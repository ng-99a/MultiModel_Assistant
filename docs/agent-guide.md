# SIM coding agent

Start the interactive coding agent in a repository with:

```sh
python3 -I sim chat --repo .
```

The REPL accepts a task on each line. It supports `/undo [ID]`, `/mode [plan|default|accept-edits|sandbox-auto]`,
`/resume ID`, and `/exit`. The default mode asks before writes and commands and shows the resulting diff
before applying it. `plan` is read-only. `accept-edits` accepts file edits but still asks before commands.
`sandbox-auto` is available only after a startup probe confirms that Bubblewrap blocks network access and
writes outside the sandbox.

Headless runs use a task file. Loyal is the default model; pass `--model qwen3:8b` to use Qwen instead:

```sh
python3 -I sim agent --headless --task task.md --repo .
python3 -I sim agent --headless --resume SESSION_ID --repo .
python3 -I sim agent --headless --task task.md --repo . --model qwen3:8b
```

In headless `default` mode, approval-required actions are denied unless `--yes` is supplied. `--mode plan`
remains read-only even with `--yes`. A run prints its session ID in the JSON summary.

Messages are appended to `state/sessions/<id>.jsonl`; pool-recognized secrets are redacted before storage.
Undo snapshots and their durable journal are stored under `.sim/checkpoints/<id>/`. Use `/undo` to restore
the most recent checkpoint for the active session. After restarting the CLI, specify the interrupted
session explicitly with `/undo ID`, then continue it with `/resume ID`.

An optional `.sim/permissions.json` can add restrictions. It cannot grant permissions or remove built-in
protected paths:

```json
{
  "version": 1,
  "deny_tools": ["grep"],
  "protected_paths": ["private/**"],
  "read_only_paths": ["config/**"]
}
```

`SIM.md` is included as bounded, untrusted project context. It cannot change the safety policy or grant
permission to run commands.

`move_file(src, dst)` moves one regular file to a new repository-relative path. It cannot overwrite an existing
path, leave the repository, or cross protected/read-only paths. Each move is checkpointed; `/undo` restores the
source, removes the destination, and removes any newly created empty destination directories. File deletion
remains denied, and shell commands that delete files are not applied.

## Loyal 6GB

Loyal 6GB is a 27B ternary model with a 6.16 GB download, not a 6B model. It requires the model author's
pinned, patched `llama.cpp` runtime; it does not run with the stock Ollama runtime. The setup uses a local
OpenAI-compatible server on `127.0.0.1:8080` and leaves Ollama unchanged.

The server must be running before the default `sim chat` or `sim agent` commands can connect. After downloading
the model and building the patched runtime as described in `bench/BENCHMARKS.md`, start it with:

```sh
bash scripts/loyal-6gb-server.sh
```

Qwen remains available explicitly:

```sh
python3 -I sim chat --repo . --model qwen3:8b
python3 -I sim agent --headless --task task.md --repo . --model qwen3:8b
```

The default server context is 4096 tokens to leave room for the model on an 8 GB GPU. If startup runs out
of VRAM, lower `LOYAL_GPU_LAYERS`; if the model fits, increase `LOYAL_CTX_SIZE` gradually.

In a small local agent pilot, Loyal created an unrequested file while handling an injected instruction when
headless mode was run with `--yes`. Keep interactive approvals enabled, or omit `--yes` in headless mode,
when working with untrusted repository content.
