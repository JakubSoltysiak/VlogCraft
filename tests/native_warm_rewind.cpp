#include "media.h"
#include "timeline.h"
#include "renderer.h"

namespace {
using namespace std::chrono_literals;

void require(bool condition, const char* message) {
    if (!condition) throw std::runtime_error(message);
}

template<class Ready> void await(Ready&& ready) {
    const auto deadline = Clock::now() + 5s;
    while (!ready()) {
        require(Clock::now() < deadline, "Timed out waiting for a real decoder interval");
        Sleep(1);
    }
}

void run(const char* config, const char* outputs, DXGI_FORMAT format, const std::string& mode) {
    Plan plan(config);
    Renderer renderer(plan, nullptr, true);
    const auto& outgoing = plan.clips.at(0);
    const auto& incoming = plan.clips.at(1);
    Producer producer(outgoing, outgoing.inTick, renderer.hw, false, 8, 6);
    constexpr int64_t generation = 12;
    auto select = [&](const Clip& clip, int64_t frame, int64_t epoch, bool prefer) {
        bool ready = false;
        return producer.at(clip, frame, epoch, plan.sourceTick(clip, frame), ready, false,
                           nullptr, nullptr, prefer);
    };
    for (auto frame = outgoing.position; frame < outgoing.end; ++frame)
        await([&] { return bool(select(outgoing, frame, generation, false)); });
    await([&] { return producer.primeRewind(plan, outgoing, incoming, outgoing.end - 1, generation,
                                          [](const auto&) { return true; }); });
    Frame warm, live, successor;
    await([&] {
        std::lock_guard<std::mutex> lock(producer.guard);
        if (producer.epoch != producer.workerEpoch || !producer.current || producer.queue.empty()) return false;
        require(producer.warm.size() >= 2, "Expected the already retained exact warm interval");
        warm = producer.warm[0]; successor = producer.warm[1]; live = producer.current;
        return true;
    });
    D3D11_TEXTURE2D_DESC descriptor{};
    require(warm != live && warm->format == AV_PIX_FMT_D3D11 && live->format == AV_PIX_FMT_D3D11 &&
            warm->data[0] == live->data[0] && warm->data[1] != live->data[1], "Distinct hardware slices were not retained");
    reinterpret_cast<ID3D11Texture2D*>(warm->data[0])->GetDesc(&descriptor);
    require(descriptor.Format == format, "Unexpected decoder plane format");
    require(warm->best_effort_timestamp == live->best_effort_timestamp, "The decoded floors differ");
    require(producer.adoptRewind(incoming, generation), "The prepared rewind was not adopted");
    const auto frame = incoming.position;
    require(select(incoming, frame, generation, false) == live, "The ordinary rule was bypassed with preference disabled");
    require(select(incoming, frame, generation + 1, true) == live, "A different transport generation reused the warm preference");
    auto otherClip = incoming;
    require(select(otherClip, frame, generation, true) == live, "A different clip reused the warm preference");
    if (mode == "packet") {
        auto impostor = retain(warm.get());
        require(impostor->opaque_ref && av_buffer_make_writable(&impostor->opaque_ref) == 0,
                "The MOV key frame has no source sample identity");
        impostor->opaque_ref->data[0] ^= 1;
        {
            std::lock_guard<std::mutex> lock(producer.guard);
            producer.warm[0] = impostor;
        }
        require(select(incoming, frame, generation, true) == live,
                "Equal timestamps allowed reuse of a different source packet");
        av_buffer_unref(&impostor->opaque_ref);
        require(select(incoming, frame, generation, true) == live,
                "Missing packet provenance allowed warm reuse");
        {
            std::lock_guard<std::mutex> lock(producer.guard);
            producer.warm[0] = warm;
        }
    }
    {
        std::lock_guard<std::mutex> lock(producer.guard);
        auto different = retain(successor.get());
        different->best_effort_timestamp++;
        producer.warm[1] = different;
    }
    require(select(incoming, frame, generation, true) == live, "Different successor PTS incorrectly enabled warm preference");
    {
        std::lock_guard<std::mutex> lock(producer.guard);
        producer.warm[1] = successor;
    }
    require(producer.warmRewindHits == 0, "A rejected match counted as a warm rewind");
    auto selected = select(incoming, frame, generation, true);
    if (mode == "duplicate")
        require(selected == live && producer.warmRewindHits == 0, "A repeated-PTS key picture replaced the live floor");
    else
        require(selected == warm && producer.warmRewindHits == 1, "The exact adopted rewind did not select the warm hardware slice");
    for (const auto& entry : {std::make_pair("-live.rgba16f", live), std::make_pair("-warm.rgba16f", selected)}) {
        auto& slot = *renderer.available();
        renderer.draw(slot, plan, frame, generation, {{&incoming, entry.second}});
        renderer.capture(slot, std::string(outputs) + entry.first);
    }
    renderer.drain();
}
}

int main(int argc, char** argv) {
    if (argc != 4 && argc != 5) return 2;
    try {
        av_log_set_level(AV_LOG_QUIET);
        run(argv[1], argv[2], std::strcmp(argv[3], "nv12") == 0 ? DXGI_FORMAT_NV12 : DXGI_FORMAT_P010,
            argc == 5 ? argv[4] : "historical");
        return 0;
    } catch (const std::exception& failure) {
        std::cerr << failure.what() << '\n';
        return 1;
    }
}
