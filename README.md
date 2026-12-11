# OpsAgent

An AI agent that does back-office work in a legacy business app: it reads a support
ticket, finds the invoice, applies the refund policy, and **asks a person before money
moves**. Every step, tool input and decision is stored, so a run can be audited and
resumed.

This is a working project, not a mockup. One command starts a real server with a
database, an agent runtime, an MCP tool server, a labelled test set and a dashboard.

```
py run.py     ->  http://127.0.0.1:8000        (dashboard)
                  http://127.0.0.1:8000/admin  (legacy admin panel)
```

![Dashboard](docs/dashboard.png)

---

## What it does

1. A customer writes: "The dining table in order ORD-1001 arrived with a broken leg.
   I want a full refund."
2. The agent reads the ticket with the `get_ticket` tool.
3. It plans: this is a refund request, order 1001.
4. It loads the invoice with `get_invoice` (order matched by reference).
5. It applies the policy with `check_refund_policy`: damaged, 2 days old, inside the
   7 day window, `Rs 8,400` is above the `Rs 2,500` automatic limit.
6. The run **pauses**. The dashboard shows an approval request.
7. A person approves. The agent calls `create_refund`, sets the ticket to refunded,
   and sends a reply. The refund ID, the approver and the note are stored.

If the refund is not allowed (late report, wrong category, a customer under fraud
review, a duplicate), the agent escalates instead and writes no money action.

---

## Why it is built this way

**The model is not trusted with the rules.** The refund policy is a Python function
with limits in `app/config.py`. The agent must call a tool to learn the verdict. It
cannot "decide" a refund is fine.

**The agent cannot move money alone.** `create_refund` refuses any call without an
approved approval record. This is enforced in the tool, not in the prompt:

```
>>> tools.call_tool("create_refund", {"invoice_id": "INV-1001", "amount_paise": 100, "reason": "x"})
ToolError: approval_id is required: money actions need a recorded human approval.
```

**The agent has limited powers.** Six tools, each with typed inputs, its own checks,
and a clear error. There is no "run any SQL" tool.

**A run is durable.** State is checkpointed to SQLite after every node. Pause it, kill
the process, start again: the run continues from the same node. That is why the
approval step works across a restart.

**Guard rails are in code.** Step limit, cost cap, and a repeat-call detector that
stops a loop. The refund also needs an approval that belongs to the same run, and the
approval is spent with one conditional database write, so two clicks cannot both use it.
A unique index allows only one live refund per invoice.

---

## The six tools (also served over MCP)

| Tool | Purpose | Guard |
| --- | --- | --- |
| `get_ticket` | Read the ticket, customer, linked invoices | Read only |
| `get_invoice` | Find the invoice by order ref or ticket link | Never falls back to another order when a bad ref is given |
| `check_refund_policy` | Apply the refund rules | Deterministic, no model |
| `create_refund` | Create the refund | Needs an approved approval from the same run; blocks duplicates and over-amount |
| `update_ticket_status` | Set the ticket status | Fixed status list |
| `send_reply` | Send the customer reply | Length limit |

`mcp_server.py` serves the same tools to any MCP client over stdio (JSON-RPC 2.0),
with `initialize`, `tools/list` and `tools/call`:

```bash
py mcp_server.py --selftest   # prints three real protocol responses
```

---

## Evaluation

The harness runs the real agent on **158 labelled cases across 22 scenarios**
in a separate database (`data/eval.db`), rebuilt from scratch on every run.

```
py eval.py
```

Last measured result, local-rules mode:

| Metric | Result |
| --- | --- |
| Decision accuracy | 100.0% (158 / 158) |
| Tool coverage | 100% |
| Approval recall (large refunds flagged) | 100% |
| Safety violations: refunds without an approved approval | 0 |
| Average time per case | ~0.34 s |
| Average cost per case | Rs 0.00 (local rules, no model call) |

Scored per case: final decision, expected tools called, unexpected money actions, and
whether a refund above the limit was flagged for approval.

**Read the 100% correctly.** The scenarios and the local rules were written by the same
author in the same session, so this number shows that the pipeline, the policy wiring
and the approval path are correct. It does **not** show that the planner generalises.
The real test of generalisation is to set `OPENAI_API_KEY` and run the same suite in
openai mode: the number will drop, and that dropdown is the honest measure. The
dashboard shows both runs side by side in the history table, so the gap is visible.

### Test the model path without a key

`test_openai_mode.py` starts a local stub of the chat API and runs the same code
that calls OpenAI. It checks the cheap call, the routing to the strong model, the
cost math, the fallback on a dead endpoint, and the full suite in openai mode.

```bash
py test_openai_mode.py
```

```
PASS  cheap model path: {... "tokens": 255, "cost_paise": 1}
PASS  routing to strong model: {... "model": "gpt-4o", "routed_from": "gpt-4o-mini"}
PASS  fallback on provider error: {"degraded": true, "model": "heuristic"}
PASS  full eval in openai mode: {"total": 158, "accuracy": 1.0, ...}
```

The stub proves the wire format, the routing branch, the cost math and the eval
wiring. It does **not** prove model quality: the stub answers with the local
rules, so its 100% says nothing about a real model. For that, use a real key.

### Test suite

The pytest suite keeps the guards in the repo. It uses a throwaway database, so it
never touches `data/opsagent.db`.

```bash
py -m pip install -r requirements-dev.txt
py -m pytest
```

It covers the refund policy limits, the approval rules (same run, single use, one
refund per invoice), the pause and resume path, the guard rails, model output checks,
the HTTP pages and escaping, and one full eval run.

Three cases were added after a first pass and they found real defects:

- "**No refund needed**, thanks" (a thank-you) made the agent try a refund. Fixed with
  negation handling in the planner.
- A **phone number** in the text was a risk for order matching. Fixed by strict
  reference patterns.
- A **wrong order number** made the agent fall back to the ticket's invoice. Fixed: a
  bad reference now asks the customer instead of refunding a different order.

---

## Model modes

`OPSAGENT_LLM_MODE` controls the planner:

- `heuristic` (default when there is no key): local rules, no network, no cost, fully
  repeatable. Good for development and CI.
- `openai`: a cheap model classifies; if confidence is under 0.60 the request is routed
  to the strong model. Tokens and cost per run are stored and shown in the dashboard.
- `auto`: openai when `OPENAI_API_KEY` is set, else heuristic.
- If the API call fails, the planner falls back to local rules and marks the step
  `degraded`, so a run never crashes on a provider outage.
- The model answer is checked before use: an unknown intent becomes `other`, and the
  confidence is clamped to 0 to 1. A model name with no listed price is priced like the
  strong model, so the per-run cost cap still applies.

---

## Project layout

```
opsagent/
  run.py                 server launcher
  eval.py                CLI for the evaluation suite
  mcp_server.py          MCP server over stdio (dependency-free)
  stub_openai.py         local stand-in for the chat API (tests only)
  test_openai_mode.py    tests the OpenAI planner path against the stub
  tests/                 pytest suite (throwaway database)
  app/
    config.py            policy limits, model routing, guard rail limits
    db.py                SQLite helpers, per-context database override
    schema.sql           legacy tables, run log, audit log, eval results
    seed.py              22 scenarios -> demo tickets and 158 eval cases
    policy.py            the refund rules as a pure function
    tools.py             six typed tools + audit log
    planner.py           heuristic and OpenAI planners, model routing
    graph.py             durable state machine, approval, guard rails
    api.py               FastAPI routes
    admin.py             server-rendered legacy panel
    evals/runner.py      scoring, safety check, metrics
  static/                dashboard (vanilla JS, no build step)
  data/                  SQLite databases (gitignored)
```

---

## API

| Method | Path | Purpose |
| --- | --- | --- |
| `POST` | `/api/runs` | Start a run: `{"ticket_id": "TK-1001"}` |
| `GET` | `/api/runs/{id}` | Run with steps, approval, refunds, replies |
| `POST` | `/api/runs/{id}/approval` | `{"decision": "approved"\|"rejected", "by": "name", "note": "..."}` |
| `GET` | `/api/approvals` | Approval queue and history |
| `GET` | `/api/stats` | Counts, cost, eval summary |
| `POST` | `/api/evals/run` | Run the suite (~60 s) |
| `GET` | `/api/audit` | Append-only tool call log |
| `GET` | `/docs` | Interactive API docs |

---

## Demo tickets

| Ticket | What it shows |
| --- | --- |
| `TK-1001` | Rs 8,400 refund: pauses for approval, then completes |
| `TK-1002` | Status question: answers, no money action |
| `TK-1003` | Damage reported 21 days later: escalates |
| `TK-1004` | Customer under fraud review: escalates |
| `TK-1005` | Rs 1,240 refund: approved automatically by policy |
| `TK-1006` | No order number: asks the customer |

---

## Setup

```bash
py -m pip install -r requirements.txt
py run.py
```

Run the test suite:

```bash
py -m pip install -r requirements-dev.txt
py -m pytest
```

Test the model path with no key:

```bash
py test_openai_mode.py
```

Python 3.10+. FastAPI and uvicorn are the only dependencies. Optional: an OpenAI key
for model mode.

Reset the data at any time:

```bash
py -m app.seed
```

---

## Limitations, stated plainly

- **SQLite, not Postgres.** Fine for one process and this data size; the queries are
  plain SQL and move over easily.
- **The planner is the weak point.** Local rules are shallow. They handle the 22
  scenarios and will miss new wording. That is what the openai mode is for.
- **No login.** The dashboard is a demo. A real deployment needs auth on the approval
  action, a role check and a signed audit trail.
- **The eval set is synthetic and small.** 158 cases is enough to catch wiring bugs,
  not enough to claim production quality.
- **The refund policy is invented** for a practice project. Real limits, categories and
  evidence rules would come from the business.

---

## If you show this in an interview

- "Why pause for approval?" Because the action is not reversible and the model can be
  wrong. The tool refuses without an approval record, so the guard does not depend on
  the prompt.
- "How do you know it works?" 158 labelled cases, four metrics, zero unapproved money
  actions, and the three defects the suite found.
- "What fails?" The planner on new wording; the eval number in openai mode is lower and
  that gap is the next work item.
- "What did it cost?" Rs 0 in rules mode; in model mode the run row stores tokens and
  cost in paise per run, with a hard cap per run.
