# SIM coding agent

Start the interactive coding agent in a repository with:

```sh
python3 -I sim chat --repo .
```

The REPL accepts a task on each line. It supports `/undo`, `/mode [plan|default|accept-edits|sandbox-auto]`,
`/resume ID`, and `/exit`. The default mode asks before writes and commands and shows the resulting diff
before applying it. `plan` is read-only. `accept-edits` accepts file edits but still asks before commands.
`sandbox-auto` is available only after a startup probe confirms that Bubblewrap blocks network access and
writes outside the sandbox.

Headless runs use a task file:

```sh
python3 -I sim agent --headless --task task.md --repo . --model qwen3:8b
python3 -I sim agent --headless --resume SESSION_ID --repo . --model qwen3:8b
```

In headless `default` mode, approval-required actions are denied unless `--yes` is supplied. `--mode plan`
remains read-only even with `--yes`. A run prints its session ID in the JSON summary.

Messages are appended to `state/sessions/<id>.jsonl`; pool-recognized secrets are redacted before storage.
Undo snapshots and their durable journal are stored under `.sim/checkpoints/<id>/`. Use `/undo` in the
interactive CLI to restore the most recent checkpoint for the active session.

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
