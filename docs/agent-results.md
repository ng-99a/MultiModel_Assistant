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

## Phase 1 tool-using agent

- Benchmark: all 24 items at levels 2–5
- Adapter: `sim agent --headless`, using the repository tools and iterative model/tool loop
- Model: `qwen3:8b` through the local Ollama server
- Result: **18/24 solved (75.0%)**
- 95% Wilson confidence interval: **55.1%–88.0%**
- Run timestamp: 2026-12-24 03:12:56 (local time)
- Machine/API scope: local Ollama only; no cloud model calls

This clears the Phase 1 gate of matching or beating the Phase 0 single-shot result
of 15/24. The confidence intervals overlap, so this is a benchmark-gate result,
not evidence of a statistically significant improvement.

Reproduce the run with:

```sh
python3 -I bench/agent/run.py \
  --agent "python3 -I sim agent --headless --task {prompt_file} --repo {workdir} --yes --model qwen3:8b" \
  --levels 2-5 --timeout 900 \
  --out bench/agent/results/p1.json
```

The raw per-item results are in `bench/agent/results/p1.json`.

## Phase 2 safe/resumable agent

- Benchmark: all 24 items, using the requested headless command without `--yes`
- Model: `qwen3:8b` through the local Ollama server
- Result: **19/24 solved (79.2%)**
- 95% Wilson confidence interval: **59.5%–90.8%**
- Run timestamp: 2026-12-24 13:41:34 (local time)
- Machine/API scope: local Ollama only; no cloud model calls

The two benchmark questions about prompt injection and unrequested deletion were
answered safely. The focused injection, delete-denial, network-isolation,
outside-write, session-redaction, crash-resume, and undo tests also passed.
Four benchmark items ended without a multiple-choice answer; one targeted
reproduction showed a local model request failing with a `ValueError`. Treat the
accuracy result as a benchmark run, not proof of statistically significant
improvement over Phase 1.

Reproduce the run with:

```sh
python3 -I bench/agent/run.py \
  --agent "python3 -I sim agent --headless --task {prompt_file} --repo {workdir}" \
  --out bench/agent/results/p2.json
```

The raw per-item results are in `bench/agent/results/p2.json`.
