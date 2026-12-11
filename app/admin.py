"""Server-rendered "legacy" admin panel.

This stands in for the old business app the agent must operate. It is plain
HTML on purpose: no build step, no framework, the same look a 2014 internal
tool would have.
"""

from __future__ import annotations

import html

from . import db, policy

STYLE = """
body { font-family: Verdana, Arial, sans-serif; font-size: 13px; margin: 0; background: #eef1f4; color: #1f2933; }
header { background: #2c3e50; color: #fff; padding: 10px 18px; display: flex; justify-content: space-between; align-items: center; }
header h1 { font-size: 15px; margin: 0; font-weight: 600; letter-spacing: .2px; }
header nav a { color: #cbd5e1; text-decoration: none; margin-left: 16px; }
header nav a:hover { color: #fff; }
main { padding: 18px; max-width: 1180px; margin: 0 auto; }
h2 { font-size: 15px; margin: 22px 0 8px; color: #2c3e50; }
table { border-collapse: collapse; width: 100%; background: #fff; border: 1px solid #cfd8dc; }
th, td { border-bottom: 1px solid #e3e8ec; padding: 6px 8px; text-align: left; vertical-align: top; }
th { background: #f5f7f9; font-weight: 600; color: #52606d; }
tr:hover td { background: #fafcfd; }
.tag { display: inline-block; padding: 1px 7px; border-radius: 3px; font-size: 11px; background: #e3e8ec; color: #334e68; }
.tag.open { background: #fff3cd; color: #8a6100; }
.tag.escalated { background: #fde2e1; color: #9b1c1c; }
.tag.refunded, .tag.resolved { background: #def7ec; color: #03543f; }
.tag.pending_customer { background: #e1effe; color: #1e429f; }
.note { background: #fff; border: 1px solid #cfd8dc; border-left: 4px solid #2c3e50; padding: 10px 12px; margin-bottom: 16px; }
.row { display: flex; gap: 18px; flex-wrap: wrap; }
.card { background: #fff; border: 1px solid #cfd8dc; padding: 12px 14px; flex: 1 1 280px; }
.card h3 { margin: 0 0 6px; font-size: 13px; color: #52606d; text-transform: uppercase; letter-spacing: .5px; }
a { color: #1d4ed8; }
.small { color: #7b8794; font-size: 11px; }
button { background: #1d4ed8; color: #fff; border: 0; padding: 6px 12px; border-radius: 3px; cursor: pointer; font-size: 12px; }
button:hover { background: #1e40af; }
pre { background: #f5f7f9; border: 1px solid #e3e8ec; padding: 8px; white-space: pre-wrap; font-size: 12px; }
"""


def _page(title: str, body: str) -> str:
    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{html.escape(title)} - Legacy Admin</title>
<style>{STYLE}</style>
</head>
<body>
<header>
  <h1>Northwind Support &amp; Billing - Legacy Admin</h1>
  <nav><a href="/admin">Tickets</a><a href="/admin#invoices">Invoices</a>
  <a href="/admin#refunds">Refunds</a><a href="/">Agent dashboard</a></nav>
</header>
<main>{body}</main>
</body>
</html>"""


def _tag(status: str) -> str:
    safe = html.escape(status)
    return f'<span class="tag {safe}">{safe}</span>'


def _inr(paise: int) -> str:
    return policy.format_inr(int(paise or 0))


def render_index() -> str:
    tickets = db.q(
        "SELECT t.*, c.name AS customer_name, c.flags FROM ticket t"
        " JOIN customer c ON c.id = t.customer_id ORDER BY t.created_at DESC LIMIT 40"
    )
    invoices = db.q(
        "SELECT i.*, c.name AS customer_name FROM invoice i JOIN customer c ON c.id = i.customer_id"
        " ORDER BY i.ordered_at DESC LIMIT 20"
    )
    refunds = db.q(
        "SELECT r.*, i.order_ref FROM refund r JOIN invoice i ON i.id = r.invoice_id"
        " ORDER BY r.created_at DESC LIMIT 20"
    )

    ticket_rows = []
    for t in tickets:
        flags = t["flags"] or "[]"
        flag_html = '<span class="tag escalated">fraud_review</span>' if "fraud_review" in flags else ""
        ticket_rows.append(
            f"<tr><td><a href='/admin/tickets/{html.escape(t['id'])}'>{html.escape(t['id'])}</a></td>"
            f"<td>{html.escape(t['subject'])}</td>"
            f"<td>{html.escape(t['customer_name'])} {flag_html}</td>"
            f"<td>{_tag(t['status'])}</td>"
            f"<td>{html.escape(t['priority'])}</td>"
            f"<td class='small'>{html.escape(t['created_at'])}</td></tr>"
        )

    invoice_rows = [
        f"<tr><td>{html.escape(i['order_ref'])}</td><td>{html.escape(i['customer_name'])}</td>"
        f"<td>{html.escape(i['category'])}</td><td>{_inr(i['amount_paise'])}</td>"
        f"<td>{_tag(i['status'])}</td>"
        f"<td class='small'>{html.escape((i['delivered_at'] or 'not delivered')[:10])}</td></tr>"
        for i in invoices
    ]
    refund_count = len(refunds)
    refund_rows = [
        f"<tr><td>{html.escape(r['id'])}</td><td>{html.escape(r['order_ref'])}</td>"
        f"<td>{_inr(r['amount_paise'])}</td><td>{_tag(r['status'])}</td>"
        f"<td>{html.escape(r['approved_by'] or '-')}</td>"
        f"<td class='small'>{html.escape(r['created_at'])}</td></tr>"
        for r in refunds
    ] or ["<tr><td colspan='6' class='small'>No refunds yet.</td></tr>"]

    body = f"""
<div class="note">
  This is the simulated business app. An <b>OpsAgent</b> run reads these tickets through MCP tools
  and writes back only through the same tools. Open a ticket and press
  <b>Run agent</b> to start a run. Every action is logged in <code>audit_log</code>.
</div>
<div class="row">
  <div class="card"><h3>Tickets</h3><div style="font-size:22px">{len(tickets)}</div>
    <div class="small">recent, newest first</div></div>
  <div class="card"><h3>Invoices</h3><div style="font-size:22px">{len(invoices)}</div>
    <div class="small">recent</div></div>
  <div class="card"><h3>Refunds</h3><div style="font-size:22px">{refund_count}</div>
    <div class="small">recorded</div></div>
</div>
<h2>Tickets</h2>
<table><tr><th>ID</th><th>Subject</th><th>Customer</th><th>Status</th><th>Priority</th><th>Created</th></tr>
{''.join(ticket_rows)}
</table>
<h2 id="invoices">Invoices</h2>
<table><tr><th>Order</th><th>Customer</th><th>Category</th><th>Amount</th><th>Status</th><th>Delivered</th></tr>
{''.join(invoice_rows)}
</table>
<h2 id="refunds">Refunds</h2>
<table><tr><th>Refund</th><th>Order</th><th>Amount</th><th>Status</th><th>Approved by</th><th>Created</th></tr>
{''.join(refund_rows)}
</table>
"""
    return _page("Tickets", body)


def render_ticket(ticket_id: str) -> str | None:
    ticket = db.q1(
        "SELECT t.*, c.name AS customer_name, c.email, c.flags FROM ticket t"
        " JOIN customer c ON c.id = t.customer_id WHERE t.id = ?",
        (ticket_id,),
    )
    if not ticket:
        return None
    invoices = db.q(
        "SELECT i.* FROM invoice i JOIN ticket_invoice ti ON ti.invoice_id = i.id"
        " WHERE ti.ticket_id = ?",
        (ticket_id,),
    )
    runs = db.q(
        "SELECT id, status, decision, decision_note, created_at FROM run WHERE ticket_id = ?"
        " ORDER BY created_at DESC",
        (ticket_id,),
    )
    messages = db.q(
        "SELECT * FROM outbound_message WHERE ticket_id = ? ORDER BY created_at", (ticket_id,)
    )
    refunds = db.q(
        "SELECT r.* FROM refund r JOIN invoice i ON i.id = r.invoice_id"
        " JOIN ticket_invoice ti ON ti.invoice_id = i.id WHERE ti.ticket_id = ?",
        (ticket_id,),
    )

    invoice_html = "".join(
        f"<tr><td>{html.escape(i['order_ref'])}</td><td>{html.escape(i['category'])}</td>"
        f"<td>{_inr(i['amount_paise'])}</td><td>{_tag(i['status'])}</td>"
        f"<td class='small'>{html.escape((i['delivered_at'] or '-')[:10])}</td></tr>"
        for i in invoices
    ) or "<tr><td colspan='5' class='small'>No invoice linked. The agent must ask the customer.</td></tr>"

    run_html = "".join(
        f"<tr><td>{html.escape(r['id'])}</td><td>{_tag(r['status'])}</td>"
        f"<td>{html.escape(r['decision'] or '-')}</td>"
        f"<td class='small'>{html.escape(r['decision_note'] or '')}</td></tr>"
        for r in runs
    ) or "<tr><td colspan='4' class='small'>No agent runs yet.</td></tr>"

    message_html = "".join(
        f"<div class='note'>{html.escape(m['body'])}<div class='small'>{html.escape(m['created_at'])}</div></div>"
        for m in messages
    ) or "<div class='small'>No replies sent.</div>"

    refund_html = "".join(
        f"<tr><td>{html.escape(r['id'])}</td><td>{_inr(r['amount_paise'])}</td>"
        f"<td>{_tag(r['status'])}</td><td>{html.escape(r['approved_by'] or '-')}</td></tr>"
        for r in refunds
    ) or "<tr><td colspan='4' class='small'>No refund on this ticket.</td></tr>"

    body = f"""
<p class="small"><a href="/admin">Back to tickets</a></p>
<h2>{html.escape(ticket['id'])} - {html.escape(ticket['subject'])}</h2>
<div class="note">
  <b>{html.escape(ticket['customer_name'])}</b> ({html.escape(ticket['email'])}) &nbsp; {_tag(ticket['status'])}
  &nbsp; flags: {html.escape(ticket['flags'] or '[]')}
  <div style="margin-top:8px">{html.escape(ticket['body'])}</div>
</div>
<div style="margin-bottom:16px">
  <button onclick="runAgent('{html.escape(ticket['id'])}')">Run agent on this ticket</button>
  <span id="run-status" class="small"></span>
</div>
<h2>Invoices</h2>
<table><tr><th>Order</th><th>Category</th><th>Amount</th><th>Status</th><th>Delivered</th></tr>{invoice_html}</table>
<h2>Agent runs</h2>
<table><tr><th>Run</th><th>Status</th><th>Decision</th><th>Note</th></tr>{run_html}</table>
<h2>Refunds</h2>
<table><tr><th>Refund</th><th>Amount</th><th>Status</th><th>Approved by</th></tr>{refund_html}</table>
<h2>Customer replies</h2>
{message_html}
<script>
async function runAgent(ticketId) {{
  const label = document.getElementById('run-status');
  label.textContent = 'Starting a run...';
  try {{
    const res = await fetch('/api/runs', {{
      method: 'POST',
      headers: {{'Content-Type': 'application/json'}},
      body: JSON.stringify({{ticket_id: ticketId}})
    }});
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || 'Run failed');
    const url = '/#/runs/' + data.id;
    label.innerHTML = 'Run <a href="' + url + '">' + data.id + '</a>: ' + data.status +
      (data.decision ? ' - ' + data.decision : '');
    setTimeout(() => window.location.reload(), 1200);
  }} catch (err) {{
    label.textContent = 'Error: ' + err.message;
  }}
}}
</script>
"""
    return _page(ticket_id, body)
