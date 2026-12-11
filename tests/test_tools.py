"""Guard rails in the tool layer. These are the checks the audit added."""

from __future__ import annotations

import pytest

from app import db, tools

INVOICE = "INV-1005"  # TK-1005, damaged, Rs 1,240, inside the window.


def add_run(run_id: str, ticket_id: str = "TK-1005") -> None:
    db.execute(
        "INSERT INTO run (id, ticket_id, goal, status, mode, created_at) VALUES (?,?,?,?,?,?)",
        (run_id, ticket_id, "test run", "running", "heuristic", tools.now_iso()),
    )


def add_approval(approval_id: str, run_id: str, status: str = "approved") -> None:
    db.execute(
        "INSERT INTO approval (id, run_id, status, requested_by, decided_by, note, created_at, decided_at)"
        " VALUES (?,?,?,?,?,?,?,?)",
        (approval_id, run_id, status, "agent", "you", "", tools.now_iso(), tools.now_iso()),
    )


def refund(run_id: str, approval_id: str, invoice_id: str = INVOICE) -> dict:
    return tools.create_refund(
        {
            "invoice_id": invoice_id,
            "amount_paise": 100_000,
            "reason": "damaged: eligible",
            "approval_id": approval_id,
            "_run_id": run_id,
        }
    )


def test_refund_needs_a_run_context(isolated_db):
    add_run("RUN-T1")
    add_approval("APR-T1", "RUN-T1")
    with pytest.raises(tools.ToolError, match="run context is required"):
        tools.create_refund(
            {
                "invoice_id": INVOICE,
                "amount_paise": 100_000,
                "reason": "damaged: eligible",
                "approval_id": "APR-T1",
            }
        )


def test_refund_refuses_an_approval_from_another_run(isolated_db):
    add_run("RUN-T1")
    add_run("RUN-T2")
    add_approval("APR-T1", "RUN-T1")
    with pytest.raises(tools.ToolError, match="different run"):
        refund("RUN-T2", "APR-T1")


def test_refund_refuses_an_unapproved_approval(isolated_db):
    add_run("RUN-T1")
    add_approval("APR-T1", "RUN-T1", status="pending")
    with pytest.raises(tools.ToolError, match="not in the 'approved' state"):
        refund("RUN-T1", "APR-T1")


def test_approval_can_be_spent_only_once(isolated_db):
    add_run("RUN-T1")
    add_approval("APR-T1", "RUN-T1")
    first = refund("RUN-T1", "APR-T1", invoice_id="INV-1005")
    assert first["status"] == "created"
    # The invoice now has a live refund, so a retry is refused.
    with pytest.raises(tools.ToolError, match="already has a refund"):
        refund("RUN-T1", "APR-T1", invoice_id="INV-1005")


def test_database_blocks_two_live_refunds_on_one_invoice(isolated_db):
    import sqlite3

    row = db.q1("SELECT * FROM invoice WHERE id = ?", (INVOICE,))
    db.execute(
        "INSERT INTO refund (id, invoice_id, amount_paise, reason, status, created_at)"
        " VALUES (?,?,?,?,?,?)",
        ("RFD-T1", INVOICE, row["amount_paise"], "test", "created", tools.now_iso()),
    )
    with pytest.raises(sqlite3.IntegrityError):
        db.execute(
            "INSERT INTO refund (id, invoice_id, amount_paise, reason, status, created_at)"
            " VALUES (?,?,?,?,?,?)",
            ("RFD-T2", INVOICE, row["amount_paise"], "test", "created", tools.now_iso()),
        )


def test_unknown_order_ref_is_not_swapped_for_another(isolated_db):
    result = tools.get_invoice({"ticket_id": "TK-1005", "order_ref": "ORD-9999"})
    assert result["found"] is False
    assert result["invoice"] is None


def test_unknown_ticket_status_is_refused(isolated_db):
    with pytest.raises(tools.ToolError, match="Unknown status"):
        tools.update_ticket_status({"ticket_id": "TK-1005", "status": "paid"})


def test_missing_customer_is_a_tool_error(isolated_db):
    conn = db.connect()
    try:
        conn.execute("PRAGMA foreign_keys = OFF")
        conn.execute("UPDATE ticket SET customer_id = 'CUS-MISSING' WHERE id = 'TK-1005'")
        conn.commit()
    finally:
        conn.close()
    with pytest.raises(tools.ToolError, match="Customer record"):
        tools.get_ticket({"ticket_id": "TK-1005"})
