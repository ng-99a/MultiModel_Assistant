# Agent benchmark results

## Phase 0 single-shot baseline

- Benchmark: `bench/agent/` (24 multiple-choice items; self-test 24/24)
- Adapter: `single_shot.py`, one completion per item, no tools
- Model: `qwen3:8b` through the local Ollama server
- Result: **15/24 solved (62.5%)**
- 95% Wilson confidence interval: **42.7%–78.8%**
- Run timestamp: 2026-12-24 00:08:35 (local time)
- Machine/API scope: local Ollama only; no cloud model calls

Reproduce the recorded run with:

```sh
BENCH_MODEL=qwen3:8b python3 -I bench/agent/run.py \
  --agent "python3 bench/agent/adapters/single_shot.py --prompt-file {prompt_file} --workdir {workdir}" \
  --out bench/agent/results/baseline-single-shot.json
```

The raw per-item results are in `bench/agent/results/baseline-single-shot.json`.
`mini-swe-agent` was not installed, so the optional bash-agent comparison was not run.
