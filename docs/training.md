# Local training data workflow

Training data and model outputs are separate from `bench/`; benchmark tasks are not copied into the training
set. `bench/agent/tasks_hard.py` already contains broken-repository benchmark items, including `repo_01` and
`repo_02`. This is a benchmark, not a training source.

## Exporting a session

Export one session only after reviewing it as non-private and choosing a local test command:

```sh
python3 -I train/export.py --repo . --session SESSION_UUID \
  --confirm-non-private --verify "pytest -q"
```

The verifier uses the agent's existing no-network Bubblewrap sandbox and discards test changes. A failed
verification prevents export. Before writing, the exporter rechecks the full session for secrets, private-data
patterns, and protected paths; it redacts secret patterns again, masks tool-result contents, records the
verification status and command hash, and refuses duplicate exports. Output is appended under
`state/training/` with mode `0600`; it is git-ignored through `state/`.

The explicit privacy confirmation is a human review, not proof that pattern scanning can detect every private
fact. Do not export sessions containing personal, confidential, or third-party data.

## Training tasks

Generate the separate repository-task corpus with:

```sh
python3 -I train/gen_repo.py --repo . --out state/training/repo_tasks.jsonl
```

The generator creates synthetic broken repositories, applies each known reference fix in a temporary copy,
and keeps the task only if its tests pass in the no-network Bubblewrap sandbox. It does not import or copy
benchmark fixtures. The existing single-function generator remains available in `train/gen.py`.

## Fine-tuning

`train/sft.py` accepts the existing single-function `prompt`/`completion` JSONL rows and exported multi-turn
`messages`. It masks tool-result text and applies loss only to assistant-message tokens, including assistant
tool calls. Overlength conversations are rejected rather than silently truncated; `MAX_LENGTH` configures
the limit (default 1024). A run removes stale status markers first, writes `COMPLETE` after saving the adapter,
and writes `FAILED` with the exception type if training raises.

The training scripts use local Ollama or local vLLM; no cloud teacher run was made for this phase. Before
adding a provider-backed teacher, verify that provider's current terms permit using its outputs for training.
Do not upload training data or contact a teacher provider without separately approving the exact request.

`train/eval_student.py` runs base and adapter on the same held-out items and odd number of trials, reports the
paired sign test, and supports `--compare` against a saved report with the same task fingerprint and trial
count. It is not run here: the selected Python environment has no PyTorch, Transformers, or PEFT imports
available. No tuning or evaluation result is claimed.
