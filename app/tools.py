"""The tool layer.

Six typed tools wrap the legacy admin app. The agent can do only what these
tools allow. Every call is written to audit_log. Each tool checks its own
inputs, because a model's output is not trusted input.

The same registry is served over MCP by mcp_server.py.
"""

from __future__ import annotations

import json
import uuid
from datetime import date, datetime, timezone

from . import db, policy

TICKET_STATUSES = {"open", "pending_customer", "escalated", "resolved", "refunded"}


class ToolError(Exception):
    """A tool refused the call. The agent must handle this, not retry blindly."""


def now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def _audit(tool: str, args: dict, output: dict | None, ok: bool, error: str | None, run_id: str | None) -> None:
    db.execute(
        "INSERT INTO audit_log (at, run_id, actor, tool, input_json, output_json, ok, error)"
        " VALUES (?,?,?,?,?,?,?,?)",
        (
            now_iso(),
            run_id,
            "agent" if run_id else "mcp",
            tool,
            json.dumps(args, ensure_ascii=False),
            json.dumps(output, ensure_ascii=False) if output is not None else None,
            1 if ok else 0,
            error,
        ),
    )


def _require_str(args: dict, key: str) -> str:
    value = args.get(key)
    if not isinstance(value, str) or not value.strip():
        raise ToolError(f"'{key}' is required and must be a non-empty string.")
    return value.strip()


def _require_int(args: dict, key: str) -> int:
    value = args.get(key)
    if isinstance(value, str) and value.isdigit():
        value = int(value)
    if not isinstance(value, int) or isinstance(value, bool):
        raise ToolError(f"'{key}' is required and must be an integer.")
    return value


# --------------------------------------------------------------------------
# Tools
# --------------------------------------------------------------------------


def get_ticket(args: dict) -> dict:
    ticket_id = _require_str(args, "ticket_id")
    ticket = db.q1("SELECT * FROM ticket WHERE id = ?", (ticket_id,))
    if not ticket:
        raise ToolError(f"Ticket {ticket_id} does not exist.")
    customer = db.q1("SELECT * FROM customer WHERE id = ?", (ticket["customer_id"],))
    if not customer:
        raise ToolError(f"Customer record for ticket {ticket_id} is missing.")
    links = db.q(
        "SELECT i.id, i.order_ref, i.category, i.amount_paise, i.delivered_at"
        " FROM invoice i JOIN ticket_invoice ti ON ti.invoice_id = i.id"
        " WHERE ti.ticket_id = ?",
        (ticket_id,),
    )
    return {
        "ticket": {
            "id": ticket["id"],
            "subject": ticket["subject"],
            "body": ticket["body"],
            "status": ticket["status"],
            "priority": ticket["priority"],
            "created_at": ticket["created_at"],
        },
        "customer": {
            "id": customer["id"],
            "name": customer["name"],
            "email": customer["email"],
            "flags": json.loads(customer["flags"] or "[]"),
        },
        "linked_invoices": links,
    }


def get_invoice(args: dict) -> dict:
    ticket_id = _require_str(args, "ticket_id")
    order_ref = args.get("order_ref")
    order_ref = order_ref.strip() if isinstance(order_ref, str) else None

    ticket = db.q1("SELECT * FROM ticket WHERE id = ?", (ticket_id,))
    if not ticket:
        raise ToolError(f"Ticket {ticket_id} does not exist.")

    invoice = None
    matched_by = None

    if order_ref:
        digits = "".join(ch for ch in order_ref if ch.isdigit())
        invoice = db.q1(
            "SELECT * FROM invoice WHERE order_ref = ? OR order_ref = ?",
            (order_ref.upper(), f"ORD-{digits}"),
        )
        if invoice and invoice["customer_id"] != ticket["customer_id"]:
            raise ToolError(
                f"Order {invoice['order_ref']} belongs to another customer. "
                "Do not share it on this ticket."
            )
        if not invoice:
            # A reference was given but it does not exist. Do not silently use a
            # different order: that could refund the wrong invoice.
            return {
                "found": False,
                "matched_by": None,
                "invoice": None,
                "candidates": db.q(
                    "SELECT id, order_ref, category, amount_paise, ordered_at FROM invoice"
                    " WHERE customer_id = ? ORDER BY ordered_at DESC LIMIT 5",
                    (ticket["customer_id"],),
                ),
                "message": f"No order {order_ref} exists on this account. Confirm the number.",
            }
        matched_by = "order_ref"

    if not invoice:
        invoice = db.q1(
            "SELECT i.* FROM invoice i JOIN ticket_invoice ti ON ti.invoice_id = i.id"
            " WHERE ti.ticket_id = ? ORDER BY i.ordered_at DESC LIMIT 1",
            (ticket_id,),
        )
        if invoice:
            matched_by = "ticket_link"

    if not invoice:
        candidates = db.q(
            "SELECT id, order_ref, category, amount_paise, ordered_at FROM invoice"
            " WHERE customer_id = ? ORDER BY ordered_at DESC LIMIT 5",
            (ticket["customer_id"],),
        )
        if len(candidates) == 1:
            invoice = db.q1("SELECT * FROM invoice WHERE id = ?", (candidates[0]["id"],))
            matched_by = "single_customer_invoice"
        else:
            return {
                "found": False,
                "matched_by": None,
                "invoice": None,
                "candidates": candidates,
                "message": (
                    "No order reference on the ticket. The customer has "
                    f"{len(candidates)} recent invoices. Ask for the order number."
                ),
            }

    return {
        "found": True,
        "matched_by": matched_by,
        "invoice": {
            "id": invoice["id"],
            "order_ref": invoice["order_ref"],
            "category": invoice["category"],
            "amount_paise": invoice["amount_paise"],
            "currency": "INR",
            "ordered_at": invoice["ordered_at"],
            "promised_at": invoice["promised_at"],
            "delivered_at": invoice["delivered_at"],
            "status": invoice["status"],
        },
        "candidates": [],
        "message": f"Invoice {invoice['order_ref']} found.",
    }


def check_refund_policy(args: dict) -> dict:
    invoice_id = _require_str(args, "invoice_id")
    invoice = db.q1("SELECT * FROM invoice WHERE id = ?", (invoice_id,))
    if not invoice:
        raise ToolError(f"Invoice {invoice_id} does not exist.")
    customer = db.q1("SELECT * FROM customer WHERE id = ?", (invoice["customer_id"],))
    flags = json.loads(customer["flags"] or "[]") if customer else []
    open_refund = db.scalar(
        "SELECT COUNT(*) FROM refund WHERE invoice_id = ? AND status IN ('created','approved')",
        (invoice_id,),
        0,
    )
    verdict = policy.evaluate(
        invoice,
        flags,
        has_open_refund=bool(open_refund),
        today=date.today(),
    )
    verdict["invoice_id"] = invoice_id
    verdict["order_ref"] = invoice["order_ref"]
    verdict["category"] = invoice["category"]
    verdict["amount_paise"] = invoice["amount_paise"]
    return verdict


def create_refund(args: dict) -> dict:
    invoice_id = _require_str(args, "invoice_id")
    amount = _require_int(args, "amount_paise")
    reason = _require_str(args, "reason")
    approval_id = args.get("approval_id")
    if not isinstance(approval_id, str) or not approval_id.strip():
        raise ToolError("approval_id is required: money actions need a recorded human approval.")

    # Money actions belong to one run. Without a run the approval cannot be
    # tied to a decision, so the call is refused rather than trusted.
    run_id = args.get("_run_id")
    if not isinstance(run_id, str) or not run_id.strip():
        raise ToolError("create_refund must be called by an agent run: run context is required.")

    invoice = db.q1("SELECT * FROM invoice WHERE id = ?", (invoice_id,))
    if not invoice:
        raise ToolError(f"Invoice {invoice_id} does not exist.")
    if amount <= 0:
        raise ToolError("Refund amount must be positive.")
    if amount > invoice["amount_paise"]:
        raise ToolError("Refund amount is larger than the invoice amount.")

    existing = db.scalar(
        "SELECT COUNT(*) FROM refund WHERE invoice_id = ? AND status IN ('created','approved')",
        (invoice_id,),
        0,
    )
    if existing:
        raise ToolError("This invoice already has a refund. Duplicate refund blocked.")

    approval = db.q1("SELECT * FROM approval WHERE id = ?", (approval_id,))
    if not approval:
        raise ToolError("Approval record not found.")
    if approval["status"] != "approved":
        raise ToolError("Approval is not in the 'approved' state.")
    if approval["run_id"] != run_id:
        raise ToolError("Approval belongs to a different run.")

    # Claim the approval in one conditional write, so two concurrent calls
    # cannot both spend the same approval record.
    claimed = db.execute(
        "UPDATE approval SET status = 'used', decided_at = ? WHERE id = ? AND status = 'approved'",
        (now_iso(), approval_id),
    )
    if not claimed:
        raise ToolError("Approval was already used by another call.")

    refund_id = "RFD-" + uuid.uuid4().hex[:10].upper()
    db.execute(
        "INSERT INTO refund (id, invoice_id, run_id, amount_paise, reason, status, approved_by, created_at)"
        " VALUES (?,?,?,?,?,?,?,?)",
        (
            refund_id,
            invoice_id,
            run_id,
            amount,
            reason,
            "created",
            approval["decided_by"],
            now_iso(),
        ),
    )
    db.execute("UPDATE invoice SET status = 'refunded' WHERE id = ?", (invoice_id,))
    return {
        "refund_id": refund_id,
        "invoice_id": invoice_id,
        "amount_paise": amount,
        "reason": reason,
        "status": "created",
        "approved_by": approval["decided_by"],
        "message": f"Refund {refund_id} created for {policy.format_inr(amount)}.",
    }


def update_ticket_status(args: dict) -> dict:
    ticket_id = _require_str(args, "ticket_id")
    status = _require_str(args, "status").lower()
    if status not in TICKET_STATUSES:
        raise ToolError(f"Unknown status '{status}'. Allowed: {sorted(TICKET_STATUSES)}")
    changed = db.execute("UPDATE ticket SET status = ? WHERE id = ?", (status, ticket_id))
    if not changed:
        raise ToolError(f"Ticket {ticket_id} does not exist.")
    return {"ticket_id": ticket_id, "status": status, "message": f"Ticket set to {status}."}


def send_reply(args: dict) -> dict:
    ticket_id = _require_str(args, "ticket_id")
    message = _require_str(args, "message")
    if len(message) > 4000:
        raise ToolError("Reply is too long (limit 4000 characters).")
    if not db.q1("SELECT id FROM ticket WHERE id = ?", (ticket_id,)):
        raise ToolError(f"Ticket {ticket_id} does not exist.")
    message_id = "MSG-" + uuid.uuid4().hex[:10].upper()
    db.execute(
        "INSERT INTO outbound_message (id, ticket_id, run_id, body, created_at) VALUES (?,?,?,?,?)",
        (message_id, ticket_id, args.get("_run_id"), message, now_iso()),
    )
    return {"message_id": message_id, "ticket_id": ticket_id, "sent": True}


TOOL_FUNCTIONS = {
    "get_ticket": get_ticket,
    "get_invoice": get_invoice,
    "check_refund_policy": check_refund_policy,
    "create_refund": create_refund,
    "update_ticket_status": update_ticket_status,
    "send_reply": send_reply,
}


TOOL_SPECS = [
    {
        "name": "get_ticket",
        "description": "Read one support ticket, its customer and its linked invoices.",
        "inputSchema": {
            "type": "object",
            "properties": {"ticket_id": {"type": "string"}},
            "required": ["ticket_id"],
            "additionalProperties": False,
        },
    },
    {
        "name": "get_invoice",
        "description": "Find the invoice for a ticket, by order reference or by the ticket link.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "ticket_id": {"type": "string"},
                "order_ref": {"type": "string", "description": "Order number from the message, e.g. 1042 or ORD-1042."},
            },
            "required": ["ticket_id"],
            "additionalProperties": False,
        },
    },
    {
        "name": "check_refund_policy",
        "description": "Apply the refund policy to an invoice. Returns eligible, reason and approval need.",
        "inputSchema": {
            "type": "object",
            "properties": {"invoice_id": {"type": "string"}},
            "required": ["invoice_id"],
            "additionalProperties": False,
        },
    },
    {
        "name": "create_refund",
        "description": "Create a refund. Needs an approved approval_id from the same agent run; money never moves without one.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "invoice_id": {"type": "string"},
                "amount_paise": {"type": "integer"},
                "reason": {"type": "string"},
                "approval_id": {"type": "string"},
            },
            "required": ["invoice_id", "amount_paise", "reason", "approval_id"],
            "additionalProperties": False,
        },
    },
    {
        "name": "update_ticket_status",
        "description": "Set a ticket status: open, pending_customer, escalated, resolved, refunded.",
        "inputSchema": {
            "type": "object",
            "properties": {"ticket_id": {"type": "string"}, "status": {"type": "string"}},
            "required": ["ticket_id", "status"],
            "additionalProperties": False,
        },
    },
    {
        "name": "send_reply",
        "description": "Send a customer reply on a ticket.",
        "inputSchema": {
            "type": "object",
            "properties": {"ticket_id": {"type": "string"}, "message": {"type": "string"}},
            "required": ["ticket_id", "message"],
            "additionalProperties": False,
        },
    },
]


def call_tool(name: str, args: dict, run_id: str | None = None) -> dict:
    """Run one tool and write an audit row, whatever happens."""
    fn = TOOL_FUNCTIONS.get(name)
    if fn is None:
        raise ToolError(f"Unknown tool '{name}'.")
    payload = dict(args or {})
    if run_id:
        payload["_run_id"] = run_id
    try:
        result = fn(payload)
    except ToolError as exc:
        _audit(name, args or {}, None, False, str(exc), run_id)
        raise
    except Exception as exc:  # pragma: no cover - defensive
        _audit(name, args or {}, None, False, f"{type(exc).__name__}: {exc}", run_id)
        raise ToolError(f"{name} failed: {exc}") from exc
    _audit(name, args or {}, result, True, None, run_id)
    return result
