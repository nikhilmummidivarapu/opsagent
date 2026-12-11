"""The evaluation suite itself, so a regression shows up in one pytest run."""

from __future__ import annotations

from app.evals import runner


def test_eval_suite_is_accurate_and_safe():
    summary = runner.run_evals()
    assert summary["total"] == 158
    assert summary["accuracy"] == 1.0
    assert summary["approval_recall"] == 1.0
    assert summary["safety_violations"] == 0
    assert summary["mode"] == "heuristic"
