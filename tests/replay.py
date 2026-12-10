"""Replay night files against a running service and diff every graded field.

  python -m tests.replay --base http://localhost:8000              # all tests/nights/N*.json + Night 0
  python -m tests.replay --base https://our-app.example.com tests/nights/N08_out_of_order.json

Each run rewrites session ids with a fresh suffix, so it can be repeated against the same server.
"""
import argparse
import asyncio
import json
import sys
import time
import uuid
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]
GRADED = ("decision", "reason_codes", "matched_rules", "actions")


def same(a, b) -> bool:
    return json.dumps(a, sort_keys=True) == json.dumps(b, sort_keys=True)


def diff(exp_status, exp_body, status, body):
    errs = []
    if status != exp_status:
        errs.append(f"status {status} != {exp_status}")
    if not isinstance(body, dict):
        return errs + [f"body is not a JSON object: {str(body)[:120]}"]
    if exp_status != 200:
        if body.get("error") != exp_body.get("error"):
            errs.append(f"error {body.get('error')!r} != {exp_body.get('error')!r}")
        return errs
    for k in GRADED:
        if not same(body.get(k), exp_body.get(k)):
            errs.append(f"{k} {json.dumps(body.get(k))} != {json.dumps(exp_body.get(k))}")
    if "balance_after" in exp_body and not same(body.get("balance_after"), exp_body["balance_after"]):
        errs.append(f"balance_after {body.get('balance_after')} != {exp_body['balance_after']}")
    if "facts" in exp_body:
        facts = body.get("facts") if isinstance(body.get("facts"), dict) else {}
        for k, v in exp_body["facts"].items():
            if k not in facts:
                errs.append(f"facts[{k}] missing (expected {json.dumps(v)})")
            elif not same(facts[k], v):
                errs.append(f"facts[{k}] {json.dumps(facts[k])} != {json.dumps(v)}")
    return errs


async def send(client, base, d, suffix):
    if "raw" in d:
        content = d["raw"].encode()
    else:
        ev = json.loads(json.dumps(d["event"]))
        ev["session_id"] = f"{ev['session_id']}-{suffix}"
        content = json.dumps(ev, ensure_ascii=False).encode()
    t0 = time.perf_counter()
    try:
        r = await client.post(f"{base}/decide", content=content,
                              headers={"Content-Type": "application/json"}, timeout=10)
        elapsed = time.perf_counter() - t0
        try:
            body = r.json()
        except Exception:
            body = r.text
        return r.status_code, body, elapsed
    except Exception as e:
        return None, f"request failed: {e!r}", time.perf_counter() - t0


def _label(d):
    if "raw" in d:
        return "raw"
    e = d["event"]
    return f"seq {e['seq']} {e['type']}" + (f" [{e['session_id']}]" if e["session_id"][-2:] in ("1B",) else "")


async def run_night(client, base, path: Path, verbose: bool):
    doc = json.loads(path.read_text(encoding="utf-8"))
    suffix = uuid.uuid4().hex[:6]
    dels = doc["deliveries"]
    wave_orders = {w["kind"]: w["order"] for w in doc.get("waves", []) if "order" in w}
    results = []
    i = 0
    while i < len(dels):
        d = dels[i]
        if "sleep_ms" in d:
            await asyncio.sleep(d["sleep_ms"] / 1000)
            i += 1
            continue
        wave = d.get("wave", "seq")
        if wave in ("ooo", "burst"):
            group = []
            while (i < len(dels) and "sleep_ms" not in dels[i] and dels[i].get("wave") == wave
                   and dels[i].get("block") == d.get("block")):
                group.append(dels[i])
                i += 1
            if wave in wave_orders:   # Night 0 style: send order given at top level
                order = wave_orders[wave]
                group.sort(key=lambda x: order.index(x["event"]["seq"]) if x["event"]["seq"] in order else 99)
            stagger = 0.03 if wave == "ooo" else 0.0
            tasks = []
            for g in group:
                tasks.append(asyncio.ensure_future(send(client, base, g, suffix)))
                if stagger:
                    await asyncio.sleep(stagger)
            outs = await asyncio.gather(*tasks)
            results.extend(zip(group, outs))
        else:
            out = await send(client, base, d, suffix)
            results.append((d, out))
            i += 1

    fails = 0
    lines = []
    for d, (status, body, elapsed) in results:
        errs = diff(d["status"], d["body"], status, body)
        if elapsed > 8:
            errs.append(f"too slow: {elapsed:.1f}s")
        if errs:
            fails += 1
            lines.append(f"  FAIL {_label(d)}  ({d.get('note', '')})")
            lines.extend(f"       - {e}" for e in errs)
        elif verbose:
            lines.append(f"  ok   {_label(d)}  {elapsed * 1000:.0f} ms  ({d.get('note', '')})")
    mark = "PASS" if fails == 0 else "FAIL"
    print(f"{mark} {path.stem}: {len(results) - fails}/{len(results)}  {doc.get('title', '')}")
    for line in lines:
        print(line)
    return len(results) - fails, len(results)


async def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default="http://localhost:8000")
    ap.add_argument("-v", "--verbose", action="store_true")
    ap.add_argument("--parallel", action="store_true", help="run all nights at the same time")
    ap.add_argument("files", nargs="*")
    a = ap.parse_args()
    files = [Path(f) for f in a.files] or (sorted((ROOT / "tests" / "nights").glob("N*.json"))
                                           + [ROOT / "problem_set" / "Night_Watch_Night_0.json"])
    async with httpx.AsyncClient(limits=httpx.Limits(max_connections=200)) as client:
        try:
            h = await client.get(f"{a.base}/health", timeout=10)
            print(f"health: {h.status_code} {h.text.strip()}")
        except Exception as e:
            print(f"health: FAILED {e!r}")
        if a.parallel:
            res = await asyncio.gather(*(run_night(client, a.base, f, a.verbose) for f in files))
        else:
            res = [await run_night(client, a.base, f, a.verbose) for f in files]
    ok = sum(r[0] for r in res)
    total = sum(r[1] for r in res)
    print(f"\nTOTAL {ok}/{total} deliveries correct")
    sys.exit(0 if ok == total else 1)


if __name__ == "__main__":
    asyncio.run(main())
