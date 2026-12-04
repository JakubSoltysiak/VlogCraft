#pragma once

#include <d3d11.h>
#include <stdexcept>

extern "C" {
#include <libavutil/hwcontext_d3d11va.h>
}

namespace render_phase2 {

// Some FFmpeg builds return from a failed staging allocation without releasing
// the D3D11 lock. Observe the owned device's existing callbacks and balance only
// acquisitions left by this synchronous download on its calling thread.
class CameraTransferLock {
    AVD3D11VADeviceContext* device=nullptr;
    void* originalContext=nullptr;
    void (*originalLock)(void*)=nullptr;
    void (*originalUnlock)(void*)=nullptr;

    struct TransferScope;
    inline static thread_local TransferScope* active=nullptr;

    struct TransferScope {
        CameraTransferLock& owner;
        TransferScope* previous=active;
        int depth=0;

        explicit TransferScope(CameraTransferLock& owner) : owner(owner) { active=this; }
        ~TransferScope() {
            while (depth>0) {
                owner.originalUnlock(owner.originalContext);
                --depth;
            }
            active=previous;
        }
    };

    static TransferScope* local_scope(const CameraTransferLock& owner) {
        for (auto* scope=active; scope; scope=scope->previous)
            if (&scope->owner==&owner) return scope;
        return nullptr;
    }

    static void lock(void* opaque) {
        auto& owner=*static_cast<CameraTransferLock*>(opaque);
        owner.originalLock(owner.originalContext);
        if (auto* scope=local_scope(owner)) ++scope->depth;
    }

    static void unlock(void* opaque) {
        auto& owner=*static_cast<CameraTransferLock*>(opaque);
        owner.originalUnlock(owner.originalContext);
        if (auto* scope=local_scope(owner)) --scope->depth;
    }

public:
    CameraTransferLock()=default;
    CameraTransferLock(const CameraTransferLock&)=delete;
    CameraTransferLock& operator=(const CameraTransferLock&)=delete;

    // Install before opening decoders and restore after all decoder references
    // are destroyed. FFmpeg still owns and closes its original mutex.
    void attach(AVD3D11VADeviceContext& context) {
        if (device||!context.lock||!context.unlock)
            throw std::runtime_error("Camera transfer requires an initialized D3D11 lock");
        device=&context;
        originalContext=context.lock_ctx;
        originalLock=context.lock;
        originalUnlock=context.unlock;
        context.lock_ctx=this;
        context.lock=lock;
        context.unlock=unlock;
    }

    ~CameraTransferLock() {
        if (!device) return;
        device->lock=originalLock;
        device->unlock=originalUnlock;
        device->lock_ctx=originalContext;
    }

    template<class Transfer>
    int run(Transfer&& transfer) {
        if (!device) throw std::runtime_error("Camera transfer lock was not attached");
        TransferScope scope(*this);
        const int result=transfer();
        if (result>=0 && scope.depth!=0)
            throw std::runtime_error("Camera transfer left the D3D11 lock unbalanced");
        return result;
    }
};

} // namespace render_phase2
