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

To explore multiple local implementations, pass an explicit candidate count:

```sh
python3 -I sim agent --task task.md --repo . --model qwen3:8b --route local --best-of 3
```

Each candidate runs in a separate temporary Git worktree with the current safe, uncommitted workspace
overlaid. Cloud routing is refused. Candidate diffs are shown separately; choosing one still asks for
per-file approval before applying changes, which are checkpointed and undoable. With no interactive
terminal, candidates are reported but nothing is applied. The candidate count has no default.

For a read-only second opinion, configure a local reviewer from a different model family:

```sh
python3 -I sim agent --headless --task task.md --repo . --model qwen3:8b --route local \
  --reviewer gpt-oss:20b
```

The primary model can call `review_diff()` to send the sanitized tracked-file diff to that local model.
The reviewer has no tools, cannot apply edits, and its findings are untrusted suggestions. Reviewer
models must be marked `tier: local` and have a different `family` in `sim/models.json`; this option
cannot be combined with cloud routing.

### Model privacy policy

The coding agent defaults to local models. `--route local` stays local; `--route hybrid` starts local and
hands off only on an observable failure; `--route cloud` uses only agent candidates from `.sim/routing.json`.
A cloud request requires both `--allow-cloud` and explicit repository consent; without those, cloud routing
is disabled. Each candidate must be explicitly listed as supporting tool calls, its provider must have
`allow_code: true`, and all four per-task/per-day request and token caps must be positive integers. `null`
means no cap and disables cloud requests.

Create `.sim/routing.json` with this structure. The empty/false settings below intentionally keep cloud
disabled; choose your own provider, model and caps only after reviewing the data-sharing policy:

```sh
mkdir -p .sim
```

```json
{
  "version": 1,
  "cloud_enabled": false,
  "default_route": "local",
  "providers": {
    "provider-name": {"allow_code": false}
  },
  "agent_candidates": [
    {
      "provider": "provider-name",
      "model": "tool-capable-model",
      "supports_tool_calls": true
    }
  ],
  "budgets": {
    "per_task": {"requests": null, "tokens": null},
    "per_day": {"requests": null, "tokens": null}
  },
  "escalation": {
    "same_action_repeats": null,
    "failed_tool_errors": null
  },
  "handoff_history": "compact"
}
```

Before sending, the agent scans the complete serialized request—including message content, tool results, and
tool-call arguments—for its secret/private patterns, and blocks protected path references (`.env`, `.git`,
`state/`, and `sim/pool.json`). A match fails closed; it is not redacted and sent. These checks cannot identify
every sensitive value. Cloud request/token caps are reserved before each provider attempt; retries and
fallbacks count. `--dry-run-cloud` applies routing, privacy, and budget checks but sends nothing and consumes
no budget. Keep `cloud_enabled` false unless you intend to allow transfer. Credentials remain in existing
provider configuration and are never copied into `.sim/routing.json` or session files.

For a configured setup, `--route hybrid --allow-cloud` enables eligible handoff; add `--dry-run-cloud` to
exercise the policy without sending. `--yes` does not enable cloud use. One-shot read-only `sim chat TASK...`
remains local-only. Verify the boundary with `python3 -I bench/agent_modelio_test.py`,
`python3 -I bench/agent_routing_test.py`, `python3 -I bench/agent_budget_test.py`, and
`python3 -I bench/pool_test.py`; the local loopback request path is exercised by
`python3 -I bench/agent_adapter_test.py`.

In headless `default` mode, approval-required actions are denied unless `--yes` is supplied. `--mode plan`
remains read-only even with `--yes`. A run prints its session ID in the JSON summary.
An empty local model reply is treated as a malformed response and sent through the agent's existing action-format
repair path; empty cloud replies still fail closed.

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

`git_diff()` shows sanitized changes to tracked files. `git_commit(message)` commits only staged regular-file
changes and always displays the staged diff and asks for interactive approval; `--yes` cannot approve it.
Staged deletions, protected paths, and secret-like staged content are refused. Git hooks and signing are disabled
for this tool so a commit cannot execute repository hooks or trigger a signing command.
The approved index and parent commit are fingerprinted and must remain unchanged until the commit.

An optional `.sim/mcp.json` may configure exact stdio server commands and per-server tool allow-lists. MCP
servers run in a Bubblewrap copy with no network; file changes are discarded. Every `mcp_call` asks for
interactive approval even with `--yes`. Server configuration cannot provide environment variables or credentials.
For example:

```json
{
  "version": 1,
  "servers": {
    "local-search": {
      "command": ["python3", "mcp_server.py"],
      "tools": ["search"]
    }
  }
}
```

Each listing or call starts a fresh process, so MCP servers must not rely on client-side session state.

An optional `.sim/skills/<name>/SKILL.md` contains on-demand guidance for a narrow workflow. Skill names use
lowercase letters, digits, and hyphens. When skills exist, the agent lists their names in its prompt and can
load relevant content with `use_skill(name)`. Skill text is untrusted repository data; it cannot change
permissions, safety rules, or the user's task. Skill files are local-only and are never executed.

An optional `.sim/hooks.json` can set `before_tool` and `after_tool` lists of argv arrays. Each hook receives
JSON on stdin containing its event, the tool action, and (for `after_tool`) the tool result. Hooks run in the
network-disabled Bubblewrap copy; their file changes are discarded. A failing `before_tool` hook prevents the
agent action from running. Hook errors are reported to the model as tool observations.

```json
{
  "version": 1,
  "before_tool": [["python3", "-m", "ruff", "check", "."]],
  "after_tool": []
}
```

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
