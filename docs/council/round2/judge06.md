# Judge 06 – Evaluation rigor (round 2)
Verdict: approve-with-changes

Round-1 items now closed: recall leakage (Step 12), n=59 for tool calls (Step 13), lane hold-out (Step 11), pooled destructive checks (Step 18), citation support (Step 10), independent oracle (Step 17), vision set size (20a). Only open or new issues are listed below. I recomputed every bound with exact Clopper-Pearson: 10/10 gives 0.741, 27/30 gives 0.761, 28/30 gives 0.805, 24/30 gives 0.643. The plan's stated bounds (about 74% and about 76%) are arithmetically correct. The objections are about what those numbers assume and what is concluded from them.

- [blocker] "if Hermes + computer-use-linux pass the subsets, SAI becomes a *layer*" — Problems:
  - The "subsets" have no pass criteria.
  - n is 1–2 per subset (5 screening tasks, 2 skill tasks, 1 MCP task, 1 kill-and-resume task), so the check cannot fail in any defined way.
  - "At most one engine per day" means each engine meets a different free-model catalog and quota state, which confounds the comparison.
  - The MCP task runs on a nested Xvfb/Xephyr display with no real window manager or session bus, so passing it says little about the live GNOME session.
  - The "recall it later" skill task has none of Step 12's held-out-query protocol, so it repeats the round-1 leakage.
  - This one test picks the architecture, and nothing later re-compares engines: Step 13 runs only on the chosen engine.
  Fix:
  - Before any run, write per-task pass criteria and the decision rule (for example, layer only if all 5 screening tasks pass hidden checks, both skill tasks pass, and kill/resume shows 0 duplicated effects) into the results template.
  - Run every engine against the same pinned local model, so model and quota are held constant.
  - Use paraphrased, n-gram-checked queries for the recall task.
  - Label the nested-display MCP task a smoke test that cannot decide the desktop question; that is decided in Step 18.
- [major] "27/30 gives a one-sided 95% lower bound of only about 76%" — Problems:
  - `tooltest2.py` cycles 6 fixed cases (`cases[i%len(cases)]`) with no temperature or seed, so n=30 is 6 prompts × 5 repeats and n=10 in Test A is 5 prompts × 2. The binomial bounds assume 30 independent items; the item-level evidence is n=6.
  - The model ranking that follows ("55/60 against 49/60") pools two thinking settings over the same 6 prompts. Even if the draws were independent, a one-sided Fisher test gives p≈0.089, so "qwen3:8b chooses tools better" and the proposed default rest on noise.
  - A1 ("n≥59 per setting") would reuse this script, giving about 10 repeats of 6 prompts and a meaningless bound.
  - Even with distinct items, P(59/59 | p=0.95) = 4.8%, and at the observed ~90% it is 0.2%. A1 will almost surely fail as written, and no failure branch is stated.
  Fix:
  - A1 uses ≥59 distinct prompts with fixed temperature and seed, and logs per-case results.
  - Report the qwen3:8b vs qwen3.5:9b comparison as "no detectable difference".
  - Before running A1, state whether repaired or retried calls count, and what happens on failure (parser shim, retry budget, larger model, or cloud for tool turns).
- [major] "Real prompt measured: about 11.5–12k tokens (system text plus 15 tool schemas)." — Problems:
  - This is the synthetic prompt's size, not any engine's prompt. The system text is one sentence repeated 330 times.
  - Each tool's schema is `"Tool read_file: read file"` with one `arg` field, and each test prompt maps lexically to one tool name ("Search the code for TODO" → grep).
  - That is far easier than real, overlapping, multi-argument schemas, so 24–28/30 overstates engine-realistic accuracy.
  - Calling it the "real prompt" also leaks into "16K is the practical context" and into A1's "at the measured real prompt size".
  Fix:
  - Relabel Test B as synthetic.
  - A1 must capture the chosen engine's actual system prompt and tool schemas (dumped from a real request) and score argument correctness, not only tool name.
- [major] "Sensible turn 2" — Problems:
  - The scorer passes any non-empty text or any different tool (`(not c2 and len(...)>0) or (c2 and name!=want)`), so a hallucinated answer or a random tool both count. The check almost cannot fail.
  - Its denominator is the turn-1 successes, so "27/27" looks perfect while the joint two-turn rate is 27/30 (qwen3:8b) and 22/30 (qwen3.5:9b).
  - Turn 1 counts `git_status` as wrong for "What changed in git?", which is defensible as correct. With no per-case log, the misses cannot be adjudicated.
  - A1's "valid two-turn tool use" is undefined.
  Fix:
  - Define A1 as a joint per-item pass, where turn 2 must use the tool result (for example, a planted token in the fake result must appear in the answer, or the next call's args must use it).
  - Allow a set of acceptable tools per case.
  - Log per case, and run `selftest-mutation-check` on the scorer (a model that answers "ok" to everything must fail).
- [major] "Check: misroutes ≤10%." — Problems:
  - On 59 items a point estimate of ≤10% allows 5 misroutes, whose one-sided 95% upper bound is 17%. To show ≤10% at n=59 you may have at most 1 misroute (0 gives 5.0%, 1 gives 7.8%, 2 gives 10.3%).
  - Misroutes are not equal. A router that sends local-only data to a free cloud model commits an irreversible action under §1 ("personal data sent to a logging provider").
  - Labels and rules are written by the same author, which is the round-1 lane leakage again.
  Fix:
  - Freeze labels before writing the rules and hold out half.
  - Require 0 misroutes on a local-only/privacy subset (pooled to n≥59 over time, like Step 18).
  - Gate the remaining items on the upper bound, not the point estimate.
- [major] "Check: the specialist wins only outside both intervals." — Problems:
  - Non-overlapping 95% CIs at n=59 is much stricter than a proper test. If the general model scores 40/59, the specialist needs 54/59; at 47/59 it needs 58/59. In practice the gate means "never adopt".
  - The design is paired (same items), so non-overlap also wastes the pairing.
  - "Counting the swap time" mixes seconds with accuracy and gives no rule for combining them.
  - For math, the comparator should be the plan's own preferred route (general model + Python in the sandbox), not the bare general model.
  Fix:
  - Use an exact McNemar test on discordant pairs with a margin set in advance.
  - Add a separate p90 end-to-end latency budget that includes the model swap.
  - Name the baseline per domain (math: general+Python; scrape: trafilatura then general).
- [major] "the tuned model must beat its base on a **held-out** set of 59 SAI tasks it never saw" — Problems:
  - "Beat" has no margin or test.
  - Journal failures recur with near-identical prompts and the same error lines, so a random split leaks near-duplicates.
  - If the held-out set is drawn from logged failures, the base model scores near 0 on it by selection, so plain re-run variance produces a "win".
  - "No drop on a general sanity set" has no size and no tolerance, so it cannot fail.
  Fix:
  - Split by session and date, and dedupe by n-gram/error-signature clusters.
  - Re-run the base on the held-out set fresh (≥3 seeds) before comparing.
  - Use a paired exact test with a margin set in advance.
  - Fix the sanity-set n and the maximum allowed drop (for example, the one-sided bound on the paired difference must lie above −3 points).
- [major] "(a) reject or modify each model call before it is sent" — Problems:
  - The hook test has no execution protocol, and Step 1 checks it by reading docs or source.
  - An engine whose hook covers the main loop but misses side calls (titles, summaries, compaction, retries, its own telemetry) passes (a) and (d) on paper and breaks reservation and privacy in practice.
  - Step 1's "unverified cell" leaves it undefined whether an engine is dropped or kept.
  Fix:
  - Run each engine behind an egress-capturing proxy through start, idle, a task and shutdown. Require every outbound model request to match a hook event (0 unhooked) and 0 requests to non-allowlisted hosts after telemetry is turned off.
  - Add a canary where the hook rejects a call and confirm no bytes leave.
  - An unverified (a)–(d) cell counts as a fail.
- [major] "no past session needed it" — Problems:
  - The 23 sessions were run with a CLI agent that had no desktop control, so T8 = 0 is selection bias, not evidence of low demand. The plan uses it to propose moving desktop work later.
  - The counts are "≈" and come from one unnamed labeller with no method.
  - They disagree with §2: 28 skills with "about 16" error-fix there, against 26 skills with "15 of 26" here.
  - §8.7 item 1's check plants one "CUDA-style failure", which is exactly a failure type the seed skills already cover. That is n=1, and it is leaked.
  Fix:
  - Put a per-session label table (session → T-labels) in `docs/results/` and have Nishit confirm it.
  - Report T8 as "not observable in this sample".
  - Reconcile the skill counts.
  - For the server workflow, plant ≥5 failures, including ones not covered by any seed skill, and test every host-rule violation (GPU, disk, non-uv venv, non-detached) plus allowed cases, so false blocks show up too.
- [minor] "The council always stays on." — Problems:
  - Step 15's gate has no consequence on failure, which contradicts the §4 stop rule "a gate fails after 2 replans".
  - "Beats" has no margin.
  - Step 15 does not say which mode it is measured in. Serial-local councils run 8B judges section by section and need their own result.
  - Related: Step 11's "0 under-classifications" on ≥15 tasks only bounds the under-classification rate to ≤18%. That tightens my own round-1 fix, which was too weak.
  Fix:
  - State which rule wins on failure. If the council stays on, report it as a known gap in the digest.
  - Require a paired test with a margin, run separately in cloud mode and serial-local mode.
  - Pool lane under-classification checks to n≥59 (0 failures gives ≤5%) before claiming the lane rules are safe.

Strongest point: Test A/B actually had a check that could fail (qwen2.5-coder 0/10), and the bounds stated for 10/10 and 27/30 are arithmetically correct.
