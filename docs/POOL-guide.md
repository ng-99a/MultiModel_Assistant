# Free-API pool: guide

The pool lets SIM call many free AI APIs through one function. You list your keys, including several accounts of the same provider, and it picks a model for the task, rotates between keys, and moves on when one is rate-limited or dead.

Code: `sim/pool.py`. Template: `sim/pool.example.json`. Test: `bench/pool_test.py`.

## 1. Set up (5 minutes)

1. Get free keys from the providers you want. The template lists Groq, Cerebras, Gemini, OpenRouter, Mistral, NVIDIA and SambaNova. You do not need all of them.
2. Open `sim/pool.json`. It is already a copy of the template with permissions 600.
3. Put each key under its provider's `keys` list. Three ways to write a key:
   - Plain text: `"gsk_abc..."`
   - From an environment variable: `"env:GROQ_KEY_1"` (the key stays out of the file)
   - With a label and its own limit: `{"key": "env:GROQ_KEY_2", "label": "acct2", "rpm": 20}`
4. Delete providers you do not use, or leave them. A provider with no key is skipped.
5. Check: `python3 sim pool status`

Several accounts of the same provider are just several entries in that provider's `keys` list.

```json
"groq": {
  "base_url": "https://api.groq.com/openai/v1",
  "rpm": 25,
  "code_ok": true,
  "private_ok": false,
  "keys": [
    {"key": "env:GROQ_KEY_1", "label": "me"},
    {"key": "env:GROQ_KEY_2", "label": "friend"},
    "gsk_plain_text_key_is_also_ok"
  ]
}
```

`code_ok` is a deliberate provider-level approval; leave it false or unset unless code may be sent there.
`private_ok` is also false unless explicitly enabled. Secrets and protected paths are never eligible.

## 2. Use it

Command line (run from the `SAI` folder):

| Command | What it does |
|---|---|
| `python3 sim pool status` | Lists every key (masked, like `gsk…st`) with its state, ok count and fail count. Providers with no key say "no key set". |
| `python3 sim pool ask "prompt"` | Picks the task kind from your words, calls the pool, prints which provider, model and key answered. |
| `python3 sim pool ask --task=code "prompt"` | Forces the task kind: `fast`, `code`, `reason` or `long`. |
| `python3 sim pool reset` | Clears the "dead" and cooldown marks on all keys. `pool reset groq/acct2` clears one key. |

From code:

```python
import pool
P = pool.Pool()
r = P.ask("write a python function that merges intervals", task="code")
print(r["text"], r["provider"], r["model"], r["key"])
```

Through the model registry, `models.chat("pool")` or `models.chat("pool:code")` goes through the pool. If every key fails, it falls back to local `qwen3:8b`.

## 3. What it does

**Task routing.** The prompt is classified by its words:

| Kind | Triggered by | First choices in the template |
|---|---|---|
| `code` | def, function, python, code, bug, regex, script, refactor, SQL, traceback | Cerebras gpt-oss-120b, Groq gpt-oss-120b, NVIDIA llama-3.3-70b, Gemini flash |
| `reason` | prove, derive, step by step, analyse, compare, plan, design, math | Gemini flash, Groq gpt-oss-120b, Cerebras, SambaNova |
| `long` | summarise, document, article, paper, transcript, or over 12,000 characters | Gemini flash, Mistral small, OpenRouter |
| `fast` | everything else | Groq llama-3.1-8b, Cerebras llama3.1-8b, Gemini flash-lite, Mistral small |

You can change these lists in the `tasks` section of `pool.json`. Each task is an ordered list; the pool tries them in order.

**Key rotation.** Within a provider the key used least recently goes first, so accounts alternate evenly. Each key also has a requests-per-minute cap (`rpm` on the provider or on one key). A key at its cap is skipped until the minute is up.

**Provider budgets.** Optional `tpm`, `rpd`, and `tpd` fields cap provider-wide tokens per minute, requests per UTC day, and tokens per UTC day. They have no numeric defaults. Each request reserves the estimated input plus requested maximum output before sending; failed attempts and fallbacks count. Counters persist in `state/pool_state.json.budgets.json`.

**Failure handling:**

| What happened | What the pool does |
|---|---|
| 429 rate limit | Rests that key for the `Retry-After` time, or 60 s. Tries the next key. |
| 429 saying daily or quota | Rests that key for 6 hours. |
| 500, timeout, network error | Rests that key for 30 s. Tries the next key. |
| 401 or 403 | Marks the key dead until you run `pool reset`. Never used again. |
| 400 or 404 (wrong model name) | Marks that provider and model as bad for 10 minutes. The key is not blamed. |
| All keys of a provider unavailable | Moves to the next provider in the task list. |
| Nothing works | Uses the local model if one was given, otherwise raises `PoolError` listing which keys failed. |

**Privacy guard.** The full outgoing payload is scanned, including messages, tool results and tool-call arguments. Secret patterns and protected paths are always blocked. A PRIVATE-pattern match (such as audio, speaker or diary content) is allowed only when both the caller explicitly passes `allow_private=True` and the selected provider has `private_ok: true`; the command line has no override.

**Persistence.** Counters and cooldowns are saved in `state/pool_state.json`, so a dead key stays dead across runs. The file holds no key text, only ids like `groq/acct2`. Error messages and `status` never show a full key.

## 4. Files

| File | Purpose |
|---|---|
| `sim/pool.json` | Your keys and routing. Permissions 600, listed in `.gitignore`. Do not share it. |
| `sim/pool.example.json` | The template with every provider and the model lists. |
| `state/pool_state.json` | Usage, cooldowns, dead flags. Safe to delete. |
| `bench/pool_test.py` | Fake-server coverage for pool routing, privacy, expiry, and provider budgets. Run `python3 -I bench/pool_test.py`. |

## 5. Limits and what to check

- **Not tried with a real key.** The tests use a fake server with scripted answers. The first live `pool ask` is the real test.
- **Model names are from memory.** Providers rename free models often. If a call fails with 404, the pool skips that model for 10 minutes and tries the next. Fix the name in `pool.json`.
- **Free tiers change.** The `rpm` numbers in the template are cautious guesses. Lower them if you still see 429s, raise them if a provider allows more.
- **Task kind is a word match.** A short vague prompt falls to `fast`. Pass `--task=` when you know better.
- **Answers only.** The pool returns text. It does not stream, call tools, or keep chat history; each `ask` is one prompt, with an optional system prompt.
- **Terms of use.** Using many accounts of one provider to get around its limits may break that provider's terms. Using your own accounts, or ones owned by people who agreed, is the safe case.

## 6. Quick troubleshooting

| Symptom | Likely cause and fix |
|---|---|
| `no pool.json` | Copy the template: `cp sim/pool.example.json sim/pool.json && chmod 600 sim/pool.json`. |
| `pool status` shows "no key set" | The `env:` variable is empty in this shell, or the key is missing. |
| A key shows `dead (auth)` | The provider rejected it (401/403). Check the key, then `pool reset <key id>`. |
| `PoolError: no provider answered; tried groq/1:429, ...` | Every key is cooling down. Wait, add keys, or pass a local fallback. |
| `PoolError: blocked: prompt looks private` | The guard fired. Remove the private part of the prompt. |
| Always the same provider answers | The task list puts it first. Reorder `tasks` or lower its `rpm`. |

## 7. Remote control page

A small web page that lets you use the pool from a phone or another computer. It runs on the laptop. It can only do three things: show key status, ask a prompt, and reset keys. It cannot run shell commands or touch files.

Start it (from the `SAI` folder):

```
python3 sim/remote.py                      # this laptop only: http://127.0.0.1:8765
python3 sim/remote.py --host 0.0.0.0       # reachable from other devices on your network
python3 sim/remote.py --local              # also allow the local qwen3:8b fallback (uses the laptop GPU)
```

- **Token.** The first start makes a random token and saves it in `state/remote_token` (permissions 600). It is not printed. Read it with `cat state/remote_token` and type it into the page. The page keeps it only for that browser tab.
- **From outside your home network.** Do not open the port to the internet. Plain HTTP is not encrypted. Use a private tunnel or VPN you already trust, for example the laptop on the same Wi-Fi, or an SSH tunnel: `ssh -L 8765:127.0.0.1:8765 you@laptop`.
- **Protection.** Every call needs the token. Five wrong tries from one address lock it out for 60 seconds. Requests over 20 KB are refused. The same privacy guard applies, so prompts with passwords, secrets or audio words are rejected.
- **Stop it.** Press Ctrl+C in its terminal.
- **Tests.** `python3 -I bench/remote_test.py` runs 14 checks against a stub pool. The lockout and body-size checks fail when I break those protections on purpose.
- **Not covered.** No HTTPS, no per-user accounts, and the lockout is per address, so many devices behind one router share it.

## 8. Hosting your own model on a free platform

Besides API providers, the pool can use a model you host yourself on a free GPU machine. The script `hosts/start_host.py` does the work. A hosted model is just another OpenAI-style URL, so it uses the same rotation, cooldowns and privacy guard.

Provider-level privacy settings are opt-in: `code_ok` defaults to false and must be true before code tasks
can reach that provider. `private_ok` defaults to false; a PRIVATE-pattern match can pass only when the
caller also explicitly sets `allow_private=True`. Secret patterns and protected paths are always blocked.

**Where to run it** (free tiers change; check each site's current limits and terms before relying on one):

| Platform | What you get | Notes |
|---|---|---|
| Kaggle notebook | A GPU (T4 x2 or P100), about 30 GPU-hours a week | Needs Internet switched on in the notebook, which needs a verified phone number. Session ends after a few hours. |
| Lightning AI Studio | Monthly free GPU credits | Available only while the free credits last. |
| Modal | A monthly free credit | Needs its own deploy code; the script here targets plain Linux machines. |
| Hugging Face Spaces | Free CPU only | Too slow for big models; fine for small ones. |

**Steps (Kaggle only; check current terms before hosting):**
1. Make a notebook, switch the accelerator to GPU, and switch Internet on.
2. Upload `hosts/start_host.py` or paste its contents into a cell, then run with a finite lifetime:
   ```
   !python start_host.py --model gpt-oss:20b --hours 3
   ```
   It installs Ollama, pulls the model, starts a token-protected proxy, opens a free Cloudflare quick tunnel and prints a `URL` and a `TOKEN`. A 16 GB T4 fits gpt-oss:20b (about 13 GB). Pick a smaller model if the GPU is smaller.
3. Keep that cell running. On your laptop run the line it prints:
   ```
   python3 sim pool host add kaggle1 https://xxxx.trycloudflare.com/v1 THE_TOKEN
   ```
   This checks the host answers with that token, reads its model list, and puts the host first for `code`, `reason` and `long` tasks. Options: `--model NAME` to choose a model, `--tasks code,fast` to choose which task kinds use it.
4. Several hosts: add each under its own name (`kaggle1`, `kaggle2`). The pool alternates between them like any other keys.
5. `python3 sim pool host list` shows them. `python3 sim pool host remove kaggle1` deletes one.

**What to expect:**
- The tunnel URL changes every session and dies when the session ends. A dead host is rested for 5 minutes after each failure, and the pool uses your other providers or the local model meanwhile. When you start a new session, run `host add` again with the new URL.
- `pool host add` accepts `--hours N` or `--expires-at UNIX`; expired endpoints are not selected for new requests. The Kaggle launcher publishes its actual start/stop timestamps and registers the endpoint with the corresponding expiration. `python3 sim pool kaggle usage` reports locally observed runtime over the last seven days; it is not Kaggle's official quota meter.
- The proxy rejects any call without the token. The token is printed once in the notebook output, so treat that notebook as private and do not share its output.
- Only code and research prompts should go to a hosted endpoint. The pool's privacy guard blocks passwords, keys and audio words, but your own rule that audio and speaker data never leave the servers still holds.
- Free hosts are shared and slower than the API providers. Kaggle's permission for a tunnel-backed inference endpoint is unverified; see [hosting-notes.md](./hosting-notes.md). Do not use a real Kaggle endpoint until you check current terms and your account quota.
- The launcher script itself is untested on a real Kaggle machine. The proxy, `host add`, `host remove`, expiry, cooldown and fallback use fake-server tests (`python3 -I bench/host_test.py`); lifecycle timestamp and weekly usage accounting use `python3 -I bench/kaggle_host_test.py`.

**Kaggle API.** If you give me your Kaggle API token later, I can write a small notebook and push it with the Kaggle command-line tool, so the host starts without you pasting anything. I have not done this yet.

## 9. Chinese-hosted providers

The template also lists five providers based in China, each with an OpenAI-style endpoint. Their free terms change often and the sources I found disagree, so check each provider's own page before relying on one.

| Provider | Base URL | What I found |
|---|---|---|
| Zhipu (GLM) | `https://open.bigmodel.cn/api/paas/v4` | Free "Flash" models (GLM-4.7-Flash, GLM-4.5-Flash, a vision one), no card, phone check, about 1 request at a time. |
| SiliconFlow | `https://api.siliconflow.cn/v1` | Some models are permanently free; identity verification needed. One blog claims a generous request rate; unverified. |
| ModelScope | `https://api-inference.modelscope.cn/v1` | Free daily quota of open models (Qwen, DeepSeek and others); phone check. |
| Qwen (DashScope) | `https://dashscope-intl.aliyuncs.com/compatible-mode/v1` | International endpoint. I found no clear free-tier terms. |
| DeepSeek | `https://api.deepseek.com` | Cheap, not clearly free. Many blogs say 5 million free tokens for new accounts; the most careful page I found says DeepSeek publishes no free credit. Check your console balance. |

Moonshot (Kimi) is not in the template. I found nothing on a free tier.

**Setup** is the same as for the others: put the key in `sim/pool.json`, run `python3 sim pool models <provider>` to see the model names your key can use, and fix the names in `tasks`. The model names in the template are guesses; a wrong one is skipped and retried later.

**Privacy.** Prompts sent to these providers leave India and are handled under their own rules. Send only code and research prompts that you would be fine with a third party seeing. The pool's guard blocks passwords, keys and audio words, but it cannot judge anything else.

These providers are at the end of each task list, so they are tried after the others. Move them up in `tasks` if you prefer them.

## 10. Kaggle one-command host (tested 2026-12-15)

With a Kaggle API token saved as `state/kaggle_api_1` (permissions 600) and the Kaggle command-line tool in `state/venv_kaggle`, the host launches without any pasting:

```
python3 sim pool kaggle launch k1 --hours 3     # pushes a private GPU notebook (T4, Internet on)
python3 sim pool kaggle status k1                # queued, running, complete or error
python3 sim pool kaggle connect k1               # reads the URL the host announced and registers it in the pool
```

- The notebook installs Ollama, pulls `gpt-oss:20b` (about 13 GB, downloaded on Kaggle's machine, not yours), opens a Cloudflare tunnel, and announces its URL on a private ntfy.sh topic that only you know. `connect` reads that topic and runs `host add` with the saved host token.
- It stops itself after `--hours` so it does not use up your weekly GPU quota (about 30 hours). Use a small number for tests.
- Kaggle script logs are readable only after the run ends, which is why the URL goes through ntfy.sh.
- The first call after start takes about 45 seconds while the model loads. Hosts get a 240-second timeout.
- Verified live: launch, connect, and a code answer from `k1/gpt-oss:20b` through the pool. Kaggle's image has no `zstd`; the launcher unpacks Ollama with Python instead.
- The URL changes with every launch, so run `launch` and `connect` again after a host ends.
- Kaggle's terms of use may restrict tunnels or long-running servers; check them.

## 11. Which free accounts are worth making (several accounts per provider)

The pool rotates over several keys of one provider, so a second account doubles that provider's free quota. Order by value:

| Provider | Extra accounts help? | Why |
|---|---|---|
| Groq | Yes, 3 to 4 | Very fast; limits are per account, and the daily token cap is the thing you hit. |
| Gemini (AI Studio) | Yes, 3 to 4 | Daily request cap per Google project; each Google account has its own. Use a new project per account. |
| OpenRouter | Yes, 2 to 3 | Free models are capped at about 50 requests a day per account. |
| NVIDIA build | Yes, 2 | Credit or rate limit per account; the best models in the table (kimi, glm) are here. |
| Cerebras | Yes, 2 to 3 | Fast, generous free tokens per account. Not added yet. |
| Mistral (La Plateforme, free tier) | Yes, 2 | Per-account rate limit. Not added yet. |
| Zhipu | One is enough | Free models are busy, not quota-limited. |
| SambaNova | No | The good models need a payment method. |
| DeepSeek, DashScope, SiliconFlow, ModelScope | One each, if signup works | Mostly small trial credit; Chinese phone verification may block signup. |

Rules: one real person per account. Do not make accounts with fake details; providers ban the whole group for that, and the pool would lose every key. Put each new key in `pool.json` under that provider's `keys` list (see section 3); no other change is needed.
