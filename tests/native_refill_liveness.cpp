#include "../native/media.h"
#include "../native/timeline.h"

using namespace std::chrono_literals;

// Exercise the decoded-floor guard with a real producer and a queued
// successor that arrives after the request reverses across a continuous cut.
int checkRetarget(const Clip& clip){
 Producer producer(clip,0,nullptr,true,0,0);
 int64_t floor,step,epoch;
 uint64_t seeks;
 {
  std::unique_lock<std::mutex> lock(producer.guard);
  if(!producer.changed.wait_for(lock,3s,[&]{return producer.queue.size()==4&&!producer.decoding;}))return 10;
  auto& queue=producer.queue;
  floor=queue.back()->best_effort_timestamp;
  step=floor-queue[2]->best_effort_timestamp;
  if(step<=1||av_cmp_q(producer.base,clip.timebase)||producer.origin)return 11;
  producer.setRefillLocked(true,1);
  producer.current=queue.back();queue.clear();
  producer.wantedPTS=floor+4*step;
  epoch=producer.epoch;seeks=producer.seeks;
 }
 if(producer.retargetFromFloor(floor-1,clip.timebase))return 12;
 const auto target=floor+step/2;
 if(!producer.retargetFromFloor(target,clip.timebase))return 13;
 producer.releaseRefill();
 {
  std::unique_lock<std::mutex> lock(producer.guard);
  if(!producer.changed.wait_for(lock,3s,[&]{return producer.queue.size()==4;}))return 14;
  if(producer.current->best_effort_timestamp!=floor||producer.queue.front()->best_effort_timestamp!=floor+step||
     producer.epoch!=epoch||producer.seeks!=seeks||producer.peakCombinedQueue>4)return 15;
 }
 bool ready=false;
 auto picture=producer.at(clip,839,2,target,ready,false);
 if(!ready||!picture||picture->best_effort_timestamp!=floor)return 16;
 producer.cancel();
 if(producer.retargetFromFloor(target,clip.timebase))return 17;
 return 0;
}

int checkStartup(const Clip& clip){
 Producer producer(clip,0,nullptr,true,0,0);
 Frame current;std::deque<Frame> queue;
 int64_t floor,through,beyond,step;
 {
  std::unique_lock<std::mutex> lock(producer.guard);
  if(!producer.changed.wait_for(lock,3s,[&]{return producer.queue.size()==4&&!producer.decoding;}))return 20;
  current=producer.current;queue=producer.queue;
  if(!current)return 21;
  floor=current->best_effort_timestamp;through=queue[1]->best_effort_timestamp;
  beyond=queue.back()->best_effort_timestamp;step=queue[0]->best_effort_timestamp-floor;
 }
 if(producer.startupCoverage(clip,floor,through)!=StartupCoverage::ready)return 22;
 if(producer.startupCoverage(clip,floor,beyond)!=StartupCoverage::unavailable)return 23;
 {
  std::lock_guard<std::mutex> lock(producer.guard);
  if(producer.current!=current||producer.queue!=queue||producer.wantedPTS!=floor||producer.epoch!=0)return 24;
  producer.setRefillLocked(true,1);
  producer.queue.clear();
 }
 if(producer.startupCoverage(clip,floor,floor)!=StartupCoverage::pending)return 25;
 const int64_t terminal=floor+19*step;
 producer.reset(terminal,clip.timebase);
 {
  std::unique_lock<std::mutex> lock(producer.guard);
  if(!producer.changed.wait_for(lock,3s,[&]{return producer.eof&&!producer.decoding;}))return 26;
  if(!producer.current||producer.current->best_effort_timestamp!=terminal||!producer.queue.empty())return 27;
 }
 if(producer.startupCoverage(clip,terminal,terminal+step)!=StartupCoverage::ready)return 28;
 producer.cancel();
 if(producer.startupCoverage(clip,terminal,terminal)!=StartupCoverage::unavailable)return 29;
 return 0;
}

int checkRefillInterrupt(const Clip& clip,bool reset,bool timerAvailable){
 Producer producer(clip,0,nullptr,true,0,0);
 int64_t target;
 {
  std::unique_lock<std::mutex> lock(producer.guard);
  if(!producer.changed.wait_for(lock,3s,[&]{return producer.queue.size()==4&&!producer.decoding;}))return 30;
  target=producer.queue.front()->best_effort_timestamp;
  if(!timerAvailable)producer.refillWait.initialized=true;
 }
 const RefillWindow hold{Clock::now(),0,2000000,100000};
 bool ready=false;
 producer.at(clip,0,2,target,ready,true,nullptr,&hold);
 if(!ready)return 31;
 const auto armedDeadline=Clock::now()+500ms;
 while(Clock::now()<armedDeadline){
  std::unique_lock<std::mutex> lock(producer.guard);
  if(producer.refillWait.event||producer.cvRefillWaits)break;
  producer.changed.wait_for(lock,1ms);
 }
 {
  std::lock_guard<std::mutex> lock(producer.guard);
  if(!producer.holdRefill||(!producer.refillWait.event&&!producer.cvRefillWaits))return 32;
 }
 if(reset){
  producer.reset(0,clip.timebase);
  std::unique_lock<std::mutex> lock(producer.guard);
  if(!producer.changed.wait_for(lock,1s,[&]{return producer.workerEpoch==1&&producer.queue.size()==4;}))return 33;
  if(producer.holdRefill||producer.refillExpiryDelay.count||producer.epoch!=1)return 34;
 }else{
  const auto start=Clock::now();producer.cancel();producer.worker.join();
  if(seconds(start)>=1||producer.holdRefill||producer.refillExpiryDelay.count)return 35;
 }
 return 0;
}

int main(int argc,char** argv){
 if(argc!=2)return 2;
 av_log_set_level(AV_LOG_QUIET);
 Clip clip;clip.path=argv[1];clip.timebase={1,60000};
 Producer producer(clip,0,nullptr,true,0,0);
 int64_t target;
 uint64_t before;
 {
  std::unique_lock<std::mutex> lock(producer.guard);
  if(!producer.changed.wait_for(lock,3s,[&]{return producer.queue.size()==4&&!producer.decoding;}))return 3;
  target=producer.queue.front()->best_effort_timestamp;
  before=producer.decoded;
 }
 constexpr int64_t generation=2;
 const RefillWindow first{Clock::now(),0,0,100000};
 bool ready=false;
 auto picture=producer.at(clip,0,generation,target,ready,true,nullptr,&first);
 if(!ready||!picture||picture->best_effort_timestamp!=target)return 4;
 {
  // Simulate a blocked Present. The real producer starts in an indefinite
  // queue-space wait and must wake for expiry without a renderer release.
  std::unique_lock<std::mutex> lock(producer.guard);
  if(!producer.changed.wait_for(lock,2s,[&]{return producer.decoded>before;}))return 5;
  if(producer.holdRefill||producer.deferredRefills!=1||producer.queue.size()!=4||producer.epoch!=0)return 6;
  if(producer.refillExpiryDelay.count!=1||!(producer.timerRefillWaits||producer.cvRefillWaits))return 18;
  // Make room while retaining the same valid interval. A later inspection
  // with the same generation and frame must not arm another hold.
  producer.queue.pop_back();before=producer.decoded;
 }
 const RefillWindow repeat{Clock::now(),0,0,100000};
 picture=producer.at(clip,0,generation,target,ready,true,nullptr,&repeat);
 if(!ready||!picture||picture->best_effort_timestamp!=target)return 7;
 {
  std::unique_lock<std::mutex> lock(producer.guard);
  if(!producer.changed.wait_for(lock,2s,[&]{return producer.decoded>before;}))return 8;
  if(producer.holdRefill||producer.deferredRefills!=1||producer.peakCombinedQueue>4)return 9;
 }
 producer.cancel();
 if(const auto failure=checkRetarget(clip))return failure;
 if(const auto failure=checkStartup(clip))return failure;
 if(const auto failure=checkRefillInterrupt(clip,true,true))return failure;
 return checkRefillInterrupt(clip,false,false);
}
