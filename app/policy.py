"""Refund policy as a pure function.

The policy is data (see config.REFUND_POLICY) applied by code. It never runs
inside a prompt, so a model cannot talk its way around it.
"""

from __future__ import annotations

from datetime import date, datetime

from . import config


def _days_between(start: date, end: date) -> int:
    return (end - start).days


def _as_date(value: str) -> date:
    """Accept a date or a full ISO timestamp from the database."""
    return datetime.fromisoformat(value).date()


def evaluate(
    invoice: dict,
    customer_flags: list[str],
    has_open_refund: bool,
    today: date,
) -> dict:
    """Return the policy verdict for one invoice.

    The result is deterministic: same inputs, same output, no model involved.
    """
    policy = config.REFUND_POLICY
    amount = int(invoice["amount_paise"])
    category = invoice["category"]
    checks: list[dict] = []

    def add(rule: str, ok: bool, detail: str) -> None:
        checks.append({"rule": rule, "ok": ok, "detail": detail})

    add("amount_positive", amount > 0, f"Refund amount is {amount} paise.")

    blocked = [flag for flag in customer_flags if flag in policy["blocked_customer_flags"]]
    add(
        "customer_not_blocked",
        not blocked,
        "Customer has a fraud review flag." if blocked else "Customer has no block flag.",
    )

    add(
        "already_refunded",
        not has_open_refund,
        "A refund already exists for this invoice." if has_open_refund else "No earlier refund.",
    )

    category_ok = category in policy["refundable_categories"]
    add(
        "category_refundable",
        category_ok,
        f"Category '{category}' is {'refundable' if category_ok else 'not refundable'}.",
    )

    delivered = invoice.get("delivered_at")
    window_ok = True
    window_detail = ""
    if delivered:
        days = _days_between(_as_date(delivered), today)
        window_ok = 0 <= days <= policy["max_days_after_delivery"]
        window_detail = f"Delivered {days} day(s) ago; window is {policy['max_days_after_delivery']} days."
    else:
        promised = _as_date(invoice["promised_at"])
        late = _days_between(promised, today)
        window_ok = late >= policy["not_delivered_grace_days"]
        window_detail = (
            f"No delivery record. Promised date was {late} day(s) ago; "
            f"grace is {policy['not_delivered_grace_days']} days."
        )
    add("refund_window", window_ok, window_detail)

    eligible = all(check["ok"] for check in checks)
    if not blocked and not category_ok:
        reason_code, reason = "category_not_refundable", "This charge category cannot be refunded."
    elif blocked:
        reason_code, reason = "customer_blocked", "Customer is under fraud review."
    elif has_open_refund:
        reason_code, reason = "already_refunded", "A refund already exists for this invoice."
    elif not window_ok:
        reason_code, reason = "outside_refund_window", (
            "The refund window has closed." if delivered else "The delivery is still within the grace period."
        )
    else:
        reason_code, reason = "eligible", "Invoice meets every refund rule."

    approval_required = eligible and amount > policy["auto_refund_max_paise"]
    if approval_required:
        reason += (
            f" Amount {format_inr(amount)} is above the automatic limit of "
            f"{format_inr(policy['auto_refund_max_paise'])}."
        )

    return {
        "eligible": eligible,
        "reason_code": reason_code,
        "reason": reason,
        "refundable_paise": amount if eligible else 0,
        "approval_required": approval_required,
        "auto_limit_paise": policy["auto_refund_max_paise"],
        "checks": checks,
    }


def format_inr(paise: int) -> str:
    rupees = paise / 100
    text = f"{rupees:,.2f}"
    return f"Rs {text}"
