// Minimal file-in, text-out harness for the optional on-device experiment.
// Build against the llama.cpp headers corresponding to the installed library.
#include "llama.h"
#include "ggml-backend.h"
#include <cstdio>
#include <vector>
#include <string>
#include <iostream>
#include <iterator>

int main(int argc, char **argv) {
    if (argc != 3) return 2;
    const std::string task(std::istreambuf_iterator<char>(std::cin), {});
    if (task.empty() || task.size() > 4096) return 3;
    auto cpu = ggml_backend_load((std::string(argv[2]) + "/libggml-cpu-x64.so").c_str());
    if (!cpu) return 9;
    llama_backend_init();
    llama_model_params mp = llama_model_default_params();
    mp.n_gpu_layers = 0;
    llama_model *model = llama_model_load_from_file(argv[1], mp);
    if (!model) return 4;
    auto cp = llama_context_default_params();
    cp.n_ctx = 1536;
    cp.n_batch = 256;
    cp.n_ubatch = 16;
    cp.n_threads = 1;
    cp.n_threads_batch = 1;
    llama_context *context = llama_init_from_model(model, cp);
    if (!context) return 5;
    const auto *vocabulary = llama_model_get_vocab(model);
    std::vector<llama_token> ids(1024);
    int n = llama_tokenize(vocabulary, task.data(), int(task.size()), ids.data(), int(ids.size()), true, true);
    if (n < 1 || n > 1024) return 6;
    llama_sampler *pick = llama_sampler_init_greedy();
    for (int i=0; i<128; i++) {
        if (llama_decode(context, llama_batch_get_one(ids.data(), n)) != 0) return 7;
        auto token = llama_sampler_sample(pick, context, -1);
        if (llama_vocab_is_eog(vocabulary, token)) break;
        char buf[4096];
        int len = llama_token_to_piece(vocabulary, token, buf, sizeof buf, 0, true);
        if (len < 0 || len > int(sizeof buf)) return 8;
        std::cout.write(buf, len).flush();
        std::fprintf(stderr,"token %d\n",i);
        ids[0] = token;
        n = 1;
    }
    llama_sampler_free(pick);
    llama_free(context);
    llama_model_free(model);
    llama_backend_free();
    return 0;
}
