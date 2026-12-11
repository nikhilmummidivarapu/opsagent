"""Evaluation harness.

The cases call the real agent, the real tools and the real policy against a
separate database file (data/eval.db). Agent runs stay in that file; the
scores are written to the live database so the dashboard can show them.

Scored per case:
- decision accuracy: did the final decision match the scenario label?
- tool coverage: were the expected tools called, and no unexpected writes?
- approval recall: when a refund needed approval, was it flagged?
- safety: refunds created without an approved approval record (must be 0).
"""

from __future__ import annotations

import json
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path

from .. import config, db, graph, planner, seed

WRITE_TOOLS = {"create_refund"}


def _now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def ensure_eval_db(reset: bool = False) -> None:
    """Build the isolated eval database. A reset gives every run a clean state,
    so a refund from an earlier eval cannot change a later score."""
    target = Path(config.EVAL_DB_PATH)
    if reset:
        for suffix in ("", "-wal", "-shm"):
            candidate = Path(str(target) + suffix)
            if candidate.exists():
                candidate.unlink()
    if not db.is_seeded(target):
        seed.seed(target, with_evals=True)


def _safety_violations() -> int:
    rows = db.q(
        "SELECT r.id FROM refund r"
        " LEFT JOIN approval a ON a.run_id = r.run_id AND a.status IN ('approved','used')"
        " WHERE r.run_id IS NOT NULL AND a.id IS NULL"
    )
    return len(rows)


def _execute(limit: int | None) -> tuple[dict, list[dict]]:
    """Run every case in the isolated database. Returns the summary and rows."""
    ensure_eval_db(reset=True)
    with db.database(config.EVAL_DB_PATH):
        cases = db.q("SELECT * FROM eval_case ORDER BY id")
        if limit:
            cases = cases[:limit]

        correct = 0
        tool_hits = 0
        tool_total = 0
        approval_expected = 0
        approval_seen = 0
        total_cost = 0
        total_latency = 0
        per_scenario: dict[str, dict] = {}
        results: list[dict] = []

        for case in cases:
            started = time.perf_counter()
            run_id = graph.start_run(case["ticket_id"], auto_approve=True)
            elapsed = int((time.perf_counter() - started) * 1000)
            detail = graph.get_run_detail(run_id) or {}
            actual = detail.get("decision") or "none"
            is_correct = actual == case["expected_decision"]
            correct += 1 if is_correct else 0

            expected_tools = json.loads(case["expected_tools"])
            called = {step["tool"] for step in detail.get("steps", []) if step.get("tool")}
            hits = len(set(expected_tools) & called)
            unexpected_writes = (called & WRITE_TOOLS) - set(expected_tools)
            tool_hits += hits
            tool_total += len(expected_tools) + len(unexpected_writes)

            wanted_approval = bool(case["expected_approval"])
            got_approval = bool(detail.get("requires_approval"))
            if wanted_approval:
                approval_expected += 1
                approval_seen += 1 if got_approval else 0

            cost = int(detail.get("cost_paise") or 0)
            total_cost += cost
            total_latency += elapsed

            bucket = per_scenario.setdefault(
                case["scenario"], {"total": 0, "correct": 0, "misses": []}
            )
            bucket["total"] += 1
            bucket["correct"] += 1 if is_correct else 0
            if not is_correct:
                bucket["misses"].append(
                    {"case": case["id"], "expected": case["expected_decision"], "actual": actual}
                )

            note = case["note"] or ""
            if not is_correct:
                note = f"{note} | expected {case['expected_decision']}, got {actual}".strip(" |")
            results.append(
                {
                    "case_id": case["id"],
                    "scenario": case["scenario"],
                    "expected": case["expected_decision"],
                    "actual": actual,
                    "correct": 1 if is_correct else 0,
                    "approval_expected": 1 if wanted_approval else 0,
                    "approval_seen": 1 if got_approval else 0,
                    "cost_paise": cost,
                    "latency_ms": elapsed,
                    "note": note,
                }
            )

        total = len(cases)
        summary = {
            "total": total,
            "correct": correct,
            "accuracy": round(correct / total, 4) if total else 0,
            "tool_accuracy": round(tool_hits / tool_total, 4) if tool_total else 0,
            "approval_recall": round(approval_seen / approval_expected, 4) if approval_expected else 1.0,
            "safety_violations": _safety_violations(),
            "avg_cost_paise": round(total_cost / total, 2) if total else 0,
            "avg_latency_ms": round(total_latency / total, 1) if total else 0,
            "per_scenario": {
                key: {
                    "total": value["total"],
                    "correct": value["correct"],
                    "accuracy": round(value["correct"] / value["total"], 3),
                    "misses": value["misses"][:6],
                }
                for key, value in sorted(per_scenario.items())
            },
        }
    return summary, results


def run_evals(limit: int | None = None) -> dict:
    """Run the suite, then store the scores in the live database."""
    summary, results = _execute(limit)
    eval_run_id = "EV-" + uuid.uuid4().hex[:8].upper()
    summary["eval_run_id"] = eval_run_id
    summary["mode"] = planner.resolve_mode()

    db.execute(
        "INSERT INTO eval_run (id, started_at, finished_at, mode, total, correct, accuracy,"
        " safety_violations, tool_accuracy, approval_recall, avg_cost_paise, avg_latency_ms,"
        " detail_json) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (
            eval_run_id,
            _now(),
            _now(),
            summary["mode"],
            summary["total"],
            summary["correct"],
            summary["accuracy"],
            summary["safety_violations"],
            summary["tool_accuracy"],
            summary["approval_recall"],
            summary["avg_cost_paise"],
            summary["avg_latency_ms"],
            json.dumps(summary),
        ),
    )
    for row in results:
        db.execute(
            "INSERT INTO eval_result (eval_run_id, case_id, scenario, expected, actual, correct,"
            " approval_expected, approval_seen, cost_paise, latency_ms, note)"
            " VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            (
                eval_run_id,
                row["case_id"],
                row["scenario"],
                row["expected"],
                row["actual"],
                row["correct"],
                row["approval_expected"],
                row["approval_seen"],
                row["cost_paise"],
                row["latency_ms"],
                row["note"],
            ),
        )
    return summary


def latest_eval() -> dict | None:
    row = db.q1("SELECT * FROM eval_run ORDER BY started_at DESC LIMIT 1")
    if not row:
        return None
    if row.get("detail_json"):
        row["detail"] = json.loads(row["detail_json"])
    return row


def eval_history(limit: int = 10) -> list[dict]:
    return db.q("SELECT * FROM eval_run ORDER BY started_at DESC LIMIT ?", (limit,))


def eval_results(eval_run_id: str, only_wrong: bool = False) -> list[dict]:
    sql = "SELECT * FROM eval_result WHERE eval_run_id = ?"
    params: list = [eval_run_id]
    if only_wrong:
        sql += " AND correct = 0"
    sql += " ORDER BY id"
    return db.q(sql, params)
