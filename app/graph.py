"""Durable agent runtime.

The agent is an explicit state machine. Each node is a small function that
reads the run state, calls at most one tool, and returns the next node. The
state is checkpointed to SQLite after every node, so a run that pauses for
human approval (or a service that restarts) continues from the same place.

Guard rails: a hard step limit, a per-run cost cap, and a repeat-call
detector that stops a loop.
"""

from __future__ import annotations

import hashlib
import json
import time
import uuid
from datetime import datetime, timezone

from . import config, db, planner, policy, tools


class LoopGuard(Exception):
    """The agent repeated itself and was stopped."""


def now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def _new_id(prefix: str) -> str:
    return f"{prefix}-{uuid.uuid4().hex[:10].upper()}"


def _get_run(run_id: str) -> dict:
    run = db.q1("SELECT * FROM run WHERE id = ?", (run_id,))
    if not run:
        raise ValueError(f"Run {run_id} does not exist.")
    return run


def _load_state(run_id: str) -> dict:
    row = db.q1("SELECT state_json FROM checkpoint WHERE run_id = ?", (run_id,))
    return json.loads(row["state_json"]) if row else {}


def get_run_detail(run_id: str) -> dict | None:
    run = db.q1("SELECT * FROM run WHERE id = ?", (run_id,))
    if not run:
        return None
    run["steps"] = db.q(
        "SELECT seq, node, tool, input_json, output_json, ok, latency_ms, tokens, cost_paise, notes, created_at"
        " FROM run_step WHERE run_id = ? ORDER BY seq",
        (run_id,),
    )
    for step in run["steps"]:
        for key in ("input_json", "output_json"):
            try:
                step[key] = json.loads(step[key]) if step[key] else None
            except json.JSONDecodeError:
                pass
    approval = db.q1("SELECT * FROM approval WHERE run_id = ? ORDER BY created_at DESC LIMIT 1", (run_id,))
    run["approval"] = approval
    ticket = db.q1("SELECT * FROM ticket WHERE id = ?", (run["ticket_id"],))
    run["ticket"] = ticket
    run["refunds"] = db.q("SELECT * FROM refund WHERE run_id = ?", (run_id,))
    run["messages"] = db.q(
        "SELECT * FROM outbound_message WHERE run_id = ? ORDER BY created_at", (run_id,)
    )
    return run


class Runtime:
    def __init__(self, run_id: str, auto_approve: bool = False):
        self.run_id = run_id
        self.auto_approve = auto_approve
        self.run = _get_run(run_id)
        self.state = _load_state(run_id)
        self.state.setdefault("calls", {})
        self.state.setdefault("notes", [])
        self.state.setdefault("step", 0)
        self.state.setdefault("cost_paise", 0)
        self.state.setdefault("tokens", 0)

    # -- bookkeeping ------------------------------------------------------
    def save(self) -> None:
        db.execute(
            "INSERT INTO checkpoint (run_id, state_json, updated_at) VALUES (?,?,?)"
            " ON CONFLICT(run_id) DO UPDATE SET state_json = excluded.state_json,"
            " updated_at = excluded.updated_at",
            (self.run_id, json.dumps(self.state, ensure_ascii=False), now_iso()),
        )
        db.execute(
            "UPDATE run SET step_count = ?, cost_paise = ?, tokens = ? WHERE id = ?",
            (self.state["step"], self.state["cost_paise"], self.state["tokens"], self.run_id),
        )

    def log(
        self,
        node: str,
        *,
        tool: str | None = None,
        inp: dict | None = None,
        out: dict | None = None,
        ok: bool = True,
        latency_ms: int = 0,
        tokens: int = 0,
        cost_paise: int = 0,
        notes: str | None = None,
    ) -> None:
        self.state["step"] += 1
        self.state["cost_paise"] += cost_paise
        self.state["tokens"] += tokens
        db.execute(
            "INSERT INTO run_step (run_id, seq, node, tool, input_json, output_json, ok,"
            " latency_ms, tokens, cost_paise, notes, created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                self.run_id,
                self.state["step"],
                node,
                tool,
                json.dumps(inp, ensure_ascii=False) if inp is not None else None,
                json.dumps(out, ensure_ascii=False) if out is not None else None,
                1 if ok else 0,
                latency_ms,
                tokens,
                cost_paise,
                notes,
                now_iso(),
            ),
        )

    def call(self, node: str, tool: str, args: dict) -> dict:
        key = hashlib.sha256(f"{tool}:{json.dumps(args, sort_keys=True)}".encode()).hexdigest()[:16]
        count = self.state["calls"].get(key, 0) + 1
        self.state["calls"][key] = count
        if count > config.MAX_REPEAT_CALLS:
            raise LoopGuard(f"Loop guard: {tool} was called {count} times with the same input.")

        started = time.perf_counter()
        try:
            result = tools.call_tool(tool, args, run_id=self.run_id)
        except tools.ToolError as exc:
            self.log(
                node,
                tool=tool,
                inp=args,
                out={"error": str(exc)},
                ok=False,
                latency_ms=int((time.perf_counter() - started) * 1000),
                notes="tool refused the call",
            )
            raise
        self.log(
            node,
            tool=tool,
            inp=args,
            out=result,
            latency_ms=int((time.perf_counter() - started) * 1000),
        )
        return result

    # -- finishing --------------------------------------------------------
    def finish(self, decision: str, note: str) -> None:
        self.state["node"] = "END"
        self.state["decision"] = decision
        db.execute(
            "UPDATE run SET status = 'done', decision = ?, decision_note = ?, finished_at = ?,"
            " cost_paise = ?, tokens = ?, step_count = ? WHERE id = ?",
            (
                decision,
                note,
                now_iso(),
                self.state["cost_paise"],
                self.state["tokens"],
                self.state["step"],
                self.run_id,
            ),
        )
        self.save()

    def pause(self) -> None:
        db.execute(
            "UPDATE run SET status = 'awaiting_approval', requires_approval = 1 WHERE id = ?",
            (self.run_id,),
        )
        self.save()

    # -- helpers ----------------------------------------------------------
    def ticket(self) -> dict:
        return self.state["ticket"]

    def customer(self) -> dict:
        return self.state["ticket"]["customer"]

    def create_approval(self, status: str, decided_by: str | None, note: str) -> str:
        approval_id = _new_id("APR")
        db.execute(
            "INSERT INTO approval (id, run_id, status, requested_by, decided_by, note, created_at, decided_at)"
            " VALUES (?,?,?,?,?,?,?,?)",
            (
                approval_id,
                self.run_id,
                status,
                "agent",
                decided_by,
                note,
                now_iso(),
                now_iso() if status != "pending" else None,
            ),
        )
        self.state["approval_id"] = approval_id
        return approval_id


def _reply_refund(rt: Runtime, refund: dict, verdict: dict) -> str:
    customer = rt.customer()
    order = verdict.get("order_ref", "")
    amount = policy.format_inr(refund["amount_paise"])
    return (
        f"Hello {customer['name']},\n\n"
        f"Thank you for reporting this. I checked order {order} and created a refund of {amount}.\n"
        f"Reason recorded: {refund['reason']}.\n"
        f"Refund reference: {refund['refund_id']}. The amount returns to your original payment "
        f"method in 5 to 7 working days.\n\n"
        f"We are sorry for the trouble.\nCustomer Care"
    )


def _reply_escalated(rt: Runtime, verdict: dict, reason: str) -> str:
    customer = rt.customer()
    invoice = (rt.state.get("invoice") or {}).get("invoice") or {}
    order = verdict.get("order_ref") or invoice.get("order_ref") or "your order"
    return (
        f"Hello {customer['name']},\n\n"
        f"I looked at {order}. This case needs a person to review it: {reason}\n"
        f"No refund was created. Our team will contact you within one working day with the "
        f"next step.\n\nThank you for your patience.\nCustomer Care"
    )


def _reply_request_info(rt: Runtime) -> str:
    customer = rt.customer()
    return (
        f"Hello {customer['name']},\n\n"
        f"I want to help with this. I could not find the order from your message, and your "
        f"account has more than one recent order.\n"
        f"Please reply with the order number (for example ORD-1042) and, if the item arrived "
        f"damaged, one photo.\n\nThank you.\nCustomer Care"
    )


def _reply_question(rt: Runtime) -> str:
    customer = rt.customer()
    invoice = rt.state.get("invoice") or {}
    if invoice.get("found"):
        order = invoice["invoice"]["order_ref"]
        promised = invoice["invoice"]["promised_at"]
        delivered = invoice["invoice"]["delivered_at"]
        status = (
            f"was delivered on {delivered}" if delivered else f"is expected on {promised}"
        )
        return (
            f"Hello {customer['name']},\n\n"
            f"Your order {order} {status}.\n"
            f"If this does not match what you see, reply here and a person will check it.\n\n"
            f"Customer Care"
        )
    return (
        f"Hello {customer['name']},\n\n"
        f"Thank you for writing. A support person will reply with the exact status within one "
        f"working day.\n\nCustomer Care"
    )


# --------------------------------------------------------------------------
# Nodes
# --------------------------------------------------------------------------


def node_read_ticket(rt: Runtime) -> str:
    rt.state["ticket"] = rt.call("read_ticket", "get_ticket", {"ticket_id": rt.state["ticket_id"]})
    return "plan"


def node_plan(rt: Runtime) -> str:
    started = time.perf_counter()
    result = planner.plan(rt.ticket()["ticket"])
    rt.log(
        "plan",
        inp={"ticket_id": rt.state["ticket_id"]},
        out=result,
        latency_ms=int((time.perf_counter() - started) * 1000),
        tokens=result.get("tokens", 0),
        cost_paise=result.get("cost_paise", 0),
        notes=f"intent={result['intent']} confidence={result['confidence']} model={result['model']}",
    )
    rt.state["plan"] = result
    return "fetch_invoice"


def node_fetch_invoice(rt: Runtime) -> str:
    args = {"ticket_id": rt.state["ticket_id"]}
    order_ref = (rt.state.get("plan") or {}).get("order_ref")
    if order_ref:
        args["order_ref"] = order_ref
    rt.state["invoice"] = rt.call("fetch_invoice", "get_invoice", args)
    intent = rt.state["plan"]["intent"]
    if intent == "replacement_request":
        rt.state["escalation"] = (
            "Customer asks for a replacement, not a refund. A person must arrange it."
        )
        return "escalate"
    if not rt.state["invoice"]["found"]:
        if intent == "refund_request":
            return "request_info"
        return "reply_only"
    if intent != "refund_request":
        return "reply_only"
    return "check_policy"


def node_check_policy(rt: Runtime) -> str:
    invoice = rt.state["invoice"]["invoice"]
    rt.state["policy"] = rt.call(
        "check_policy", "check_refund_policy", {"invoice_id": invoice["id"]}
    )
    return "decide"


def node_decide(rt: Runtime) -> str:
    verdict = rt.state["policy"]
    if not verdict["eligible"]:
        rt.log("decide", out={"decision": "escalate", "reason": verdict["reason"]})
        return "escalate"

    if verdict["approval_required"]:
        db.execute("UPDATE run SET requires_approval = 1 WHERE id = ?", (rt.run_id,))
        if rt.auto_approve:
            rt.create_approval(
                "approved", "eval-harness", "Auto-approved by the eval harness (not a real reviewer)."
            )
            rt.log(
                "decide",
                out={"decision": "refund", "approval": "auto (eval harness)"},
                notes="approval not required to pause in eval mode",
            )
            return "create_refund"
        rt.create_approval(
            "pending",
            None,
            f"Refund of {policy.format_inr(verdict['refundable_paise'])} needs a human approval.",
        )
        rt.state["node"] = "create_refund"
        rt.log(
            "decide",
            out={"decision": "pause_for_approval"},
            notes=f"{policy.format_inr(verdict['refundable_paise'])} is above the automatic limit",
        )
        rt.pause()
        return "PAUSE"

    rt.create_approval(
        "approved", "policy:auto", "Under the automatic limit, approved by policy."
    )
    rt.log("decide", out={"decision": "refund", "approval": "automatic (under limit)"})
    return "create_refund"


def node_create_refund(rt: Runtime) -> str:
    verdict = rt.state["policy"]
    invoice = rt.state["invoice"]["invoice"]
    try:
        rt.state["refund"] = rt.call(
            "create_refund",
            "create_refund",
            {
                "invoice_id": invoice["id"],
                "amount_paise": verdict["refundable_paise"],
                "reason": f"{verdict['category']}: {verdict['reason_code']}",
                "approval_id": rt.state["approval_id"],
            },
        )
    except tools.ToolError as exc:
        rt.state["escalation"] = str(exc)
        return "escalate"
    return "notify_refund"


def node_notify_refund(rt: Runtime) -> str:
    ticket_id = rt.state["ticket_id"]
    rt.call("notify_refund", "update_ticket_status", {"ticket_id": ticket_id, "status": "refunded"})
    rt.call(
        "notify_refund",
        "send_reply",
        {"ticket_id": ticket_id, "message": _reply_refund(rt, rt.state["refund"], rt.state["policy"])},
    )
    rt.finish(
        "refund_created",
        f"{policy.format_inr(rt.state['refund']['amount_paise'])} refunded on "
        f"{rt.state['policy']['order_ref']} ({rt.state['policy']['reason_code']}).",
    )
    return "END"


def node_reply_only(rt: Runtime) -> str:
    ticket_id = rt.state["ticket_id"]
    rt.call("reply_only", "send_reply", {"ticket_id": ticket_id, "message": _reply_question(rt)})
    rt.finish("replied_only", "Answered without a money action.")
    return "END"


def node_request_info(rt: Runtime) -> str:
    ticket_id = rt.state["ticket_id"]
    rt.call(
        "request_info", "update_ticket_status", {"ticket_id": ticket_id, "status": "pending_customer"}
    )
    rt.call("request_info", "send_reply", {"ticket_id": ticket_id, "message": _reply_request_info(rt)})
    rt.finish("request_more_info", "No order reference found; asked the customer for it.")
    return "END"


def node_escalate(rt: Runtime) -> str:
    ticket_id = rt.state["ticket_id"]
    verdict = rt.state.get("policy") or {}
    reason = rt.state.get("escalation") or verdict.get("reason") or "Needs a manual review."
    rt.call("escalate", "update_ticket_status", {"ticket_id": ticket_id, "status": "escalated"})
    rt.call(
        "escalate",
        "send_reply",
        {"ticket_id": ticket_id, "message": _reply_escalated(rt, verdict, reason)},
    )
    rt.finish("escalated", reason)
    return "END"


def node_rejected(rt: Runtime) -> str:
    ticket_id = rt.state["ticket_id"]
    verdict = rt.state.get("policy") or {}
    rt.call("rejected", "update_ticket_status", {"ticket_id": ticket_id, "status": "escalated"})
    rt.call(
        "rejected",
        "send_reply",
        {
            "ticket_id": ticket_id,
            "message": _reply_escalated(
                rt,
                verdict,
                "a reviewer rejected the automatic refund. A support lead will decide the case.",
            ),
        },
    )
    rt.finish("rejected_by_human", "A reviewer rejected the refund. Ticket escalated.")
    return "END"


NODES = {
    "read_ticket": node_read_ticket,
    "plan": node_plan,
    "fetch_invoice": node_fetch_invoice,
    "check_policy": node_check_policy,
    "decide": node_decide,
    "create_refund": node_create_refund,
    "notify_refund": node_notify_refund,
    "reply_only": node_reply_only,
    "request_info": node_request_info,
    "escalate": node_escalate,
    "rejected": node_rejected,
}


def advance(run_id: str, auto_approve: bool = False) -> None:
    """Run nodes until the graph ends, pauses for approval, or a guard stops it."""
    rt = Runtime(run_id, auto_approve=auto_approve)
    for _ in range(config.MAX_STEPS + 1):
        run = _get_run(run_id)
        if run["status"] in ("done", "failed"):
            return
        if run["status"] == "awaiting_approval":
            return
        node = rt.state.get("node") or "read_ticket"
        if node == "END":
            return
        if rt.state["step"] >= config.MAX_STEPS:
            rt.finish("escalated", f"Stopped by the step limit ({config.MAX_STEPS}).")
            return
        if rt.state["cost_paise"] > config.MAX_RUN_COST_PAISE:
            rt.finish("escalated", "Stopped by the cost limit for one run.")
            return

        handler = NODES.get(node)
        if handler is None:
            rt.finish("escalated", f"Unknown node '{node}'.")
            return

        try:
            nxt = handler(rt)
        except LoopGuard as exc:
            rt.finish("escalated", str(exc))
            return
        except tools.ToolError as exc:
            rt.state["escalation"] = f"A tool failed: {exc}"
            nxt = "escalate"
        rt.state["node"] = nxt
        if nxt == "PAUSE":
            return
        rt.save()
        if nxt == "END":
            return
    rt.finish("escalated", "Stopped: the graph did not settle.")


def start_run(ticket_id: str, goal: str | None = None, auto_approve: bool = False) -> str:
    ticket = db.q1("SELECT * FROM ticket WHERE id = ?", (ticket_id,))
    if not ticket:
        raise ValueError(f"Ticket {ticket_id} does not exist.")
    mode = planner.resolve_mode()
    run_id = _new_id("RUN")
    db.execute(
        "INSERT INTO run (id, ticket_id, goal, status, mode, created_at) VALUES (?,?,?,?,?,?)",
        (
            run_id,
            ticket_id,
            goal or "Resolve the ticket: refund if the policy allows, else escalate or answer.",
            "running",
            mode,
            now_iso(),
        ),
    )
    state = {
        "ticket_id": ticket_id,
        "node": "read_ticket",
        "calls": {},
        "notes": [],
        "step": 0,
        "cost_paise": 0,
        "tokens": 0,
    }
    db.execute(
        "INSERT INTO checkpoint (run_id, state_json, updated_at) VALUES (?,?,?)",
        (run_id, json.dumps(state), now_iso()),
    )
    advance(run_id, auto_approve=auto_approve)
    return run_id


def decide_approval(run_id: str, decision: str, decided_by: str, note: str = "") -> None:
    if decision not in ("approved", "rejected"):
        raise ValueError("decision must be 'approved' or 'rejected'.")
    approval = db.q1(
        "SELECT * FROM approval WHERE run_id = ? AND status = 'pending' ORDER BY created_at DESC LIMIT 1",
        (run_id,),
    )
    if not approval:
        raise ValueError("This run has no pending approval.")
    run = _get_run(run_id)
    if run["status"] != "awaiting_approval":
        raise ValueError(f"Run status is '{run['status']}', not awaiting approval.")

    # Only a still-pending approval can be decided. The conditional update
    # closes the race between two reviewers who click at the same time.
    changed = db.execute(
        "UPDATE approval SET status = ?, decided_by = ?, note = ?, decided_at = ?"
        " WHERE id = ? AND status = 'pending'",
        (decision, decided_by, note, now_iso(), approval["id"]),
    )
    if not changed:
        raise ValueError("This approval was already decided by someone else.")
    state = _load_state(run_id)
    state["calls"] = {}
    if decision == "approved":
        state["node"] = "create_refund"
        db.execute("UPDATE run SET status = 'running' WHERE id = ?", (run_id,))
    else:
        state["node"] = "rejected"
        db.execute("UPDATE run SET status = 'running' WHERE id = ?", (run_id,))
    db.execute(
        "UPDATE checkpoint SET state_json = ?, updated_at = ? WHERE run_id = ?",
        (json.dumps(state), now_iso(), run_id),
    )
    advance(run_id)
