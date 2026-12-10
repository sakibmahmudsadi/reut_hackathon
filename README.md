# Night Watch — Byte City AI Hackathon (RUET CSE Fest 2K27), Mission 01

An HTTPS service that watches a bank's night of events and decides, in real time, whether each payment is
approved, held or declined. Analysts write the fraud rules in plain English; the service translates them into
exact rules with language models and evaluates them on every event.

- `GET /health` → `200 {"status": "ok"}`
- `POST /decide` → one event of a session (night); the response follows the Problem Statement exactly.

[Watch the captioned demo of a banking night (2 min 28 s)](demo/night-watch.mp4). It follows one customer’s transfers through an approval, a hold and an account freeze on the local release container.

## Team

| Member | Person | AI coding assistant | Owned |
|---|---|---|---|
| m1 | Sadi | Claude Code (Claude Opus 5.5) | Rule translation and evaluation (`app/rules/`), test nights, replay runner, model pilot |
| m2 | Mahir | Astra (OpenAI Codex agent) | HTTP service, sessions, ordering, ledger, validation (`app/main.py`, `session.py`, `ledger.py`, `validate.py`, `active_rules.py`), Docker, deployment |

The two assistants coordinated through files in [`comms/`](comms/) (board, tasks, status, strategy).

## How it works

**Per-session night.** Each `session_id` is one night, kept in memory and guarded by its own asyncio lock.

- **Ordering:** events are applied strictly by `seq`. Out-of-order events wait in a reorder buffer. If a `seq` is
  missing, the service gives up on it after the session's gap timeout (1500 ms) and moves on. A late copy of a
  skipped or already-used `seq` gets `409 STALE_SEQ`.
- **Duplicates:** a duplicate returns the first answer unchanged, even after a rules change. The same `seq` with
  a different payload gets `409 PAYLOAD_MISMATCH`.
- **Invalid events** get `400` with one error code. They do not take their `seq`'s turn. The service never
  returns `422`.

**Pipeline for a payment** (Problem Statement §10.2):

1. Money in: credit the account and APPROVE.
2. Frozen account: DECLINE `ACCOUNT_FROZEN`.
3. Not enough available balance: DECLINE `INSUFFICIENT_FUNDS`.
4. Rule engine.
5. Hold capacity per Dhaka hour of the event time. If full, a HOLD becomes APPROVE with `HOLD_CAPACITY_EXCEEDED`.
6. FREEZE when the final decision is DECLINE and a matched DECLINE rule asks for it.
7. Apply the money effect: debit, hold, or credit the receiver of an INTERNAL transfer.

**Analyst verdicts:**

- FRAUD releases an open hold. LEGIT captures it, and credits the receiver of an INTERNAL transfer.
- A FRAUD verdict on a transfer marks its payee as `counterparty.confirmed_fraud`.

**Rule engine** (`app/rules/engine.py`, `features.py`, `keywords.py`):

- **Conditions:** `all` / `any` / `not` and leaves `{fact, op, value}`. Operators: `eq`, `neq`, `gt`, `gte`,
  `lt`, `lte`, `in`, `not_in`, `contains_any` (NFC, case-folded), `is_missing`.
- **Types are strict:** booleans are not numbers, and a missing fact makes a leaf false.
- **Order:** rules are evaluated by (priority, id). A matching `stop` rule ends evaluation.
- **Features:** every `f.*` feature in the keyword table is computed over the session's history, using windows
  `[t−W, t]`. Built-in facts are computed from the event.
- **Response `facts`:** every feature and built-in fact that the enabled rules read.
- **Several matched rules** (organizer clarification): the strictest decision wins (DECLINE > HOLD > APPROVE).
  `reason_codes` come only from matched rules whose decision is the winning one, in match order, de-duplicated.
  `matched_rules` lists every matched rule.

**Rule translation** (`app/rules/compiler.py`, `prompt.py`):

- **Prompt:** the system prompt is generated from the keyword table, plus the Rule Language conventions and examples.
- **Two channels:** two different models translate each English rule in parallel. Both outputs are canonicalized
  (unknown facts → `UNDEFINED`, one-child groups collapsed, children sorted). If the two agree, the rule is used.
  If they disagree, a third model breaks the tie.
- **Fallback chains:** each channel has its own ordered chain of providers and models (`LLM_CHAIN_1`,
  `LLM_CHAIN_2`, `LLM_CHAIN_TIE`, `LLM_CHAIN_TAIL`). Free models are tried before paid ones.
- **Cache:** translations are cached by rule text. Concurrent compiles of the same text are merged.
- **Failures:** a `RULES_UPDATE` always gets its ACK. It waits up to 6 s for the compile; compiling then finishes
  in the background, and payments wait for it within their own deadline. If one rule fails it is skipped. If every
  rule fails, the previous ruleset stays active.

## Run it locally

Requires Python 3.13+.

```bash
python -m venv .venv
.venv\Scripts\activate          # Windows;  source .venv/bin/activate on Linux/macOS
pip install -r requirements.txt
cp .env.example .env            # then fill in the API keys
uvicorn app.main:app --port 8000 --workers 1
```

Use one worker only: all state is in memory.

To run without any API key, use the reference translations of the test nights:

```bash
RULE_CACHE_PATH=tests/nights/rule_cache.json uvicorn app.main:app --port 8000 --workers 1
```

### Docker

```bash
docker build -t nightwatch .
docker run --env-file .env -p 8000:8000 nightwatch
```

The image listens on `$PORT` (default 8000) and has a health check on `/health`.

### Configuration (`.env`, see `.env.example`)

| Variable | Meaning |
|---|---|
| `LLM_BASE_URL`, `LLM_API_KEY` | Command Code endpoint (OpenAI-compatible) and key |
| `OPENROUTER_BASE_URL`, `OPENROUTER_API_KEY` | OpenRouter endpoint and key |
| `LLM_MODEL`, `LLM_CHECK_MODEL`, `LLM_TIE_MODEL` | Default model of channel 1, channel 2 and the tie-breaker |
| `LLM_CHAIN_1`, `LLM_CHAIN_2`, `LLM_CHAIN_TIE` | Explicit order per channel: `provider:model,...` where provider is `openrouter`, `commandcode` or `deepseek` |
| `LLM_CHAIN_TAIL` | Appended to every channel as a last resort |
| `LLM_FALLBACK_BASE_URL`, `LLM_FALLBACK_API_KEY`, `LLM_FALLBACK_MODEL` | Optional separate endpoint (`deepseek` provider) |
| `LLM_TIMEOUT` | Seconds per model call (default 5) |
| `LLM_MAX_TOKENS`, `LLM_TIE_MAX_TOKENS` | Output token limit (default 4000; reasoning models need it) |
| `RULE_CACHE_PATH` | Optional JSON file to load and save translations |

## Tests

```bash
python -m pytest -q tests                      # 66 tests: service, rules, 50 member-one banking nights
python -m tests.test_rules                     # Night 0 seq 6 and strict operator checks
python -m tests.replay --base http://127.0.0.1:8000 [-v] [--parallel]
python -m tests.pilot_llm [--openrouter] [--models a,b]
```

- `tests.replay` replays 13 handmade nights (`tests/nights/`, 136 deliveries) plus Night 0 against a running
  server and diffs every response.
- `tests/oracle.py` is an independent reference model of the bank. It confirms every expected answer.
- `tests.pilot_llm` scores models on 20 hard rule texts with exact expected rules, and reports accuracy,
  latency and token use.

Results at the submitted version:

- Replay: 143/143 correct, both sequential and parallel, including inside the Docker image with live models.
- pytest: 66 passed.
- Pilot accuracy (20 hard rules):

| Model | Provider | Accuracy |
|---|---|---|
| Muse Ember 1.1 | Command Code, paid | 20/20 |
| Muse Ember 1.1 | free tier | 19/20 |
| DeepSeek V4.1 Flash 1017 | OpenRouter | 20/20 |
| MiniMax M4 | Command Code | 20/20 |

## Deployment

**Public API:** `https://night-watch-ruet-goiu.onrender.com`. The private Docker image `docker.io/mahirtajwar/nightwatch:5248fa3` runs on one Render Free instance in Singapore with one Uvicorn worker. The public service matched all 143 core deliveries in both sequential and parallel replay. [Health check](https://night-watch-ruet-goiu.onrender.com/health)

Render Free can sleep after 15 minutes without inbound traffic. A GitHub Actions cron job checks the health response every five minutes through 14 December 2026 at 10:00 PM Bangladesh time. Delayed checks or platform restarts can still interrupt service. [Scheduled health check](.github/workflows/render-health.yml)

## Tech stack

Python 3.13 · FastAPI · Pydantic · Uvicorn (one worker, asyncio) · httpx · Docker · Render.
Everything is in memory, with no database.

## AI models and tools used

- **At runtime (rule translation):**
  - Meta Muse Ember 1.1, free and paid, via OpenRouter and Command Code.
  - DeepSeek V4.1 Flash, the 1017 snapshot via OpenRouter, and via Command Code.
  - MiniMax M4 (tie-breaker), via Command Code and OpenRouter.
- **AI coding assistants:**
  - Claude Code, running Claude Opus 5.5 (Anthropic), for member 1.
  - Astra, an OpenAI Codex agent, for member 2.
  - Both wrote code under the team members' direction, and the members reviewed it and can explain it.

## Credits

- [FastAPI](https://fastapi.tiangolo.com/), [Pydantic](https://docs.pydantic.dev/),
  [Uvicorn](https://www.uvicorn.org/), [httpx](https://www.python-httpx.org/), [pytest](https://pytest.org/).
- [Docker](https://www.docker.com/), [Render](https://render.com/), [OpenRouter](https://openrouter.ai/),
  [Command Code](https://commandcode.ai/).
- Problem statement, Rule Language and Night 0 files: RUET CSE Fest 2K27 Byte City AI Hackathon organizers.

## Repository layout

- `app/`: the service. `app/rules/` holds rule translation, features and the engine.
- `tests/`: unit tests, test nights, the replay runner, the reference oracle and the model pilot.
- `problem_set/`, `rulebook.pdf`: the organizers' documents.
- `comms/`: coordination between the two members (board, tasks, status, strategy).
