"""Offline tests for app.rules (no LLM needed: Night 0 texts are cached)."""
import asyncio
import json
from pathlib import Path

from app.rules import EvalContext, compile_ruleset, evaluate
from app.rules.engine import eval_leaf

ROOT = Path(__file__).resolve().parents[1]
NIGHT0 = json.loads((ROOT / "problem_set" / "Night_Watch_Night_0.json").read_text(encoding="utf-8"))
EVENTS = {d["event"]["seq"]: d["event"] for d in NIGHT0["deliveries"]}


def test_night0_seq6():
    rs = asyncio.run(compile_ruleset(EVENTS[5]["rules"]))
    history = [EVENTS[s] for s in (1, 2, 3, 4, 5)]
    res = evaluate(rs, EVENTS[6], EvalContext(history=history, available_balance=80000))
    expected = NIGHT0["deliveries"][5]["body"]
    assert res.decision == expected["decision"]
    assert res.reason_codes == expected["reason_codes"]
    assert res.matched_rules == expected["matched_rules"]
    assert res.facts == expected["facts"], res.facts
    assert res.freeze is False


def test_night0_r1_compiles_from_cache():
    rs = asyncio.run(compile_ruleset(EVENTS[1]["config"]["rules"]))
    assert [r.id for r in rs.rules] == ["R-ATO-02"]
    assert rs.rules[0].freeze and rs.rules[0].stop


def test_operators_strict_types():
    assert eval_leaf("eq", True, 1) is False
    assert eval_leaf("neq", None, 5) is False            # missing -> false, even neq
    assert eval_leaf("not_in", None, ["BD"]) is False
    assert eval_leaf("not_in", "IN", ["BD"]) is True
    assert eval_leaf("in", 1, [True, "1"]) is False
    assert eval_leaf("in", "x", []) is False
    assert eval_leaf("not_in", "x", []) is True
    assert eval_leaf("contains_any", "Send CASH now", ["cash"]) is True
    assert eval_leaf("contains_any", "abc", [""]) is True
    assert eval_leaf("contains_any", "abc", []) is False
    assert eval_leaf("contains_any", 5, ["5"]) is False
    assert eval_leaf("gte", True, 1) is False
    assert eval_leaf("gt", 10**12, 10**11) is True
    assert eval_leaf("is_missing", None, None) is True
    assert eval_leaf("is_missing", "", None) is False
    assert eval_leaf("eq", "Cash", "cash") is False


def test_reasons_only_from_winning_decision():
    # Organizer clarification: strictest decision wins; reason_codes only from rules with that decision.
    from app.rules import CompiledRule, CompiledRuleset
    amt = {"fact": "event.amount", "op": "gte", "value": 1}
    rules = [
        CompiledRule("R-A", 1, True, amt, "HOLD", "MULE_ACTIVITY", False, False, ""),
        CompiledRule("R-B", 2, True, amt, "DECLINE", "ACCOUNT_TAKEOVER", True, False, ""),
        CompiledRule("R-C", 3, True, amt, "APPROVE", "NONE", False, False, ""),
        CompiledRule("R-D", 4, True, amt, "DECLINE", "CARD_TESTING", False, False, ""),
        CompiledRule("R-E", 5, True, amt, "DECLINE", "ACCOUNT_TAKEOVER", False, False, ""),
    ]
    rs = CompiledRuleset(1, "APPROVE", "NONE", rules)
    res = evaluate(rs, {"amount": 100}, EvalContext([], 1000, set()))
    assert res.decision == "DECLINE"
    assert res.reason_codes == ["ACCOUNT_TAKEOVER", "CARD_TESTING"]
    assert res.matched_rules == ["R-A", "R-B", "R-C", "R-D", "R-E"]
    assert res.freeze is True
    res = evaluate(CompiledRuleset(1, "APPROVE", "NONE", rules[:1] + rules[2:3]), {"amount": 100},
                   EvalContext([], 1000, set()))
    assert (res.decision, res.reason_codes) == ("HOLD", ["MULE_ACTIVITY"])


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
