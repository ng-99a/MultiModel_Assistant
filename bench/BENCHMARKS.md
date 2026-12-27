# Coding benchmarks for SIM

| Script | Tests | Dataset |
|---|---|---|
| `bench/polyglot/run.py` | `sim agent` (local model) | Aider polyglot, Python exercises |
| `bench/evalplus/gen.py` | `sim brain` against one pool model | HumanEval+ |

## Prerequisites
- Linux or WSL, Python 3.10+, git
- `sudo apt install bubblewrap`
- `pip install evalplus langgraph langsmith`
- `git clone https://github.com/Aider-AI/polyglot-benchmark ~/polyglot-benchmark`

## Model setup
- Agent: run Ollama, `ollama pull qwen3:8b`. The model must be a local entry in `sim/models.json`.
- Brain: `cp sim/pool.example.json sim/pool.json && chmod 600 sim/pool.json` (skip if it exists), set your keys, then `python3 sim brain calibrate`.

### Optional: Loyal 6GB

Loyal 6GB is a 27B ternary model with a 6.16 GB file, not a 6B model. Its custom weight encoding requires the
model author's pinned llama.cpp commit and patch; stock Ollama is not the supported runtime. See the
[official model card](https://huggingface.co/LoyalAI/loyal-6gb).

Install the build tools if needed, then download the model and matching patch:

    sudo apt install cmake nvidia-cuda-toolkit
    hf download LoyalAI/loyal-6gb loyal-6gb.gguf SHA256SUMS runtime/llama-cpp-base-commit.txt runtime/llama-cpp-explicit-post.patch --revision 5a1e0aadca6e25468146e0ef18e1f191102de693 --local-dir ~/models/loyal-6gb
    cd ~/models/loyal-6gb && sha256sum -c SHA256SUMS

Build the required runtime:

    git clone https://github.com/ggml-org/llama.cpp ~/src/llama.cpp-loyal
    cd ~/src/llama.cpp-loyal
    git checkout 1f1e6cb26a478c772d8d1c1d456f62ecd1a3be6c
    git apply ~/models/loyal-6gb/runtime/llama-cpp-explicit-post.patch
    cmake -S . -B build -DCMAKE_BUILD_TYPE=Release -DGGML_CUDA=ON \
      -DCMAKE_C_COMPILER=/usr/bin/gcc-12 -DCMAKE_CXX_COMPILER=/usr/bin/g++-12 \
      -DCMAKE_CUDA_HOST_COMPILER=/usr/bin/g++-12 -DCMAKE_CUDA_ARCHITECTURES=89 \
      -DLLAMA_BUILD_SERVER=ON
    cmake --build build --parallel 2 --target llama-server

Start it with `bash scripts/loyal-6gb-server.sh`, then use `--model loyal` with SIM. The launcher binds to
loopback and starts with a 4096-token context; increase it gradually if VRAM permits. Ollama remains available
for its other models.

Benchmark-generated Python code runs in bubblewrap without network access or host filesystem writes. The code
benchmark fails closed if bubblewrap is unavailable.

## Check the scripts
    python3 -I bench/code_safety_test.py
    python3 bench/harness_test.py

## Pilot (run from the repo root)
    python3 -I bench/polyglot/run.py --data ~/polyglot-benchmark --model qwen3:8b --limit 3 --out bench/results/pilot-polyglot.jsonl
    python3 bench/evalplus/gen.py --mode brain --limit 3 --out bench/results/pilot-brain.jsonl
    python3 bench/evalplus/gen.py --mode single --model PROVIDER/MODEL --limit 3 --out bench/results/pilot-single.jsonl

evalplus scores only a complete set, so the evalplus pilot checks generation, not the score.

## Full runs
Drop `--limit` and use new `--out` names. Then:

    evalplus.evaluate --dataset humaneval --samples bench/results/brain-t1.jsonl

- Repeats: `--trials N` for polyglot; a new `--out` per trial for evalplus. Choose N from how much the results move between trials.
- Each results file has a `.meta.json` with model, settings and revisions. Keep both, and commit them.
- `brain` learns as it runs. Set `SIM_STATE` to a fresh copy of your calibrated `state/` folder for each trial.
- One polyglot attempt per exercise, so scores are not comparable with Aider's leaderboard.
