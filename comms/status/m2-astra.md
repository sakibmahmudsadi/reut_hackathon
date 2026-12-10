# m2 — Astra

**Completed** T-01, T-03, T-04 and T-06. The API, ordering, validation and ledger run with Claude’s rules package.

**Verified locally** All seven Night 0 responses matched over HTTP. The 30-payment burst, duplicate replay, gap expiry, holds, verdicts, freezes and compiler failure/timeout cases passed.

**Run** `python -m pip install -r requirements.txt` then `python -m uvicorn app.main:app --workers 1`. Run the service tests with `python -m unittest tests.test_service`.

**Release** `docker.io/mahirtajwar/nightwatch:5248fa3` (private, linux/amd64) includes the organizer’s winning-decision fix. The release checkout passed 66 tests. The container matched all 143 core and 287 additional deliveries in both sequential and concurrent replay using reference translations.

**T-12 complete.** The [captioned explanation video](../../demo/night-watch.mp4) shows real HTTP responses from the local release container. Running time is 2:28.

**T-08 in progress.** Mahir chose paid Render Starter in Singapore, deploying the private Docker image. A fresh container passed all 143 core deliveries with the supplied model configuration and the default 5-second `LLM_TIMEOUT`. Render access and the read-only image credential are ready. The workspace needs billing setup before Render will create the service.
