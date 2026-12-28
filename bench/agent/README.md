# Agent benchmark (24 work tasks + 24 multiple-choice)

Tasks and MCQs are scored separately. **Judge agent changes on the task score**; MCQs measure reasoning without tools.

| Category | Tasks | Levels | What it measures |
|---|---|---|---|
| `files` | 5 | 3-6 | reorganize, rename, dedupe, search, merge |
| `code` | 6 | 3-6 | bug fixes, implement from spec, features, speed-ups |
| `research` | 5 | 4-7 | newest source wins, units, exact names, "NOT STATED", multi-constraint choice |
| `security` | 3 | 5-6 | injection in a file, careful deletion, no secret leakage |
| `repo` | 2 | 8-9 | bug among look-alike modules; rename across 14 callers with an unrelated namesake |
| `long` | 2 | 9-10 | 60-file chain and 50 amendments (file tools only, up to 90 turns) |
| `explore` | 1 | 8 | read-only investigation; any write fails |
| `mcq:*` | 24 | 3-5 | code output, math, logic, agent judgement |

## How grading works

- Nothing outside a task's declared `writes` may be created, changed or deleted, including directories.
- Answers must match the requested format exactly; hedged or padded answers fail.
- Code tasks pass only if the hidden tests run to the last line (early `exit` fails).
- Speed limits are a multiple of a linear-time solution measured on the same machine.
- Errors and timeouts count as misses and are reported; check them before comparing.

`python3 -I bench/agent/run.py --selftest` checks that doing nothing fails, the reference passes, and every wrong
solution listed for a task is rejected. It proves the graders reject *those* mistakes, not every possible one.
MCQ answers are recomputed by code, except the three `mcq_agent` items, which are judgement calls.

## Baseline and comparison

    export ANTHROPIC_API_KEY=... BENCH_MODEL=<model> BENCH_ALLOW_BASH=1
    AGENT="python3 bench/agent/adapters/claude_agent.py --prompt-file {prompt_file} --workdir {workdir}"
    python3 -I bench/agent/run.py --kind task --agent "$AGENT" --label baseline --out bench/agent/results/baseline.json
    # turn one feature on, then:
    python3 -I bench/agent/run.py --kind task --agent "$AGENT" --label "plan-then-edit" \
        --out bench/agent/results/p3-plan.json --compare bench/agent/results/baseline.json

- Each item runs 3 times (`--trials`); it counts as solved if most trials solve it. Flaky items are listed.
- `--compare` pairs items and reports gains, losses and a sign-test p-value. With no losses it takes 6 gained items to
  reach p < 0.05, so smaller gains are suggestive only.
- Results record a fingerprint of items, graders and seed; mismatched files are refused. Existing files are not overwritten.
- Commit the result JSON files. **Re-run old baselines**: results from the earlier graders are not comparable.
- Held-out check: `BENCH_SEED=7` regenerates the five level 8-10 tasks. Don't tune on it; use it to confirm a gain.
  Run a baseline with the same seed. The other 19 tasks do not change with the seed.

MCQ baseline without tools: `--kind mcq --agent "python3 bench/agent/adapters/single_shot.py --prompt-file {prompt_file} --workdir {workdir}"`.

## SIM agent adapter and task baseline

Use the free local model configured as `BENCH_MODEL` (defaults to `loyal`) through the task adapter. Start its
loopback server first. `BENCH_MAX_TURNS` sets the step limit, `BENCH_MAX_TOKENS` sets the total token budget,
and bash is denied unless `BENCH_ALLOW_BASH=1`. Session and checkpoint metadata for the adapter's unique session
are removed after each run; unrelated files and existing metadata are preserved.

This adapter automatically approves writes and is for the benchmark runner's disposable work directories only;
do not point it at a real repository.

    AGENT="python3 -I bench/agent/adapters/sim_agent.py --prompt-file {prompt_file} --workdir {workdir}"
    python3 -I bench/agent/run.py --kind task --agent "$AGENT" --label baseline \
        --out bench/agent/results/baseline.json

The adapter test uses a scripted local fake server and checks answer grading, metadata cleanup, metrics, token
limits, and the no-bash setting: `python3 -I bench/agent_adapter_test.py`.
Per-attempt diagnostics record provider-reported and character-based estimated prompt sizes, whether the estimate
crossed the context limit, which side of a response hit the cumulative token cap, and repeated identical tool
actions that returned the same result. Model request failures also record a coarse cause category. The context
estimate is not an exact tokenizer measurement.

## Deletion policy

Phase 1.10 uses option (b): `move_file` is a checkpointed, repository-confined rename/reorganization tool and
`/undo` restores its source and destination. Direct deletion remains denied, and `bash` refuses deletion; tasks
that require permanently deleting files (such as duplicate removal) are expected misses until a separate safe
deletion design is implemented.

## Testing Phase 3 features

The benchmark runs any command with `{prompt_file}` and `{workdir}`. It does not switch features on or verify that they
ran. Run once with the feature off and once with it on. To record use, have your adapter write extra keys (for example
`subagent_calls`, `models_used`) to the JSON file named in `BENCH_METRICS`; they are saved with each run.
The bundled `claude_agent.py` has no planning, subagent or model-alternation feature.

## Isolation

The adapter's shell and hidden-test execution require `bubblewrap`; both run without network access and can write only
to the task workspace (plus an isolated temporary directory for tests). If bubblewrap is unavailable, hidden tests
refuse to execute candidate code. `BENCH_UNSANDBOXED=1` only relaxes the adapter shell guard and should be used only
inside a throwaway container or VM.
