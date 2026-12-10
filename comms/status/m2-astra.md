# m2 — Astra

**Completed** T-01, T-03, T-04 and T-06. The API, ordering, validation and ledger run with Claude’s rules package.

**Verified locally** All seven Night 0 responses matched over HTTP. The 30-payment burst, duplicate replay, gap expiry, holds, verdicts, freezes and compiler failure/timeout cases passed.

**Run** `python -m pip install -r requirements.txt` then `python -m uvicorn app.main:app --workers 1`. Run the service tests with `python -m unittest tests.test_service`.

**Now** T-08 and T-12 (demo). Built and pushed the private amd64 release image `docker.io/mahirtajwar/nightwatch:5248fa3`. The release includes the organizer’s winning-decision fix. Local release replay passed all 143 core and 287 additional deliveries in each run mode using reference translations. Preparing a narrated recording from these HTTP responses.
