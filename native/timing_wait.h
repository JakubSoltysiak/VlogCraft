#pragma once
#include <mutex>
// Per-thread deadline wait; no global timer-resolution or power-plan change.
struct DeadlineWait {
 HANDLE timer=nullptr,event=nullptr;Distribution overshoot;
 DeadlineWait(HANDLE input):event(input){timer=CreateWaitableTimerExW(nullptr,nullptr,0x2,TIMER_ALL_ACCESS);}
 ~DeadlineWait(){if(timer)CloseHandle(timer);}
 void wait(int64_t microseconds){
  microseconds=std::clamp<int64_t>(microseconds,100,20000);auto began=Clock::now();
  if(timer){
   LARGE_INTEGER due;due.QuadPart=-microseconds*10;
   if(SetWaitableTimer(timer,&due,0,nullptr,nullptr,FALSE)){
    HANDLE handles[2]={event,timer};DWORD result=MsgWaitForMultipleObjectsEx(2,handles,25,QS_ALLINPUT,MWMO_INPUTAVAILABLE);
    if(result==WAIT_OBJECT_0+1)overshoot.add(std::max(0.,seconds(began)*1000-microseconds/1000.));return;
   }
  }
  MsgWaitForMultipleObjectsEx(1,&event,(DWORD)std::max<int64_t>(1,(microseconds+999)/1000),QS_ALLINPUT,MWMO_INPUTAVAILABLE);
 }
};

// Used only for a producer's finite refill hold. The producer guard serializes
// arming/resetting the wake event with renderer release, epoch reset and stop.
struct RefillExpiryWait {
 HANDLE event=nullptr,timer=nullptr;
 bool initialized=false;
 ~RefillExpiryWait(){if(timer)CloseHandle(timer);if(event)CloseHandle(event);}
 void wake(){if(event)SetEvent(event);}
 bool wait(std::unique_lock<std::mutex>& lock,Clock::time_point deadline){
  if(!initialized){
   initialized=true;
   timer=CreateWaitableTimerExW(nullptr,nullptr,0x2,TIMER_MODIFY_STATE|SYNCHRONIZE);
   if(timer)event=CreateEventW(nullptr,TRUE,FALSE,nullptr);
  }
  if(!timer||!event||!ResetEvent(event))return false;
  const auto remaining=std::chrono::duration_cast<std::chrono::nanoseconds>(deadline-Clock::now()).count();
  if(remaining<=0)return true;
  LARGE_INTEGER due;due.QuadPart=-std::max<int64_t>(1,remaining/100);
  if(!SetWaitableTimer(timer,&due,0,nullptr,nullptr,FALSE))return false;
  HANDLE handles[]={event,timer};
  const auto timeout=static_cast<DWORD>(std::min<int64_t>(INFINITE-1,remaining/1000000+26));
  lock.unlock();
  const auto result=WaitForMultipleObjects(2,handles,FALSE,timeout);
  if(result!=WAIT_OBJECT_0+1)CancelWaitableTimer(timer);
  lock.lock();
  return result==WAIT_OBJECT_0||result==WAIT_OBJECT_0+1;
 }
};
