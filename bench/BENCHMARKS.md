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

## Check the scripts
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
