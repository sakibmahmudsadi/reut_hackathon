"""Generates organizer-style test nights for the server side (m2).

Run:  python -m tests.make_nights
Writes tests/nights/N*.json and tests/nights/rule_cache.json.

Every expected body is computed by hand from the Problem Statement (§6, §8, §10).
The rules used are simple and never match more than one rule at a time, so these
tests do not depend on how several matching rules combine.

Delivery fields (same as Night 0, plus a few of ours):
  wave: "seq"   send alone and wait for the reply
        "ooo"   all consecutive deliveries with the same block go out at once, in list order
        "burst" same as ooo, for rush-hour tests
        "late"  a re-sent copy of a dropped event (always after a sleep)
  sleep_ms  a pause, no request
  raw       send this exact string as the body instead of event
  note      what the delivery tests
"""
import copy
import json
from pathlib import Path

OUT = Path(__file__).resolve().parent / "nights"

# ---------- rules ----------
T1_TEXT = {
    "R-DEC": "If the amount is more than 50000 Taka, decline it as an account takeover, freeze the account, and don't check any further rules.",
    "R-HOLD": "If the amount is 20000 Taka or more, hold it for the analysts as a social engineering scam and don't check any further rules.",
    "R-DEC2": "If the amount equals 777 Taka, decline it as mule activity and don't check any further rules.",
}
CF_TEXT = "If the bank's analysts have confirmed the payee as a fraudster, decline it as mule activity and don't check any further rules."
ALL_TEXT = "If the amount is at least 1 Taka, hold it for the analysts as card testing and keep checking the rest."

RULE_CACHE = {
    T1_TEXT["R-DEC"]: {"when": {"fact": "event.amount", "op": "gt", "value": 50000},
                       "decision": "DECLINE", "reason": "ACCOUNT_TAKEOVER", "freeze": True, "stop": True},
    T1_TEXT["R-HOLD"]: {"when": {"fact": "event.amount", "op": "gte", "value": 20000},
                        "decision": "HOLD", "reason": "SOCIAL_ENGINEERING_SCAM", "freeze": False, "stop": True},
    T1_TEXT["R-DEC2"]: {"when": {"fact": "event.amount", "op": "eq", "value": 777},
                        "decision": "DECLINE", "reason": "MULE_ACTIVITY", "freeze": False, "stop": True},
    CF_TEXT: {"when": {"fact": "counterparty.confirmed_fraud", "op": "eq", "value": True},
              "decision": "DECLINE", "reason": "MULE_ACTIVITY", "freeze": False, "stop": True},
    ALL_TEXT: {"when": {"fact": "event.amount", "op": "gte", "value": 1},
               "decision": "HOLD", "reason": "CARD_TESTING", "freeze": False, "stop": False},
}


def rules_t1(version="T-1"):
    return {"version": version, "default": {"decision": "APPROVE", "reason": "NONE"},
            "rules": [{"id": "R-DEC", "priority": 10, "enabled": True, "text": T1_TEXT["R-DEC"]},
                      {"id": "R-HOLD", "priority": 20, "enabled": True, "text": T1_TEXT["R-HOLD"]},
                      {"id": "R-DEC2", "priority": 30, "enabled": True, "text": T1_TEXT["R-DEC2"]}]}


def rules_t2():
    rs = rules_t1("T-2")
    rs["rules"].insert(0, {"id": "R-CF", "priority": 5, "enabled": True, "text": CF_TEXT})
    return rs


def rules_t3():
    return {"version": "T-3", "default": {"decision": "APPROVE", "reason": "NONE"},
            "rules": [{"id": "R-ALL", "priority": 10, "enabled": True, "text": ALL_TEXT}]}


# ---------- event builders ----------
def ts(hhmm, sec=0, day=10):
    h, m = hhmm.split(":")
    return f"2026-12-{day:02d}T{int(h):02d}:{int(m):02d}:{sec:02d}+06:00"


def cust(n):
    return {"id": f"C-{n}", "segment": "SALARIED", "age_band": "26-35", "account_age_days": 900,
            "last_active_days": 1, "avg_monthly_out": 40000, "home_geo": "Rajshahi"}


class Night:
    def __init__(self, name, sid, accounts, rules, cap=5, start="22:00", title=""):
        self.name, self.sid, self.title = name, sid, title
        self.deliveries = []
        self.accounts = accounts
        self.cfg = {"night_start": ts(start), "night_end": ts("04:00", day=11), "hold_capacity_per_hour": cap,
                    "gap_timeout_ms": 1500,
                    "accounts": [{"account_id": f"A-{n}", "customer_id": f"C-{n}", "balance": b} for n, b in accounts],
                    "rules": rules}

    def ev(self, seq, typ, t, sid=None, **fields):
        e = {"session_id": sid or self.sid, "seq": seq, "type": typ, "ts": t, "received_at": t}
        e.update(fields)
        return e

    def add(self, event, body, status=200, wave="seq", block=None, note=""):
        d = {"event": event, "wave": wave, "status": status, "body": body}
        if block is not None:
            d["block"] = block
        if note:
            d["note"] = note
        self.deliveries.append(d)
        return event

    def start(self, seq=1, sid=None, cfg=None):
        e = self.ev(seq, "SESSION_START", self.cfg["night_start"], sid=sid, config=cfg or self.cfg)
        return self.add(e, ACK, note="session start")

    def write(self):
        OUT.mkdir(exist_ok=True)
        doc = {"night": self.name, "title": self.title, "path": "main", "deliveries": self.deliveries}
        (OUT / f"{self.name}.json").write_text(json.dumps(doc, indent=1, ensure_ascii=False), encoding="utf-8")


ACK = {"decision": "ACK", "reason_codes": ["NONE"], "matched_rules": [], "actions": []}


def money(decision, reasons, matched, bal, actions=None, facts=None):
    b = {"decision": decision, "reason_codes": reasons, "matched_rules": matched,
         "actions": actions or [], "balance_after": bal}
    if facts is not None:
        b["facts"] = facts
    return b


def err(code):
    return {"error": code}


def transfer(n, amount, payee="X-500", first_seen="2026-01-01", rail="NPSB", memo=None, **extra):
    f = {"customer": cust(n), "account_id": f"A-{n}", "amount": amount, "rail": rail, "device_id": f"D-{n}",
         "geo": "Rajshahi", "counterparty": {"account_id": payee, "bank": "Other Bank", "name": "Payee",
                                             "first_seen": first_seen}}
    if memo is not None:
        f["memo"] = memo
    f.update(extra)
    return f


def bill(n, amount):
    return {"customer": cust(n), "account_id": f"A-{n}", "amount": amount, "biller_category": "ELECTRICITY"}


def cashout(n, amount):
    return {"customer": cust(n), "account_id": f"A-{n}", "amount": amount, "agent_id": "AG-1", "geo": "Rajshahi"}


def card(n, amount):
    return {"customer": cust(n), "account_id": f"A-{n}", "amount": amount, "card_id": f"K-{n}",
            "merchant": {"id": "M-1", "category": "GROCERY", "country": "BD"}, "entry_mode": "POS"}


def salary(n, amount):
    return {"customer": cust(n), "account_id": f"A-{n}", "amount": amount, "source": "Byte Corp"}


def remit(n, amount):
    return {"customer": cust(n), "account_id": f"A-{n}", "amount": amount, "source_country": "MY"}


def verdict(ref, v):
    return {"ref_seq": ref, "verdict": v}


def end(night, seq, t, sid=None):
    night.add(night.ev(seq, "SESSION_END", t, sid=sid), ACK, note="session end")


# ---------- nights ----------
def n01():
    n = Night("N01_ledger_freeze", "S-T01", [(201, 100000)], rules_t1(), title="Approve, hold, decline+freeze, frozen account, credit into frozen account")
    n.start()
    n.add(n.ev(2, "TRANSFER", ts("22:10"), **transfer(201, 10000)), money("APPROVE", ["NONE"], [], 90000, facts={}), note="small transfer approved and debited")
    n.add(n.ev(3, "MFS_CASHOUT", ts("22:11"), **cashout(201, 25000)), money("HOLD", ["SOCIAL_ENGINEERING_SCAM"], ["R-HOLD"], 65000, facts={}), note="HOLD reserves the amount")
    n.add(n.ev(4, "CARD_TXN", ts("22:12"), **card(201, 60000)),
          money("DECLINE", ["ACCOUNT_TAKEOVER"], ["R-DEC"], 65000, actions=[{"type": "FREEZE", "account_id": "A-201"}], facts={}),
          note="DECLINE with freeze rule -> FREEZE action, no debit")
    n.add(n.ev(5, "BILL_PAY", ts("22:13"), **bill(201, 100)), money("DECLINE", ["ACCOUNT_FROZEN"], [], 65000), note="frozen account declined at step 2")
    n.add(n.ev(6, "SALARY_CREDIT", ts("22:14"), **salary(201, 50000)), money("APPROVE", ["NONE"], [], 115000), note="money in is credited even when frozen")
    end(n, 7, ts("22:20"))
    return n


def n02():
    n = Night("N02_funds", "S-T02", [(202, 5000)], rules_t1(), title="Insufficient funds, remittance credit, exact balance")
    n.start()
    n.add(n.ev(2, "TRANSFER", ts("22:10"), **transfer(202, 6000)), money("DECLINE", ["INSUFFICIENT_FUNDS"], [], 5000), note="amount above available balance")
    n.add(n.ev(3, "REMITTANCE_IN", ts("22:11"), **remit(202, 3000)), money("APPROVE", ["NONE"], [], 8000), note="remittance credited")
    n.add(n.ev(4, "TRANSFER", ts("22:12"), **transfer(202, 6000)), money("APPROVE", ["NONE"], [], 2000, facts={}), note="now affordable")
    n.add(n.ev(5, "BILL_PAY", ts("22:13"), **bill(202, 2000)), money("APPROVE", ["NONE"], [], 0, facts={}), note="amount equal to balance is allowed")
    n.add(n.ev(6, "CARD_TXN", ts("22:14"), **card(202, 1)), money("DECLINE", ["INSUFFICIENT_FUNDS"], [], 0), note="zero balance")
    end(n, 7, ts("22:20"))
    return n


def n03():
    n = Night("N03_hold_capacity", "S-T03", [(203, 200000)], rules_t1(), cap=2, title="Hold capacity per Dhaka hour, verdict does not give capacity back")
    n.start()
    n.add(n.ev(2, "TRANSFER", ts("22:10"), **transfer(203, 20000)), money("HOLD", ["SOCIAL_ENGINEERING_SCAM"], ["R-HOLD"], 180000, facts={}), note="hold 1 of 2 in hour 22")
    n.add(n.ev(3, "TRANSFER", ts("22:20"), **transfer(203, 20000)), money("HOLD", ["SOCIAL_ENGINEERING_SCAM"], ["R-HOLD"], 160000, facts={}), note="hold 2 of 2")
    n.add(n.ev(4, "TRANSFER", ts("22:30"), **transfer(203, 20000)), money("APPROVE", ["HOLD_CAPACITY_EXCEEDED"], ["R-HOLD"], 140000, facts={}), note="capacity used: becomes APPROVE, matched_rules kept")
    n.add(n.ev(5, "ANALYST_VERDICT", ts("22:40"), **verdict(2, "LEGIT")), ACK, note="LEGIT captures hold 2; no balance change")
    n.add(n.ev(6, "TRANSFER", ts("22:50"), **transfer(203, 20000)), money("APPROVE", ["HOLD_CAPACITY_EXCEEDED"], ["R-HOLD"], 120000, facts={}), note="resolving a hold does not return capacity")
    n.add(n.ev(7, "TRANSFER", ts("23:05"), **transfer(203, 20000)), money("HOLD", ["SOCIAL_ENGINEERING_SCAM"], ["R-HOLD"], 100000, facts={}), note="new hour 23: capacity again")
    end(n, 8, ts("23:10"))
    return n


def n04():
    n = Night("N04_verdict_release", "S-T04", [(204, 100000)], rules_t1(), title="FRAUD verdict releases a hold; repeated or wrong verdicts do nothing")
    n.start()
    n.add(n.ev(2, "TRANSFER", ts("22:10"), **transfer(204, 30000, payee="X-900")), money("HOLD", ["SOCIAL_ENGINEERING_SCAM"], ["R-HOLD"], 70000, facts={}), note="hold reserves 30000")
    n.add(n.ev(3, "ANALYST_VERDICT", ts("22:11"), **verdict(2, "FRAUD")), ACK, note="FRAUD releases the reserved amount")
    n.add(n.ev(4, "BILL_PAY", ts("22:12"), **bill(204, 1000)), money("APPROVE", ["NONE"], [], 99000, facts={}), note="balance shows the release")
    n.add(n.ev(5, "ANALYST_VERDICT", ts("22:13"), **verdict(2, "LEGIT")), ACK, note="already resolved: no effect")
    n.add(n.ev(6, "BILL_PAY", ts("22:14"), **bill(204, 1000)), money("APPROVE", ["NONE"], [], 98000, facts={}), note="no capture happened")
    n.add(n.ev(7, "ANALYST_VERDICT", ts("22:15"), **verdict(6, "FRAUD")), ACK, note="verdict on an approved event: no effect")
    n.add(n.ev(8, "BILL_PAY", ts("22:16"), **bill(204, 1000)), money("APPROVE", ["NONE"], [], 97000, facts={}), note="still no change")
    end(n, 9, ts("22:20"))
    return n


def n05():
    n = Night("N05_internal_transfer", "S-T05", [(205, 50000), (206, 1000)], rules_t1(), title="INTERNAL transfers credit the receiver; held ones only after LEGIT")
    n.start()
    n.add(n.ev(2, "TRANSFER", ts("22:10"), **transfer(205, 10000, payee="A-206", rail="INTERNAL")), money("APPROVE", ["NONE"], [], 40000, facts={}), note="approved INTERNAL credits A-206 at once")
    n.add(n.ev(3, "BILL_PAY", ts("22:11"), **bill(206, 11000)), money("APPROVE", ["NONE"], [], 0, facts={}), note="A-206 had 1000 + 10000")
    n.add(n.ev(4, "TRANSFER", ts("22:12"), **transfer(205, 25000, payee="A-206", rail="INTERNAL")), money("HOLD", ["SOCIAL_ENGINEERING_SCAM"], ["R-HOLD"], 15000, facts={}), note="held INTERNAL does not credit yet")
    n.add(n.ev(5, "BILL_PAY", ts("22:13"), **bill(206, 500)), money("DECLINE", ["INSUFFICIENT_FUNDS"], [], 0), note="receiver not credited while held")
    n.add(n.ev(6, "ANALYST_VERDICT", ts("22:14"), **verdict(4, "LEGIT")), ACK, note="LEGIT captures and credits A-206")
    n.add(n.ev(7, "BILL_PAY", ts("22:15"), **bill(206, 500)), money("APPROVE", ["NONE"], [], 24500, facts={}), note="receiver now has 25000")
    n.add(n.ev(8, "BILL_PAY", ts("22:16"), **bill(205, 15000)), money("APPROVE", ["NONE"], [], 0, facts={}), note="sender's reservation became a debit")
    end(n, 9, ts("22:20"))
    return n


def n06():
    n = Night("N06_confirmed_fraud_payee", "S-T06", [(207, 100000)], rules_t2(), title="FRAUD verdict on a TRANSFER marks its payee for later transfers")
    n.start()
    cf = "counterparty.confirmed_fraud"
    n.add(n.ev(2, "TRANSFER", ts("22:10"), **transfer(207, 5000, payee="X-666")), money("APPROVE", ["NONE"], [], 95000, facts={cf: False}), note="payee not yet confirmed")
    n.add(n.ev(3, "ANALYST_VERDICT", ts("22:11"), **verdict(2, "FRAUD")), ACK, note="FRAUD on an approved transfer: no money effect, payee confirmed")
    n.add(n.ev(4, "TRANSFER", ts("22:12"), **transfer(207, 5000, payee="X-666")), money("DECLINE", ["MULE_ACTIVITY"], ["R-CF"], 95000, facts={cf: True}), note="confirmed payee declined, no freeze")
    n.add(n.ev(5, "TRANSFER", ts("22:13"), **transfer(207, 5000, payee="X-777")), money("APPROVE", ["NONE"], [], 90000, facts={cf: False}), note="other payee fine; account not frozen")
    n.add(n.ev(6, "BILL_PAY", ts("22:14"), **bill(207, 100)), money("APPROVE", ["NONE"], [], 89900, facts={cf: None}), note="fact is null on non-transfers")
    end(n, 7, ts("22:20"))
    return n


def n07():
    n = Night("N07_duplicates", "S-T07", [(208, 50000)], rules_t1(), title="Duplicates repeat the first answer; changed payload is 409")
    s1 = n.start()
    e2 = n.add(n.ev(2, "TRANSFER", ts("22:10"), **transfer(208, 10000)), money("APPROVE", ["NONE"], [], 40000, facts={}), note="first delivery")
    n.add(copy.deepcopy(e2), money("APPROVE", ["NONE"], [], 40000, facts={}), note="duplicate: same answer, no second debit")
    n.add(n.ev(3, "RULES_UPDATE", ts("22:11"), rules=rules_t3()), ACK, note="new ruleset: hold everything")
    n.add(copy.deepcopy(e2), money("APPROVE", ["NONE"], [], 40000, facts={}), note="duplicate after rule change: still the first answer")
    n.add(n.ev(4, "BILL_PAY", ts("22:12"), **bill(208, 1000)), money("HOLD", ["CARD_TESTING"], ["R-ALL"], 39000, facts={}), note="new ruleset applies to new events")
    bad = copy.deepcopy(e2)
    bad["amount"] = 9999
    n.add(bad, err("PAYLOAD_MISMATCH"), status=409, note="same seq, different payload")
    n.add(copy.deepcopy(s1), ACK, note="duplicate SESSION_START")
    end(n, 5, ts("22:20"))
    return n


def n08():
    n = Night("N08_out_of_order", "S-T08", [(209, 100000)], rules_t1(), title="Wave arrives 4,3,2: must be processed 2,3,4")
    n.start()
    e2 = n.ev(2, "TRANSFER", ts("22:10"), **transfer(209, 30000))
    e3 = n.ev(3, "BILL_PAY", ts("22:11"), **bill(209, 80000))
    e4 = n.ev(4, "SALARY_CREDIT", ts("22:12"), **salary(209, 20000))
    n.add(e4, money("APPROVE", ["NONE"], [], 90000), wave="ooo", block=0, note="arrives first, processed last")
    n.add(e3, money("DECLINE", ["INSUFFICIENT_FUNDS"], [], 70000), wave="ooo", block=0, note="must see the hold from seq 2, not the salary")
    n.add(e2, money("HOLD", ["SOCIAL_ENGINEERING_SCAM"], ["R-HOLD"], 70000, facts={}), wave="ooo", block=0, note="arrives last, processed first")
    end(n, 5, ts("22:20"))
    return n


def n09():
    n = Night("N09_gap_timeout_stale", "S-T09", [(210, 10000)], rules_t1(), title="Lost event: give up after gap timeout; late copy is STALE_SEQ")
    n.start()
    n.add(n.ev(2, "BILL_PAY", ts("22:10"), **bill(210, 1000)), money("APPROVE", ["NONE"], [], 9000, facts={}))
    e3 = n.ev(3, "BILL_PAY", ts("22:11"), **bill(210, 1000))
    n.add(n.ev(4, "BILL_PAY", ts("22:12"), **bill(210, 1000)), money("APPROVE", ["NONE"], [], 8000, facts={}), note="seq 3 never comes: answer after ~1500 ms, without it")
    n.deliveries.append({"sleep_ms": 4200, "note": "late copy comes at least 4 s after the slot was given up"})
    n.add(e3, err("STALE_SEQ"), status=409, wave="late", note="night moved past seq 3")
    end(n, 5, ts("22:20"))
    return n


def n10():
    n = Night("N10_validation", "S-T10", [(211, 10000)], rules_t1(), title="One problem per invalid event; invalid events take no seq turn")

    def tr(**over):
        e = n.ev(2, "TRANSFER", ts("22:10"), **transfer(211, 1000))
        e.update(over)
        return e

    pre = tr()
    pre["session_id"] = "S-T10-NOSTART"
    n.add(pre, err("UNKNOWN_SESSION"), status=400, note="no SESSION_START for this session")
    n.start()
    e = tr(); del e["amount"]
    n.add(e, err("MISSING_FIELD"), status=400, note="amount absent")
    n.add(tr(amount=None), err("MISSING_FIELD"), status=400, note="amount null")
    n.add(tr(amount=-5), err("INVALID_FIELD"), status=400, note="negative amount")
    n.add(tr(amount=0), err("INVALID_FIELD"), status=400, note="zero amount")
    n.add(tr(amount="1000"), err("INVALID_FIELD"), status=400, note="amount is a string")
    n.add(tr(amount=10.5), err("INVALID_FIELD"), status=400, note="amount not an integer")
    n.add(tr(rail="SWIFT"), err("INVALID_FIELD"), status=400, note="unknown rail")
    n.add(tr(ts="2026-12-10 22:10"), err("INVALID_FIELD"), status=400, note="malformed timestamp")
    n.add(tr(type="WIRE"), err("UNKNOWN_TYPE"), status=400, note="unknown event type")
    n.add(tr(account_id="A-999"), err("UNKNOWN_ACCOUNT"), status=400, note="account not in config")
    bad_cp = tr(rail="INTERNAL")
    bad_cp["counterparty"] = dict(bad_cp["counterparty"], account_id="A-998")
    n.add(bad_cp, err("UNKNOWN_ACCOUNT"), status=400, note="INTERNAL payee not in config")
    e = tr(); del e["customer"]
    n.add(e, err("MISSING_FIELD"), status=400, note="customer block absent")
    c = n.ev(2, "CARD_TXN", ts("22:10"), **card(211, 1000)); del c["merchant"]
    n.add(c, err("MISSING_FIELD"), status=400, note="card payment without merchant")
    n.deliveries.append({"raw": "{not json", "wave": "seq", "status": 400, "body": err("MALFORMED_JSON"), "note": "body is not JSON"})
    n.deliveries.append({"raw": "[1, 2, 3]", "wave": "seq", "status": 400, "body": err("MALFORMED_JSON"), "note": "JSON but not an object"})
    n.add(tr(extra_field={"x": 1}), money("APPROVE", ["NONE"], [], 9000, facts={}), note="valid seq 2 at last; unknown fields ignored")
    n.add(n.ev(3, "TRANSFER", ts("22:11"), **transfer(211, 1000, memo=None), **{"memo": None}), money("APPROVE", ["NONE"], [], 8000, facts={}), note="memo null is allowed")
    end(n, 4, ts("22:20"))
    return n


def n11():
    n = Night("N11_isolation", "S-T11A", [(212, 10000)], rules_t1(), title="Two nights at once with the same account ids stay separate")
    cfg_b = copy.deepcopy(n.cfg)
    cfg_b["accounts"][0]["balance"] = 50000
    n.start()
    n.start(sid="S-T11B", cfg=cfg_b)
    n.add(n.ev(2, "TRANSFER", ts("22:10"), **transfer(212, 4000)), money("APPROVE", ["NONE"], [], 6000, facts={}))
    n.add(n.ev(2, "TRANSFER", ts("22:10"), sid="S-T11B", **transfer(212, 4000)), money("APPROVE", ["NONE"], [], 46000, facts={}), note="same seq and account, other night")
    n.add(n.ev(3, "TRANSFER", ts("22:11"), **transfer(212, 4000)), money("APPROVE", ["NONE"], [], 2000, facts={}))
    n.add(n.ev(3, "TRANSFER", ts("22:11"), sid="S-T11B", **transfer(212, 4000)), money("APPROVE", ["NONE"], [], 42000, facts={}))
    end(n, 4, ts("22:20"))
    end(n, 4, ts("22:20"), sid="S-T11B")
    return n


def n12():
    n = Night("N12_rush_hour", "S-T12", [(213, 100000)], rules_t1(), title="30 payments from one account at once: exactly 20 fit")
    n.start()
    burst = []
    for k in range(2, 32):
        e = n.ev(k, "BILL_PAY", ts("22:10", sec=k), **bill(213, 5000))
        if k <= 21:
            body = money("APPROVE", ["NONE"], [], 100000 - 5000 * (k - 1), facts={})
        else:
            body = money("DECLINE", ["INSUFFICIENT_FUNDS"], [], 0)
        burst.append((e, body))
    order = burst[1::2] + burst[0::2]          # scrambled: evens of the list first
    for e, body in order:
        n.add(e, body, wave="burst", block=0)
    end(n, 32, ts("22:20"))
    return n


def n13():
    n = Night("N13_verdict_edges", "S-T13", [(214, 50000)], rules_t1(), title="Verdicts on non-money, future and declined events; decline without freeze")
    n.start()
    n.add(n.ev(2, "LOGIN", ts("22:10"), customer=cust(214), device_id="D-214", geo="Rajshahi", success=True), ACK)
    n.add(n.ev(3, "ANALYST_VERDICT", ts("22:11"), **verdict(2, "FRAUD")), ACK, note="not a money event")
    n.add(n.ev(4, "ANALYST_VERDICT", ts("22:12"), **verdict(9, "FRAUD")), ACK, note="seq still in the future")
    n.add(n.ev(5, "CARD_TXN", ts("22:13"), **card(214, 777)), money("DECLINE", ["MULE_ACTIVITY"], ["R-DEC2"], 50000, facts={}), note="DECLINE rule without freeze: actions empty")
    n.add(n.ev(6, "ANALYST_VERDICT", ts("22:14"), **verdict(5, "LEGIT")), ACK, note="verdict on a declined event: no effect")
    n.add(n.ev(7, "BILL_PAY", ts("22:15"), **bill(214, 1000)), money("APPROVE", ["NONE"], [], 49000, facts={}), note="account is not frozen")
    n.add(n.ev(8, "DEVICE_CHANGE", ts("22:16"), customer=cust(214), old_device_id="D-214", new_device_id="D-999"), ACK)
    n.add(n.ev(9, "SIM_SWAP", ts("22:17"), customer=cust(214)), ACK)
    end(n, 10, ts("22:20"))
    return n


ALL = [n01, n02, n03, n04, n05, n06, n07, n08, n09, n10, n11, n12, n13]


def main():
    OUT.mkdir(exist_ok=True)
    total = 0
    for f in ALL:
        n = f()
        n.write()
        checks = sum(1 for d in n.deliveries if "body" in d)
        total += checks
        print(f"{n.name}: {checks} deliveries")
    (OUT / "rule_cache.json").write_text(json.dumps(RULE_CACHE, indent=1, ensure_ascii=False), encoding="utf-8")
    print("total deliveries:", total)


if __name__ == "__main__":
    main()
