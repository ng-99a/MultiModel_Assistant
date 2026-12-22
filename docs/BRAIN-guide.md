# The decision maker ("brain"): guide

`sim/brain.py` sits on top of the free-API pool (`docs/POOL-guide.md`). The pool knows how to call a model. The brain decides **what to call, in what order, how many times, and whether the answer is good enough**.

## 1. What it does for one task

1. **Plan.** A short, plain task is one step. A longer task, or one with sequence words (then, first, compare, both, each...), goes to the best reasoning model, which splits it into 1 to 6 parts as JSON: each part has a kind (`code`, `reason`, `long`, `classify`, `tools`, `fast`), a self-contained prompt, the parts it depends on, and a flag for "check this one". A bad or cyclic plan falls back to a single step.
2. **Choose a model per part.** Every (provider, model) has a score per kind, taken from real results. The best-scoring models that currently have capacity are tried first.
3. **Run.** Parts with no dependencies run in parallel (up to 4 at once). A dependent part receives the outputs of the parts it needs.
4. **Check each part.**
   - `code`: the model also writes asserts, and both are executed in an isolated Python process.
   - `reason` (and any part the planner marked costly): a critic from a different model checks it and answers `PASS` or `FAIL: reason`.
   - other kinds: only that the answer is not empty.
5. **Retry.** A part that fails its check goes to the next-best model, with the reason for the failure added to the prompt. Up to 3 tries.
6. **Combine.** For several parts, the best writing model merges them into one answer without adding facts.
7. **Learn.** Every pass or fail updates the score table, so a model that starts failing drops in the ranking and a good one rises. `state/outcomes.jsonl` keeps one line per outcome (model, kind, ok, seconds, a short reason; never the prompt).

## 2. How it picks a model

Score for a (model, kind) = `(passes + 2*0.5) / (tries + 2)` plus an exploration bonus `0.12/sqrt(tries+1)` for models with little evidence, minus a small penalty for slow models. A kind a model has never seen is estimated from how it did on other kinds. A critic avoids the model it is checking (same model: heavy penalty, same provider: light penalty).

Models are skipped when: their provider has no free key right now (cooling, at its per-minute cap, or dead), the model was just marked bad (404), or calibration found it down.

## 3. Commands

Run from the `SAI` folder.

| Command | What it does |
|---|---|
| `python3 sim brain "task"` | Plan, run, check, combine; prints the plan, which model did each part, and the answer. |
| `python3 sim brain plan "task"` | Shows the split and the top three models for each part. Calls only the planner. |
| `python3 sim brain calibrate [--levels 2,5,8] [--only provider]` | Tests every catalog model on the bench (code, judge, router, tool calls; synthetic prompts only) and fills the score table. About 24 calls per model, paced by each key's per-minute limit. |
| `python3 sim brain board` | Prints the score table. |
| add `--local` | Allow the local qwen3:8b as a last fallback (uses the laptop GPU). |

The remote page (`python3 sim/remote.py`) has a "Brain (plan, several models)" choice in the task menu.

## 4. Files

| File | Purpose |
|---|---|
| `sim/brain.py` | The decision maker. |
| `sim/pool.json` → `catalog` | The list of (provider, model) the brain may use. Add or remove models here. `pool host add` adds hosted models to it automatically. |
| `state/scoreboard.json` | Scores per model and kind. Safe to delete (it is rebuilt by `calibrate` and by use). |
| `state/outcomes.jsonl` | One line per result; the data for a future learned router. |
| `bench/brain_test.py` | 14 checks against a fake multi-model server; break the ranking, the retry or the parallelism on purpose and it fails. |

## 5. Safety

- Prompts with passwords, keys, or audio and speaker words are refused before anything leaves the laptop. Calibration is the one exception: its bench prompts are synthetic test cases (some mention private-data situations on purpose), so it bypasses the guard for those items only.
- The brain only produces text. It has no tools to move, delete or send anything.
- Free-tier terms and limits change; keep `rpm` low enough that you rarely see 429 errors.

## 6. When to run calibration again

After adding keys or models, when a model is renamed or removed, or about once a month. Use `--only provider` to refresh one provider. Live use also updates the scores, so calibration is only for the first fill and for models that are rarely chosen.

## 7. What training could add later

Nothing needs training today. After a few hundred real tasks, `state/outcomes.jsonl` can train a small router that predicts the best model from the prompt itself, which saves the planner call and the exploration cost. That is a small job for the laptop CPU or one idle gpu-host-b GPU, and I will do it when the log is large enough.
