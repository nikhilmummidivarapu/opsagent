"""The refund policy is pure data plus code, so it can be tested directly."""

from __future__ import annotations

from datetime import date

from app import policy

TODAY = date(2026, 12, 10)
LIMIT = 250_000


def invoice(amount=LIMIT, category="damaged", delivered="2026-12-03", promised="2026-12-01"):
    return {
        "amount_paise": amount,
        "category": category,
        "delivered_at": delivered,
        "promised_at": promised,
    }


def test_exactly_at_limit_needs_no_approval():
    verdict = policy.evaluate(invoice(amount=LIMIT), [], False, TODAY)
    assert verdict["eligible"] is True
    assert verdict["approval_required"] is False


def test_one_paisa_over_limit_needs_approval():
    verdict = policy.evaluate(invoice(amount=LIMIT + 1), [], False, TODAY)
    assert verdict["eligible"] is True
    assert verdict["approval_required"] is True


def test_window_last_day_is_inside():
    verdict = policy.evaluate(invoice(delivered="2026-12-03"), [], False, TODAY)
    assert verdict["eligible"] is True


def test_window_one_day_late_is_outside():
    verdict = policy.evaluate(invoice(delivered="2026-12-02"), [], False, TODAY)
    assert verdict["eligible"] is False
    assert verdict["reason_code"] == "outside_refund_window"


def test_blocked_customer_is_never_eligible():
    verdict = policy.evaluate(invoice(), ["fraud_review"], False, TODAY)
    assert verdict["eligible"] is False
    assert verdict["reason_code"] == "customer_blocked"


def test_open_refund_blocks_a_second_one():
    verdict = policy.evaluate(invoice(), [], True, TODAY)
    assert verdict["eligible"] is False
    assert verdict["reason_code"] == "already_refunded"


def test_not_delivered_needs_the_grace_period():
    inside = policy.evaluate(invoice(delivered=None, promised="2026-12-09"), [], False, TODAY)
    outside = policy.evaluate(invoice(delivered=None, promised="2026-12-07"), [], False, TODAY)
    assert inside["eligible"] is False
    assert outside["eligible"] is True
