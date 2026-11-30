#pragma once

#include "media.h"
#include <mutex>

// Opt-in capture of a short playback run. Ring IDs, slot serials and
// process-local picture keys identify work without retaining any frames.
class PictureHandoffTrace {
    static constexpr size_t limit = 65536;
    struct Event {
        const char* name;
        int64_t us, qpc, generation, sequence, pts, value;
        uint64_t serial;
        uintptr_t identity, texture;
        intptr_t slice;
        DWORD thread;
        int ring, lane, slot;
    };
    LARGE_INTEGER clockFrequency_{}, clockStart_{}, clockEnd_{};
    FILETIME clockUtc_{};
    std::mutex mutex_;
    std::vector<Event> events_;
    std::ofstream output_;
    size_t dropped_ = 0;
    int rings_ = 0;

    uintptr_t key(const void* value) const {
        return value ? reinterpret_cast<uintptr_t>(value) ^ reinterpret_cast<uintptr_t>(this) : 0;
    }

public:
    explicit PictureHandoffTrace(const char* path) {
        QueryPerformanceFrequency(&clockFrequency_);
        QueryPerformanceCounter(&clockStart_);
        GetSystemTimePreciseAsFileTime(&clockUtc_);
        QueryPerformanceCounter(&clockEnd_);
        const auto file = std::filesystem::u8path(path);
        if (std::filesystem::exists(file)) throw std::runtime_error("Handoff trace already exists");
        output_.open(file);
        if (!output_) throw std::runtime_error("Cannot open handoff trace");
        events_.reserve(limit);
    }
    ~PictureHandoffTrace() {
        output_ << "# capacity=" << limit << ",stored=" << events_.size() << ",dropped=" << dropped_
                << ",pid=" << GetCurrentProcessId() << ",qpc_hz=" << clockFrequency_.QuadPart
                << ",qpc_before=" << clockStart_.QuadPart << ",qpc_after=" << clockEnd_.QuadPart
                << ",utc_100ns=" << (uint64_t(clockUtc_.dwHighDateTime) << 32 | clockUtc_.dwLowDateTime)
                << "\nindex,us,event,ring,lane,generation,sequence,slot,serial,picture,texture,slice,pts,value,qpc,thread\n";
        for (size_t i = 0; i < events_.size(); ++i) {
            const auto& e = events_[i];
            output_ << i << ',' << e.us << ',' << e.name << ',' << e.ring << ',' << e.lane
                    << ',' << e.generation << ',' << e.sequence << ',' << e.slot << ',' << e.serial
                    << ',' << e.identity << ',' << e.texture << ',' << e.slice << ',' << e.pts << ',' << e.value
                    << ',' << e.qpc << ',' << e.thread << '\n';
        }
    }
    // Only the compositor constructs rings.
    int openRing() { return ++rings_; }

    void add(const char* event, int ring, int lane, int64_t generation, int64_t sequence,
             int slot = -1, uint64_t serial = 0, const AVFrame* frame = nullptr, int64_t value = 0) {
        std::lock_guard<std::mutex> lock(mutex_);
        if (events_.size() == limit) {
            ++dropped_;
            return;
        }
        LARGE_INTEGER clock{};
        QueryPerformanceCounter(&clock);
        const auto us = (clock.QuadPart-clockStart_.QuadPart)*1000000/clockFrequency_.QuadPart;
        const auto texture = frame && frame->format == AV_PIX_FMT_D3D11 ? key(frame->data[0]) : 0;
        events_.push_back({event,us,clock.QuadPart,generation,sequence,frame ? frame->best_effort_timestamp : AV_NOPTS_VALUE,
                           value,serial,key(frame),texture,texture ? reinterpret_cast<intptr_t>(frame->data[1]) : -1,
                           GetCurrentThreadId(),ring,lane,slot});
    }
};
