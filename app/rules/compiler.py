"""English ruleset -> CompiledRuleset, using an OpenAI-compatible chat API.

Env vars:
  LLM_BASE_URL   e.g. https://api.deepseek.com/v1
  LLM_API_KEY
  LLM_MODEL      main model
  LLM_CHECK_MODEL   optional second model for the self-check (defaults to LLM_MODEL)
  LLM_TIMEOUT    seconds per call, default 6
  RULE_CACHE_PATH   optional JSON file to persist translations
"""
import asyncio
import json
import os
import re
from pathlib import Path

import httpx

from .keywords import DECISIONS, OPERATORS, REASONS
from .prompt import (EXAMPLE_OUT_1, EXAMPLE_OUT_2, EXAMPLE_TEXT_1, EXAMPLE_TEXT_2,
                     system_prompt)
from .types import CompileError, CompiledRule, CompiledRuleset


def _load_dotenv():
    p = Path(__file__).resolve().parents[2] / ".env"
    if p.exists():
        for line in p.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


_load_dotenv()

# Official translations from Rule Language section 1.7 (Night 0). Free cache hits.
_R1_TEXT = ("If the customer's SIM was swapped 60 minutes ago or less, and it's a transfer to a payee they have never "
            "paid before, and on top of both of those either the amount is 50000 Taka or more or the account has already "
            "sent 1 or more outgoing payments (transfers, MFS cash-outs, card payments or bill payments) in the 10 minutes "
            "before this one, then decline it as an account takeover, freeze the account, and don't check any further rules.")
_CACHE: dict = {
    _R1_TEXT: json.loads(EXAMPLE_OUT_1),
    EXAMPLE_TEXT_1: json.loads(EXAMPLE_OUT_1),
    EXAMPLE_TEXT_2: json.loads(EXAMPLE_OUT_2),
}
_CACHE_PATH = os.environ.get("RULE_CACHE_PATH")
if _CACHE_PATH and Path(_CACHE_PATH).exists():
    try:
        _CACHE.update(json.loads(Path(_CACHE_PATH).read_text(encoding="utf-8")))
    except Exception:
        pass
_INFLIGHT: dict = {}
_client: httpx.AsyncClient | None = None
_SYSTEM = system_prompt()


def _http() -> httpx.AsyncClient:
    global _client
    if _client is None:
        _client = httpx.AsyncClient(limits=httpx.Limits(max_connections=64))
    return _client


def _save_cache():
    if not _CACHE_PATH:
        return
    try:
        Path(_CACHE_PATH).write_text(json.dumps(_CACHE, ensure_ascii=False), encoding="utf-8")
    except Exception:
        pass


# ---------- validation ----------

def _valid_cond(c, depth=0) -> bool:
    if not isinstance(c, dict) or depth > 12:
        return False
    if "all" in c or "any" in c:
        k = "all" if "all" in c else "any"
        return len(c) == 1 and isinstance(c[k], list) and all(_valid_cond(x, depth + 1) for x in c[k])
    if "not" in c:
        return len(c) == 1 and _valid_cond(c["not"], depth + 1)
    if not isinstance(c.get("fact"), str) or c.get("op") not in OPERATORS:
        return False
    if c["op"] in ("in", "not_in", "contains_any") and not isinstance(c.get("value"), list):
        return False
    return True


def _validate(obj) -> dict:
    if not isinstance(obj, dict):
        raise ValueError("not an object")
    when = obj.get("when")
    if not _valid_cond(when):
        raise ValueError("bad condition")
    d, r = obj.get("decision"), obj.get("reason")
    if d not in DECISIONS or r not in REASONS:
        raise ValueError("bad outcome")
    if not isinstance(obj.get("stop"), bool):
        raise ValueError("bad stop")
    freeze = bool(obj.get("freeze")) and d == "DECLINE"
    return {"when": when, "decision": d, "reason": r, "freeze": freeze, "stop": obj["stop"]}


def _canon(obj) -> str:
    return json.dumps(obj, sort_keys=True, ensure_ascii=False)


def _parse(text: str) -> dict:
    text = text.strip()
    text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text)
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end < 0:
        raise ValueError("no JSON")
    return json.loads(text[start:end + 1])


# ---------- LLM calls ----------

async def _ask(text: str, model: str, extra: str = "") -> dict:
    base = os.environ.get("LLM_BASE_URL", "").rstrip("/")
    key = os.environ.get("LLM_API_KEY", "")
    if not base or not key or not model:
        raise CompileError("LLM not configured")
    user = f"Text: {text}\nJSON:" if not extra else f"{extra}\n\nText: {text}\nJSON:"
    body = {"model": model, "temperature": 0, "max_tokens": 1500,
            "messages": [{"role": "system", "content": _SYSTEM}, {"role": "user", "content": user}]}
    timeout = float(os.environ.get("LLM_TIMEOUT", "6"))
    resp = await _http().post(f"{base}/chat/completions", json=body,
                              headers={"Authorization": f"Bearer {key}"}, timeout=timeout)
    resp.raise_for_status()
    content = resp.json()["choices"][0]["message"]["content"]
    return _validate(_parse(content))


async def _ask_safe(text, model, extra=""):
    for _ in range(2):
        try:
            return await _ask(text, model, extra)
        except CompileError:
            raise
        except Exception:
            continue
    return None


async def _translate(text: str) -> dict:
    main = os.environ.get("LLM_MODEL", "")
    check = os.environ.get("LLM_CHECK_MODEL") or main
    a, b = await asyncio.gather(_ask_safe(text, main), _ask_safe(text, check))
    if a and b and _canon(a) == _canon(b):
        return a
    drafts = [x for x in (a, b) if x]
    if not drafts:
        raise CompileError("no valid translation")
    hint = ("Two earlier drafts disagreed. Re-read the text very carefully and output the single correct JSON.\n"
            + "\n".join(f"Draft {i + 1}: {_canon(d)}" for i, d in enumerate(drafts)))
    c = await _ask_safe(text, main, hint)
    if c is None:
        return drafts[0]
    return c


async def compile_text(text: str) -> dict:
    if text in _CACHE:
        return _CACHE[text]
    task = _INFLIGHT.get(text)
    if task is None:
        task = asyncio.ensure_future(_translate(text))
        _INFLIGHT[text] = task
    try:
        out = await task
    finally:
        _INFLIGHT.pop(text, None)
    _CACHE[text] = out
    _save_cache()
    return out


async def compile_ruleset(ruleset: dict) -> CompiledRuleset:
    """Raises CompileError if any enabled rule cannot be translated."""
    try:
        default = ruleset.get("default") or {}
        raw_rules = ruleset.get("rules") or []
        enabled = [r for r in raw_rules if r.get("enabled")]
        results = await asyncio.gather(*(compile_text(r["text"]) for r in enabled), return_exceptions=True)
    except CompileError:
        raise
    except Exception as e:
        raise CompileError(str(e))
    rules = []
    for r, res in zip(enabled, results):
        if isinstance(res, BaseException):
            raise CompileError(f"rule {r.get('id')}: {res}")
        rules.append(CompiledRule(id=r["id"], priority=r.get("priority", 0), enabled=True,
                                  when=res["when"], decision=res["decision"], reason=res["reason"],
                                  freeze=res["freeze"], stop=res["stop"], text=r.get("text", "")))
    rules.sort(key=lambda x: (x.priority, x.id))
    return CompiledRuleset(version=str(ruleset.get("version", "")),
                           default_decision=default.get("decision", "APPROVE"),
                           default_reason=default.get("reason", "NONE"),
                           rules=rules)


def empty_ruleset(ruleset: dict | None) -> CompiledRuleset:
    """Default-only ruleset, for after a failed SESSION_START compile."""
    default = (ruleset or {}).get("default") or {}
    return CompiledRuleset(version=str((ruleset or {}).get("version", "")),
                           default_decision=default.get("decision", "APPROVE"),
                           default_reason=default.get("reason", "NONE"), rules=[])
