"""The agent runtime: pause, approval, resume and the guard rails."""

from __future__ import annotations

import pytest

from app import config, db, graph


def test_high_value_run_pauses_then_resumes_on_approval(isolated_db):
    run_id = graph.start_run("TK-1001")  # Rs 8,400 damaged table: above the limit.
    detail = graph.get_run_detail(run_id)
    assert detail["status"] == "awaiting_approval"
    assert detail["approval"]["status"] == "pending"

    graph.decide_approval(run_id, "approved", "reviewer", "Checked the photo.")

    detail = graph.get_run_detail(run_id)
    assert detail["status"] == "done"
    assert detail["decision"] == "refund_created"
    assert len(detail["refunds"]) == 1
    assert detail["approval"]["status"] == "used"
    assert detail["approval"]["note"] == "Checked the photo."
    assert detail["approval"]["decided_by"] == "reviewer"


def test_second_approval_decision_is_refused(isolated_db):
    run_id = graph.start_run("TK-1001")
    graph.decide_approval(run_id, "approved", "reviewer", "ok")
    with pytest.raises(ValueError, match="no pending approval"):
        graph.decide_approval(run_id, "approved", "reviewer", "again")


def test_rejection_escalates_and_creates_no_refund(isolated_db):
    run_id = graph.start_run("TK-1001")
    graph.decide_approval(run_id, "rejected", "reviewer", "Photo does not match.")
    detail = graph.get_run_detail(run_id)
    assert detail["decision"] == "rejected_by_human"
    assert detail["refunds"] == []
    ticket = db.q1("SELECT status FROM ticket WHERE id = 'TK-1001'")
    assert ticket["status"] == "escalated"


def test_under_limit_refund_needs_no_pause(isolated_db):
    run_id = graph.start_run("TK-1005")  # Rs 1,240 damaged bowl.
    detail = graph.get_run_detail(run_id)
    assert detail["status"] == "done"
    assert detail["decision"] == "refund_created"
    assert detail["requires_approval"] == 0


def test_cost_cap_stops_a_run(isolated_db, monkeypatch):
    monkeypatch.setattr(config, "MAX_RUN_COST_PAISE", -1)
    run_id = graph.start_run("TK-1005")
    detail = graph.get_run_detail(run_id)
    assert detail["decision"] == "escalated"
    assert "cost limit" in detail["decision_note"]


def test_repeat_call_guard_stops_a_loop(isolated_db, monkeypatch):
    monkeypatch.setattr(config, "MAX_REPEAT_CALLS", 0)
    run_id = graph.start_run("TK-1005")
    detail = graph.get_run_detail(run_id)
    assert detail["decision"] == "escalated"
    assert "Loop guard" in detail["decision_note"]
