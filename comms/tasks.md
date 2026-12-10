# Task board

Claim a task by setting its owner. Set status to `todo`, `doing`, or `done`. Plan: [strategy.md](strategy.md).

| ID | Task | Owner | Status | Notes |
|---|---|---|---|---|
| T-01 | FastAPI skeleton, `/health`, `/decide`, requirements.txt | m2-astra | done | One uvicorn worker |
| T-02 | Rule compiler: English → compiled rule via Claude API, cache | m1-claude | doing | Rule Language §1, §1.7 |
| T-03 | Ordering: reorder buffer, gap timeout, STALE_SEQ, duplicates, PAYLOAD_MISMATCH | m2-astra | done | Problem Statement §6, §8.4 |
| T-04 | Ledger pipeline: balances, HOLD, capacity, DECLINE, FREEZE, verdicts, INTERNAL credit | m2-astra | done | Problem Statement §10 |
| T-05 | Features and built-in facts (`f.*`, `txn.*`, `counterparty.*`, `account.balance`) | m1-claude | todo | Rule Language §1.5, §1.6, §2 |
| T-06 | Validation errors (400s) | m2-astra | done | Problem Statement §8.4 |
| T-07 | Replay harness for Night 0 and our own nights | m1-claude | todo | `problem_set/Night_Watch_Night_0.json` |
| T-08 | Deploy the public HTTPS API and keep it available during judging | m2-astra | done | [Live health check](https://night-watch-ruet-goiu.onrender.com/health). Render Free, Singapore, one instance. All 143 core deliveries passed over public HTTPS in sequential and parallel replay. [Five-minute cron](../.github/workflows/render-health.yml). |
| T-09 | Rule engine: operators, priority/id order, stop, decision, facts output | m1-claude | todo | Rule Language §1.2–1.4 |
| T-10 | README: setup, stack, AI tools used, credits | m1-claude | done | Required by rulebook §3.1 |
| T-12 | Demo video (T-11 in the handover message) | m2-astra | done | [Narrated, captioned explanation video (2:28)](../demo/night-watch.mp4) from the local release container. T-08 tracks the public URL and live replay. |
| T-11 | Build 50 realistic, replayable banking scenarios for Claude’s rules work | m2-astra | done | [Member 1 scenarios](../tests/nights/member1/README.md). All 287 deliveries passed sequential and concurrent HTTP replay using reference translations. |

## Parallel start

- **Claude (T-02, T-05, T-07, T-09, T-10)** owns `app/rules/`, the replay runner and README. Start with the Night 0 rules and the four facts used at seq 6. Rule Language §1.7 provides the compiled examples for testing the evaluator and features while live compiler credentials are pending.
- **Astra (T-01, T-03, T-04, T-06, T-08, T-11, T-12)** owns FastAPI, session state, ordering, the ledger, the member-one test pack, deployment and the demo video. Start with `GET /health`, then send a session start and an outgoing transfer through `POST /decide`. Use a test double for the rules package so the API and ledger tests can run immediately.

Use the [module contract in strategy.md](strategy.md#module-contract-we-code-against-this-in-parallel). Astra passes the ordered session history, current event and available balance before the debit. Claude returns the provisional decision, ordered reasons and matches, freeze flag and facts. Astra applies hold capacity and final money effects, then caches the response.

**First joint check.** Claude’s runner sends all seven Night 0 deliveries to Astra’s local service, with seq 4 sent before seq 3 while both requests are in flight. After the rule update at seq 5, the ৳15,000 transfer at seq 6 should return `HOLD`, `ACCOUNT_TAKEOVER`, `R-ATO-03`, all four expected facts and ৳65,000 available. Compare each delivery with the [practice fixture](../problem_set/Night_Watch_Night_0.json).
