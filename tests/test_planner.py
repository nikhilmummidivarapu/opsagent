"""Planner: local rules, model output checks and safe fallback."""

from __future__ import annotations

import json

from app import config, planner

REFUND_TICKET = {
    "subject": "Broken table leg",
    "body": "My dining table from order ORD-1001 arrived with a broken leg. I want a refund.",
}


def test_heuristic_plan_reads_intent_and_order():
    result = planner.plan_heuristic(REFUND_TICKET)
    assert result["intent"] == "refund_request"
    assert result["order_ref"] == "1001"
    assert result["cost_paise"] == 0
    assert result["model"] == "heuristic"


def test_phone_number_is_not_an_order_number():
    result = planner.plan_heuristic(
        {"subject": "Damaged", "body": "Order ORD-1005 is damaged. Call 9876543210."}
    )
    assert result["order_ref"] == "1005"


def test_unknown_model_still_costs_money():
    # A zero price for an unknown model would defeat the per-run cost cap.
    cost = planner._price("some-new-model", 1_000_000, 1_000_000)
    expected = int(round((config.FALLBACK_MODEL_PRICE[0] + config.FALLBACK_MODEL_PRICE[1]) * config.USD_TO_INR * 100))
    assert cost == expected > 0


def test_bad_model_output_is_clamped(monkeypatch):
    payload = {
        "choices": [{"message": {"content": json.dumps({
            "intent": "steal_money",
            "order_ref": 1001,
            "confidence": 9,
            "reason": "x" * 500,
        })}}],
        "usage": {"prompt_tokens": 100_000, "completion_tokens": 50_000},
    }

    class FakeResponse:
        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def read(self):
            return json.dumps(payload).encode("utf-8")

    monkeypatch.setattr(planner.urllib.request, "urlopen", lambda *a, **k: FakeResponse())
    monkeypatch.setattr(config, "OPENAI_API_KEY", "test-key")

    result = planner._call_openai(REFUND_TICKET, config.MODEL_CHEAP)
    assert result["intent"] == "other"
    assert result["confidence"] == 1.0
    assert result["order_ref"] == "1001"
    assert len(result["reason"]) <= 240
    assert result["cost_paise"] > 0


def test_dead_provider_falls_back_to_local_rules(monkeypatch):
    monkeypatch.setattr(config, "OPENAI_API_KEY", "test-key")
    monkeypatch.setattr(config, "LLM_MODE", "openai")
    monkeypatch.setattr(config, "OPENAI_BASE_URL", "http://127.0.0.1:9/v1")
    result = planner.plan(REFUND_TICKET)
    assert result["degraded"] is True
    assert result["model"] == "heuristic"
    assert result["intent"] == "refund_request"
