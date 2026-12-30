# Local and cloud routing for `sim agent`

This document records the design and implementation gates for Phases 1–5. No real cloud request is permitted
before Phase 6; current tests use fakes only.

## Current gate status

Phases 0–4 are implemented and their focused regressions pass. Phase 5's fake-server routing, resume,
privacy/cap mutation checks, and task-grader self-tests pass. The requested full local benchmark with
`--dry-run-cloud` and escalation spot-check has not been run: there is no repository routing config with
user-selected caps/candidate, and the Loyal server is unavailable. No benchmark or escalation rate is claimed
from that missing run. Phase 6 remains blocked until the user approves each exact live request; Phase 7 depends
on those approved runs and a held-out evaluation.

## Modes and opt-in

`sim agent` accepts `--route local|hybrid|cloud`.

- `local` is the default and preserves today's agent behavior exactly: use only the selected configured local
  model, require a loopback endpoint, and do not attempt cloud fallback.
- `hybrid` starts locally and may hand off only on the observable failure signals below. Cloud routing is
  disabled unless the routing configuration explicitly opts in. Until then, a hybrid request behaves
  locally and reports that cloud routing is disabled if escalation is needed.
- `cloud` uses only the configured agent cloud candidates. It still requires cloud opt-in, repository
  eligibility, provider permission to receive code, the privacy gate, and available budgets. It never
  bypasses permissions or sandbox restrictions.

The non-secret routing configuration is `.sim/routing.json`; absent settings mean cloud is disabled and
the route is local. The route can be set per invocation, but CLI flags cannot enable cloud against a disabled
configuration. Provider credentials remain in the existing provider configuration/state and are never copied
into `.sim/routing.json`, session files, or logs. After explicit opt-in, a user may set the configured
default route to `hybrid`; opting in alone does not silently change the default.

## Model interface and candidates

Routing belongs behind a `RoutedModel` implementing the same `complete(messages, max_tokens, timeout)`
interface and response shape as `ModelIO`. `AgentLoop` should remain responsible for the task/tool lifecycle;
it should not know provider-specific request or response details. The local model continues through the
existing `ModelIO` path, including its loopback check. Do not weaken `ModelIO` to make routing work.

The cloud handoff calls `pool.ask(messages=..., tools=..., candidates=...)`. Agent-step candidates are a
separate configured list, not the general `code`, `fast`, or other task pool. Each candidate must have
verified tool-call support for the configured provider/model. Do not infer that capability from a model's
name or general coding role. An empty or invalid list cannot fall back to arbitrary pool candidates.

## Privacy gate (Phase 2)

No `RoutedModel` cloud request may be sent until the gate is implemented and tested. Eligibility requires
both a per-repository opt-in and a provider setting that permits code. Before calling `pool.ask`, scan the
complete serialized outgoing request with `pool.SECRET` and `pool.PRIVATE`: all message content, tool
results, and tool-call arguments.

The implemented configuration is `.sim/routing.json`. Cloud requires the invocation's `--allow-cloud`,
`cloud_enabled: true`, an `allow_code: true` repository flag, a listed candidate declared to support tool calls,
the provider's separate `code_ok: true` flag in `sim/pool.json`, and positive per-task and per-day request/token
caps. Missing flags or caps disable eligibility. `pool.ask` now scans
the full serialized payload, including tool calls, and always rejects references to `.env`, `.git`, `state/`,
and `sim/pool.json`. A block raises an explicit error before any provider request; it is not redacted and
sent. `bench/pool_test.py`, `bench/agent_routing_test.py`, and `bench/agent_modelio_test.py` exercise this
boundary with fake data.

The pool's optional provider-wide `tpm`, `rpd`, and `tpd` caps are a second budget layer. They are configured
per provider, persisted separately from routing-session counters, and do not have default numeric limits.

Pattern checks cannot prove that arbitrary content originated from a protected file or detect every private
value. Agent tools prohibit reading protected paths, and outgoing secret/private pattern matches fail closed.

## Escalation signals (Phase 3)

Before the first step, escalate only when locally computable request facts show the local context cannot fit
the system prompt, tool schemas, task, and reserved output. During execution, escalation is allowed only for
observable failures:

| Signal | Evidence |
| --- | --- |
| The next request cannot fit local context | Exact tokenization or an estimator validated against the local backend shows the request exceeds its context |
| Local server fails after its existing retry/fallback | No local answer was produced |
| Tool call remains unparseable after one repair retry | The requested step cannot be executed |
| Same tool call and arguments recur with the same result while the workspace is unchanged | The agent made no progress |
| Failed edits or tool errors recur | Repeated execution failures; tune the count on validation data |
| `--verify "<command>"` fails after the model says it is done | An external check contradicts the completion claim |

Do not escalate for permission denials, user-rejected actions, sandbox errors, privacy blocks, or test-harness
errors. A more capable model cannot resolve those gates. Do not add difficulty-based, learned, or speculative
triggers in this phase; there is not yet labeled routing data.

The implementation catches explicit local context-overflow and local provider failures. It retries one
malformed response locally before escalating, then stays on cloud for the task. Repeated action/result and
failed-tool thresholds are configuration values; `null` disables those signals rather than selecting an
unvalidated threshold. `--verify` runs inside the no-network Bubblewrap workspace and discards file changes;
a failing verification becomes an observation for the next model turn. The local `chars/4` estimator has not
been validated against the local tokenizer, so it is not used to preemptively escalate context overflow.

## Handoff and session behavior

Handoff resumes from the current workspace and conversation history; it never re-executes completed tool
calls. Convert history to the selected provider's message format, including tool-call IDs and the relevant
Ollama/OpenAI differences. Start with compact history containing the task, files changed, the failing
observation, and recent steps. Keep a full-history mode for comparison.

Once escalated, remain on cloud for the rest of that task to avoid route flip-flopping and resending a
growing history to the local context. If the provider is unavailable or the budget is exhausted, stop with an
explicit reason; do not retry indefinitely. Record route, model, escalation reason, and token counts per step.
Use provider-reported counts when present; otherwise mark counts as estimates. Store these events in a
separate protected session sidecar, not in model-visible conversation messages, and preserve the route when
resuming. Compact handoff preserves the initial task and recent history and adds the escalation reason and
changed-file list; `handoff_history: "full"` keeps the entire conversation.

## Budgets (Phase 4 prerequisite)

Cloud is also disabled when no hard caps are configured. The budget store reads per-task and per-day
request/token caps from `.sim/routing.json`; no numeric defaults are supplied. It preflights the serialized
payload estimate plus requested output allowance before each provider/key attempt, so retries and provider
fallbacks consume the same budget. Reservations and the UTC daily counter persist in protected
`state/agent-cloud-budget.json` across restarts; per-task counters are keyed by session ID.

`--dry-run-cloud` records whether a request would be sent and why, but sends nothing and consumes no budget.
It uses the same routing, privacy, and budget preflight without contacting a provider.

## Validation order

Keep cloud execution disabled through Phases 0–5. Use scripted fake local/cloud servers to validate every
signal and exclusion, local-only behavior, privacy blocks, budgets, provider errors, resume after escalation,
and non-reexecution of prior writes. Disabling either the privacy gate or budget checks must make a test fail.
Run the task benchmark in dry-run mode and inspect a sample of proposed escalations before any real cloud
request. Phase 6 requires separate user approval before each real request.

## Phase 6 live replay status

Two keyless Groq replay pairs are stored under `bench/agent/results/`:

- `phase6-groq-format-replay.json`: a trivial native-tool-call format check returned one `format_ping`
  tool call.
- `phase6-groq-code02-replay.json`: one code_02 request returned a native `glob` tool call. The approved
  one-request cap prevented the next agent step, so the task did not complete.

The replay test uses these recorded responses with a loopback fake pool and makes no network request.
