# Agent benchmark

24 hard multiple-choice items in 4 groups: code output (10), math (8), logic (3), agent judgement (3).
Gold answers are checked by running a `verify` program, so `--selftest` proves each answer is right.

    python3 -I bench/agent/run.py --selftest
    export BENCH_MODEL=qwen3:8b            # your local model
    python3 -I bench/agent/run.py --agent "python3 bench/agent/adapters/single_shot.py --prompt-file {prompt_file} --workdir {workdir}" --out bench/agent/results/baseline-single-shot.json

Any agent works if it reads `{prompt_file}`, may use `{workdir}`, and prints `ANSWER: <letter>` on its last line.
The results JSON holds the solved count, accuracy, and a 95% Wilson interval.
