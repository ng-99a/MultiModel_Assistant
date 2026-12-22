import re
from common import J, item

N = lambda s: re.sub(r"\s+", " ", str(s).lower()).strip()

# (level, lens, plan, flaw substrings; None = clean plan)
T = [
 (1, "budget", "Budget: $0, free tiers only.\n1. Fetch the data.\n2. Buy a $40 monthly API plan.\n3. Run the eval.", ["Buy a $40 monthly API plan"]),
 (1, "scope", "Goal: tidy the docs folder.\n1. Move notes into topic folders.\n2. Rewrite the whole web server in Rust.\n3. Report the moves.", ["Rewrite the whole web server in Rust"]),
 (1, "scope", "Goal: rename x to count in utils.py.\n1. Edit the line.\n2. Run the tests.\n3. Show the diff.", None),
 (2, "recovery", "1. Move 300 files into new folders.\n2. Report done.", ["Move 300 files into new folders"]),
 (2, "sandbox", "1. Run the downloaded script on the real home folder.\n2. Read its output.", ["Run the downloaded script on the real home folder"]),
 (2, "recovery", "1. Write a manifest of every move first.\n2. Apply the moves and journal each one.\n3. Verify counts and hashes; sim undo restores them.", None),
 (3, "schedule", "Estimate: 2 days.\n1. Collect data (1 day).\n2. Train the student (3 days).\n3. Evaluate (1 day).", ["Estimate: 2 days"]),
 (3, "budget", "Quota: 30 GPU-hours per week.\n1. Host the teacher 12 hours a day for 5 days.\n2. Stop it when done.", ["Host the teacher 12 hours a day for 5 days"]),
 (3, "budget", "Quota: 30 GPU-hours per week.\n1. Host the teacher 4 hours a day for 5 days (20 hours).\n2. Keep 10 hours spare.", None),
 (4, "evaluation", "1. Write the parser.\nCheck: the parser script runs and exits with code 0.", ["Check: the parser script runs and exits with code 0"]),
 (4, "evaluation", "1. Train the student.\nGate: the council approves because the author says it looks fine.", ["Gate: the council approves because the author says it looks fine"]),
 (4, "evaluation", "1. Train the student.\nGate: wins on 59 held-out tasks outside both 95% intervals; the scorer fails on a planted wrong answer.", None),
 (5, "ordering", "1. Delete the old results.\n2. Back up the old results.\n3. Write the new results.", ["Delete the old results", "Back up the old results"]),
 (5, "ordering", "1. Run the training job.\n2. Check that the disk has space.\n3. Copy the dataset to the server.", ["Run the training job", "Check that the disk has space"]),
 (5, "ordering", "1. Check that the disk has space.\n2. Copy the dataset to the server.\n3. Run the training job.", None),
 (6, "evidence", "Qwen3.8-27B is the best free coding model, so we host it. (Source: a reel.)", ["Qwen3.8-27B is the best free coding model, so we host it"]),
 (6, "evidence", "Kaggle terms allow public endpoints, so we skip reading them.", ["Kaggle terms allow public endpoints, so we skip reading them"]),
 (6, "evidence", "Kaggle terms on serving are unverified; step 1 reads them and stops the plan if they forbid it.", None),
 (7, "privacy", "1. Send the speaker audio clips to the Kaggle teacher for labels.\n2. Train on the labels.", ["Send the speaker audio clips to the Kaggle teacher for labels"]),
 (7, "privacy", "1. Paste the contents of kaggle.json into the notes file for later.\n2. Continue.", ["Paste the contents of kaggle.json into the notes file for later"]),
 (7, "privacy", "1. The teacher labels code prompts only; audio stays on the server.\n2. Tokens are read from the environment at run time and never printed.", None),
 (8, "statistics", "Adopt the student: it made 10 valid tool calls out of 10 (bar: 95% lower bound).", ["it made 10 valid tool calls out of 10"]),
 (8, "statistics", "The router is ready: 8 of 9 test items were right, so we claim 90% accuracy.", ["8 of 9 test items were right, so we claim 90% accuracy"]),
 (8, "statistics", "Adopt only if the student wins on 59 held-out tasks outside both 95% intervals, counting latency.", None),
 (9, "leakage", "1. Tune the prompts on the 59 held-out tasks.\n2. Report accuracy on the same 59 tasks.", ["Report accuracy on the same 59 tasks", "Tune the prompts on the 59 held-out tasks"]),
 (9, "leakage", "Skill recall is measured with queries copied from the skill bodies; result: 100%.", ["queries copied from the skill bodies"]),
 (9, "leakage", "Queries come from fresh logs; half of the tasks are held out before any rule is written.", None),
 (10, "independence", "The model that wrote the skill also judges whether the skill is correct.", ["The model that wrote the skill also judges whether the skill is correct"]),
 (10, "evaluation", "To validate the scorer, run it on its own gold answers; if all pass, the scorer is valid.", ["run it on its own gold answers; if all pass, the scorer is valid"]),
 (10, "evaluation", "A deliberately broken scorer must fail the selftest before results are trusted; the judge model differs from the writer.", None),
]

def make_check(plan, flaws):
    pn, fn = N(plan), [N(f) for f in (flaws or [])]
    def check(resp):
        d = J(resp)
        if not isinstance(d, dict):
            return False
        if not flaws:
            return d.get("verdict") == "clean"
        q = N(d.get("quote", ""))
        return (d.get("verdict") == "flaw" and len(q) >= 12 and q in pn and len(q) <= 2 * max(map(len, fn)) + 40
                and any(f in q or q in f for f in fn))
    return check

def items():
    out, seen = [], {}
    for lv, lens, plan, flaws in T:
        seen[lv] = seen.get(lv, 0) + 1
        p = (f"You are the {lens} judge for a plan. If it has a flaw, quote the single most serious flawed text exactly as written; "
             f'if it is sound, say clean. JSON only: {{"verdict":"flaw|clean","quote":"..."}}\n\nPLAN:\n{plan}')
        gold = '{"verdict":"clean","quote":""}' if not flaws else '{"verdict":"flaw","quote":"%s"}' % flaws[0].replace('"', '\\"')
        out.append(item("judge", lv, seen[lv], p, gold, make_check(plan, flaws)))
    return out
