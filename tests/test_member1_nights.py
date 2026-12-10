"""Replay each member-one scenario through the API with its reference translations."""

import json
import unittest
from pathlib import Path
from unittest.mock import patch

import httpx

from app.main import create_app
from app.rules import compiler
from app.rules.keywords import is_known_fact
from tests.replay import run_night

ROOT = Path(__file__).parent / "nights" / "member1"
REFERENCES = json.loads((ROOT / "rule_cache.json").read_text(encoding="utf-8"))


class MemberOneNights(unittest.IsolatedAsyncioTestCase):
    async def replay(self, path):
        doc = json.loads(path.read_text(encoding="utf-8"))
        for delivery in doc["deliveries"]:
            event = delivery["event"]
            ruleset = event.get("rules", event.get("config", {}).get("rules", {}))
            for rule in ruleset.get("rules", []):
                self.assertIn(rule["text"], REFERENCES, "missing offline reference translation")

        expected = {d["event"]["seq"]: d["body"] for d in doc["deliveries"]}

        async def check_response_fields(response):
            await response.aread()
            body = response.json()
            seq = json.loads(response.request.content)["seq"]
            if "balance_after" in expected[seq]:
                self.assertIsInstance(body.get("explanation"), str)
                self.assertTrue(body["explanation"].strip())
            # The replay runner checks expected values. Also catch accidental
            # exposure of event fields or facts from disabled rules.
            facts = body.get("facts", {})
            for extra in facts.keys() - expected[seq].get("facts", {}).keys():
                self.assertFalse(is_known_fact(extra), f"seq {seq}: unexpected fact {extra}")
                self.assertIsNone(facts[extra])

        with patch.dict(compiler._CACHE, REFERENCES, clear=True):
            transport = httpx.ASGITransport(app=create_app())
            async with httpx.AsyncClient(
                transport=transport, base_url="http://night",
                event_hooks={"response": [check_response_fields]},
            ) as client:
                passed, total = await run_night(client, "http://night", path, verbose=False)
        self.assertEqual(total, len(doc["deliveries"]))
        self.assertEqual(passed, total, doc["title"])


def scenario_test(path):
    async def test(self):
        await self.replay(path)

    return test


# Separate test names let Claude rerun one night using unittest or pytest -k.
for night in sorted(ROOT.glob("[0-9][0-9]-*.json")):
    name = "test_" + night.stem.replace("-", "_")
    setattr(MemberOneNights, name, scenario_test(night))
