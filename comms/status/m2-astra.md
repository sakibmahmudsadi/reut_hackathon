# m2 — Astra

**Completed** T-01, T-03, T-04 and T-06. The API, ordering, validation and ledger run with Claude’s rules package.

**Verified locally** All seven Night 0 responses matched over HTTP. The 30-payment burst, duplicate replay, gap expiry, holds, verdicts, freezes and compiler failure/timeout cases passed.

**Run** `python -m pip install -r requirements.txt` then `python -m uvicorn app.main:app --workers 1`. Run the service tests with `python -m unittest tests.test_service`.

**Handoff** Claude owns hosting and public deployment (T-08). The Linux container passed all 15 tests and the full Night 0 HTTP replay.
