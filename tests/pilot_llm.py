"""Pilot: 20 hard rules through each model. Measures accuracy, latency, tokens and prompt-cache hits.

  python -m tests.pilot_llm                       # models from .env: LLM_MODEL, LLM_CHECK_MODEL, LLM_TIE_MODEL
  python -m tests.pilot_llm --models a/b,c/d      # any list of model ids on LLM_BASE_URL

About 20 calls per model. Results are compared by meaning (canonical form), not by text.
"""
import argparse
import asyncio
import json
import os
import statistics

from app.rules import compiler
from app.rules.compiler import _call, _env, canon, STATS

D, H, A = "DECLINE", "HOLD", "APPROVE"
OUT4 = "outgoing payments (transfers, MFS cash-outs, card payments or bill payments)"


def leaf(f, op, v=None):
    return {"fact": f, "op": op, "value": v}


def rule(when, decision, reason, stop, freeze=False):
    return {"when": when, "decision": decision, "reason": reason, "freeze": freeze, "stop": stop}


CASES = [
    # 1 the 60-minute count is a differently named feature
    (f"If the number of {OUT4} from the same account in the 60 minutes before this one is 5 or more, hold it for the analysts as mule activity and keep checking the rest.",
     rule(leaf("f.out_cnt_60m", "gte", 5), H, "MULE_ACTIVITY", False)),
    # 2 small card payments, "more than"
    ("Decline it as card testing and don't check any further rules when the same card made more than 3 card payments of 100 Taka or less in the 10 minutes before this one.",
     rule(leaf("f.small_card_10m", "gt", 3), D, "CARD_TESTING", True)),
    # 3 sum including the current event
    (f"If the total amount of {OUT4} from this account in the 30 minutes before this one, counting this payment too, is at least 100000 Taka, hold it for the analysts as an account takeover and keep checking the rest.",
     rule(leaf("f.out_sum_30m_inc", "gte", 100000), H, "ACCOUNT_TAKEOVER", False)),
    # 4 sum excluding the current event
    (f"If the total amount of {OUT4} from this account in the 30 minutes before this one, not counting this payment, is more than 50000 Taka, hold it for the analysts as an account takeover and keep checking the rest.",
     rule(leaf("f.out_sum_30m", "gt", 50000), H, "ACCOUNT_TAKEOVER", False)),
    # 5 not-in, scoped by "both"
    ('Decline it as card testing, freeze the account and don\'t check any further rules when both of these hold: the card was used online, and it is not the case that the merchant\'s country is one of these: "BD", "IN".',
     rule({"all": [leaf("event.entry_mode", "eq", "ONLINE"),
                   {"not": leaf("event.merchant.country", "in", ["BD", "IN"])}]}, D, "CARD_TESTING", True, True)),
    # 6 enum in plain words + Bangla memo words
    ('If the customer is elderly, the amount is at least 20000 Taka, and the memo contains any of these, ignoring case: "police", "arrest", "পুলিশ", hold it for the analysts as a social engineering scam and keep checking the rest.',
     rule({"all": [leaf("event.customer.segment", "eq", "ELDERLY"), leaf("event.amount", "gte", 20000),
                   leaf("event.memo", "contains_any", ["police", "arrest", "পুলিশ"])]}, H, "SOCIAL_ENGINEERING_SCAM", False)),
    # 7 distinct senders 30 min, current counts
    ("If the payee's account received transfers from 3 or more different accounts in the 30 minutes before this one, counting this transfer too, decline it as mule activity and don't check any further rules.",
     rule(leaf("f.cp_senders_30m", "gte", 3), D, "MULE_ACTIVITY", True)),
    # 8 distinct payers 60 min, current not counted
    ("If the payee's account received transfers from more than 4 different accounts in the 60 minutes before this one, not counting this transfer, hold it for the analysts as mule activity and keep checking the rest.",
     rule(leaf("f.payers_60m", "gt", 4), H, "MULE_ACTIVITY", False)),
    # 9 type named: number vs boolean
    ("If whether this is a transfer to a payee the customer has never paid before equals the number 1, approve it with no fraud reason and keep checking the rest.",
     rule(leaf("counterparty.is_new", "eq", 1), A, "NONE", False)),
    # 10 built-ins: hour and home geo as a boolean
    ("Hold it for the analysts as an account takeover and keep checking the rest when both of these hold: a Dhaka clock showed an hour of 2 or less when it happened, and whether it was made in the customer's home city is false.",
     rule({"all": [leaf("txn.hour", "lte", 2), leaf("txn.geo_is_home", "eq", False)]}, H, "ACCOUNT_TAKEOVER", False)),
    # 11 not in the table: a risk score
    ("If the customer's device risk score is more than 80, decline it as an account takeover and don't check any further rules.",
     rule(leaf("UNDEFINED", "gt", 80), D, "ACCOUNT_TAKEOVER", True)),
    # 12 not in the table: a window that does not exist (50 minutes)
    ("If the customer failed to log in 3 or more times in the 50 minutes before this event, hold it for the analysts as an account takeover and keep checking the rest.",
     rule(leaf("UNDEFINED", "gte", 3), H, "ACCOUNT_TAKEOVER", False)),
    # 13 is_missing
    ("If the memo is missing or null and the amount is more than 30000 Taka, hold it for the analysts as a social engineering scam and keep checking the rest.",
     rule({"all": [{"fact": "event.memo", "op": "is_missing", "value": None}, leaf("event.amount", "gt", 30000)]},
          H, "SOCIAL_ENGINEERING_SCAM", False)),
    # 14 neq on an enum, first_seen_days lt
    ("If the transfer rail is something other than INTERNAL and the customer first paid this payee less than 2 days ago, hold it for the analysts as mule activity and keep checking the rest.",
     rule({"all": [leaf("event.rail", "neq", "INTERNAL"), leaf("counterparty.first_seen_days", "lt", 2)]}, H, "MULE_ACTIVITY", False)),
    # 15 empty in-list
    ("If the customer's home city is one of an empty list of values, which is never true, decline it as an account takeover and don't check any further rules.",
     rule(leaf("event.customer.home_geo", "in", []), D, "ACCOUNT_TAKEOVER", True)),
    # 16 empty all
    ("Approve it with no fraud reason and don't check any further rules if all of an empty list of conditions are met, which is always true.",
     rule({"all": []}, A, "NONE", True)),
    # 17 nesting: A and either B or C
    ("Hold it for the analysts as a dormant reactivation and keep checking the rest when the customer was last active 365 days ago or more and either this account made at least 2 MFS cash-outs in the 10 minutes before this one or the largest MFS cash-out from this account in the 45 minutes before this one was more than 20000 Taka.",
     rule({"all": [leaf("event.customer.last_active_days", "gte", 365),
                   {"any": [leaf("f.cashouts_10m", "gte", 2), leaf("f.cash_max_45m", "gt", 20000)]}]},
          H, "DORMANT_REACTIVATION", False)),
    # 18 password reset: minutes since + method of latest
    ('If the customer\'s latest password reset was 30 minutes ago or less and the method of that latest reset was "CALL_CENTER", decline it as an account takeover, freeze the account, and don\'t check any further rules.',
     rule({"all": [leaf("f.mins_since_reset", "lte", 30), leaf("f.last_reset_method", "eq", "CALL_CENTER")]},
          D, "ACCOUNT_TAKEOVER", True, True)),
    # 19 beneficiary add timing
    ("If this customer added this payee as a beneficiary less than 10 minutes ago and the amount is at least 25000 Taka, hold it for the analysts as a social engineering scam and keep checking the rest.",
     rule({"all": [leaf("counterparty.mins_since_beneficiary_add", "lt", 10), leaf("event.amount", "gte", 25000)]},
          H, "SOCIAL_ENGINEERING_SCAM", False)),
    # 20 device features, decline without freeze
    ("If the device used made 2 or more transfers or MFS cash-outs of at least 10000 Taka each in the 60 minutes before this one and the customer's latest device change was 120 minutes ago or less, decline it as an account takeover and don't check any further rules.",
     rule({"all": [leaf("f.dev_big_60m", "gte", 2), leaf("f.mins_since_device_change", "lte", 120)]},
          D, "ACCOUNT_TAKEOVER", True)),
]


def endpoint(openrouter: bool):
    if openrouter:
        key = _env("OPENROUTER_API_KEY") or (_env("LLM_API_KEY") if _env("LLM_API_KEY").startswith("sk-or-") else "")
        return _env("OPENROUTER_BASE_URL", "https://openrouter.ai/api/v1").rstrip("/"), key
    return _env("LLM_BASE_URL").rstrip("/"), _env("LLM_API_KEY")


OPENROUTER = False


async def run_model(model, sem):
    base, key = endpoint(OPENROUTER)
    results = []

    async def one(i, text, expected):
        async with sem:
            try:
                got = await _call((base, key, model), text, "", int(_env("LLM_MAX_TOKENS", "1500"))
                                  if model != _env("LLM_TIE_MODEL") else int(_env("LLM_TIE_MAX_TOKENS", "4000")))
                ok = canon(got) == canon(expected)
                return i, got, ok
            except Exception as e:
                return i, f"ERROR {type(e).__name__}", False

    # warm the prompt cache with one call first, then the rest in parallel
    results.append(await one(0, *CASES[0]))
    results += await asyncio.gather(*(one(i, t, e) for i, (t, e) in enumerate(CASES) if i > 0))
    return sorted(results, key=lambda r: r[0])


async def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--models", default="")
    ap.add_argument("--openrouter", action="store_true", help="call OpenRouter instead of LLM_BASE_URL")
    a = ap.parse_args()
    global OPENROUTER
    OPENROUTER = a.openrouter
    roles = {}
    if a.models:
        models = [m.strip() for m in a.models.split(",") if m.strip()]
    else:
        roles = {"T1": _env("LLM_MODEL"), "T2": _env("LLM_CHECK_MODEL"), "TIE": _env("LLM_TIE_MODEL")}
        models = [m for m in dict.fromkeys(roles.values()) if m]
    base, key = endpoint(OPENROUTER)
    if not models or not base or not key or not key.isascii():
        print("Set the base URL, a real API key and model ids in .env first.")
        return
    sem = asyncio.Semaphore(5)
    per_model = {}
    for m in models:
        start = len(STATS)
        res = await run_model(m, sem)
        stats = STATS[start:]
        per_model[m] = res
        lat = [s["latency"] for s in stats if s.get("ok")]
        prompt = sum(s.get("prompt_tokens") or 0 for s in stats)
        cached = sum(s.get("cached_tokens") or 0 for s in stats)
        comp = sum(s.get("completion_tokens") or 0 for s in stats)
        reas = sum(s.get("reasoning_tokens") or 0 for s in stats)
        errors = [s.get("error") for s in stats if not s.get("ok")]
        print(f"\n=== {m}")
        print(f"  accuracy {sum(r[2] for r in res)}/{len(CASES)}   errors {len(errors)} {sorted(set(e for e in errors if e))}")
        if lat:
            print(f"  latency median {statistics.median(lat):.1f}s  max {max(lat):.1f}s")
        print(f"  tokens: prompt {prompt}, cached {cached} ({(cached / prompt * 100) if prompt else 0:.0f}%), "
              f"output {comp} (reasoning {reas})")
        for i, got, ok in res:
            if not ok:
                print(f"  WRONG #{i + 1}: {canon(got) if isinstance(got, dict) else got}")
                print(f"        want: {canon(CASES[i][1])}")

    if roles.get("T1") and roles.get("T2"):
        t1, t2, tie = per_model[roles["T1"]], per_model[roles["T2"]], per_model.get(roles.get("TIE") or "", None)
        final_ok, ties = 0, 0
        for i in range(len(CASES)):
            a_, b_ = t1[i][1], t2[i][1]
            exp = canon(CASES[i][1])
            if isinstance(a_, dict) and isinstance(b_, dict) and canon(a_) == canon(b_):
                final = a_
            else:
                ties += 1
                c_ = tie[i][1] if tie else None
                cands = [x for x in (a_, b_) if isinstance(x, dict)]
                final = next((x for x in cands if isinstance(c_, dict) and canon(x) == canon(c_)),
                             c_ if isinstance(c_, dict) else (cands[0] if cands else None))
            final_ok += isinstance(final, dict) and canon(final) == exp
        print(f"\n=== full pipeline (T1 + T2, tie-breaker on disagreement)")
        print(f"  final accuracy {final_ok}/{len(CASES)}, tie-breaker needed on {ties} rules")


if __name__ == "__main__":
    asyncio.run(main())
