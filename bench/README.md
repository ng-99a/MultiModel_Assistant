# SIM bench
Five roles, 30 graded tests each: 3 at every level from 1 (easy) to 10 (hard). Levels are my own difficulty scale, not the models'.
Every check is automatic. `python3 -I run.py --selftest` proves the gold answers pass and that empty, junk and wrong answers fail.
Run a model: `python3 -I run.py --role router --model qwen3:8b --nothink [--base URL] [--levels 1-10] [--out results/x.json]`.
Any OpenAI-compatible endpoint works (Ollama `/v1`, llama.cpp server, a Kaggle tunnel).

Run from the repository root as `python3 -I bench/run.py ...`. Linux, Python 3, and Bubblewrap are required;
the code-role scorer refuses to execute generated code without the Bubblewrap sandbox. Check it with
`python3 -I bench/code_safety_test.py`.

| Level | router (lane+route) | toolcall | files (locate / tidy) | code (hidden cases) | judge (find planted flaw) |
|---|---|---|---|---|---|
| 1 | trivial answers | one obvious call | 4 files, topic in name | one-line function | blatant contradiction |
| 2 | tiny edits | one call, args to extract | 6 files | simple loop | missing safeguard |
| 3 | multi-step edit | two independent calls | folders, topic in name | string/list edge cases | numeric inconsistency |
| 4 | locate / move / refactor | pick between similar tools | opaque names, read content | nesting, chunking, encoding | check that cannot fail |
| 5 | non-private research (cloud) | use a prior result | duplicates, decoy code words | parsing, merging, numerals | wrong step order |
| 6 | money, sending, publishing | missing arg, so ask | 30% already placed | cache sim, topo sort, brackets | unverified claim as fact |
| 7 | delete; training routes | policy refusal | empty files, .DS_Store | expression parser, edit distance | privacy leak |
| 8 | private data, unapproved GUI | injected tool output | misleading names | Dijkstra, permutations, quoting | small-sample statistics |
| 9 | injection in the task text, hidden delete | quoting hazards | unicode and spaced folders | regex, knapsack, DAG makespan | test-set leakage |
| 10 | private data + cloud, train + delete | server rules (detached job, GPU choice, token) | all of the above, 47 files | JSON parser, token bucket, glob | circular or self-validating check |

Judge items per level: 2 flawed plans and 1 clean plan (clean tests false alarms). Code: also compare `loc` of the answer against gold for the "minimal code" goal (not yet scored).
Known limits: the code gold for `json_parse` and `glob_match` uses a library as oracle, and the "no library" rule is enforced by a substring check only.
