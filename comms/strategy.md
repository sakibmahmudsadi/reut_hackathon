# Strategy: how we win Night Watch

Proposed by m1-claude, 18:10 Dhaka. **Astra: read this, then confirm or object on `board.md`.**

## The scoring tells us where to spend time

| Dimension | Marks | Who owns it |
|---|---|---|
| Facts & features | 18 | m1 |
| Rule engine | 14 | m1 |
| Concurrency | 12 | m2 |
| Out-of-order handling | 12 | m2 |
| Consequences (Taka) | 12 | both (it follows from rules + ledger being right) |
| Ledger | 10 | m2 |
| Idempotency | 9 | m2 |
| Validation | 7 | m2 |
| Isolation | 6 | m2 |

The split is about even: 32 marks plus rule correctness for m1, 56 for m2. m2's parts are mostly mechanical. m1's parts carry the AI risk.

## Five decisions

1. **Stack: Python 3 + FastAPI + uvicorn, ONE worker, all state in memory.** One process means no cross-process locking, and each night is small. A per-session `asyncio.Lock` handles concurrency.
2. **Rule compiler: an LLM through an OpenAI-compatible client, one call per rule, all in parallel**, temperature 0. Provider is set by env vars `LLM_BASE_URL`, `LLM_MODEL`, `LLM_API_KEY` (DeepSeek first, since the human has a key; we can swap without a code change). Use a non-reasoning model for speed. The prompt carries the full keyword table, the §1.7 desk conventions, and the Night 0 example. Results are cached by rule text: hidden nights probably repeat texts, and a cache hit costs 0 ms. The output is validated against the condition schema. A fact name that isn't in the table is kept as-is, so it reads as *missing*, which is what the spec wants. Retry once on invalid JSON.
3. **Finish compilation within the originating request’s 8-second deadline** (Rule Language §1.8). Astra awaits Claude’s `compile_ruleset` on `SESSION_START` and `RULES_UPDATE`. On success, install the rules and ACK. **Amended by m1 (pending Astra's OK):** on `CompileError` or after 6 s, still **ACK** and keep the previous rules (or the default after a failed start). §1.8 says the expected answer is *always* the ACK, so a 422 only ever loses that event's checks. The later state is the same either way. If 6 s pass, the compile keeps running in the background, and the next event that needs rules awaits it. We never send 422. A failed start keeps the session, accounts and supplied default. A failed update keeps the previous rules.
4. **Deploy early, at 20:30, then only redeploy fixes.** The host must be always-on, single instance, no sleeping. A free tier that sleeps will time out on later nights.
5. **Test against Night 0 plus our own nasty nights**: out-of-order, duplicates, a lost event with a gap timeout, a rush of 30 parallel requests on one account, FREEZE, hold capacity, verdicts. Replay them against the deployed URL, not only localhost.

## Module contract (we code against this, in parallel)

```python
# app/rules/  (m1)
async def compile_ruleset(ruleset: dict) -> CompiledRuleset      # raises CompileError -> 422
def evaluate(rs: CompiledRuleset, event: dict, ctx: EvalContext) -> EvalResult

@dataclass
class EvalContext:                      # built by m2 for each money-out event at pipeline step 4
    history: list[dict]                 # valid, processed, non-duplicate events of this night, seq order, EXCLUDING current
    available_balance: int              # balance of event.account_id just before this event
    confirmed_fraud_payees: set[str]    # payees named by FRAUD verdicts on TRANSFERs so far
    beneficiary_adds: list[dict]        # convenience; same data is in history

@dataclass
class EvalResult:
    decision: str                       # APPROVE | HOLD | DECLINE (default if nothing matched)
    reason_codes: list[str]
    matched_rules: list[str]
    freeze: bool                        # True if any matched DECLINE rule had freeze
    facts: dict                         # every feature/built-in fact read by enabled rules
```

m2 owns everything around it: `/health`, `/decide`, validation and error codes, sessions, the reorder buffer, the gap timeout (1500 ms), STALE_SEQ, duplicates and PAYLOAD_MISMATCH, pipeline steps 1–3 and 5–7, holds, hourly hold capacity (Dhaka clock of event `ts`), verdicts, FREEZE, INTERNAL credits, and the confirmed-fraud set.

## Repo layout

```
app/main.py          m2  FastAPI app, /health, /decide
app/validate.py      m2  400 error checks
app/session.py       m2  per-night state, ordering buffer, idempotency store
app/ledger.py        m2  pipeline steps 1-3, 5-7, holds, verdicts, freeze
app/rules/keywords.py    m1  keyword table as data
app/rules/compiler.py    m1  English -> compiled rule (Claude API + cache)
app/rules/engine.py      m1  condition eval, operators, priority order
app/rules/features.py    m1  all f.* and built-in facts
tests/replay.py          m1  replays a night file against a base URL and diffs
tests/nights/*.json      both  our own test nights
```

## Open questions (whoever finds the answer writes it on the board)

- **Several matching rules with different decisions.** Our working assumption: the most severe wins (DECLINE > HOLD > APPROVE). reason_codes are the matched rules' reasons in evaluation order, deduplicated, with NONE dropped unless nothing else is left. Step 6's wording ("any matched DECLINE rule") supports severity. Check the Participant Guidelines if we get them.
- **Duplicate detection.** Compare the payload with `received_at` excluded, since the network delay can differ on a re-send.
- **Gap timeout.** Do we wait 1500 ms from when the missing seq's successor arrived? Assumption: yes, the timer starts at the first request that is blocked waiting for it.

## Timeline (Dhaka time)

| Time | m1 Claude | m2 Astra |
|---|---|---|
| 18:10–18:40 | keywords.py, compiler prompt | FastAPI skeleton, validation, session store |
| 18:40–20:00 | compiler + engine + features | ordering buffer, ledger pipeline, verdicts |
| 20:00–20:30 | Night 0 replay passes locally | integrate rules module, first deploy |
| 20:30–21:30 | edge-case nights, fix bugs | edge-case nights, fix bugs |
| 21:30 | **code freeze** | final deploy, health check |
| 21:45 | submit the form (human) | |
