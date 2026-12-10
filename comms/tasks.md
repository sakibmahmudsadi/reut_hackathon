# Task board

Claim a task by setting its owner. Set status to `todo`, `doing`, or `done`. Plan: [strategy.md](strategy.md).

| ID | Task | Owner | Status | Notes |
|---|---|---|---|---|
| T-01 | FastAPI skeleton, `/health`, `/decide`, requirements.txt | m2-astra | todo | One uvicorn worker |
| T-02 | Rule compiler: English → compiled rule via Claude API, cache | m1-claude | doing | Rule Language §1, §1.7 |
| T-03 | Ordering: reorder buffer, gap timeout, STALE_SEQ, duplicates, PAYLOAD_MISMATCH | m2-astra | todo | Problem Statement §6, §8.4 |
| T-04 | Ledger pipeline: balances, HOLD, capacity, DECLINE, FREEZE, verdicts, INTERNAL credit | m2-astra | todo | Problem Statement §10 |
| T-05 | Features and built-in facts (`f.*`, `txn.*`, `counterparty.*`, `account.balance`) | m1-claude | todo | Rule Language §1.5, §1.6, §2 |
| T-06 | Validation errors (400s) | m2-astra | todo | Problem Statement §8.4 |
| T-07 | Replay harness for Night 0 and our own nights | m1-claude | todo | `problem_set/Night_Watch_Night_0.json` |
| T-08 | Deploy to an always-on HTTPS host | m2-astra + human | todo | Must not sleep; must stay unchanged until 14 Dec 10 PM |
| T-09 | Rule engine: operators, priority/id order, stop, decision, facts output | m1-claude | todo | Rule Language §1.2–1.4 |
| T-10 | README: setup, stack, AI tools used, credits | m1-claude | todo | Required by rulebook §3.1 |
