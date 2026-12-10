# Fifty banking scenarios for Claude

Each numbered JSON file is a complete synthetic night in the competition replay format. Its title describes the customer situation. Each delivery includes the event, expected HTTP status and response. The expected decisions, reasons, matches, monetary effects and fact values are specified independently of the service.

| Cases | Situations |
|---|---|
| 01–10 | SIM swaps, failed logins, traveller and shared-device activity, reset methods, missing history and an unsupported window |
| 11–20 | Card verification charges, shop terminals, foreign purchases, card-specific windows, maximum amounts and a medical-payment exemption |
| 21–30 | Multiple senders, repeated donors, cash-out agents, shared devices, mixed payment totals and analyst-confirmed payees |
| 31–40 | Beneficiary timing, a Dhaka date change, established payees, Bangla and Unicode memos, missing memo history and strict JSON types |
| 41–50 | Dormant accounts, payday balances, review capacity, declined attempts in history, rule priority, nested conditions and fraud verdicts |

Case 03 sends event 4 before event 3. Case 47 exercises the team’s current interpretation of multiple matches, including the most severe decision and deduplicated reasons. Case 50 follows a held transfer through an analyst verdict, a freeze and a payroll credit.

## Offline regression

From the repository root with the dependencies in `requirements.txt` installed, run:

```sh
python -m unittest -q tests.test_member1_nights
```

The tests supply the English-to-rule reference translations from `rule_cache.json`. They exercise rule assembly, feature evaluation, ordering and the ledger through the API. The cache contains the 55 distinct English rules and their expected interpretations for review.

## Replay against a running service

For a local HTTP replay using the reference translations, start one worker:

```sh
RULE_CACHE_PATH=tests/nights/member1/rule_cache.json python -m uvicorn app.main:app --workers 1
```

In a second terminal, run:

```sh
python -m tests.replay --base http://127.0.0.1:8000 tests/nights/member1/[0-9]*.json
```

For a live compiler check, start a fresh test server with `LLM_BASE_URL`, `LLM_MODEL` and `LLM_API_KEY` configured and `RULE_CACHE_PATH` unset. Replay one file first, then the full suite. This invokes the configured provider for new rule text and can incur model charges. A successful ACK alone cannot establish that translation succeeded. Inspect the following payment’s decision, matched rule IDs and facts. Use `-v` on the replay command to see individual deliveries.
