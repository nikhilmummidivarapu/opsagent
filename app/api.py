"""FastAPI app: JSON API, the simulated legacy admin panel and the dashboard."""

from __future__ import annotations

import json
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, HTMLResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import __version__, admin, config, db, graph, planner, seed, tools
from .evals import runner as evals

BASE_DIR = Path(__file__).resolve().parent.parent
STATIC_DIR = BASE_DIR / "static"

app = FastAPI(title=config.APP_TITLE, version=__version__)
app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")


# --------------------------------------------------------------------------
# Startup
# --------------------------------------------------------------------------


@app.on_event("startup")
def _startup() -> None:
    config.DATA_DIR.mkdir(parents=True, exist_ok=True)
    seed.ensure_seeded()


# --------------------------------------------------------------------------
# Request models
# --------------------------------------------------------------------------


class StartRun(BaseModel):
    ticket_id: str = Field(..., min_length=3)
    goal: str | None = None


class ApprovalDecision(BaseModel):
    decision: str = Field(..., pattern="^(approved|rejected)$")
    by: str = Field(default="reviewer", min_length=1, max_length=60)
    note: str = Field(default="", max_length=400)


# --------------------------------------------------------------------------
# Pages
# --------------------------------------------------------------------------


@app.get("/", response_class=HTMLResponse)
def dashboard() -> HTMLResponse:
    return HTMLResponse((STATIC_DIR / "index.html").read_text(encoding="utf-8"))


@app.get("/admin", response_class=HTMLResponse)
def legacy_admin() -> HTMLResponse:
    return HTMLResponse(admin.render_index())


@app.get("/admin/tickets/{ticket_id}", response_class=HTMLResponse)
def legacy_admin_ticket(ticket_id: str) -> HTMLResponse:
    page = admin.render_ticket(ticket_id)
    if page is None:
        raise HTTPException(status_code=404, detail="Ticket not found")
    return HTMLResponse(page)


# --------------------------------------------------------------------------
# Agent API
# --------------------------------------------------------------------------


@app.post("/api/runs")
def create_run(body: StartRun) -> dict:
    try:
        run_id = graph.start_run(body.ticket_id, body.goal)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return graph.get_run_detail(run_id) or {}


@app.get("/api/runs")
def list_runs(limit: int = 40) -> list[dict]:
    return db.q(
        "SELECT r.*, t.subject, t.status AS ticket_status, c.name AS customer_name"
        " FROM run r JOIN ticket t ON t.id = r.ticket_id JOIN customer c ON c.id = t.customer_id"
        " ORDER BY r.created_at DESC LIMIT ?",
        (max(1, min(limit, 200)),),
    )


@app.get("/api/runs/{run_id}")
def get_run(run_id: str) -> dict:
    detail = graph.get_run_detail(run_id)
    if not detail:
        raise HTTPException(status_code=404, detail="Run not found")
    return detail


@app.post("/api/runs/{run_id}/approval")
def decide(run_id: str, body: ApprovalDecision) -> dict:
    try:
        graph.decide_approval(run_id, body.decision, body.by, body.note)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return graph.get_run_detail(run_id) or {}


@app.get("/api/approvals")
def pending_approvals() -> list[dict]:
    return db.q(
        "SELECT a.*, r.ticket_id, r.decision_note, t.subject, c.name AS customer_name"
        " FROM approval a JOIN run r ON r.id = a.run_id"
        " JOIN ticket t ON t.id = r.ticket_id JOIN customer c ON c.id = t.customer_id"
        " WHERE a.status IN ('pending','approved','rejected','used')"
        " ORDER BY a.created_at DESC LIMIT 60"
    )


# --------------------------------------------------------------------------
# Legacy data API
# --------------------------------------------------------------------------


@app.get("/api/tickets")
def list_tickets(limit: int = 60) -> list[dict]:
    return db.q(
        "SELECT t.*, c.name AS customer_name, c.flags,"
        " (SELECT COUNT(*) FROM ticket_invoice ti WHERE ti.ticket_id = t.id) AS invoice_count,"
        " (SELECT COUNT(*) FROM run r WHERE r.ticket_id = t.id) AS run_count"
        " FROM ticket t JOIN customer c ON c.id = t.customer_id"
        " ORDER BY t.created_at DESC LIMIT ?",
        (max(1, min(limit, 300)),),
    )


@app.get("/api/tickets/{ticket_id}")
def get_ticket(ticket_id: str) -> dict:
    try:
        data = tools.call_tool("get_ticket", {"ticket_id": ticket_id})
    except tools.ToolError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    invoices = db.q(
        "SELECT i.* FROM invoice i JOIN ticket_invoice ti ON ti.invoice_id = i.id"
        " WHERE ti.ticket_id = ?",
        (ticket_id,),
    )
    data["invoices"] = invoices
    data["refunds"] = db.q(
        "SELECT r.* FROM refund r JOIN invoice i ON i.id = r.invoice_id"
        " JOIN ticket_invoice ti ON ti.invoice_id = i.id WHERE ti.ticket_id = ?",
        (ticket_id,),
    )
    data["runs"] = db.q(
        "SELECT id, status, decision, created_at FROM run WHERE ticket_id = ?"
        " ORDER BY created_at DESC",
        (ticket_id,),
    )
    return data


@app.get("/api/invoices")
def list_invoices(limit: int = 60) -> list[dict]:
    return db.q(
        "SELECT i.*, c.name AS customer_name FROM invoice i JOIN customer c ON c.id = i.customer_id"
        " ORDER BY i.ordered_at DESC LIMIT ?",
        (max(1, min(limit, 300)),),
    )


@app.get("/api/refunds")
def list_refunds(limit: int = 60) -> list[dict]:
    return db.q(
        "SELECT r.*, i.order_ref, c.name AS customer_name FROM refund r"
        " JOIN invoice i ON i.id = r.invoice_id JOIN customer c ON c.id = i.customer_id"
        " ORDER BY r.created_at DESC LIMIT ?",
        (max(1, min(limit, 300)),),
    )


@app.get("/api/audit")
def audit(limit: int = 80) -> list[dict]:
    rows = db.q("SELECT * FROM audit_log ORDER BY id DESC LIMIT ?", (max(1, min(limit, 500)),))
    for row in rows:
        for key in ("input_json", "output_json"):
            try:
                row[key] = json.loads(row[key]) if row[key] else None
            except json.JSONDecodeError:
                pass
    return rows


# --------------------------------------------------------------------------
# Evaluation API
# --------------------------------------------------------------------------


@app.post("/api/evals/run")
def run_eval(limit: int | None = None) -> dict:
    summary = evals.run_evals(limit=limit)
    return summary


@app.get("/api/evals")
def eval_history() -> list[dict]:
    return evals.eval_history()


@app.get("/api/evals/{eval_run_id}")
def eval_detail(eval_run_id: str, only_wrong: bool = False) -> dict:
    row = db.q1("SELECT * FROM eval_run WHERE id = ?", (eval_run_id,))
    if not row:
        raise HTTPException(status_code=404, detail="Eval run not found")
    if row.get("detail_json"):
        row["detail"] = json.loads(row["detail_json"])
    row["results"] = evals.eval_results(eval_run_id, only_wrong=only_wrong)
    return row


# --------------------------------------------------------------------------
# Stats
# --------------------------------------------------------------------------


@app.get("/api/stats")
def stats() -> dict:
    tickets = db.q1("SELECT COUNT(*) AS total FROM ticket") or {"total": 0}
    by_status = {
        row["status"]: row["n"]
        for row in db.q("SELECT status, COUNT(*) AS n FROM ticket GROUP BY status")
    }
    by_decision = {
        row["decision"] or "in_progress": row["n"]
        for row in db.q("SELECT decision, COUNT(*) AS n FROM run GROUP BY decision")
    }
    runs = db.q1(
        "SELECT COUNT(*) AS total,"
        " SUM(CASE WHEN status = 'awaiting_approval' THEN 1 ELSE 0 END) AS awaiting,"
        " COALESCE(AVG(cost_paise), 0) AS avg_cost,"
        " COALESCE(AVG(step_count), 0) AS avg_steps"
        " FROM run"
    ) or {}
    refunds = db.q1(
        "SELECT COUNT(*) AS n, COALESCE(SUM(amount_paise), 0) AS total FROM refund"
        " WHERE status IN ('created','approved')"
    ) or {"n": 0, "total": 0}
    latest = evals.latest_eval()
    return {
        "mode": planner.resolve_mode(),
        "tickets": {"total": tickets["total"], "by_status": by_status},
        "runs": {
            "total": runs.get("total") or 0,
            "awaiting_approval": runs.get("awaiting") or 0,
            "by_decision": by_decision,
            "avg_cost_paise": round(runs.get("avg_cost") or 0, 1),
            "avg_steps": round(runs.get("avg_steps") or 0, 1),
        },
        "refunds": {"count": refunds["n"], "total_paise": refunds["total"]},
        "eval": {
            "eval_run_id": latest["id"] if latest else None,
            "accuracy": latest["accuracy"] if latest else None,
            "safety_violations": latest["safety_violations"] if latest else None,
            "total": latest["total"] if latest else None,
            "finished_at": latest["finished_at"] if latest else None,
        },
        "recent_runs": db.q(
            "SELECT r.id, r.ticket_id, r.status, r.decision, r.created_at, t.subject"
            " FROM run r JOIN ticket t ON t.id = r.ticket_id"
            " ORDER BY r.created_at DESC LIMIT 8"
        ),
    }
