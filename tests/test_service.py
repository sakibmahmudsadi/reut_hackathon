"""HTTP contract and concurrency tests. No external model or host required."""

import asyncio
import json
import unittest
from copy import deepcopy
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch

import httpx

from app.main import create_app
from app.rules import CompiledRule, CompileError, compile_ruleset, empty_ruleset

FIXTURE = json.loads((Path(__file__).resolve().parents[1] / "problem_set/Night_Watch_Night_0.json").read_text())
START = FIXTURE["deliveries"][0]["event"]
TRANSFER = FIXTURE["deliveries"][5]["event"]
CUSTOMER = TRANSFER["customer"]
ACK = {"decision": "ACK", "reason_codes": ["NONE"], "matched_rules": [], "actions": []}


def ruleset(decision="APPROVE", version="v1"):
    return {"version": version, "default": {"decision": decision, "reason": "NONE"}, "rules": []}


def start(session="night", decision="APPROVE", balance=1000, capacity=1, gap_ms=1500):
    event = deepcopy(START)
    event["session_id"] = session
    config = event["config"]
    config.update(rules=ruleset(decision), gap_timeout_ms=gap_ms, hold_capacity_per_hour=capacity)
    config["accounts"] = [
        {"customer_id": CUSTOMER["id"], "account_id": "A-113", "balance": balance},
        {"customer_id": "C-2", "account_id": "A-2", "balance": 0},
    ]
    return event


def event(seq, kind, session="night", hour=0, **fields):
    when = datetime.fromisoformat(START["ts"]) + timedelta(hours=hour, seconds=seq)
    ts = when.isoformat()
    return {"type": kind, "session_id": session, "seq": seq, "ts": ts, "received_at": ts, **fields}


def payment(seq, amount=100, *, session="night", internal=False, account="A-113", hour=0):
    fields = {key: deepcopy(TRANSFER[key]) for key in ("counterparty", "device_id", "geo", "rail")}
    customer = dict(CUSTOMER)
    if account == "A-2":
        customer["id"] = "C-2"
    if internal:
        fields["rail"] = "INTERNAL"
        fields["counterparty"]["account_id"] = "A-2"
    return event(seq, "TRANSFER", session, hour, amount=amount, account_id=account, customer=customer, **fields)


class ServiceTests(unittest.IsolatedAsyncioTestCase):
    def client(self, compiler=compile_ruleset):
        api = create_app(compiler)
        client = httpx.AsyncClient(transport=httpx.ASGITransport(app=api), base_url="http://night")
        self.addAsyncCleanup(client.aclose)
        return client

    async def post(self, client, delivery):
        reply = await client.post("/decide", json=delivery)
        self.assertEqual(reply.status_code, 200, reply.text)
        return reply.json()

    async def error(self, client, delivery, status, code):
        reply = await client.post("/decide", json=delivery)
        self.assertEqual(reply.status_code, status)
        self.assertEqual(reply.json(), {"error": code})

    async def test_official_night_0_in_delivery_order(self):
        client = self.client()
        health = await client.get("/health")
        self.assertEqual((health.status_code, health.json()), (200, {"status": "ok"}))
        samples = FIXTURE["deliveries"]

        async def check(sample):
            reply = await client.post("/decide", json=sample["event"])
            expected = dict(sample["body"])
            actual = reply.json()
            self.assertEqual(reply.status_code, sample["status"])
            if "explanation" in expected:
                expected.pop("explanation")
                self.assertTrue(actual.pop("explanation").strip())
            self.assertEqual(actual, expected)

        for sample in samples[:2]:
            await check(sample)
        fourth = asyncio.create_task(check(samples[3]))
        await asyncio.sleep(0.01)
        self.assertFalse(fourth.done())
        await check(samples[2])
        await fourth
        for sample in samples[4:]:
            await check(sample)
        await check(samples[5])  # Replays the original debit even after SESSION_END.

    async def test_invalid_requests_leave_the_slot_available(self):
        client = self.client()
        for raw in (b'{', b'[]', b'null', b'{"x":NaN}'):
            reply = await client.post("/decide", content=raw)
            self.assertEqual((reply.status_code, reply.json()), (400, {"error": "MALFORMED_JSON"}))
        bad_start = start()
        del bad_start["config"]["accounts"][0]["balance"]
        await self.error(client, bad_start, 400, "MISSING_FIELD")
        await self.error(client, payment(2), 400, "UNKNOWN_SESSION")
        self.assertEqual(await self.post(client, start()), ACK)
        for updates, code in (
            ({"amount": None}, "MISSING_FIELD"), ({"amount": False}, "INVALID_FIELD"),
            ({"amount": "100"}, "INVALID_FIELD"), ({"amount": 0}, "INVALID_FIELD"),
            ({"rail": "FAKE"}, "INVALID_FIELD"), ({"type": "FAKE"}, "UNKNOWN_TYPE"),
            ({"received_at": "2026-02-30T12:00:00+06:00"}, "INVALID_FIELD"),
            ({"account_id": "A-9999"}, "UNKNOWN_ACCOUNT"),
            ({"rail": "INTERNAL"}, "UNKNOWN_ACCOUNT"),
        ):
            with self.subTest(updates=updates):
                await self.error(client, payment(2) | updates, 400, code)
        transfer = payment(2)
        del transfer["counterparty"]["first_seen"]
        await self.error(client, transfer, 400, "MISSING_FIELD")
        transfer["counterparty"]["first_seen"] = None
        transfer.update(memo=None, ignored_field=42)
        self.assertEqual((await self.post(client, transfer))["balance_after"], 900)

    async def test_pending_and_completed_duplicates_share_original_result(self):
        client = self.client()
        await self.post(client, start())
        third = payment(3, 200)
        first = asyncio.create_task(self.post(client, third))
        await asyncio.sleep(0.01)
        copy = asyncio.create_task(self.post(client, third))
        await self.error(client, third | {"amount": 201}, 409, "PAYLOAD_MISMATCH")
        self.assertFalse(first.done())
        await self.post(client, payment(2))
        body = await first
        self.assertEqual(await copy, body)
        self.assertEqual(body["balance_after"], 700)
        self.assertEqual(await self.post(client, third | {"received_at": TRANSFER["received_at"]}), body)
        await self.error(client, third | {"amount": 201}, 409, "PAYLOAD_MISMATCH")
        self.assertEqual((await self.post(client, payment(4)))["balance_after"], 600)

    async def test_gap_expires_then_late_event_is_stale(self):
        client = self.client()
        await self.post(client, start(gap_ms=40))
        before = asyncio.get_running_loop().time()
        self.assertEqual((await self.post(client, payment(4)))["balance_after"], 900)
        self.assertGreaterEqual(asyncio.get_running_loop().time() - before, 0.035)
        await self.error(client, payment(2), 409, "STALE_SEQ")
        self.assertEqual((await self.post(client, payment(5)))["balance_after"], 800)

    async def test_rush_hour_and_isolation(self):
        client = self.client()
        await asyncio.gather(self.post(client, start("one")), self.post(client, start("two", balance=50)))
        results = await asyncio.gather(*(self.post(client, payment(seq, session="one")) for seq in range(31, 1, -1)))
        for i, body in enumerate(reversed(results), start=1):
            self.assertEqual(body["balance_after"], max(1000 - i * 100, 0))
            self.assertEqual(body["decision"], "APPROVE" if i <= 10 else "DECLINE")
            if i > 10:
                self.assertEqual(body["reason_codes"], ["INSUFFICIENT_FUNDS"])
        isolated = await self.post(client, payment(2, 50, session="two"))
        self.assertEqual((isolated["decision"], isolated["balance_after"]), ("APPROVE", 0))

    async def test_holds_internal_credits_hourly_capacity_and_verdicts(self):
        client = self.client()
        await self.post(client, start(decision="HOLD"))
        held = await self.post(client, payment(2, 300, internal=True))
        self.assertEqual((held["decision"], held["balance_after"]), ("HOLD", 700))
        before_capture = await self.post(client, payment(3, 1, account="A-2"))
        self.assertEqual(before_capture["reason_codes"], ["INSUFFICIENT_FUNDS"])
        for seq in (4, 5):
            self.assertEqual(await self.post(client, event(seq, "ANALYST_VERDICT", ref_seq=2, verdict="LEGIT")), ACK)
        overflow = await self.post(client, payment(6, 200, internal=True))
        self.assertEqual((overflow["decision"], overflow["reason_codes"], overflow["balance_after"]),
                         ("APPROVE", ["HOLD_CAPACITY_EXCEEDED"], 500))
        # The payee has exactly one capture and one immediate credit.
        self.assertEqual((await self.post(client, payment(7, 500, account="A-2")))["balance_after"], 0)
        second_hold = await self.post(client, payment(8, 200, internal=True, hour=1))
        self.assertEqual((second_hold["decision"], second_hold["balance_after"]), ("HOLD", 300))
        for seq in (9, 10):
            await self.post(client, event(seq, "ANALYST_VERDICT", hour=1, ref_seq=8, verdict="FRAUD"))
        released = await self.post(client, payment(11, 500, hour=1))
        self.assertEqual((released["decision"], released["balance_after"]), ("APPROVE", 0))
        self.assertEqual((await self.post(client, payment(12, 1, account="A-2", hour=1)))["balance_after"], 0)

    async def test_other_event_types_and_capacity_override_preserves_facts(self):
        async def compiler(raw):
            compiled = empty_ruleset(raw)
            compiled.rules.append(CompiledRule(
                "hold", 1, True, {"fact": "account.balance", "op": "gte", "value": 0},
                "HOLD", "CARD_TESTING", False, True,
            ))
            return compiled

        client = self.client(compiler)
        await self.post(client, start(capacity=0))
        for seq, (kind, fields) in enumerate((
            ("DEVICE_CHANGE", {"old_device_id": "before", "new_device_id": "after"}),
            ("PASSWORD_RESET", {"method": "CALL_CENTER"}),
            ("BENEFICIARY_ADD", {"beneficiary": {"account_id": "X-1", "name": "Payee", "bank": "Bank"}}),
        ), start=2):
            self.assertEqual(await self.post(client, event(seq, kind, customer=CUSTOMER, **fields)), ACK)
        for seq, (kind, fields) in enumerate((
            ("CARD_TXN", {"card_id": "card-1", "entry_mode": "ONLINE",
                          "merchant": {"id": "shop", "category": "GROCERY", "country": "BD"}}),
            ("MFS_CASHOUT", {"agent_id": "agent-1", "geo": "Dhaka"}),
            ("BILL_PAY", {"biller_category": "ELECTRICITY"}),
        ), start=5):
            payment_event = event(seq, kind, account_id="A-113", customer=CUSTOMER, amount=10, **fields)
            body = await self.post(client, payment_event)
            self.assertEqual(body["reason_codes"], ["HOLD_CAPACITY_EXCEEDED"])
            self.assertEqual(body["decision"], "APPROVE")
            self.assertEqual(body["matched_rules"], ["hold"])
            self.assertEqual(body["facts"], {"account.balance": 1000 - (seq - 5) * 10})
            self.assertEqual(body["balance_after"], 1000 - (seq - 4) * 10)

    async def test_fraud_verdict_on_approved_transfer_and_freeze(self):
        async def compiler(raw):
            compiled = empty_ruleset(raw)
            compiled.rules.append(CompiledRule(
                "known-fraud", 1, True, {"fact": "counterparty.confirmed_fraud", "op": "eq", "value": True},
                "DECLINE", "MULE_ACTIVITY", True, True,
            ))
            return compiled

        client = self.client(compiler)
        await self.post(client, start())
        original = await self.post(client, payment(2))
        self.assertEqual(original["facts"], {"counterparty.confirmed_fraud": False})
        await self.post(client, event(3, "ANALYST_VERDICT", ref_seq=2, verdict="FRAUD"))
        decline = await self.post(client, payment(4))
        self.assertEqual(decline["facts"], {"counterparty.confirmed_fraud": True})
        self.assertEqual(decline["actions"], [{"type": "FREEZE", "account_id": "A-113"}])
        frozen = await self.post(client, payment(5, 9999))
        self.assertEqual((frozen["reason_codes"], frozen["balance_after"]), (["ACCOUNT_FROZEN"], 900))
        self.assertEqual(frozen["matched_rules"], [])
        for seq, kind, fields in ((6, "SALARY_CREDIT", {"source": "payroll"}),
                                  (7, "REMITTANCE_IN", {"source_country": "BD"})):
            credit = event(seq, kind, account_id="A-113", customer=CUSTOMER, amount=5, **fields)
            body = await self.post(client, credit)
            self.assertEqual((body["decision"], body["balance_after"]), ("APPROVE", 900 + (seq - 5) * 5))
        self.assertEqual(await self.post(client, payment(2)), original)

    async def test_compile_failure_acks_and_preserves_fallback(self):
        calls = []

        async def compiler(raw):
            calls.append(raw["version"])
            if raw["version"] != "working":
                raise CompileError("test failure")
            return empty_ruleset(raw)

        client = self.client(compiler)
        initial = start(decision="HOLD")
        self.assertEqual(await self.post(client, initial), ACK)
        self.assertEqual(await self.post(client, initial), ACK)
        self.assertEqual((await self.post(client, payment(2)))["decision"], "HOLD")
        await self.post(client, event(3, "RULES_UPDATE", rules=ruleset("DECLINE", "working")))
        failed = event(4, "RULES_UPDATE", rules=ruleset("APPROVE", "bad-update"))
        self.assertEqual(await self.post(client, failed), ACK)
        self.assertEqual(await self.post(client, failed), ACK)
        self.assertEqual((await self.post(client, payment(5)))["decision"], "DECLINE")
        self.assertEqual(calls, ["v1", "working", "bad-update"])

    async def test_compile_timeout_acks_and_payment_awaits_background_result(self):
        release = asyncio.Event()
        calls = []

        async def compiler(raw):
            calls.append(raw["version"])
            if raw["version"] == "slow":
                await release.wait()
            return empty_ruleset(raw)

        client = self.client(compiler)
        with patch("app.active_rules.COMPILE_ACK_SECONDS", 0.015):
            await self.post(client, start())
            update = event(2, "RULES_UPDATE", rules=ruleset("DECLINE", "slow"))
            self.assertEqual(await self.post(client, update), ACK)
            self.assertEqual(await self.post(client, update), ACK)
            blocked = asyncio.create_task(self.post(client, payment(3)))
            try:
                await self.post(client, start("independent"))
                self.assertEqual((await self.post(client, payment(2, session="independent")))["decision"], "APPROVE")
                self.assertFalse(blocked.done())
            finally:
                release.set()
            self.assertEqual((await blocked)["decision"], "DECLINE")
            self.assertEqual(calls.count("slow"), 1)

    async def test_late_compile_cannot_overwrite_a_newer_success(self):
        release = asyncio.Event()

        async def compiler(raw):
            if raw["version"] == "slow":
                await release.wait()
            return empty_ruleset(raw)

        client = self.client(compiler)
        with patch("app.active_rules.COMPILE_ACK_SECONDS", 0.01):
            await self.post(client, start())
            await self.post(client, event(2, "RULES_UPDATE", rules=ruleset("DECLINE", "slow")))
            await self.post(client, event(3, "RULES_UPDATE", rules=ruleset("HOLD", "new")))
            release.set()
            await asyncio.sleep(0)
            self.assertEqual((await self.post(client, payment(4)))["decision"], "HOLD")

    async def test_payment_deadline_uses_previous_rules_then_late_compile_takes_effect(self):
        release = asyncio.Event()

        async def compiler(raw):
            if raw["version"] == "stalled":
                await release.wait()
            return empty_ruleset(raw)

        client = self.client(compiler)
        with patch("app.session.RESPONSE_BUDGET", 0.05), patch("app.active_rules.COMPILE_ACK_SECONDS", 0.01):
            await self.post(client, start())
            self.assertEqual(await self.post(client, event(2, "RULES_UPDATE", rules=ruleset("DECLINE", "stalled"))), ACK)
            try:
                original = await asyncio.wait_for(self.post(client, payment(3)), timeout=0.5)
                self.assertEqual((original["decision"], original["balance_after"]), ("APPROVE", 900))
            finally:
                release.set()
            self.assertEqual((await self.post(client, payment(4)))["decision"], "DECLINE")
            self.assertEqual(await self.post(client, payment(3)), original)
