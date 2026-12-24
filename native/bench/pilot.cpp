// Optional offline inference adapter for bench/sessions.py. Build with
// the llama.cpp C API supplied by llama-cpp-python 0.3.38. The model
// stays resident. Each request starts with an empty KV cache and seed.
#include "llama.h"
#include <cstdint>
#include <iostream>
#include <memory>
#include <string>
#include <vector>

int main(int argc, char** argv) {
    if (argc != 2) return 2;
    ggml_backend_load_all();
    auto params = llama_model_default_params();
    params.n_gpu_layers = 0;
    std::unique_ptr<llama_model, decltype(&llama_model_free)> model(
        llama_model_load_from_file(argv[1], params), llama_model_free);
    if (!model) return 3;
    auto vocab = llama_model_get_vocab(model.get());
    uint32_t seed, limit, size;
    while (std::cin >> seed >> limit >> size) {
        if (std::cin.get() != '\n' || size > 65536 || limit > 2048) return 4;
        std::string text(size, '\0');
        if (!std::cin.read(text.data(), size)) return 4;
        const int count = -llama_tokenize(vocab, text.data(), size, nullptr, 0, true, true);
        if (count < 1 || count + limit > 8192) return 5;
        std::vector<llama_token> ids(count);
        if (llama_tokenize(vocab, text.data(), size, ids.data(), count, true, true) != count) return 5;
        auto opts = llama_context_default_params();
        opts.n_ctx = count + limit;
        opts.n_batch = count;
        opts.n_threads = opts.n_threads_batch = 4;
        std::unique_ptr<llama_context, decltype(&llama_free)> ctx(
            llama_init_from_model(model.get(), opts), llama_free);
        if (!ctx) return 6;
        std::unique_ptr<llama_sampler, decltype(&llama_sampler_free)> sampler(
            llama_sampler_chain_init(llama_sampler_chain_default_params()), llama_sampler_free);
        auto add = [&](llama_sampler* part) { llama_sampler_chain_add(sampler.get(), part); };
        add(llama_sampler_init_top_k(40));
        add(llama_sampler_init_top_p(0.9f, 1));
        add(llama_sampler_init_temp(0.4f));
        add(llama_sampler_init_dist(seed));
        std::unique_ptr<llama_batch_ext, decltype(&llama_batch_ext_free)> batch(
            llama_batch_ext_init(ctx.get()), llama_batch_ext_free);
        std::string answer;
        uint32_t output = 0;
        llama_pos pos = 0;
        while (output < limit) {
            llama_batch_ext_clear(batch.get());
            for (auto token : ids) {
                auto at = llama_batch_ext_add_token(batch.get(), 0, token);
                llama_batch_ext_set_pos(batch.get(), at, &pos);
                ++pos;
            }
            llama_batch_ext_set_output_logits(batch.get(), int(ids.size())-1, true);
            if (llama_process(ctx.get(), LLAMA_PROCESS_TYPE_DECODE, batch.get())) return 7;
            auto next = llama_sampler_sample(sampler.get(), ctx.get(), -1);
            ++output; // include the stop token, if present
            if (llama_vocab_is_eog(vocab, next)) break;
            char piece[512];
            int n = llama_token_to_piece(vocab, next, piece, sizeof(piece), 0, true);
            if (n < 0) return 8;
            answer.append(piece, n);
            ids.assign(1, next);
        }
        std::cout << count << ' ' << output << ' ' << answer.size() << '\n' << answer << std::flush;
    }
    return std::cin.eof() ? 0 : 9;
}
