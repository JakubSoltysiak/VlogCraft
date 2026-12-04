// Check the owned camera transfer guard in isolation, then compare normal
// D3D11 NV12 and P010 transfer bytes on a supported adapter.
#include <cerrno>
#include <cstring>
#include <iostream>
#include <memory>
#include <string>
#include <thread>

#include "../../experiments/render_phase2/camera_transfer.h"

extern "C" {
#include <libavutil/error.h>
#include <libavutil/hwcontext.h>
#include <libavutil/frame.h>
}

using render_phase2::CameraTransferLock;

static void check(bool passed, const char* message) {
    if (!passed) throw std::runtime_error(message);
}

static void av_check(int result, const char* message) {
    if (result<0) throw std::runtime_error(std::string(message)+" ("+std::to_string(result)+")");
}

struct TestLock {
    HANDLE mutex=CreateMutexW(nullptr,FALSE,nullptr);
    AVD3D11VADeviceContext device{};

    TestLock() {
        check(mutex!=nullptr,"create synthetic D3D11 lock");
        device.lock_ctx=this;
        device.lock=acquire;
        device.unlock=release;
    }
    ~TestLock() { CloseHandle(mutex); }

    static void acquire(void* context) {
        auto& self=*static_cast<TestLock*>(context);
        check(WaitForSingleObject(self.mutex,1000)==WAIT_OBJECT_0,"obtain synthetic D3D11 lock");
    }
    static void release(void* context) {
        auto& self=*static_cast<TestLock*>(context);
        check(ReleaseMutex(self.mutex)!=0,"release synthetic D3D11 lock");
    }
    void enter() { device.lock(device.lock_ctx); }
    void leave() { device.unlock(device.lock_ctx); }

    bool available_to_peer() const {
        DWORD status=WAIT_FAILED;
        std::thread peer([&] {
            status=WaitForSingleObject(mutex,0);
            if (status==WAIT_OBJECT_0) ReleaseMutex(mutex);
        });
        peer.join();
        check(status==WAIT_OBJECT_0||status==WAIT_TIMEOUT,"inspect synthetic D3D11 lock ownership");
        return status==WAIT_OBJECT_0;
    }
};

static void check_lock() {
    TestLock first, second;
    {
        CameraTransferLock guard, other;
        guard.attach(first.device);
        other.attach(second.device);
        for (const int result : {0, AVERROR(EIO)}) {
            check(guard.run([&] {
                first.enter();
                first.leave();
                return result;
            })==result,"preserve balanced transfer result");
            check(first.available_to_peer(),"balanced transfer releases the device for a peer");
        }
        check(guard.run([&] {
            first.enter();
            check(guard.run([&] { first.enter(); return AVERROR(ENOMEM); })==AVERROR(ENOMEM),
                  "return the simulated same-device allocation error");
            check(!first.available_to_peer(),"inner failure must retain the outer lock");
            check(other.run([&] { second.enter(); return AVERROR(ENOMEM); })==AVERROR(ENOMEM),
                  "return the simulated other-device allocation error");
            check(second.available_to_peer()&&!first.available_to_peer(),"unwind only the matching device");
            return AVERROR(ENOMEM);
        })==AVERROR(ENOMEM),"preserve the simulated outer allocation error");
        check(first.available_to_peer(),"a second thread can use the device after allocation failure");

        struct Cancelled {};
        bool cancelled=false;
        try {
            guard.run([&]() -> int { first.enter(); throw Cancelled{}; });
        } catch (const Cancelled&) {
            cancelled=true;
        }
        check(cancelled&&first.available_to_peer(),"unwind a cancelled transfer");
    }
    for (auto* sample : {&first, &second}) {
        const auto& device=sample->device;
        check(device.lock_ctx==sample && device.lock==TestLock::acquire && device.unlock==TestLock::release,
              "restore the original device callbacks and context");
    }
    std::cout << "Balanced, failed, nested and cancelled calls released their scoped locks.\n";
}

struct Buffer {
    AVBufferRef* ref=nullptr;
    ~Buffer() { av_buffer_unref(&ref); }
};

struct FreeFrame {
    void operator()(AVFrame* frame) const { av_frame_free(&frame); }
};

static void check_planes(AVBufferRef* device, CameraTransferLock& guard, AVPixelFormat format) {
    constexpr int width=64, height=48;
    const int rowBytes=width*(format==AV_PIX_FMT_P010LE?2:1);
    Buffer frames;
    frames.ref=av_hwframe_ctx_alloc(device);
    check(frames.ref!=nullptr,"allocate test frame pool");
    auto* layout=reinterpret_cast<AVHWFramesContext*>(frames.ref->data);
    layout->format=AV_PIX_FMT_D3D11;
    layout->sw_format=format;
    layout->width=width;
    layout->height=height;
    layout->initial_pool_size=2;
    av_check(av_hwframe_ctx_init(frames.ref),"initialize test frame pool");
    std::unique_ptr<AVFrame,FreeFrame> source(av_frame_alloc()), resident(av_frame_alloc()),
        destination(av_frame_alloc());
    check(source&&resident&&destination,"allocate test frames");
    source->format=format;
    source->width=width;
    source->height=height;
    av_check(av_frame_get_buffer(source.get(),0),"allocate test source pixels");
    av_check(av_hwframe_get_buffer(frames.ref,resident.get(),0),"allocate test D3D11 picture");
    for (int plane=0;plane<2;++plane) {
        for (int y=0;y<(height>>plane);++y) {
            auto* row=source->data[plane]+y*source->linesize[plane];
            for (int x=0;x<width;++x) {
                const int code=(19*x+37*y+71*plane)&1023;
                if (format==AV_PIX_FMT_P010LE) {
                    const int packed=code<<6;
                    row[2*x]=packed&255;
                    row[2*x+1]=packed>>8;
                } else {
                    row[x]=code&255;
                }
            }
        }
    }
    av_check(guard.run([&] { return av_hwframe_transfer_data(resident.get(),source.get(),0); }),
             "upload valid test pixels");
    av_check(guard.run([&] { return av_hwframe_transfer_data(destination.get(),resident.get(),0); }),
             "download valid test pixels");
    check(destination->format==format&&destination->width==width&&destination->height==height,
          "retain the source pixel format and dimensions");
    for (int plane=0;plane<2;++plane) {
        for (int y=0;y<(height>>plane);++y) {
            const auto* expected=source->data[plane]+y*source->linesize[plane];
            const auto* actual=destination->data[plane]+y*destination->linesize[plane];
            check(std::memcmp(expected,actual,rowBytes)==0,"round trip changed visible plane bytes");
        }
    }
    std::cout << (format==AV_PIX_FMT_P010LE?"P010":"NV12") << " visible plane bytes match.\n";
}

int main(int argc, char** argv) {
    try {
        check(argc==2,"usage: CameraTransferCheck lock|transfer");
        if (std::strcmp(argv[1],"lock")==0) {
            check_lock();
        } else {
            check(std::strcmp(argv[1],"transfer")==0,"usage: CameraTransferCheck lock|transfer");
            Buffer device;
            av_check(av_hwdevice_ctx_create(&device.ref,AV_HWDEVICE_TYPE_D3D11VA,nullptr,nullptr,0),
                     "initialize D3D11VA device");
            const auto* context=reinterpret_cast<const AVHWDeviceContext*>(device.ref->data);
            CameraTransferLock guard;
            guard.attach(*static_cast<AVD3D11VADeviceContext*>(context->hwctx));
            for (const auto format : {AV_PIX_FMT_NV12, AV_PIX_FMT_P010LE})
                check_planes(device.ref,guard,format);
        }
        return 0;
    } catch (const std::exception& error) {
        std::cerr << error.what() << '\n';
        return 1;
    }
}
