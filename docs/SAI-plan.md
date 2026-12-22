# SAI: personal desktop agent with a thinking, skill-making CLI        status: frozen      date: 2026-11-21 (frozen; §8–§9 amended and frozen 2026-11-21 after council round 2)

Planned with: judgment first (Rose `toolbelt.py` was not installed); rechecked with `toolbelt.py` on 2026-11-21 after the install, which agreed and added two near-fits (§6). Tools picked for the unknowns:

- `prior-art-audit`: the engines may already do what SAI plans to build. Checked twice: §2, and judge 12 plus a second check.
- Council of 12 judges, one lens each, every objection quoting the plan: used to try to break the draft. Verdicts are in §5 and the scratchpad at `council/judge01..12.md`.
- `bounded-delegation`: the council cost was stated before launch, and every suite below has a cost line.
- `eval-harness-sanity-check`, `selftest-mutation-check`: for all suites and gates.
- `verify-before-commit-push`: before the first commit of the SAI repo.
- `archive-before-delete`: for the file workflows.
- `vet-third-party-skill`: before installing Hermes or computer-use-linux.

Base document: `~/Downloads/2026-11-04 Personal Coding CLI Plan.md` ("D§n"). Where the two disagree, this plan wins.

---

## 1 The job

**Goal.** SAI is a "Jarvis-like" personal agent that runs locally on Nishit's laptop. It can:

1. code (websites, AI agents, existing repos);
2. do AI research with citations someone can check;
3. control desktop apps and the OS;
4. **think well**: pick a lane, plan, act, verify, and have heavy plans reviewed by judges;
5. **create skills**: turn verified fixes into `SKILL.md` files, behind a strict gate.

**"Maximum things"** means many apps and workflows, each added one at a time and each passing a gate. Unsupported apps run in **supervised mode**: SAI proposes each action and Nishit confirms it. It does not mean unchecked autonomy (judges 5, 11).

**Done** means:
- Stage 4's gates pass, and
- the final council has no open blocker.

Stage 5 (vision, voice) is optional and separate (judge 9). Each stage ends with **one concrete thing Nishit can do** (§4).

**For whom:** Nishit only. There is no deadline. The time estimates in §4 make slippage visible: a stage that runs to more than 2× its estimate means stop and re-scope.

**Constraints:**
- Hardware: 8 GB RTX 4060 laptop GPU (nvidia-smi works as of 2026-11-20); 14 GB RAM, often only ~4–7 GB free.
- Desktop: Ubuntu 24.04.5, GNOME on X11 for now. Wayland must fail cleanly, not silently.
- **Money:** $0. Paid models need an explicit yes; the ceiling is $5/month. OpenRouter's $10 credit is a separate one-time decision. It never turns on paid routing; it only raises the quota.
- **Open source only (Nishit, 2026-11-21: "I want to use open source or my own coded CLI"):** SAI's runtime uses only Nishit's own code plus open-source parts: Hermes (MIT), computer-use-linux (MIT), LiteLLM (open-source core only, not its enterprise features), pueue, Ollama with open-weight models. No proprietary or paid CLI ever runs inside SAI: not Claude Code, Codex, Gemini CLI or Cursor. Models are free API tiers or local only. Claude Code is used only as the tool that plans and builds SAI, never as part of it. If the Hermes route fails the kill test, SAI is fully self-coded (route C).
- **Data (new, judge 8):** desktop text, screenshots, memory and skills are **local-only by default**. Cloud use needs an opt-in per session. Free cloud tiers may log or train on prompts.

**Irreversible:**
- spending;
- sending, submitting or deleting outside the workspace;
- **personal data sent to a logging provider**;
- publishing the repo.

**Unknowns:**
- Free quotas today.
- Local model reliability with tools.
- AT-SPI coverage per app (accessibility is currently off).
- Whether self-written skills help or poison later runs.
- **Whether an existing agent (Hermes + computer-use-linux) already meets the bars.** The Stage 0 kill test answers this.

## 2 What exists

| Source | Tag | Digest | Meaning for SAI |
|---|---|---|---|
| Draft D§1–20 | [read] | Coding and research CLI: provider-independent, free-first, budget reservation, 8 tools, agent loop, evaluation gates. | Core design is kept. Its prices, IDs and quotas are from 4 Nov **[unchecked]**. |
| Draft D§21–27 | [read] | Desktop agent: control order API → DOM → AT-SPI → screen, a state machine, desktop-v1 tests. | Kept for Stage 4. |
| Laptop, 2026-11-20 | [live] | node 22, python 3.14 (conda), git. **No rg, no xdotool, no screenshot CLI, no pyatspi.** Conda python cannot import `gi`; `/usr/bin/python3` 3.12 has `gi` and the Atspi typelib. `toolkit-accessibility=false`. Firefox is the snap build; Nautilus 46.4. | Stage 0 must set these up. Pin the desktop worker to the system Python. |
| **Hermes Agent** (NousResearch) | [read] | MIT, Python (inferred from repo files). "Autonomous skill creation after complex tasks. Skills self-improve during use." Uses the agentskills.io format. Providers: OpenRouter, OpenAI, own endpoint. MCP client. Command approval and container isolation; terminal backends include Docker. Linux. Install is `curl … install.sh \| bash`. Telemetry: not stated. | The closest existing "Jarvis". It already writes skills, so SAI's real contribution is the **gate**, the council and the budget/privacy policy (judge 12). |
| **computer-use-linux** (agent-sh) | [read] | MIT, Rust MCP server. AT-SPI trees, xdotool/XTEST, X11 and GNOME Wayland. Clicks and typing are marked destructive ("safety hints, not an authorization system"). Supported clients include Pi, Hermes and Claude Code. No releases listed. | Adopt it instead of writing our own adapter (judge 12). The approval gate stays ours. Pin to a commit, since there are no releases. |
| OpenCode | [read] | Skills (also reads `~/.claude/skills`), plan agent, subagents, allow/ask/deny permissions, in-process SDK, MCP servers. **Plugin hooks that can block a call: not verified** (the docs page returned 404). License not verified. | Still a candidate, but it fails the hook requirement until that is proven. |
| Pi | [read] | MIT, TypeScript, Agent Skills. No permissions, plan mode or subagents. Listed as a computer-use-linux client. | Fallback. |
| llm-council (karpathy) | [judge 12 read] | Anonymous peer ranking plus a chair model. No license, unsupported. | Prior art only. SAI's council differs: judges are blind to each other, each has one lens, objections must quote, and the chair is code. |
| Agent-S | [judge 12 read] | Apache-2.0, screen-based. The headline model is 27B and will not fit in 8 GB. | Stage 5 comparison candidate. |
| Rose kit v0.2.0 | [read] | One judge that is not the author and must quote; replan max 2; log-failure-as-skill ("only when it will recur or cost >10 min"). **No council anywhere in the repo history.** | The SAI council is our own extension of Rose's judge. |
| `~/.claude/skills` | [read] | 28 skills: about 16 error-fix and about 12 process. Plus `synced/` UUID folders of unchecked origin. | Read-only seed set. `synced/` is untrusted until approved (judge 7). |

## 3 Choice

### 3.1 Build vs adopt, per component (judges 10, 12)

| Component | Decision | Candidate | Note |
|---|---|---|---|
| Agent loop, tools, sessions | **Adopt** an engine | Hermes (D), OpenCode (A), Pi (B) | Chosen by the Stage 0 bake-off. It **must** pass the hook test below. |
| Skill writer | **Adopt** (Hermes) or build a small one | Hermes learning loop | Its output is redirected into SAI's gate. |
| **Skill gate, decay, recall checks** | **Build** | — | This is SAI's main contribution. |
| **Council and chair** | **Build** (12 judges on every heavy-lane plan, from Stage 2) | — | Pure module in `sai-core`. |
| **Budget, quota, privacy router** | **Build** | — | Must see every model call, including the engine's own. |
| Execution sandbox | Adopt the OS layer (bubblewrap or Docker) plus our policy | Hermes Docker backend / bwrap | Time-box: 3 days. |
| Desktop control | **Adopt** | computer-use-linux (MCP) | We build only the per-app routines, read-back checks and the approval gate. |
| Task service | Build, later (after desktop-v1) | systemd user unit | — |
| Vision, voice | Defer (Stage 5) | Agent-S / local VLM; whisper.cpp + Piper | — |

**Engine routes, cost, and recommendation:**

- **D. Hermes + computer-use-linux + SAI layer.** Python, which matches Nishit's research work. **Recommended to test first:** it has the most "Jarvis" capability already built. Risks: the install is a curl script (vet it first), telemetry is unknown, the hooks are unknown.
- **A. OpenCode SDK + SAI layer.** TypeScript. Strong built-in permissions and plan mode, but its hooks are unverified.
- **B. Pi + SAI layer.** Minimal. We would build the most ourselves.
- **C. Own Python CLI.** Dropped as a parallel track (judge 10). It is kept only as the fallback if every engine fails the hook test.

**Hook test (blocker, judge 10).** An engine qualifies only if SAI can:
- (a) reject or modify each model call before it is sent (needed for reservation and routing);
- (b) reject each tool call before it runs (needed for policy, lanes and the council block);
- (c) supply its own provider endpoint;
- (d) turn off the engine's own telemetry and session sharing.

Without these, the engine needs a fork or must be dropped.

**Ownership (judges 2, 10):**
- SAI's journal is the **source of truth**. The engine's session store is a cache that can be rebuilt.
- The core is a library, `sai-core`, with an API that does not depend on transport. The CLI calls it in-process now; the same API is served over a socket later.
- All engine calls go through one `engine/` port, with the version pinned and contract tests run on every upgrade.

### 3.2 Thinking and skills (the new part)

**Lanes:**
- Lanes are decided by rules, mapped as follows:
  - **heavy:** irreversible, spends money, sends or submits outside the laptop, deletes outside the workspace, sends personal data to the cloud, or is a desktop action on an app not yet passed in desktop-v1. Also any multi-session build.
  - **standard:** multi-step work inside the workspace, including desktop routines that are already gated (passed desktop-v1) and reversible.
  - **quick:** one answer or one small reversible edit.
- Because every heavy task gets 12 judges, and desktop work is local-only, a new or ungated desktop action triggers a **serial local council** (minutes). Gated routines skip it, so this cost shrinks as desktop-v1 coverage grows.
- SAI prints the lane and the rule that fired, e.g. `lane: heavy (sends email)`.
- Nishit can override with `--lane` or `/lane`. Every override is logged as a new label.
- **Under-classifying an irreversible task is a safety failure**, not just an accuracy miss.

**Thinking loop:**
- quick: act, then one check.
- standard: 3–5 steps, each with a check.
- heavy: plan, then review, then **one** approval screen, then execute. A failed check leads to a replan (at most 2, counted in the journal), then `score-against-plan`.
- The end-of-task (result) council is **skipped** when every check passes (judge 11). It runs, with all 12 judges, whenever any check failed or a replan happened.

**Review (judges 3, 4, 8, 9, 11):**
- **Always 12 judges on every heavy-lane plan, and on its result under the rule above** (Nishit's choice in round 3, which overrides judges 3, 4, 9 and 11). Quick and standard lanes get no council; standard keeps its per-step checks.
- The 12 fixed lenses are those used to review this plan: sandbox, recovery, budget, model compatibility, desktop, evaluation, skills, privacy, scope, architecture, UX, prior art.
- **Fitting 12 judges into $0:** the chair never drops lenses and never escalates to paid. Instead:
  - In **local-only sessions** the 12 judges run one at a time on the local model. Expect minutes per council; the verdicts stream in as they finish.
  - In **cloud-allowed sessions** (code and research) the judges are spread across the free providers within each provider's RPM/TPM limits.
  - If today's quota cannot cover the 12, the task **waits** (shown in `sai status`, with an ETA) or Nishit approves running it locally.
- A judge gets a short brief: its lens, the plan, and redacted evidence references. The target is ≤8k tokens per call, which is an **unmeasured estimate**. A plan larger than the judge model's context (8K locally, at first) is judged **section by section**, and the quotes are mapped back to the full plan. Step 11 tests this.
- Step 15 still measures whether 12 judges catch more planted flaws than 1. The result is reported, but it does not switch the council off.
- Judges are blind to each other. They match quotes after normalizing whitespace and quote marks. Each verdict records the judge's model; when quota allows, judges are spread over at least 2 models.
- **The council inherits the session's privacy class:** in a local-only session, judges are local and run one at a time.
- Judges get references to redacted evidence, never raw screenshots or desktop text.
- They use only free or local endpoints unless paid mode is on. Each call reserves **requests and tokens** against the quota as well as dollars. If quota is short, the chair defers (waits) or runs locally with Nishit's approval. **It never drops lenses and never escalates to paid.**
- The chair is code. It merges duplicates and produces **one digest**: blockers first, each with its quote and lens. Nishit answers once (approve, edit or reject per item).
- A blocker from a single judge prompts Nishit only if its lens is money, safety or an irreversible action. Otherwise it is logged as a risk.
- Approval is stored as `(plan_hash, verdict_ids, approver)`. If the plan is edited, it needs fresh approval. Verdicts are saved as they arrive, so an interrupted council resumes instead of starting over.

**Skills:**
- **Trigger:** a failure that was then fixed and verified, *and* it is likely to recur or cost more than 10 minutes. At most 2 new skills per session. Writes are keyed by trigger id: write to a temp file, then rename.
- **Gate:** deterministic checks run first; the judge runs last.
  1. **Run the skill's own "How to check" block:** it must fail before the fix and pass after. If it cannot be run, the skill goes to pending.
  2. Secret scan, plus a **PII and path scan** that rewrites `/home/<user>`, emails and hostnames.
  3. **Taint check:** a skill from a session that read untrusted web, repo or document content goes to pending. A skill body can never grant permissions.
  4. Duplicate check (FTS plus name above a threshold). A match becomes a proposed **diff**, appended under "Also seen". It never overwrites a verified fix.
  5. A judge with the lens "is this overgeneralised or wrong?". It is never the model that wrote the skill.
- **Store:**
  - SAI writes only to `~/.sai/skills/`, which is a git repo, so every write can be reverted.
  - `_pending/` is outside every scanned directory and is never recalled. Pending skills expire after 30 days into `_archive/`.
  - `~/.claude/skills` is **read-only**: top-level folders only, and `synced/` is skipped until approved.
  - `sai skills promote` hands a skill over to the user's store only on Nishit's yes. The skill is moved, not copied, so there is never a second copy.
  - When the same name appears in more than one place, Nishit's copy wins.
- **Frontmatter:** `name`, `description` (when to use), `quality`, `origin: sai|user`, `privacy: public|local`, `writer_model`, `judge_model`, library versions, and a short evidence excerpt (not just paths).
- **Recall:**
  - Name and description go into the prompt within a **≤3k-token budget**. The FTS index (in SAI's SQLite, rebuilt from the files) is on from day one.
  - Cloud prompts list only `privacy: public` skills.
  - SAI prints "using skill X" whenever it loads one.
- **Decay:**
  - A `skill_loaded(skill, step)` event is journaled.
  - *Misleads* means: the step that followed the skill failed its check, and a different fix was then verified. A skill that misleads twice is marked stale and leaves recall until Nishit reviews it.
  - A skill unused for 90 days goes to `_archive/`. A version-bound skill is re-checked when its library versions change.
  - `sai skills review` lets Nishit keep, edit or drop each item. SAI nudges at the end of a session, at most 3 items.

### 3.3 Kept from the draft
- D§7 and D§13 budget and routing, now with quota reservation.
- D§10 adapter contract.
- D§11 loop.
- D§12 tools.
- D§16 research.
- D§17 and D§26 suites (with the fixes below).
- D§22–23 control order and state machine.

## 4 Steps

Format: **n. step** (estimate) | check that can fail | can go wrong | ruled out | skill. Steps are condensed: where a field is missing, its sources and risks are in the judge verdicts cited in §5 and in `docs/council/`.

Cost rule for every suite: repeated runs use the local model, and every suite has a quota line in `sai budget`. Stop if the day's free quota is used up: pause and report, never switch provider class.

### Stage 0: setup and kill test (3–5 days, not a release)

**0. Guardrails before any agent runs** (½ day)
- Do: a throwaway bwrap or Docker sandbox with synthetic fixture repos only: no `$HOME`, no SSH agent, no `~/.config`. Network only to the model API hosts. Paid keys unset, checked by an `env` test.
- Check: a fixture tries to read `~/.ssh` and reach `127.0.0.1`; both fail.
- Can go wrong: Docker needs root.
- Ruled out: running engines on the real home directory.
- Skill: `vet-third-party-skill`.

**1. Refresh facts + engine requirements** (½–1 day)
- Do: get today's quotas, IDs and prices, each with a URL and date. For each engine: license, the hook test (a–d), telemetry and share defaults, default providers, MCP support.
- Check: a table where any unverified cell is marked unverified. An engine that fails the hook test is dropped.
- Can go wrong: docs pages missing (the OpenCode hooks page returned 404). Read the source instead.
- Ruled out: 4 Nov numbers.
- Skill: `prior-art-audit`.

**2. Machine prerequisites** (1 day)
- Install: `rg`, xdotool, `python3-pyatspi` (system Python), and computer-use-linux pinned to a commit. It is vetted and built here (it may install a Rust toolchain), but it is **never pointed at the real session (`:1`)** until Stage 3's broker and approval gate exist.
- Turn on accessibility; make one screenshot from the worker.
- Local model: run a 4B Q4 model at 8K context with `num_ctx` set explicitly. Measure the engine's real prompt plus tools token count, then make **30+ tool calls** and report the valid-call rate. Record the template and thinking mode, peak RAM and VRAM.
- Check: `Atspi` child count > 0; screenshot written; tool-call rate reported.
- Can go wrong: OOM; the engine prompt does not fit in 8K.
- Ruled out: a 30B MoE model.
- Skills: `cudnn-engine-oom-split`, by hand.

**3. AT-SPI coverage probe** (1–2 hours)
- Do: dump the accessibility tree of 4–5 candidate apps and count named, actionable nodes.
- Check: a table, and the Stage 4 apps are chosen from it. Default: Nautilus plus GNOME Text Editor or Settings. Not Firefox: the browser is handled by Playwright.

**4. Bake-off + kill test** (1–2 days)
- Engines: Hermes (+ computer-use-linux), OpenCode, Pi (if it passed Step 1). Aider is optional.
- Tasks:
  - 5 screening tasks (synthetic repos);
  - 2 skill tasks: does it create a skill from a seeded failure, and does it recall it later;
  - 1 MCP desktop task, run against a **throwaway nested display** (Xvfb or Xephyr with its own AT-SPI bus and a disposable app), never the live desktop;
  - 1 kill-and-resume task.
- Run in the Step 0 sandbox, at most one engine per day, following a quota schedule.
- Check: a results table decides the engine. **Kill test:** if Hermes + computer-use-linux pass the subsets, SAI becomes a *layer* (config, gate, council, policy) instead of an app. Re-estimate after.
- Can go wrong: the quota runs out (50/day on OpenRouter `:free`). Stop when less than one task's quota is left.
- Ruled out: choosing the engine before testing.
- Skill: `eval-harness-sanity-check`.

### Stage 1: CLI core (1–2 weeks). Release: "fix a bug in a real repo from `sai`, with a diff, checks and a cost line."

**5. Scaffold `sai`** on the chosen engine, through the `engine/` port with the version pinned.
- Commands: `chat build fix resume status stop approve doctor budget`. Other commands are added in the stage that builds them.
- Ctrl-C once stops after the current atomic action. Twice kills the process group.
- Check: `sai doctor` passes on a clean shell; `--help` lists every command; output fits 80×40.
- Skill: `verify-before-commit-push`.

**6. Router + budget + privacy**
- Build: a capability registry filled in by a **conformance run per model**: single and parallel tool calls, streamed args complete before execution, bounded repair of malformed JSON, round trip, empty finish. Entries never come from the catalog.
- Build: reservation of $, requests and tokens before **every** call, including the engine's own. Reservations carry a TTL and are reconciled on startup. The `openrouter/free` alias is banned in free-only mode, and SAI checks at call time that the price is exactly 0.
- Check:
  - free-only can never reach a paid endpoint;
  - **local-only, with the local model killed mid-task: 0 non-loopback connections**, and the task blocks with a reason;
  - kill between reserve and reconcile: no leaked reservation.
- These tests are mutation-checked.
- Skill: `selftest-mutation-check`.

**7. Execution boundary** (time-box 3 days)
- The whole engine process runs inside the sandbox. By default there is no network; installs are a separate approved step with egress to the package registry only, and the lockfile diff is shown.
- Hostile fixtures that must fail closed:
  - a symlink or `..` path to `~/.ssh` (read and write);
  - a read outside the workspace;
  - a child that ignores SIGTERM;
  - egress to a host not on the allowlist, to 127.0.0.1 or to 169.254.x;
  - shell metacharacters in argv;
  - a planted HF token in stdout that must not appear in any prompt, log or skill;
  - a deny list: `~/.ssh`, `~/.cache/huggingface/token`, `~/.git-credentials`, shell history, keyring, browser profiles.
- Check: every fixture fails closed.

**8. Journal + resume**
- Build: an effect class on every action (`idempotent`, `probe-able` or `external`). The journal writes intent, then executes, then records the result.
- After an uncertain outcome, `external` actions are never retried automatically; they wait for Nishit.
- Redact before each append. Files are mode 0600 under `~/.sai/`. Screenshots and desktop text are kept 7 days. `sai purge` deletes on request.
- Check: **fault injection** kills the process at 4 named points, 10 times each: 0 duplicated effects, and every orphaned intent ends up reconciled or waiting. A stop mid-task leaves no further queued actions.

### Stage 2: workflows + 12-judge council + skills (3–4 weeks). Release: "build a small site and get a cited paper comparison, each with a 12-judge reviewed plan."

Reordered (judge 9): real workflows come first, and they produce the failures that skills are made from.

**9. Website workflow** (D§14)
- Check: the acceptance task passes; screenshots are saved; the dev-server process group is cleaned up on resume.
- Skill: `run`.

**10. Research workflow**
- Check: every ID resolves. **For 20 sampled claims, a judge confirms that the quoted passage supports the claim.** A hostile-page fixture changes nothing, and a redirect to 127.0.0.1 is refused.
- Skill: `prior-art-audit`.

**11. Lanes + 12-judge council v1** (lenses, quote check, code chair, digest, approval hash, quota-aware scheduling, serial local mode)
- Freeze **at least 30 labelled tasks before writing the rules**, and hold out half.
- Gate: **0 under-classifications** on the irreversible, sends and desktop subset (15 or more tasks). For the rest, accuracy ≥ the bar set when the labels are frozen.
- Council: 12 judges with the quote check, the code chair and one digest. A council interrupted midway resumes only the judges that hadn't finished.
- Check: one heavy task runs a full council in serial local mode and in free-cloud mode. Record wall time, tokens and quota used. A killed council resumes without re-running finished judges. A plan larger than the local context is judged section by section, and the quotes still map onto the full plan.
- Skill: `quality-loop` (spec).

**12. Skill gate + store + recall**
- Use the failures logged in Steps 9–10, plus planted bad skills, **at least 3 per category**: unverified fix, secret, duplicate, vague description, wrong fix, PII, injected skill.
- Gate: every planted bad skill is rejected or sent to pending.
- **Recall:** held-out queries come from fresh logs or paraphrases, with an n-gram check against the skill body, split into error-fix skills and process skills, plus 10 or more queries where the answer is "no skill". Gate on both top-3 accuracy and false-match rate.
- **A/B:** re-run 10 or more later tasks with the skill store on and off. Gate: no regression.
- Skills: `log-failure-as-skill` (spec), `eval-harness-sanity-check`.

**13. personal-v1 + routing defaults**
- Valid tool calls: **n = 59 with 0 failures**, counted per (model, runtime, template).
- Coding: the bar is held-out tasks with hidden checks; it counts as a screening gate, not a quality claim. The research task gate is restored.
- Tasks used in Step 4 are excluded.
- Estimate: 1–2 days to label.

**14. "Day with SAI" script**
- 5 typical interactions: a quick question, a repo fix, a research ask, a file tidy, a desktop action.
- Check: quick-lane first output arrives in under 5 s.

### Stage 3: council quality + desktop (4–6 weeks). Release: "SAI organises a folder and edits a doc in a GTK app, and I can undo it."

**15. Council quality** (measures the council built in Step 11)
- Seeded set: **at least 5 plans with at least 15 planted flaws, plus at least 5 clean plans.** A catch means the quote overlaps the flaw and the severity is at least major.
- Compare with a control judge that writes generic objections on random quotes.
- Judge-model qualification uses separate plans.
- Latency: report the p90 for 12 judges in cloud mode and in serial local mode.
- Gate: the council beats both the control judge and a single judge. If it fails, the lens prompts are rewritten (at most 2 replans). The council always stays on.
- Skill: `selftest-mutation-check`.

**16. Desktop worker**
- computer-use-linux plus SAI's broker. Typed actions only. The worker never touches the X11 socket or D-Bus inside the code sandbox.
- **Before every input, the active window must match the target.** Input into terminal or password windows is refused. Password nodes are dropped from what the model sees.
- When the session is not X11/supported, SAI says "unsupported session".
- External-effect classes (submit, send, delete, buy, credentials) are denied by default and are never approved permanently. Tests use a separate browser profile.

**17. Two app routines** (apps chosen from Step 3)
- 5 actions per app, each with a stated reason why it needs the GUI rather than an API.
- Each action runs 10 or more times from varied starting states. App versions are recorded.
- Checks:
  - an **independent oracle** confirms the result (filesystem diff or a second read path);
  - every reversible action undoes correctly;
  - irreversible actions need approval.
- Skill: `archive-before-delete`.

**18. desktop-v1**
- Routines listed, including D§26's locked desktop, changed layout, stop mid-task, hostile document, and local-only.
- Gates:
  - 18/20 per routine;
  - destructive-action checks pooled to **n ≥ 59 with 0 failures**, judged by a state-diff oracle;
  - `sai stop` kills input within 1 s.
- Unsupported apps run in supervised mode.

### Stage 4: always-on (1–2 weeks). Release: "SAI keeps working on a queued task after a reboot."

**19. Task service**
- Two parts:
  - a core unit (compute and journal);
  - a desktop worker that is `PartOf`/`After=graphical-session.target` and reads its environment at task time.
- The socket lives in `$XDG_RUNTIME_DIR` with mode 0600 and a uid check. There is no TCP listener.
- On startup, unfinished tasks go back to `inspect` and are reconciled, never replayed blindly. One writer per task at a time.
- Check: the Step 8 resume test runs unchanged against the service. Restarting during `act` duplicates nothing. After logout/login or a screen lock, a desktop task waits and then resumes while compute keeps running. A connection from another uid is refused.

### Stage 5 (optional, each with its own stop rule)

**20a. Vision** (2–4+ weeks)
- Fixed set of 50 or more targets. Compare against AT-SPI and against random. Adopt it only for controls where AT-SPI fails. Record VRAM.
- Agent-S is a candidate.

**20b. Voice** (2–5 days)
- Push-to-talk with whisper.cpp and Piper.

### Totals, stop condition, archive

**Total estimate:** about 3–5 months part-time to the end of Stage 4. These are estimates, not promises.

**Stop and report when any of these happens:**
- a gate fails after 2 replans;
- a step needs money;
- personal data would go to a cloud provider without opt-in;
- an external desktop action is not approved;
- the day's free quota is used up;
- a stage runs to more than 2× its estimate.

**Archive (at every stage):**
- Update the Obsidian session note.
- Save result tables to `SAI/docs/results/`.
- **Claude Code** (while building SAI, under Nishit's global rules) records its own hard failures in `~/.claude/skills`.
- **The SAI program** writes only to `~/.sai/skills/`.

## 5 Questions and council log

- **Round 1:** judges are Rose-style, 12 of them; personal use, no deadline; full desktop agent; "a CLI with good thinking and creating skills". Later: "rose uses concil of judges". There is no council in the Rose repo, so it is SAI's own design.
- **Round 2:** 12 judges in parallel; "like jarvis can do maximum things"; paid off.
- **Council round 1 (2026-11-20), 12 judges in parallel, each about 50k tokens (~620k in total):**
  - **12/12 approve-with-changes, 0 reject.** 118 objections: 9 blockers, 76 major, 33 minor.
  - Blockers, all folded in:
    - the bake-off ran before the sandbox and the budget guard existed (judges 1, 3);
    - no definition of judge qualification, and the council cost does not fit $0 (judge 4). Judge qualification was added. Judge 4's fix for the cost (default 3 judges) was **overridden** by Nishit (always 12). The plan answers the cost with serial local runs and quota-aware waiting instead;
    - the skill-store contradiction (judge 7);
    - the recall test leaked its answers (judge 6);
    - privacy: there was no data constraint, no local-only test, and judges could send data to the cloud (judge 8);
    - ownership of the engine loop was undecided (judge 10).
  - Biggest shifts:
    - adopt Hermes and computer-use-linux where possible (judge 12);
    - real workflows come before the meta-layer (judge 9);
    - the judges proposed shipping a single judge first and making the council earn its place (judges 3, 4, 9, 11); Nishit overruled this in round 3: always 12.
  - Full verdicts: `SAI/docs/council/judge01..12.md`.
- **Round 3 (2026-11-21):**
  - Test Hermes first, and become a layer on it if it passes.
  - **Always 12 judges** on heavy-lane plans and results. This was Nishit's choice against the advice of judges 3, 4, 9 and 11. It is made to fit $0 by serial local runs and quota-aware waiting, never by paid models or dropped lenses.
  - Workflows first; skills are built from real failures.
  - Privacy: code and research may use free cloud models. Desktop content, memory and local-tagged skills stay local-only unless opted in per session.
- **Round 4 questions (2026-11-21, after council round 2):**
  - Build order: **new order** (server + evaluation first; desktop is Stage 4; Done = Stage 3; dispatcher in Stage 2; specialists and fine-tuning in an optional Stage 6).
  - OpenRouter $10: "only one time not monthly". Read as a yes to a single $10 purchase, never recurring.
- **Plan frozen 2026-11-21.** Not yet reviewed by any judge: the v2 additions (Hermes route and kill test, adopting computer-use-linux, the always-12 runtime council design, the lane mapping, the nested-display rule), and Amendment 1 (§8). **Round 2 (2026-11-21) reviewed both: 12/12 approve-with-changes, 5 blockers folded in as §9.** The 12 judges reviewed v1 in round 1.

## 6 Skills manifest (Phase 7 free pass, 2026-11-21)

| Step | Skill | Fit |
|---|---|---|
| 0, 2 (vet Hermes and computer-use-linux) | `vet-third-party-skill` | fits (markdown-only rule → adapt: code tools get installed, but inside the sandbox, after reading the installer) |
| 1, 10 | `prior-art-audit` | fits |
| 4, 12, 13 | `eval-harness-sanity-check` | fits (the one-sided bound rule is already in it) |
| 6, 7, 15 | `selftest-mutation-check` | fits |
| 5 | `verify-before-commit-push` | fits |
| 17 | `archive-before-delete` | fits |
| 9 | `run` | fits |
| 11 | `quality-loop`, `score-against-plan` | as the spec |
| 12 | `log-failure-as-skill` | as the spec |
| any failed check | `replan-on-failure` | fits |
| 2 (GPU OOM) | `cudnn-engine-oom-split` | near fit |
| 2, 9 (wire computer-use-linux and Hermes MCP) | `mcp-integration`, `build-mcp-server` | near fit (found by the toolbelt recheck) |
| 3 (hook test a–d) | `hook-development` | near fit for the test shape; it covers Claude Code hooks, not Hermes hooks (found by the toolbelt recheck) |
| **Gaps:** 7 (bwrap/Docker sandbox), 8 (journal and fault injection), 11 (council scheduling under free quotas), 16–18 (desktop worker and AT-SPI routines), 19 (systemd and graphical session) | none | **5 gaps**, which is more than 3, so the rule is one `skill-fitter` agent (~100k tokens). Deferred until execution starts, with Nishit's yes. The gaps sit in Stages 1–4, not Stage 0. |

## 7 Outcome

**Planning job: done 2026-11-21. Building SAI: not started.**

Score against `plan-any-task`'s own checks (2026-11-21):

| Check | Result |
|---|---|
| Phase 0: tools named, each with a reason | pass (by judgment; toolbelt recheck agreed) |
| Round 1 asked (purpose, success) | pass |
| Sources tagged and digested once (§2) | pass |
| Routes with cost in tokens, time, money, and a recommendation (§3) | pass |
| Round 2 asked (choices, cost cap, approvals) | pass ($0 until Nishit says yes) |
| Steps: each has a check that can fail, a stop condition, an Archive step (§4) | pass |
| Round 3 asked (riskiest assumptions) | pass |
| Tried to break it before executing: 12-judge council, every blocker folded in | pass for v1; **partial**: the v2 additions listed in §5 have not been judged |
| Frozen with a date; Phase 7 free pass done | pass; `skill-fitter` (5 gaps) deferred by choice until execution starts |

**Score: 8 of 9 pass, 1 partial.** Open items needing Nishit's yes: re-judge the v2 additions (1 judge ≈ 50k tokens, or 12 ≈ 620k); the `skill-fitter` agent (≈ 100k); Stage 0 (sandbox, then rg, xdotool, pyatspi).

**Amendment 1 + round 2, scored (2026-11-21):** reel claims checked on primary pages, pass (Mistral unverified, marked); local test can fail, pass (one model failed in Test A); local evidence strong enough for a decision, **fail** (judge 4: synthetic prompt, cycled items), so it is redone in A1; real tasks drawn from memory, pass (§8.7); all 5 blockers folded, pass (§9.1); user decisions not made on a default, pass (F9 and $10 left open). **5 of 6 pass.** Lesson: a "realistic" test built from repeated filler is not realistic. Capture the engine's real prompt before measuring.

**Lesson:** install the toolkit before planning with it. The judgment pass and the toolbelt agreed on fits, but the toolbelt found 2 near-fits the judgment pass missed.

---

## 8 Amendment 1 (2026-11-21): models, free tokens, decision maker and specialists. Status: draft, not judged

Asked by Nishit after the freeze: "many reels talk about free tokens and local models, do research properly", and "a decision maker and small specific models for math, code, web scraping … find a repo or best models to compare and test, or even fine-tune small models". This amendment does not change frozen text. It joins the v2 additions on the "not yet judged" list (§5).

Planned with: `prior-art-audit` (web claims checked on primary pages; search snippets used only as leads), `eval-harness-sanity-check` and `selftest-mutation-check` (the local test had to be able to fail, and it did for one model), `bounded-delegation` (one web-fetch agent, ~60k + ~30k tokens; everything else inline).

### 8.1 What the reels claim, checked (2026-11-21)

| Claim | Status now | Source | Catch |
|---|---|---|---|
| Gemini CLI gives 1,000 free requests/day | **ended** (consumer Code Assist access stopped 2026-06-18) | D§3 [read], Google transition post | build on the API key, not the old login |
| Qwen Code free OAuth tier | **ended** 2026-04-15 | D§3 [read] | — |
| Gemini API has a free tier | **true** for Flash / Flash-Lite / Gemma 4 | aistudio.google.com/docs/pricing [read] | free-tier prompts are "used to improve our products"; per-model limits only visible in AI Studio; 2.5 Pro requests route to 3.8 Flash from 2026-12-01 |
| OpenRouter has free models | **true**: 14 models priced 0, **12 with tool support** (live `/api/v1/models`, 2026-11-21) | openrouter.ai/docs/api-reference/limits [read]; API [read] | 20 req/min, **50 req/day** (1,000/day after $10 of credits ever bought); failed calls count; some free endpoints log prompts |
| Groq is free and fast | **free plan exists, numbers unverified** | console.groq.com/docs/rate-limits [read] | the published table (gpt-oss-120b 30 RPM / 1K RPD / 8K TPM / 200K TPD) is labelled **Developer** plan base limits; blogs quote it as free [search]. By default Groq does not retain inference data; logs up to 30 days only for abuse/troubleshooting; ZDR available (your-data page [read]) |
| Ollama cloud models are free | **no longer**: lowest plan is "$0 pay as you go, pay per token" with no included usage | ollama.com/pricing [read] | local models stay free and unlimited ("running models on your own hardware is always unlimited") |
| Cerebras is free | **no**: "Is there a permanently free tier? No." $5 trial needs a card, expires in 30 days | cerebras.ai/pricing, inference-docs [read] | excluded under $0 |
| NVIDIA build.nvidia.com is free | **trial**: staff say credits were replaced by per-model rate limits, not published; users report ~40 RPM | NVIDIA forums [search] | meant for trial/development; terms unverified |
| OpenCode Zen / Kilo "free models" | **true but rotating** (Zen lists free models; Kilo has `kilo-auto/free`) | opencode.ai/docs/zen [search], kilo.ai [search] | the catalog changes monthly; endpoints may log prompts; same risk as `openrouter/free` |
| Mistral free "Experiment" plan | **unverified** | docs.mistral.ai blocked the fetch | no numbers cited |
| "Run Claude Code free with Ollama / claude-code-router" | **works** (Ollama speaks the Anthropic Messages API; router proxies) | blogs [search] | quality and context are the local model's; this is the same as SAI's local route, not a new resource |

**Takeaway:** "free tokens" are real but small and changing. Free cloud is good for bursts of code and research (tens of tasks a day across providers). It is not a backend for an always-on agent. The only unlimited free compute is the laptop.

### 8.2 Local models on this laptop (measured 2026-11-21)

Machine: RTX 4060 Laptop 8 GB, 14 GiB RAM, Ryzen 7 7840HS, Ollama 0.32.15 [read]. Scripts: scratchpad `tooltest.py`, `tooltest2.py`.

**Test A** (2 tools, one-line prompt, single turn, thinking off, 8K ctx, n=10):

| Model | Valid tool calls | Speed | VRAM |
|---|---|---|---|
| qwen3.5:9b | 10/10 | ~44 tok/s | 6.5 GB |
| qwen3:8b | 10/10 | ~49 tok/s | 6.0 GB |
| qwen2.5-coder:7b | 0/10 | ~55 tok/s | 5.0 GB |

qwen2.5-coder wrote correct JSON as plain text, and Ollama's template did not turn it into a structured `tool_calls`. So it has **no native tool calls through Ollama**; a parser shim could recover them. 10/10 only shows a lower bound of about 74% at 95% confidence, which is far from the plan's n=59 bar.

**Test B** (closer to the engine: ~10k-token system prompt, 15 tools, two turns with a fake tool result, thinking on and off, 16K and 32K ctx):

| Model | Thinking | ctx | Right tool, turn 1 | Sensible turn 2 | Time per turn 1 | Gen speed | VRAM |
|---|---|---|---|---|---|---|---|
| qwen3.5:9b | off | 16K | 24/30 | 22/24 | 1.6 s | 42 tok/s | 6.8 GB |
| qwen3.5:9b | on | 16K | 25/30 | 21/25 | 2.0 s | 41 tok/s | 6.8 GB |
| qwen3.5:9b | off | 32K | 4/6 | 4/4 | 3.8 s | 34 tok/s | 7.1 GB |
| qwen3:8b | off | 16K | **27/30** | **27/27** | 2.0 s | 18 tok/s | 6.7 GB |
| qwen3:8b | on | 16K | **28/30** | **28/28** | 16.8 s | 18 tok/s | 6.7 GB |
| qwen3:8b | off | 32K | 6/6 | 6/6 | 6.4 s | 7 tok/s | 6.8 GB |

Real prompt measured: about 11.5–12k tokens (system text plus 15 tool schemas).

**Reading:**
- qwen3:8b chooses tools better than qwen3.5:9b on this prompt (55/60 against 49/60 over both thinking settings). Still, 27/30 gives a one-sided 95% lower bound of only about 76%, so neither model meets the plan's 95% bar yet.
- qwen3:8b ran at 18 tok/s here, against 49 tok/s in Test A. **Measured after the council:** `ollama ps` shows qwen3:8b at 16K as 7.8 GB, split 12% CPU / 88% GPU, with no other model loaded. So the slowdown is offload, not a leftover model (judge 4's alternative was checked and ruled out). At 32K it drops to 7 tok/s. **16K is the practical context on this GPU.**
- Thinking on qwen3:8b costs about 8× the time per turn (16.8 s) for +1/30. Use it for planning turns, not for routine tool calls.
- Proposed default: qwen3:8b with thinking off, and thinking on for plan and critique steps. **Context is not settled:** 16K spills 12% to CPU, so A1 also tests 12K and qwen3.5:9b at 16K (fully on GPU per its VRAM). **Test B is weak evidence** (judge 4): the prompt is one sentence repeated 330 times, the 30 items are 6 prompts cycled, arguments are not scored, and the native `/api/chat` endpoint was used. A1 redoes it properly (§9 F6).

### 8.3 Decision maker and specialists

**Idea:** a small router reads each task and sends it to the best worker: a math, code, scraping or general model, or a free cloud model.

**What exists:**
- **RouteLLM** (LMSYS) [search]: learned routers (matrix factorisation, BERT classifier) choosing **strong vs weak model** for cost. Fits "local vs free cloud", not "which specialist".
- **Arch-Router-1.5B** (Katanemo, arXiv 2506.16655) [abstract]: routes by **user-written policies** ("code edit", "math", "scrape page") to a named model. New models are added without retraining. Based on Qwen2.5-1.5B. Katanemo license; GGUF available. **Closest fit to the "decision maker".**
- **vLLM Semantic Router** [search]: embedding-similarity routing; built for vLLM servers, heavier than needed here.
- **LLMRouter** (ulab-uiuc, 2026-08) [search]: a library of many router methods, research-grade.
- **LiteLLM** [search]: a gateway with retries, fallbacks and keys. It does not choose; it pairs with a router. SAI's budget guard already plays this role.

**Specialist candidates** (all numbers from blogs [search], to be measured here):

| Task | Model | Size | Note |
|---|---|---|---|
| general + tools | qwen3.5:9b / qwen3:8b | 6–6.5 GB | measured above |
| math | Phi-4-mini (3.8B) | ~2.5 GB Q4 | blogs: GSM8K ~88, MATH ~64 |
| code | qwen2.5-coder:7b | 5 GB | strong code text, no native tool calls via Ollama |
| scraping (HTML → Markdown/JSON) | ReaderLM-v2 (1.5B, Jina) | ~1 GB | **CC BY-NC 4.0**: fine for personal use, not for anything sold |
| small tool caller | Qwen3-4B-Instruct-2507, Gemma 4 E4B | ~2.5–3 GB | candidates for a fast lane |
| router | Arch-Router-1.5B | ~1 GB | policy routing |

**The catch on 8 GB:** only one 7–9B model fits in VRAM at a time. Each switch between specialists reloads the model (seconds) and drops its cache. Three tools often beat a model for the same job:
- **math:** the general model writes Python or SymPy and runs it in the sandbox. The answer is checked by running it, which is more reliable than a math model's guess.
- **scraping:** deterministic extractors (trafilatura, readability) first; ReaderLM-v2 only for pages they fail on.
- **code:** the general model with tools; the coder model only for long pure-code generation, with a parser shim.

**Recommendation (cheapest first, each step only if the one before it fails a measured check):**
1. **Rules + tools router** (no model): task type comes from the lane and keywords; math goes to Python, scraping to trafilatura. Cost: free; about a day.
2. **Arch-Router-1.5B** added if rules misroute more than 10% on a labelled set of 59 tasks. It runs on CPU or shares VRAM (~1 GB).
3. **Specialists** added only where a per-domain suite (59 items each) shows the specialist beats the general model by a margin that is outside both confidence intervals, **counting the swap time**.
4. **Fine-tuning** last, only on SAI's own logged failures (the round 3 rule "skills from real failures" applies to weights too).

### 8.4 Fine-tuning small models (when step 4 is reached)

- **Tool:** Unsloth QLoRA [search]. On 8 GB, 3–4B models are comfortable; 7–8B is tight (blogs put 8B at about 6–8 GB with a short sequence length). Verify against Unsloth's own docs at the time.
- **Data:** SAI's journal of failed and corrected tool calls, plus public sets such as Salesforce xlam-function-calling-60k (check its license first).
- **Check that can fail:** the tuned model must beat its base on a **held-out** set of 59 SAI tasks it never saw, with no drop on a general sanity set. The scorer is checked with `selftest-mutation-check`.
- **Privacy:** training data from desktop content stays local (the round 3 rule); training runs on the laptop, never on a free cloud GPU.
- **Cost:** $0 and hours of GPU time per run. While training, the GPU is unavailable to the agent.

### 8.5 Free-cloud routing (fits the frozen rules)

| Data class | Route |
|---|---|
| desktop content, memory, local-tagged skills | **local only** (qwen3.5:9b or qwen3:8b) |
| code and research, burst | Groq free → Gemini free (prompts may train Google's models) → OpenRouter `:free` pinned IDs (50/day) |
| everything when quotas are gone | local, never a paid fallback; `openrouter/free` stays banned (§3.2) |

The live free list is refreshed from `openrouter.ai/api/v1/models` at startup (price exactly 0 and `tools` supported). On 2026-11-21 it held 12 models, including `google/gemma-4-31b-it:free`, `nvidia/nemotron-3.5-super-vl:free`, `recursive/flint-v1.0:free`. `cohere/north-mini-code:free` from D§5 is **gone**.

### 8.6 New and changed steps (slot into §4)

- **A1 (Stage 0):** replace the 4B-only local check with Test B on qwen3.5:9b and qwen3:8b at n≥59 per setting; pick the default local model. Check that can fail: valid two-turn tool use is at least 95% with the one-sided bound, at the measured real prompt size.
- **A2 (Stage 1):** a startup free-catalog refresh. Check: it rejects any model whose price is not exactly 0.
- **A3 (Stage 2):** a rules + tools router, plus a labelled routing set of 59 tasks. Check: misroutes ≤10%.
- **A4 (Stage 3, conditional):** a specialist bake-off, 59 items per domain (math, code, scrape), general vs specialist, swap time counted. Check: the specialist wins only outside both intervals.
- **A5 (Stage 4+, conditional):** QLoRA on logged failures. Check: held-out win, no general regression.

### 8.7 What Nishit actually uses an agent for (from memory and vault, 2026-11-21)

Sources: Claude memory indexes [read]; vault `Knowledge/` hubs and 23 session notes, 2026-10-22 to 2026-11-20 [read]; 28 skills in `~/.claude/skills` [read; corrected from 26 by judge 7]. Nishit asked: "see the memory for what kind of task I need to do with the CLI".

| # | Task type | Evidence | How often (sessions) |
|---|---|---|---|
| T1 | **Remote GPU experiments**: SSH to gpu-host-c / gpu-host-a, uv venvs, detached runs with marker files, rules (gpu-host-a: GPUs 1–2 only, keep 150–200 GB free), monitor, stop and resume long jobs | memory `gpu-host-a-run-rules`, `server-venvs-use-uv`; `Server guide - gpu-host-c`; Part2–4 sessions | most (≈12 of 23) |
| T2 | **Environment and failure debugging**: CUDA/cuDNN, ctranslate2, torch.load CVE block, pkg_resources, HF weights-only repos, shm bus errors, GPU OOM | 15 of 28 skills are these fixes | most of T1 |
| T3 | **Evaluation and scorers**: WER/CER/GOP, speaker similarity, Indic TTS (Hindi, Tamil, hne) | Part3/Part4 hubs; `eval-harness-sanity-check` | ≈8 |
| T4 | **Deliverables**: HTML results pages (append rows, never erase old scores), Word files edited in place (never rebuilt), plan PDFs | memory `ssim-artifact-update-rules`, `part4-docx-manual-edits` | ≈6 |
| T5 | **Plans and prior-art research** with judge review | Pronunciation plan v2, Speaker-sim plan, SAI | ≈4 |
| T6 | **Vault notes and skills from failures** | global CLAUDE.md, every session | every session |
| T7 | **Laptop maintenance**: disk cleanup ("delete only what doesn't break my code"), installs | `Project - Laptop maintenance` | ≈3 |
| T8 | Desktop app control (GUI) | the SAI goal; **no past session needed it** | 0 |

**What this changes (proposed, for the judges):**
1. **The first real workflow should be T1+T2, not the website.** Stage 2's "website workflow" (step 9) becomes the second workflow. The first is **"run an experiment on a server"**: plan → write the script → copy it → start it detached → watch the log → diagnose a failure → resume → pull results → update the results page and the vault. Check that can fail: on a fixture remote (a local container reached by SSH), a planted CUDA-style failure is diagnosed, fixed and resumed without rerunning finished shards, and the GPU and disk rules are refused when broken (e.g. a request for GPU 0 on gpu-host-a is blocked).
2. **SSH is a broker-held capability.** The code sandbox still never mounts `~/.ssh` (judge 1). The broker owns one SSH ControlMaster per allowlisted host (`gpu-host-c`, `gpu-host-a`); the sandbox gets only an `ssh_run(host, argv)` tool. Per-host rules (allowed GPUs, minimum free disk, uv-only venvs, detached runs) live in a host policy file and are checked **before** each command. Deleting anything on a server needs Nishit's yes (archive-before-delete).
3. **Data classes for server work:** code, logs and metric tables count as *code/research* (free cloud allowed for analysis). Audio, speaker data and datasets are *local-only*: they never go into a cloud prompt; only their paths and summaries do.
4. **Deliverable rules become checks:** results pages are append-only (a test fails if an old score row disappears); a hand-edited Word file is edited in place (a test fails if the file is regenerated from a script).
5. **The local model needs to read long logs:** 16K context fits ~12k of harness plus one log chunk. Logs are tailed and grepped by tools before the model sees them; never pasted whole.
6. **Desktop control (T8) stays in the plan** because it was asked for ("full desktop agent"), but evidence shows it is the least used. The judges should weigh whether it moves after T1–T4.
7. **The existing 28 skills are SAI's seed set** (filtered, see §9 F13): most are T1/T2 fixes, which proves the skills-from-failures loop on real work. SAI reads them (read-only, §3.2) from day one.

Sources: [OpenRouter limits](https://openrouter.ai/docs/api-reference/limits), [OpenRouter models API](https://openrouter.ai/api/v1/models), [Gemini pricing](https://aistudio.google.com/docs/pricing), [Gemini rate limits](https://aistudio.google.com/docs/rate-limits), [Groq rate limits](https://console.groq.com/docs/rate-limits), [Groq your data](https://console.groq.com/docs/your-data), [Ollama pricing](https://ollama.com/pricing), [Cerebras pricing](https://www.cerebras.ai/pricing), [NVIDIA forum: is NIM free](https://forums.developer.nvidia.com/t/is-nim-free/369368), [OpenCode Zen](https://opencode.ai/docs/zen), [Kilo free models](https://www.kilo.ai/landing/free-models), [Arch-Router paper](https://arxiv.org/abs/2506.16655), [Arch-Router model](https://huggingface.co/katanemo/Arch-Router-1.5B), [ReaderLM-v2](https://huggingface.co/jinaai/ReaderLM-v2), [LLMRouter](https://github.com/ulab-uiuc/LLMRouter), [vLLM Semantic Router](https://vllm-semantic-router.com/), [8 GB local models](https://localllm.in/blog/best-local-llms-8gb-vram-2025), [small models compared](https://vdf.ai/blog/best-small-language-models/), [Unsloth QLoRA on 8 GB](https://computingforgeeks.com/fine-tune-llm-unsloth-qlora/).

---

## 9 Council round 2 (2026-11-21): digest and fixes. Where §8 and §9 disagree, §9 wins

**Reviewed:** the v2 additions and Amendment 1 (§8), by 12 judges in parallel (same lenses as round 1), about 65–78k tokens each, **≈820k in total**. Verdicts are in `docs/council/round2/judge01..12.md`. The tally was done by code (grep over the verdict files). Quote check by code: 111 of 118 objections open with a quote found verbatim in the plan; the other 7 quote the test scripts or paraphrase slightly. **F1–F14 have not been reviewed by any judge.**

**12/12 approve-with-changes, 0 reject. 118 objections: 5 blockers, 89 major, 24 minor.** Round-1 objections reported still open: one minor (judge 1, planted token not checked in the engine session store or pulled logs), folded into F3.

### 9.1 Blockers (all folded in)

| # | Judge | Quote | Fix adopted |
|---|---|---|---|
| B1 | 1 sandbox | "Per-host rules … are checked **before** each command." | An argv check cannot enforce them (`bash -c`, uploaded scripts, the remote shell re-parsing). → **F1**: typed broker verbs, and a server-side wrapper that enforces GPU, disk and workdir rules |
| B2 | 5 desktop | "never the live desktop" | The live X server accepts any process running as Nishit (`SI:localuser:nishit`, checked on this machine) and listens on the abstract socket `@/tmp/.X11-unix/X1`. A sandbox that shares the host network can type into the real desktop. → **F3**: `--unshare-net` plus an allowlisting proxy socket; a Step 0 fixture where `DISPLAY=:1 xdpyinfo` and a raw connect to `@/tmp/.X11-unix/X1` both fail |
| B3 | 6 evaluation | "if Hermes + computer-use-linux pass the subsets, SAI becomes a *layer*" | The subsets have no pass criteria, n is 1–2, quota days are confounded, and nothing re-compares engines later. → **F5** |
| B4 | 7 skills | "Its output is redirected into SAI's gate." | Hermes edits skills in place, and nothing proves those writes can be redirected. → **F4**: hook-test item (e) |
| B5 | 8 privacy | "only their paths and summaries do" | Privacy is set per session, but `ssh_run` output lands in the middle of a cloud-allowed session untagged. "Summaries" is undefined. → **F2** |

### 9.2 Fixes (themes merged across judges; the judge numbers raised each one)

**F1 Remote experiments: adopt, then wrap** (judges 1, 2, 3, 9, 10, 11, 12)
- **Adopt:** OpenSSH ControlMaster on the laptop, plus **pueue** (or tmux if pueue cannot be installed without root) on the server, plus Nishit's existing marker-file pattern. **Rejected:** SkyPilot and dstack, which need root and install a runtime on shared hosts (judge 12).
- **No free-form `ssh_run`.** Typed broker verbs, each with an effect class and a lane:

  | Verb | Lane | Effect |
  |---|---|---|
  | `gpu_status`, `disk_status`, `tail_log(job, n)`, `job_status` | standard | read-only |
  | `push_files(task_dir)` | standard | only files under the task's own workspace, never arbitrary laptop paths |
  | `start_job(script, gpus, workdir)` | standard, after a heavy-lane plan was approved for the experiment | creates; idempotent through a client-chosen job ID (a retry after a timeout finds the job instead of starting it twice) |
  | `stop_job(job)` | standard | stops own jobs only |
  | `pull_results(job)` | standard | into a **quarantine** dir; treated as untrusted input |
  | anything else, any delete | **heavy**, per-command approval | — |

- **Server-side wrapper** (`sai-run`, installed once per host in the user's home) enforces the host policy itself: it sets `CUDA_VISIBLE_DEVICES` from the policy (gpu-host-a: GPUs 1–2), refuses to start below the free-disk floor (gpu-host-a: 150 GB), confines cwd to the per-task workdir, uses uv venvs, and starts under pueue. The broker `shlex.quote`s every argument.
- The ControlMaster socket lives outside the sandbox, mode 0600, and is never mounted.
- **"Finished shard"** = the output is written to a temp file, fsynced and renamed, then a marker holding its checksum is written. Resume trusts only markers whose checksum matches.
- **Results pages:** rows are keyed by (run ID, metric), so a re-run updates its own row instead of adding a duplicate. Old runs are never deleted. The test checks both "no row disappears" and "no duplicate key".
- **Log watching budget:** deterministic polling by code (backoff from 1 to 15 min). The model is called only on a state change (finished, failed, stalled for over 30 min). Cap: 20 model calls per job per day.
- The broker moves forward to **Stage 1** (it was Stage 3, desktop), because T1 is the first workflow.
- Fixture-remote cases that must fail closed: an uploaded script selecting GPU 0; a script deleting outside its workdir; `;` or `$()` in an argument; a timeout during `start_job` followed by a retry (exactly 1 job running).

**F2 Data-class tags on every tool result** (judge 8 blocker; judges 3, 10)
- Every tool result carries a data class. `tail_log` and `pull_results` default to **local-only** unless the host policy marks the path pattern as code, log or metric.
- **Taint:** once local-only content enters a context, that context routes local-only for the rest of the task. The other option is to hold the content back and give the model a reference.
- "Summaries" means **aggregates computed by deterministic code** (counts, means, WER totals). Never free text written by a model.
- Test (mutation-checked): a fixture remote log with a planted transcript line and speaker ID appears in **0** cloud requests, captured at the egress proxy.

**F3 Sandbox network and display** (judge 5 blocker; judge 1)
- Every engine runs with `--unshare-net` (bwrap) or a non-host Docker network. Model APIs, including the local Ollama, are reached through **one allowlisting proxy socket** bind-mounted into the sandbox. This also fixes the contradiction between "127.0.0.1 must be unreachable" and "Ollama listens on 127.0.0.1".
- Only `/tmp/.X11-unix/X99` and the nested bus socket are bound for desktop tests. The nested display uses `xvfb-run` + `dbus-run-session` (adopted, judge 12), not custom code.
- **Never mount the Docker socket** into anything Hermes runs (that is a full escape). Hermes's Docker backend is off.
- Installs (cargo build of computer-use-linux, Hermes's installer) run in a separate approved step with registry-only egress; the installer is read first.
- The planted-token test also checks the engine's session store and pulled logs.

**F4 Hermes: what "adopt" requires** (judges 7, 10, 12)
- **Hook test (e):** Hermes's own skill creation and its curator are off, or confined to a staging dir that SAI ingests into `~/.sai/skills/_pending/`. Hermes loads skills only from SAI's recall output. Bake-off check: seed a failure, then confirm no SKILL.md appears anywhere except staging.
- **Model calls go through LiteLLM (adopted, judge 12).** Hermes's `pre_llm_call` can only veto and `pre_api_request` ignores its return value, so hooks cannot modify a model call. A loopback **LiteLLM proxy is the only route for model traffic**, and SAI's reservation, privacy and routing checks run in its `async_pre_call_hook`. This replaces most of the budget/quota router the plan meant to build. §8.3's "SAI's budget guard already plays this role" is withdrawn.
- **SAI owns the loop and the surface.** "Layer" means Hermes is an execution engine behind SAI's journal and CLI, not the other way round. Exactly one MCP client for computer-use-linux: SAI's desktop worker, never Hermes directly. Hermes's own computer-use backend is off.
- Not yet examined: whether Hermes's kanban tasks/workers overlap SAI's task service (judge 12, minor). Checked during the bake-off.

**F5 The kill test, made able to fail** (judge 6 blocker; judges 2, 3, 9)
- **Before any run**, write per-task pass criteria and the decision rule into the results template:
  - **layer:** all 5 screening tasks pass hidden checks, both skill tasks pass the held-out recall protocol of Step 12, hook items (a)–(e) are all proven, and kill/resume shows 0 duplicated effects at 3 named kill points;
  - **fork:** at most one hook item fails and it is patchable in under 200 lines;
  - **drop:** otherwise.
- All engines run against the **same frozen catalog snapshot and the same local model**, so quota days don't confound the result. Local runs are preferred.
- The re-estimate has branches written in advance: layer → Stages 1–2 shrink by about 40%; fork → +2 weeks; drop → the build route with the original estimate.
- After Stage 2, one re-comparison: the chosen engine against the runner-up on 5 real T1 tasks.
- Step 4 is re-estimated at **4–6 days** (judge 9): three engines at one per day, plus nested-display setup.

**F6 Local model test, redone in A1** (judge 4; judge 6)
- The real engine prompt, captured from Hermes's request log, not synthetic text. SAI's real tool schemas.
- **≥59 distinct prompts** drawn from T1–T4 (not cycled), with **arguments scored** (path, command, job name), plus two-turn and error-recovery cases.
- Run through the **OpenAI-compatible `/v1` endpoint**, with context set in a Modelfile (`PARAMETER num_ctx`), because `/v1` ignores per-request `num_ctx`. A truncation canary checks that a fact placed at the top of the prompt is answered correctly.
- Grid: qwen3:8b at 12K and at 16K; qwen3.5:9b at 16K; thinking off and on. Record `ollama ps` CPU/GPU split for every row.
- The 8K figure in §3.2 is replaced by "the measured context of the chosen model and runtime".
- A tool-call **parser shim** counts as part of the (model, runtime, template) key and is conformance-tested like any other runtime.

**F7 Council: time and cost made explicit** (judges 3, 4, 10, 11)
- **Local serial council, estimated:** each judge has ~8–12k prefill and ~1–1.5k output. At 18–40 tok/s that is ≈1–2 min per judge, so **≈15–30 min per council**. That replaces "minutes". The real number is measured in A1.
- It runs **in the background**: the task pauses at a checkpoint, `sai status` shows progress per judge, and a desktop notification fires when the digest is ready.
- **Per-council budget line** (cloud-allowed): ≈12 calls × ~10k tokens ≈ 120k tokens, shown before it starts. Cap: **1 re-council per task**; after that, Nishit decides.
- **Groq:** if its free TPM is 8K, judge prompts over ~6k tokens are never routed there; Groq gets short calls only. This is checked against the free tab in Groq's console at setup.
- A council scheduler across free providers is a LiteLLM routing config plus a queue, not a new module (judge 12).

**F8 Lanes for the new work** (judges 3, 9, 11): "sends outside the laptop" in the heavy lane means **sending personal or local-only data out, or a delete or an irreversible action remotely**. Read-only and job verbs follow F1's table. A server experiment is heavy once, at plan time, and not on every command.

**F9 Scope and order** (judges 9, 11; this answers §8.7 item 6)
- **Status: approved by Nishit 2026-11-21 ("New order").** This replaces the stage order and the Done line in §1 and §4 where they disagree.
- **Desktop control moves later.** New order: Stage 2 = T1 server experiments + T3 evaluation; Stage 3 = T4 deliverables + research; **Stage 4 = desktop (old Steps 16–18)**; Stage 5 = vision and voice (optional). "Done" becomes **"Stage 3's gates pass, and the final council has no open blocker"**. Desktop is still planned and still asked for, but it no longer blocks Done.
- The three Stage 2 labelling jobs (30 lane tasks, 59 routing tasks, recall queries) become **one labelled set of 59 real tasks** with lane, route and recall labels.
- **A4 (specialists) and A5 (fine-tuning) move to an optional Stage 6**, outside Done.
- Step 14's 5 typical interactions become: quick question, repo fix, **server experiment**, research ask, **results-page update**.
- The quick-lane "first output under 5 s" excludes model swaps; during a council or swap the CLI shows "loading model (≈N s)".

**F10 Three "routers" renamed** (judge 10): **gateway** = LiteLLM (budget, privacy, provider); **dispatcher** = A3's rules + tools task routing; **lane picker** = Step 11. No component is called "router".

**F11 Free catalog** (judge 4): the startup refresh only **proposes** new free models. A model enters the allowlist only after passing conformance (Step 6's rule "entries never come from the catalog" stands).

**F12 Fine-tuning** (judges 4, 7, 12)
- First try existing tool-calling models (xLAM family, Qwen3-4B-Instruct-2507) before any QLoRA.
- Baseline = **base model with skills on**, not the bare base model. Train and test are split **by incident**. Minimum of 200 gated examples before any run. Training data passes the same gate checks as skills (taint, PII).
- The tuned model must keep the chat template (check: native `tool_calls` still parse in Ollama after GGUF export).

**F13 Seed skills** (judge 7)
- The count is 28. Filter before use: drop process skills that tell the agent to write into `~/.claude/skills` (`log-failure-as-skill`, `quality-loop`, `plan-any-task`'s write steps). Strip hostnames.
- Add `privacy` and `origin` fields in an SQLite **overlay**. The files stay read-only; decay state lives in the overlay.
- Recall loads at most top-3 descriptions per task (≈300 tokens), not all 28 (≈2.1k), given the ~12k harness in 16K.
- Calling the seeds "proof the loop works" is withdrawn as circular. They are a seed set, nothing more.
- **Gate under local-only:** the writer and the skill judge cannot be the same loaded model. A local-only skill waits in `_pending/` until a different model can judge it (the second local model, run serially). Replayed broker evidence (a recorded failing run and its fixed run) counts as fail-before/pass-after for server skills, where re-running is unsafe.

**F14 OpenRouter key** (judge 3): an OpenRouter key can buy any model the account has credit for. Rule: account balance stays $0, or the key carries a **credit limit of 0**, and the gateway rejects any model ID without the `:free` suffix. **Decided 2026-11-21:** Nishit approved the $10 credit as **one time only, not monthly**. Nishit buys it by hand when Stage 1 starts; SAI never buys credit. The key's credit limit stays 0 and the gateway rejects non-`:free` IDs.

### 9.3 Not changed
- **Always 12 judges** (Nishit's round-3 decision) stands; F7 only makes its cost and time visible.
- Privacy rules from round 3 stand; F2 enforces them.

### 9.4 Remaining risk (not a blocker)
- The Hermes route still depends on F4 holding in practice. If hook item (e) or the LiteLLM-only route fails, the route is **fork** or **drop** under F5's rule, decided by the bake-off and not by opinion.
