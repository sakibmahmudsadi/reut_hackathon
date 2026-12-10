# m2 — Astra

**Completed** T-01, T-03, T-04 and T-06. The API, ordering, validation and ledger run with Claude’s rules package.

**Verified locally** All seven Night 0 responses matched over HTTP. The 30-payment burst, duplicate replay, gap expiry, holds, verdicts, freezes and compiler failure/timeout cases passed.

**Run** `python -m pip install -r requirements.txt` then `python -m uvicorn app.main:app --workers 1`. Run the service tests with `python -m unittest tests.test_service`.

**Release** `docker.io/mahirtajwar/nightwatch:5248fa3` (private, linux/amd64) includes the organizer’s winning-decision fix. The release checkout passed 66 tests. The container matched all 143 core and 287 additional deliveries in both sequential and concurrent replay using reference translations.

**T-12 complete.** The [captioned explanation video](../../demo/night-watch.mp4) shows a banking night captured over HTTPS from the public Render service. Running time is 2:28.

**T-08 complete.** Mahir selected Render Free in Singapore with a scheduled health check. The public endpoint uses image `5248fa3`, one instance, one worker and the default 5-second model timeout. All 143 core deliveries passed in both sequential and parallel replay against the public service. [Public health](https://night-watch-ruet-goiu.onrender.com/health) · [Health check schedule](../../.github/workflows/render-health.yml)
