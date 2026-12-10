# Test nights for the server side

Same format as `problem_set/Night_Watch_Night_0.json`. The expected answers are computed by hand from the Problem Statement, and `python -m tests.oracle` cross-checks them with an independent reference model.

## Run

1. Start the server with the test rule translations, so no LLM key is needed:
   ```
   RULE_CACHE_PATH=tests/nights/rule_cache.json uvicorn app.main:app --port 8000
   ```
   (PowerShell: `$env:RULE_CACHE_PATH="tests/nights/rule_cache.json"; uvicorn app.main:app --port 8000`)
2. In another terminal:
   ```
   python -m tests.replay --base http://localhost:8000            # all nights + Night 0
   python -m tests.replay --base http://localhost:8000 -v tests/nights/N08_out_of_order.json
   python -m tests.replay --base http://localhost:8000 --parallel  # all nights at once (concurrency)
   ```
   Use the same command with the deployed URL after deploy.

To change or add a night, edit `tests/make_nights.py`, then run `python -m tests.make_nights` and `python -m tests.oracle`.

## What each night tests

| Night | Tests |
|---|---|
| N01 | approve, HOLD reserve, DECLINE + FREEZE action, frozen account (ACCOUNT_FROZEN), credit into frozen account |
| N02 | INSUFFICIENT_FUNDS, remittance credit, amount equal to balance, zero balance |
| N03 | hold capacity per Dhaka hour, HOLD_CAPACITY_EXCEEDED keeps matched_rules, verdict does not return capacity, new hour resets |
| N04 | FRAUD verdict releases hold, repeated verdict no effect, verdict on approved event no effect |
| N05 | INTERNAL transfer credits receiver; held INTERNAL credits only after LEGIT; captured hold |
| N06 | FRAUD verdict marks payee: `counterparty.confirmed_fraud` true later; null on non-transfers |
| N07 | duplicate returns first answer (even after RULES_UPDATE), PAYLOAD_MISMATCH 409, duplicate SESSION_START |
| N08 | out-of-order wave 4,3,2 processed as 2,3,4 |
| N09 | lost event: answer after 1500 ms gap timeout; late copy is 409 STALE_SEQ |
| N10 | validation: UNKNOWN_SESSION, MISSING_FIELD, INVALID_FIELD (negative, zero, string, float amount, rail, timestamp), UNKNOWN_TYPE, UNKNOWN_ACCOUNT (own and INTERNAL payee), MALFORMED_JSON (bad JSON, array); invalid events take no seq turn; unknown fields ignored; memo null |
| N11 | two nights at once with the same account ids stay separate |
| N12 | rush hour: 30 payments from one account sent at once, exactly 20 fit |
| N13 | verdicts on non-money / future / declined events, DECLINE without freeze, non-money events ACK |

The [Member 1 rules scenarios](member1/README.md) add 50 banking nights with a separate reference translation cache and commands for live compiler checks.
