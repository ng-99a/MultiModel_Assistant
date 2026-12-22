# SAI plan, Amendment 2: Kaggle-hosted models and the CLI reel transcript
status: draft, not judged     date: 2026-12-07
Base: `SAI-plan.md` (frozen 2026-11-21, with §8 and §9). Where this file and §8.5/§8.6 disagree, this file wins until the council reviews it.
Source: `~/Downloads/CLI_sravaani_transcript.txt` (auto-captioned reel compilation, Hindi/English, many names garbled).

## 1 What the transcript gives us, sorted

Tags: [verified] = checked on a web source on 2026-12-07; [claim] = only said in the reel; must be checked at Step K0.

| Reel item | Tag | Use in SAI | Where |
|---|---|---|---|
| Inkling 2 Mini (Thinking Machines): looped MoE, 26.4B total, 3.4B active, middle layers reused 3x, Apache 2.0, ~20 GB native NVFP4/MXFP8, SWE-bench Verified 79.2 (bash only, self-reported) | [verified] (VentureBeat, MarkTechPost) | Top candidate to host on Kaggle. Weak at multi-turn chat and constraint-heavy prompts, so test tool calls before trusting it | K1 |
| Qwen3.8-27B (~18 GB Q4), 77.8 on the same benchmark | [verified] via the same articles; size from the reel | Second Kaggle candidate | K1 |
| Qwen 3.8 flash next (110 GB), GLM 5.3 flash (128 GB), DeepSeek 4.1 flash (~0.5 TB) | [claim] | Do not host. They exceed Kaggle's 2x16 GB VRAM and ~30 GB RAM. Reach them only through free APIs, if at all | K5 |
| Free LLM API router: ~35 models from Google, Mistral, Groq, Cerebras, OpenRouter, "~7B free tokens/month" | [claim] | Same class as §8.5 free cloud. Prompts may be logged, so code/research only, and our price==0 check stays | K5 |
| GLM 5.2 via z.ai CLI, "300M free tokens/day" | [claim] | Verify the terms before use. If real, it is an extra free-cloud route | K5 |
| Safety story: a local-model agent tried to upload a file to a server in Beijing (<1 in 100k runs) | [claim] | Supports the frozen sandbox rules (Steps 0, 7): no network by default, allowlisted egress | Step 7 |
| llama.cpp-style engine at 7,776 tok/s on RTX 5090 | [claim] | **Not applicable**: needs Blackwell + CUDA 13; the laptop is an RTX 4060 (Ada) | skip |
| Tiny TTS, 4.5M params, 18 MB, CPU, runs in browser | [claim] | Candidate next to Piper for Stage 5 voice | 20b |
| Mirage vision model, 51M params (22 MB), objects, text, relations | [claim] | Candidate for Stage 5 vision, compare against AT-SPI | 20a |
| Frontend design skill (48k stars; 50 themes; anti-"purple gradient" checks) | [claim] | Read as a skill source for the website workflow, via `vet-third-party-skill` | Step 9 |
| "Untangle codebase" skill | [claim] | Optional; vet first | later |
| DeepSeek harness: every prompt, tool call and reasoning step traceable | [claim] | Reference for our journal's traceability. Read only | Step 8 |
| T3 Code (phone control of agents) | [claim] | **Skip**: it wraps Claude/Codex, which the open-source-only rule bans inside SAI | skip |
| Watermark remover | [claim] | **Skip**: it strips AI-provenance labels; not part of the job | skip |

## 2 Kaggle as a model host: what is true, and what it means

Facts (sources below): GPU notebooks give 2x T4 (32 GB total) or a P100 (16 GB). Session up to 12 h by Kaggle's docs, many guides say 9 h. The weekly GPU quota is about 30 h, but the true figure is shown only in your account settings. One 2026 guide says the P100 was retired on 15 Sep 2026; unconfirmed. Reset timing is unclear. So **check your own account first (K0)**.

Consequences:
1. Kaggle is a **burst provider, not an always-on server**: about 4 h/day on average, sessions that die, a new URL each time.
2. It needs an internet-on notebook (phone-verified account) and a tunnel for SAI to reach it. Use `cloudflared` quick tunnel (free, no account); the endpoint gets a random bearer token and nothing else is exposed.
3. Kaggle's terms may restrict using notebooks as a general inference server. Unverified. Read the terms at K0, and if they forbid it, drop Kaggle for serving and keep it for batch jobs only (see 5).
4. Privacy class (frozen rule): Kaggle is **cloud**. Desktop content, audio, speaker data, memory and local-tagged skills never go there. Code and research prompts only, with per-session opt-in, like the other free clouds.
5. Best use of a 30 h/week budget, in order: (a) batch work that tolerates restarts (council judges, eval scoring, QLoRA from §8.4 on non-private data); (b) interactive coding bursts on a big model; (c) never the quick lane.

## 3 Which models to host (smallest sufficient, per the "efficient and best" request)

Constraint: 32 GB VRAM over 2x T4 (Turing, no native FP4/BF16 speedups), ~29 GB RAM. T4 cannot run NVFP4 natively, so use GGUF Q4/Q5 through llama.cpp (it splits layers over two GPUs), or vLLM with AWQ/GPTQ if a quant exists.

| Rank | Model | Why | Fits? |
|---|---|---|---|
| 1 | Inkling 2 Mini, Q4 GGUF (~16 GB) | 3.4B active, so fast per token; strongest coding score per byte | yes, one T4 pair with room for 32K+ context |
| 2 | Qwen3.8-27B Q4 (~18 GB) | dense, solid tool use history in the Qwen family, our local models are Qwen | yes |
| 3 | Qwen3-8B-class judge model | cheap judge for the 12-judge council, runs in parallel on the second T4 | yes |
| no | any 100 GB+ model | does not fit | use APIs |

Decision rule: run the same test (Test B from §8.2, n>=59, two-turn tool use) on each hosted model and on local qwen3:8b. A hosted model enters the router only if it beats local qwen3:8b outside both confidence intervals, counting tunnel latency. Otherwise Kaggle is dropped from the plan, and nothing else changes.

## 4 Concrete plan (steps slot into SAI-plan.md §4)

Costs are $0. Quota: each K step states its Kaggle GPU hours; stop if the week's quota is below the step's need.

**Stage 0 additions**
- **K0 Facts and terms** (2 h, 0 GPU h). Do: in the Kaggle account, record GPU options and weekly hours; read the terms on serving, tunnels and internet; verify Inkling 2 Mini and Qwen3.8-27B license, size and GGUF availability on Hugging Face. Check: a table with URL and date per cell; unverified cells marked. Kill: terms forbid serving, so drop K1 to K4.
- **K1 Host and measure** (1 day, ~4 GPU h). Do: a notebook script (kept in `SAI/kaggle/`, no secrets) that installs llama.cpp, downloads the Q4 GGUF, starts `llama-server` with an OpenAI-compatible API, opens a `cloudflared` tunnel and prints the URL to the log. Check: tok/s at 8K and 32K, VRAM, tunnel round-trip, then Test B at n>=59 against local qwen3:8b. The test must be able to fail: include a broken-template run that should score low.
- Needs from Nishit: a Kaggle API token placed by you at `~/.kaggle/kaggle.json` (I will never read it into the vault or any prompt).

**Stage 1 additions**
- **K2 Provider adapter** (1 day). A `kaggle` provider in the router: it reads the current URL from a small state file, checks `/health` before each call, and falls back to local on failure with the reason printed. Reservation and the price==0 check apply as for every provider. Check: kill the notebook mid-task, so the task continues on local with 0 leaked reservations and the journal records the switch.
- **K3 Launcher** (1 day). `sai kaggle up|down|status` pushes the kernel with the Kaggle API, waits for the URL, stops the kernel after an idle time (default 20 min) to save quota. Check: after `down`, GPU hours stop counting.
- **K4 Privacy gate** (½ day). A test fixture sends a local-tagged prompt and a screenshot reference to the router with Kaggle on; both must be refused. Mutation-check it.

**Stage 2 additions**
- **K5 Free-cloud refresh with the reel's claims** (1 day). Verify the z.ai GLM free tier and the free-LLM-router repo on primary pages. Add only routes with price exactly 0, documented limits and a data-retention statement. Check: the startup refresh rejects an unpriced or unverifiable model.
- **K6 Council on Kaggle** (1–2 days, ~3 GPU h). Run the 12 judges in parallel on the hosted judge model (cloud-allowed sessions only). Check: wall time against serial local mode, with the quote-match rate unchanged.

**Stage 3 conditional**
- **K7 QLoRA on Kaggle** (§8.4 changed): allowed only on non-private data (journal of code failures, public sets). Audio and speaker data stay local or on the theano/rime servers.

**Stage 5**
- Compare the tiny TTS against Piper, and Mirage against AT-SPI and Agent-S, under the existing stop rules.

## 5 Order of work (about 2 weeks before it joins the main schedule)

1. A1 (local default model, §8.6), already planned.
2. K0, then K1. If K1 passes the decision rule, continue; else stop and say so.
3. K2 to K4 with Stage 1. K5, K6 with Stage 2. K7 only if Stage 3 reaches it.
Total added: about 6–8 working days, ~7 Kaggle GPU hours. Under the 2x rule, anything over 16 days stops and reports.

## 6 Risks that remain

- Kaggle terms or phone verification block serving (K0 decides).
- The 12 h session cap and quota make Kaggle unavailable mid-task; mitigated by the fallback in K2.
- Public tunnel URLs are a leak surface: bearer token, short lifetime, rotate on every `up`.
- Inkling's self-reported scores may not hold on our tasks; the Test B and held-out gates decide, not the reel.
- The transcript is auto-captioned: names such as "Qwen 3.8 flash next" and "GLM 5.3 flash" are unchecked.

## 7 Sources (checked 2026-12-07)
- [Inkling 2 Mini, VentureBeat](https://venturebeat.com/ai/thinking-machines-wows-with-inkling-2-mini-looped-transformer-model-that-runs-locally-on-laptops)
- [Inkling 2 Mini, MarkTechPost](https://www.marktechpost.com/2026/11/21/thinking-machines-inkling-2-mini-looped-transformer/)
- [Kaggle free GPU guide 2026](https://aicreditmart.com/ai-credits-providers/kaggle-free-gpu-tpu-30-hours-week-access-guide-2026/)
- [Free cloud GPUs in 2026](https://gpuperhour.com/blog/free-cloud-gpus-and-credits)

## 8 Update 2026-12-07: the "only some experts run" (mixture-of-experts) models, checked
All figures below come from blogs and aggregators, not model cards. Read each Hugging Face card before relying on them.
Key point: a mixture-of-experts model computes with only its active parameters per token (fast), but **all weights must still sit in memory or be streamed**. Active size sets speed; total size sets what fits.

| Model | Total / active | License | Q4 file | Fits Kaggle 2xT4 (32 GB)? | Fits laptop (8 GB + 4-7 GB free RAM)? | Verdict |
|---|---|---|---|---|---|---|
| Inkling 2 Mini | 26.4B / 3.4B | Apache 2.0 | ~17.6 GB (UD-Q4_K_XL; mainline-llama.cpp-safe: ggml-org IQ4_NL 17.63 GB) | **Yes**, fully in VRAM | Not at Q4. A 3-bit quant with experts in RAM was reported at ~17 tok/s on a 4060 (anecdote). Test only if free RAM allows | **Teacher #1 on Kaggle** |
| Qwen3.8-Flash-Next | 125B (about 180B with n-gram embeddings) / 6B | Qwen Community License, not Apache; commercial coding-assistant services need a separate licence | no GGUF found | No (~70 GB at Q4) | No | API only. Do not train on its outputs until the licence is read |
| GLM-5.3-Flash | 320B / 18B | MIT | ~180 GB at Q4 (my estimate) | No | No | API only; MIT makes its outputs safe to distil if the provider's terms allow |
| DeepSeek V4.1 Flash | 552B (+196B Engram) / 8B prefill, 16B decode | MIT | ~510 GB of files | No | No | API only; far too big to host anywhere we have |
| GLM-5.2 | n/a | (MIT per the reel; not checked) | n/a | n/a | n/a | free-token claim below |

Free-token claims: "300M free tokens/day via the Z.ai CLI" has **one source, a Medium post**. Other guides describe a 3M tokens/day tier, and one says there is no permanent free hosted tier. Retention terms are quoted only by aggregators. Verdict: unverified; read Z.ai's own pricing and privacy pages (K5) before any prompt goes there, and send code/research only.

Changes to the plan:
- K1 hosts **Inkling 2 Mini first** (IQ4_NL or UD-Q4_K_XL on 2xT4); Qwen3.8-27B second. Drop Qwen3.8-Flash-Next from hosting.
- Add K1b: try Inkling at 3-bit with experts in RAM on the laptop, only when `free -g` shows 10 GB or more available. Gate: n>=59 tool-call test, otherwise skip.
- The big flash models enter only through free APIs behind the router, and each is scored on the bench (`SAI/bench`) like any other model. A model joins the router only if it beats local qwen3:8b outside both confidence intervals.
- Sources: [Qwen3.8-Flash-Next](https://ai-tldr.dev/models/qwen3-8-flash-next/), [licence note](https://singularitybyte.com/models/qwen3-8-flash-next.html), [GLM-5.3-Flash](https://ai-tldr.dev/models/glm-5-3-flash/), [DeepSeek V4.1 Flash](https://ai-tldr.dev/releases/deepseek-v4-1-flash/), [Inkling 2 Mini quants (Unsloth)](https://unsloth.ai/docs/models/inkling-2-mini), [GLM-5.2 free-token test](https://medium.com/@inprogrammer/glm-5-2-gives-you-300-million-free-tokens-a-day-i-tested-if-that-is-actually-true-14ba1d378f82), [GLM-5.2 free platforms](https://www.aiforker.com/glm-5-2-free-platforms-complete-guide/).
