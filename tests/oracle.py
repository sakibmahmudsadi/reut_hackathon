"""Independent reference model of the bank pipeline (Problem Statement §10).

Checks the hand-written expected answers in tests/nights: processes each night's
valid events in seq order (no HTTP, no timing) and compares the money responses.
Validation / ordering / staleness cases are skipped here; the replay runner covers them.

  python -m tests.oracle
"""
import asyncio
import json
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
os.environ["RULE_CACHE_PATH"] = str(ROOT / "tests" / "nights" / "rule_cache.json")

from app.rules import EvalContext, compile_ruleset, evaluate  # noqa: E402
from app.rules.features import parse_ts  # noqa: E402
from app.rules.keywords import IN_TYPES, OUT_TYPES  # noqa: E402
from tests.replay import diff  # noqa: E402


class Bank:
    def __init__(self, cfg):
        self.avail = {a["account_id"]: a["balance"] for a in cfg["accounts"]}
        self.cap = cfg["hold_capacity_per_hour"]
        self.holds_used = {}
        self.open_holds = {}         # seq -> event
        self.frozen = set()
        self.fraud_payees = set()
        self.history = []
        self.responses = {}
        self.rs = asyncio.run(compile_ruleset(cfg["rules"]))

    def handle(self, ev):
        seq, typ = ev["seq"], ev["type"]
        if seq in self.responses:
            return self.responses[seq]
        resp = self._process(ev)
        self.responses[seq] = resp
        self.history.append(ev)
        return resp

    def _process(self, ev):
        typ = ev["type"]
        ack = {"decision": "ACK", "reason_codes": ["NONE"], "matched_rules": [], "actions": []}
        if typ == "RULES_UPDATE":
            self.rs = asyncio.run(compile_ruleset(ev["rules"]))
            return ack
        if typ == "ANALYST_VERDICT":
            ref = ev["ref_seq"]
            target = next((h for h in self.history if h["seq"] == ref), None)
            if ref in self.open_holds:
                held = self.open_holds.pop(ref)
                if ev["verdict"] == "FRAUD":
                    self.avail[held["account_id"]] += held["amount"]
                elif held.get("rail") == "INTERNAL":
                    self.avail[held["counterparty"]["account_id"]] += held["amount"]
            if target and target["type"] == "TRANSFER" and ev["verdict"] == "FRAUD":
                self.fraud_payees.add(target["counterparty"]["account_id"])
            return ack
        if typ not in OUT_TYPES and typ not in IN_TYPES:
            return ack
        acct, amt = ev["account_id"], ev["amount"]
        if typ in IN_TYPES:
            self.avail[acct] += amt
            return self._money("APPROVE", ["NONE"], [], [], acct)
        if acct in self.frozen:
            return self._money("DECLINE", ["ACCOUNT_FROZEN"], [], [], acct)
        if self.avail[acct] < amt:
            return self._money("DECLINE", ["INSUFFICIENT_FUNDS"], [], [], acct)
        res = evaluate(self.rs, ev, EvalContext(history=list(self.history), available_balance=self.avail[acct],
                                                confirmed_fraud_payees=set(self.fraud_payees)))
        decision, reasons = res.decision, res.reason_codes
        hour = parse_ts(ev["ts"]).strftime("%Y-%m-%d %H")
        if decision == "HOLD":
            if self.holds_used.get(hour, 0) >= self.cap:
                decision, reasons = "APPROVE", ["HOLD_CAPACITY_EXCEEDED"]
            else:
                self.holds_used[hour] = self.holds_used.get(hour, 0) + 1
        actions = []
        if decision == "DECLINE" and res.freeze:
            actions = [{"type": "FREEZE", "account_id": acct}]
            self.frozen.add(acct)
        if decision == "APPROVE":
            self.avail[acct] -= amt
            if ev.get("rail") == "INTERNAL":
                self.avail[ev["counterparty"]["account_id"]] += amt
        elif decision == "HOLD":
            self.avail[acct] -= amt
            self.open_holds[ev["seq"]] = ev
        out = self._money(decision, reasons, res.matched_rules, actions, acct)
        out["facts"] = res.facts
        return out

    def _money(self, decision, reasons, matched, actions, acct):
        return {"decision": decision, "reason_codes": reasons, "matched_rules": matched,
                "actions": actions, "balance_after": self.avail[acct]}


def check(path: Path):
    doc = json.loads(path.read_text(encoding="utf-8"))
    banks, bad, n = {}, 0, 0
    valid = [d for d in doc["deliveries"] if "event" in d and d["status"] == 200]
    # one copy per (session, seq): the first delivery; duplicates must equal it
    first = {}
    for d in valid:
        e = d["event"]
        first.setdefault((e["session_id"], e["seq"]), d)
    for key in sorted(first, key=lambda k: (k[0], k[1])):
        d = first[key]
        e = d["event"]
        if e["type"] == "SESSION_START":
            banks[e["session_id"]] = Bank(e["config"])
            resp = {"decision": "ACK", "reason_codes": ["NONE"], "matched_rules": [], "actions": []}
        else:
            resp = banks[e["session_id"]].handle(e)
        for dd in valid:
            if (dd["event"]["session_id"], dd["event"]["seq"]) == key:
                n += 1
                errs = diff(dd["status"], dd["body"], 200, resp)
                if errs:
                    bad += 1
                    print(f"  MISMATCH {path.stem} seq {key[1]} ({dd.get('note', '')}): {errs}")
    print(f"{'ok  ' if not bad else 'BAD '} {path.stem}: {n - bad}/{n}")
    return bad


if __name__ == "__main__":
    total_bad = sum(check(p) for p in sorted((ROOT / "tests" / "nights").glob("N*.json")))
    print("all expected answers agree" if not total_bad else f"{total_bad} disagreements")
