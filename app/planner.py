"""Planner: turn a ticket into an intent and an order reference.

Two modes:
- heuristic: local rules, no network, no cost. Runs the evals offline.
- openai: a small model classifies, and a second stronger model is used when
  confidence is below the floor (model routing). Every call records tokens
  and cost.
"""

from __future__ import annotations

import json
import re
import urllib.error
import urllib.request

from . import config

REFUND_HINTS = (
    "refund",
    "money back",
    "money-back",
    "reimburse",
    "chargeback",
    "paisa wapas",
    "paise wapas",
    "paisa return",
    "return my money",
    "compensate",
    "money returned",
)

RETURN_HINTS = ("return", "replace", "replacement", "send it back", "exchange")

QUESTION_HINTS = (
    "when will",
    "where is",
    "how long",
    "how do i",
    "can you check",
    "tracking",
    "status of my",
    "what is the status",
)

NEGATIONS = (
    "no refund",
    "not asking for a refund",
    "do not want a refund",
    "don't want a refund",
    "do not want any refund",
    "refund not needed",
    "no need for a refund",
    "not looking for a refund",
    "not a refund request",
    "no refund needed",
)

INTENTS = {"refund_request", "replacement_request", "question", "other"}

REF_PATTERNS = (
    re.compile(r"\b(?:ord|order|inv|invoice|bill)\s*(?:number|no\.?|id)?\s*[-:#]?\s*(\d{3,6})\b", re.I),
    re.compile(r"#\s*(\d{3,6})\b"),
    re.compile(r"\bORD-(\d{3,6})\b", re.I),
)


def _match_any(text: str, words: tuple[str, ...]) -> str | None:
    for word in words:
        if word in text:
            return word
    return None


def extract_order_ref(text: str) -> str | None:
    for pattern in REF_PATTERNS:
        match = pattern.search(text)
        if match:
            return match.group(1)
    return None


def plan_heuristic(ticket: dict) -> dict:
    text = f"{ticket.get('subject', '')} {ticket.get('body', '')}".lower()
    order_ref = extract_order_ref(text)

    refund_hit = _match_any(text, REFUND_HINTS)
    return_hit = _match_any(text, RETURN_HINTS)
    question_hit = _match_any(text, QUESTION_HINTS)

    negation = _match_any(text, NEGATIONS)

    if negation and return_hit:
        intent, confidence, why = "replacement_request", 0.8, f"replacement wording: '{return_hit}'"
    elif negation:
        intent, confidence, why = "other", 0.72, f"refund was denied in the text: '{negation}'"
    elif refund_hit:
        intent, confidence, why = "refund_request", 0.84, f"refund wording: '{refund_hit}'"
    elif return_hit:
        intent, confidence, why = "replacement_request", 0.7, f"replacement wording: '{return_hit}'"
    elif question_hit:
        intent, confidence, why = "question", 0.78, f"question wording: '{question_hit}'"
    elif not text.strip():
        intent, confidence, why = "other", 0.3, "empty message"
    else:
        intent, confidence, why = "other", 0.5, "no refund or question wording"

    if order_ref:
        confidence = min(0.95, confidence + 0.06)

    return {
        "intent": intent,
        "order_ref": order_ref,
        "confidence": round(confidence, 2),
        "reason": why,
        "model": "heuristic",
        "tokens": 0,
        "cost_paise": 0,
    }


def _price(model: str, tokens_in: int, tokens_out: int) -> int:
    # An unknown model name must not cost 0, or the per-run cost cap is defeated.
    price_in, price_out = config.MODEL_PRICES.get(model, config.FALLBACK_MODEL_PRICE)
    usd = (tokens_in / 1_000_000) * price_in + (tokens_out / 1_000_000) * price_out
    return int(round(usd * config.USD_TO_INR * 100))


def _call_openai(ticket: dict, model: str) -> dict:
    system = (
        "You classify one customer support ticket. Reply with JSON only, no prose.\n"
        'Schema: {"intent": "refund_request" | "replacement_request" | "question" | "other", '
        '"order_ref": string | null, "confidence": number between 0 and 1, "reason": string}\n'
        "Use refund_request only when the customer asks for money back or a refund, or reports "
        "a broken or missing delivery. Use replacement_request when the customer asks for a "
        "replacement or a new item instead of money. Use question for a status or tracking "
        "question, and other for anything else."
    )
    user = f"Subject: {ticket.get('subject','')}\nBody: {ticket.get('body','')}"
    body = json.dumps(
        {
            "model": model,
            "temperature": 0,
            "response_format": {"type": "json_object"},
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
        }
    ).encode("utf-8")
    request = urllib.request.Request(
        f"{config.OPENAI_BASE_URL}/chat/completions",
        data=body,
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {config.OPENAI_API_KEY}",
        },
        method="POST",
    )
    with urllib.request.urlopen(request, timeout=30) as response:
        payload = json.loads(response.read().decode("utf-8"))
    content = payload["choices"][0]["message"]["content"]
    parsed = json.loads(content)
    if not isinstance(parsed, dict):
        raise ValueError("model did not return a JSON object")
    usage = payload.get("usage", {})
    tokens_in = int(usage.get("prompt_tokens", 0))
    tokens_out = int(usage.get("completion_tokens", 0))

    intent = str(parsed.get("intent", "")).strip().lower()
    if intent not in INTENTS:
        intent = "other"
    try:
        confidence = float(parsed.get("confidence", 0.5))
    except (TypeError, ValueError):
        confidence = 0.5
    confidence = max(0.0, min(1.0, confidence))
    order_ref = parsed.get("order_ref")
    if order_ref is not None and not isinstance(order_ref, str):
        order_ref = str(order_ref)

    return {
        "intent": intent,
        "order_ref": order_ref,
        "confidence": confidence,
        "reason": str(parsed.get("reason", ""))[:240],
        "model": model,
        "tokens": tokens_in + tokens_out,
        "cost_paise": _price(model, tokens_in, tokens_out),
    }


def resolve_mode() -> str:
    mode = (config.LLM_MODE or "auto").lower()
    if mode == "auto":
        return "openai" if config.OPENAI_API_KEY else "heuristic"
    return mode


def plan(ticket: dict) -> dict:
    mode = resolve_mode()
    if mode != "openai":
        return plan_heuristic(ticket)

    try:
        first = _call_openai(ticket, config.MODEL_CHEAP)
        if first["confidence"] >= config.CONFIDENCE_FLOOR:
            return first
        second = _call_openai(ticket, config.MODEL_STRONG)
        second["tokens"] += first["tokens"]
        second["cost_paise"] += first["cost_paise"]
        second["reason"] = f"routed to strong model (cheap confidence {first['confidence']}): {second['reason']}"
        second["routed_from"] = config.MODEL_CHEAP
        return second
    except (urllib.error.URLError, urllib.error.HTTPError, KeyError, ValueError, TypeError, OSError) as exc:
        fallback = plan_heuristic(ticket)
        fallback["reason"] = f"openai call failed ({exc}); used local rules"
        fallback["degraded"] = True
        return fallback
