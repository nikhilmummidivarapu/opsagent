/* OpsAgent dashboard. Vanilla JS, no build step. */

const viewEl = document.getElementById('view');
const toastEl = document.getElementById('toast');

const esc = (value) =>
  String(value === undefined || value === null ? '' : value)
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#39;');

const inr = (paise) =>
  '₹' + ((Number(paise) || 0) / 100).toLocaleString('en-IN', {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  });

const dt = (iso) => {
  if (!iso) return '-';
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return esc(iso);
  return d.toLocaleString('en-IN', { dateStyle: 'medium', timeStyle: 'short' });
};

const pct = (value) => (value === null || value === undefined ? '-' : (value * 100).toFixed(1) + '%');

function toast(message) {
  toastEl.textContent = message;
  toastEl.classList.add('show');
  window.clearTimeout(toast._t);
  toast._t = window.setTimeout(() => toastEl.classList.remove('show'), 2600);
}

async function api(path, options = {}) {
  const response = await fetch(path, {
    headers: { 'Content-Type': 'application/json' },
    ...options,
  });
  if (!response.ok) {
    let detail = response.statusText;
    try {
      const body = await response.json();
      detail = body.detail || detail;
    } catch (err) {
      /* keep status text */
    }
    throw new Error(typeof detail === 'string' ? detail : JSON.stringify(detail));
  }
  return response.json();
}

/* ---------- badges ---------- */

const DECISION_STYLE = {
  refund_created: 'green',
  escalated: 'amber',
  replied_only: 'blue',
  request_more_info: 'indigo',
  rejected_by_human: 'red',
};

const STATUS_STYLE = {
  done: 'green',
  awaiting_approval: 'amber',
  running: 'blue',
  failed: 'red',
  approved: 'green',
  rejected: 'red',
  pending: 'amber',
  used: 'green',
};

function badge(text, tone = 'neutral') {
  return '<span class="badge ' + tone + '">' + esc(text) + '</span>';
}

const decisionBadge = (value) =>
  value
    ? badge(String(value).replace(/_/g, ' '), DECISION_STYLE[value] || 'neutral')
    : badge('in progress', 'blue');

const statusBadge = (value) => badge(String(value || '-').replace(/_/g, ' '), STATUS_STYLE[value] || 'neutral');

/* ---------- global actions ---------- */

async function startRun(ticketId) {
  if (!ticketId) return;
  try {
    toast('Starting a run on ' + ticketId + '...');
    const run = await api('/api/runs', {
      method: 'POST',
      body: JSON.stringify({ ticket_id: ticketId }),
    });
    toast('Run finished: ' + (run.decision || run.status));
    window.location.hash = '#/runs/' + run.id;
  } catch (error) {
    toast('Error: ' + error.message);
  }
}

async function sendDecision(runId, decision) {
  const noteEl = document.getElementById('approval-note-' + runId);
  const note = noteEl ? noteEl.value : '';
  const by = 'you (dashboard)';
  try {
    await api('/api/runs/' + runId + '/approval', {
      method: 'POST',
      body: JSON.stringify({ decision, by, note }),
    });
    toast(decision === 'approved' ? 'Refund approved and executed.' : 'Refund rejected. Ticket escalated.');
    render();
  } catch (error) {
    toast('Error: ' + error.message);
  }
}

async function runEval() {
  const button = document.getElementById('run-eval');
  if (button) {
    button.disabled = true;
    button.innerHTML = '<span class="spin"></span> Running the suite...';
  }
  try {
    const summary = await api('/api/evals/run', { method: 'POST' });
    toast('Evaluation done: ' + pct(summary.accuracy) + ' accuracy on ' + summary.total + ' cases.');
    render();
  } catch (error) {
    toast('Error: ' + error.message);
    if (button) {
      button.disabled = false;
      button.textContent = 'Run evaluation';
    }
  }
}

/* ---------- views ---------- */

async function overviewView() {
  const [stats, tickets] = await Promise.all([api('/api/stats'), api('/api/tickets?limit=40')]);
  const ticketOptions = tickets
    .map((t) => '<option value="' + esc(t.id) + '">' + esc(t.id + ' - ' + t.subject + ' (' + t.customer_name + ')') + '</option>')
    .join('');
  const runs = stats.recent_runs || [];
  const runRows = runs.length
    ? runs
        .map(
          (r) =>
            '<tr class="click" onclick="location.hash=\'#/runs/' + esc(r.id) + '\'">' +
            '<td class="mono">' + esc(r.id) + '</td>' +
            '<td>' + esc(r.ticket_id) + '</td>' +
            '<td>' + esc(r.subject) + '</td>' +
            '<td>' + statusBadge(r.status) + '</td>' +
            '<td>' + decisionBadge(r.decision) + '</td>' +
            '<td class="small muted nowrap">' + dt(r.created_at) + '</td></tr>'
        )
        .join('')
    : '<tr><td colspan="6" class="muted">No runs yet. Pick a ticket and start one.</td></tr>';

  const evalAccuracy = stats.eval.accuracy === null ? 'not run' : pct(stats.eval.accuracy);
  const html =
    '<div class="grid cols-4">' +
    '<div class="card stat"><span class="label">Agent runs</span><span class="value">' + stats.runs.total + '</span>' +
    '<span class="sub">' + (stats.runs.by_decision.refund_created || 0) + ' refunded, ' + (stats.runs.by_decision.escalated || 0) + ' escalated</span></div>' +
    '<div class="card stat"><span class="label">Waiting for approval</span><span class="value" style="color:' + (stats.runs.awaiting_approval ? 'var(--amber)' : 'inherit') + '">' + stats.runs.awaiting_approval + '</span>' +
    '<span class="sub">money is held until a person decides</span></div>' +
    '<div class="card stat"><span class="label">Refunds created</span><span class="value">' + stats.refunds.count + '</span>' +
    '<span class="sub">' + inr(stats.refunds.total_paise) + ' total</span></div>' +
    '<div class="card stat"><span class="label">Eval accuracy</span><span class="value">' + evalAccuracy + '</span>' +
    '<span class="sub">' + (stats.eval.total ? stats.eval.total + ' cases, ' + stats.eval.safety_violations + ' safety violations' : 'run the evaluation to fill this') + '</span></div>' +
    '</div>' +
    (stats.runs.awaiting_approval
      ? '<div class="banner amber" style="margin-top:16px"><strong>' + stats.runs.awaiting_approval + ' run(s) need your approval</strong>' +
        'A refund above the automatic limit is waiting. <a href="#/approvals">Open the approval queue</a>.</div>'
      : '') +
    '<div class="section"><div class="section-head"><h2>Start a run</h2><span class="muted">The agent reads the ticket, finds the invoice and applies the policy.</span></div>' +
    '<div class="card"><div class="toolbar">' +
    '<select id="ticket-select" aria-label="Ticket to run the agent on" style="width:380px;max-width:100%">' + ticketOptions + '</select>' +
    '<button class="primary" onclick="startRun(document.getElementById(\'ticket-select\').value)">Run agent</button>' +
    '<a class="btn" href="#/data">See all tickets</a></div>' +
    '<p class="hint" style="margin-top:10px">Try TK-1001 (high value, needs approval), TK-1003 (late report), TK-1006 (no order number).</p></div></div>' +
    '<div class="section"><div class="section-head"><h2>Recent runs</h2><a href="#/runs">All runs</a></div>' +
    '<table class="list"><thead><tr><th>Run</th><th>Ticket</th><th>Subject</th><th>Status</th><th>Decision</th><th>Started</th></tr></thead>' +
    '<tbody>' + runRows + '</tbody></table></div>';

  return { html, title: 'Overview', sub: 'A support agent that reads tickets, applies the refund policy and asks a person before money moves.', mode: stats.mode };
}

async function runsView() {
  const runs = await api('/api/runs?limit=100');
  const rows = runs.length
    ? runs
        .map(
          (r) =>
            '<tr class="click" onclick="location.hash=\'#/runs/' + esc(r.id) + '\'">' +
            '<td class="mono">' + esc(r.id) + '</td>' +
            '<td>' + esc(r.ticket_id) + ' <span class="muted small">' + esc(r.customer_name) + '</span></td>' +
            '<td>' + esc(r.subject) + '</td>' +
            '<td>' + statusBadge(r.status) + '</td>' +
            '<td>' + decisionBadge(r.decision) + '</td>' +
            '<td class="nowrap">' + inr(r.cost_paise) + '</td>' +
            '<td class="nowrap">' + r.step_count + '</td>' +
            '<td class="small muted nowrap">' + dt(r.created_at) + '</td></tr>'
        )
        .join('')
    : '<tr><td colspan="8" class="muted">No runs yet.</td></tr>';

  return {
    html:
      '<div class="card"><div class="section-head"><h2>All runs</h2><span class="muted">' + runs.length + ' runs, newest first</span></div>' +
      '<table class="list"><thead><tr><th>Run</th><th>Ticket</th><th>Subject</th><th>Status</th><th>Decision</th><th>Cost</th><th>Steps</th><th>Started</th></tr></thead>' +
      '<tbody>' + rows + '</tbody></table></div>',
    title: 'Runs',
    sub: 'Every run is checkpointed after each node, so a paused or crashed run resumes from the same place.',
  };
}

function stepHtml(step) {
  const input = step.input_json ? JSON.stringify(step.input_json, null, 2) : null;
  const output = step.output_json ? JSON.stringify(step.output_json, null, 2) : null;
  return (
    '<div class="step ' + (step.ok ? 'ok' : 'failed') + '">' +
    '<div class="step-head">' +
    '<span class="step-seq">#' + step.seq + '</span>' +
    '<span class="step-node">' + esc(step.node) + '</span>' +
    (step.tool ? '<span class="step-tool">' + esc(step.tool) + '</span>' : '') +
    (step.notes ? '<span class="small muted">' + esc(step.notes) + '</span>' : '') +
    '<span class="step-meta">' +
    '<span>' + step.latency_ms + ' ms</span>' +
    (step.tokens ? '<span>' + step.tokens + ' tokens</span>' : '') +
    (step.cost_paise ? '<span>' + inr(step.cost_paise) + '</span>' : '') +
    '</span></div>' +
    (input || output
      ? '<details><summary>Input and output</summary>' +
        (input ? '<pre>' + esc(input) + '</pre>' : '') +
        (output ? '<pre>' + esc(output) + '</pre>' : '') +
        '</details>'
      : '') +
    '</div>'
  );
}

async function runDetailView(runId) {
  const run = await api('/api/runs/' + runId);
  const steps = run.steps || [];
  const policyStep = steps.filter((s) => s.tool === 'check_refund_policy').pop();
  const verdict = policyStep && policyStep.output_json ? policyStep.output_json : null;

  const ticket = run.ticket || {};
  const customer = (steps[0] && steps[0].output_json && steps[0].output_json.customer) || {};
  const invoice = steps
    .filter((s) => s.tool === 'get_invoice')
    .map((s) => s.output_json)
    .filter((o) => o && o.found && o.invoice)
    .pop();

  const approvalBanner =
    run.status === 'awaiting_approval'
      ? '<div class="banner amber"><strong>This run is paused for a human decision</strong>' +
        esc(run.decision_note || '') +
        '<div class="toolbar" style="margin-top:10px">' +
        '<input id="approval-note-' + esc(run.id) + '" aria-label="Approval note" placeholder="Note (optional)" style="min-width:260px">' +
        '<button class="approve" onclick="sendDecision(\'' + esc(run.id) + '\', \'approved\')">Approve refund</button>' +
        '<button class="reject" onclick="sendDecision(\'' + esc(run.id) + '\', \'rejected\')">Reject and escalate</button>' +
        '</div></div>'
      : '';

  const finishedBanner =
    run.status === 'done'
      ? '<div class="banner ' + (run.decision === 'refund_created' ? 'green' : run.decision === 'escalated' || run.decision === 'rejected_by_human' ? 'amber' : 'green') + '">' +
        '<strong>' + esc(String(run.decision || '').replace(/_/g, ' ')) + '</strong>' +
        esc(run.decision_note || '') + '</div>'
      : '';

  const checks =
    verdict && verdict.checks
      ? '<ul class="checks">' +
        verdict.checks
          .map(
            (check) =>
              '<li><span class="dot ' + (check.ok ? 'green' : 'red') + '"></span><span><b>' + esc(check.rule) + '</b> ' +
              '<span class="muted">' + esc(check.detail) + '</span></span></li>'
          )
          .join('') +
        '</ul>'
      : '<p class="muted small">No policy check on this run.</p>';

  const refunds = (run.refunds || [])
    .map(
      (r) =>
        '<div class="card" style="margin-top:8px"><div class="toolbar" style="justify-content:space-between">' +
        '<span class="mono">' + esc(r.id) + '</span>' + badge(r.status, 'green') + '</div>' +
        '<div class="small muted">' + inr(r.amount_paise) + ' approved by ' + esc(r.approved_by || '-') + '</div></div>'
    )
    .join('');

  const messages = (run.messages || [])
    .map((m) => '<div class="message">' + esc(m.body) + '</div>')
    .join('') || '<p class="muted small">No reply sent yet.</p>';

  const approval = run.approval;
  const approvalRow = approval
    ? '<dt>Approval</dt><dd>' + badge(approval.status, STATUS_STYLE[approval.status] || 'neutral') +
      (approval.decided_by ? ' <span class="muted small">by ' + esc(approval.decided_by) + '</span>' : '') + '</dd>'
    : '';

  const html =
    '<p class="small"><a href="#/runs">Back to runs</a></p>' +
    approvalBanner + finishedBanner +
    '<div class="split">' +
      '<div>' +
        '<div class="card"><div class="section-head"><h2>Step trace</h2>' +
        '<span class="muted">' + steps.length + ' steps, ' + inr(run.cost_paise) + ', ' + run.tokens + ' tokens</span></div>' +
        '<div class="trace">' + (steps.map(stepHtml).join('') || '<p class="muted">No steps.</p>') + '</div></div>' +
      '</div>' +
      '<div>' +
        '<div class="card"><h2>Ticket</h2>' +
        '<dl class="kv" style="margin-top:10px">' +
        '<dt>Ticket</dt><dd class="mono">' + esc(run.ticket_id) + '</dd>' +
        '<dt>Customer</dt><dd>' + esc(ticket.customer_id || '') + ' ' + esc(customer.name || '') + '</dd>' +
        '<dt>Status</dt><dd>' + statusBadge(ticket.status) + '</dd>' +
        '<dt>Decision</dt><dd>' + decisionBadge(run.decision) + '</dd>' +
        approvalRow +
        '<dt>Mode</dt><dd>' + esc(run.mode) + '</dd>' +
        '<dt>Started</dt><dd>' + dt(run.created_at) + '</dd>' +
        '<dt>Finished</dt><dd>' + dt(run.finished_at) + '</dd>' +
        '</dl>' +
        '<p style="margin:12px 0 0"><a class="btn" href="/admin/tickets/' + esc(run.ticket_id) + '" target="_blank" rel="noopener">Open in legacy app</a></p>' +
        '</div>' +
        '<div class="card" style="margin-top:14px"><h2>Message</h2>' +
        '<div class="message">' + esc(ticket.body || '') + '</div>' +
        (invoice
          ? '<dl class="kv" style="margin-top:12px">' +
            '<dt>Order</dt><dd class="mono">' + esc(invoice.invoice.order_ref) + '</dd>' +
            '<dt>Amount</dt><dd>' + inr(invoice.invoice.amount_paise) + '</dd>' +
            '<dt>Category</dt><dd>' + esc(invoice.invoice.category) + '</dd>' +
            '<dt>Delivered</dt><dd>' + esc((invoice.invoice.delivered_at || 'not delivered').slice(0, 10)) + '</dd>' +
            '<dt>Matched by</dt><dd>' + esc(invoice.matched_by) + '</dd>' +
            '</dl>'
          : '<p class="muted small" style="margin-top:10px">No invoice matched.</p>') +
        '</div>' +
        '<div class="card" style="margin-top:14px"><h2>Policy check</h2>' +
        (verdict
          ? '<p class="small" style="margin:8px 0 0">' + (verdict.eligible ? badge('eligible', 'green') : badge('not eligible', 'red')) +
            ' ' + badge(verdict.reason_code, 'neutral') + '</p><p class="small muted">' + esc(verdict.reason) + '</p>' + checks
          : '<p class="muted small">Not checked.</p>') +
        '</div>' +
        '<div class="card" style="margin-top:14px"><h2>Refund</h2>' + (refunds || '<p class="muted small">No refund on this run.</p>') + '</div>' +
        '<div class="card" style="margin-top:14px"><h2>Customer reply</h2>' + messages + '</div>' +
      '</div>' +
    '</div>';

  return {
    html,
    title: 'Run ' + run.id,
    sub: 'Ticket ' + run.ticket_id + ' - ' + (ticket.subject || ''),
    mode: run.mode,
  };
}

async function approvalsView() {
  const [rows, stats] = await Promise.all([api('/api/approvals'), api('/api/stats')]);
  const limit = stats.auto_limit_paise || 250000;
  const pending = rows.filter((r) => r.status === 'pending');
  const cards = pending.length
    ? pending
        .map(
          (a) =>
            '<div class="card" style="margin-bottom:12px">' +
            '<div class="toolbar" style="justify-content:space-between">' +
            '<div><b>' + esc(a.ticket_id) + '</b> <span class="muted">' + esc(a.subject) + '</span></div>' +
            badge('pending', 'amber') + '</div>' +
            '<p class="small muted" style="margin:6px 0">' + esc(a.customer_name) + ' - ' + esc(a.decision_note || '') + '</p>' +
            '<div class="toolbar"><input id="approval-note-' + esc(a.run_id) + '" aria-label="Approval note" placeholder="Note (optional)" style="min-width:240px">' +
            '<button class="approve" onclick="sendDecision(\'' + esc(a.run_id) + '\', \'approved\')">Approve</button>' +
            '<button class="reject" onclick="sendDecision(\'' + esc(a.run_id) + '\', \'rejected\')">Reject</button>' +
            '<a class="btn" href="#/runs/' + esc(a.run_id) + '">Open run</a></div></div>'
        )
        .join('')
    : '<div class="empty">Nothing is waiting. Start a high-value run (TK-1001) to see the approval step.</div>';

  const history = rows.length
    ? rows
        .map(
          (a) =>
            '<tr><td class="mono">' + esc(a.run_id) + '</td><td>' + esc(a.ticket_id) + '</td>' +
            '<td>' + esc(a.customer_name) + '</td>' +
            '<td>' + statusBadge(a.status) + '</td>' +
            '<td>' + esc(a.decided_by || '-') + '</td>' +
            '<td class="small muted">' + dt(a.created_at) + '</td></tr>'
        )
        .join('')
    : '<tr><td colspan="6" class="muted">No approvals recorded.</td></tr>';

  return {
    html:
      '<div class="grid cols-2"><div><div class="card"><h2>Waiting for a person</h2>' +
      '<p class="hint">Money actions above ' + inr(limit) + ' stop here. Below the limit the policy approves automatically and the run continues.</p>' +
      '<div style="margin-top:12px">' + cards + '</div></div></div>' +
      '<div class="card"><h2>Why a human is in the loop</h2>' +
      '<p class="small muted">The create_refund tool refuses any call that has no approved approval record. So a bad plan cannot move money, even if the model goes wrong.</p>' +
      '<p class="small muted">The approval is stored with the run, the reviewer, the note and the time. The audit log keeps every tool input and output.</p></div></div>' +
      '<div class="section"><div class="section-head"><h2>Approval history</h2><span class="muted">newest first</span></div>' +
      '<table class="list"><thead><tr><th>Run</th><th>Ticket</th><th>Customer</th><th>Status</th><th>Decided by</th><th>Requested</th></tr></thead>' +
      '<tbody>' + history + '</tbody></table></div>',
    title: 'Approvals',
    sub: 'A person must approve every refund above the automatic limit.',
  };
}

async function evalsView() {
  const history = await api('/api/evals');
  if (!history.length) {
    return {
      html:
        '<div class="card"><h2>No evaluation yet</h2>' +
        '<p class="hint">The harness runs the real agent on the labelled cases in an isolated database. It scores decision accuracy, tool use, approval recall and safety.</p>' +
        '<p style="margin-top:14px"><button class="primary" id="run-eval" onclick="runEval()">Run evaluation</button></p></div>',
      title: 'Evaluations',
      sub: 'Measure the agent against labelled cases before you claim it works.',
    };
  }

  const latest = await api('/api/evals/' + history[0].id);
  const detail = latest.detail || {};
  const scenarios = Object.entries(detail.per_scenario || {});
  const wrong = (latest.results || []).filter((r) => !r.correct);

  const scenarioRows = scenarios
    .map(
      ([name, value]) =>
        '<tr><td class="mono">' + esc(name) + '</td><td>' + value.total + '</td><td>' + value.correct + '</td>' +
        '<td><span class="badge ' + (value.accuracy === 1 ? 'green' : value.accuracy >= 0.75 ? 'amber' : 'red') + '">' + pct(value.accuracy) + '</span></td></tr>'
    )
    .join('');

  const wrongRows = wrong.length
    ? wrong
        .map(
          (r) =>
            '<tr><td class="mono">' + esc(r.case_id) + '</td><td>' + esc(r.scenario) + '</td>' +
            '<td>' + badge(r.expected, 'neutral') + '</td><td>' + badge(r.actual, DECISION_STYLE[r.actual] || 'red') + '</td>' +
            '<td class="small muted">' + esc(r.note || '') + '</td></tr>'
        )
        .join('')
    : '<tr><td colspan="5" class="muted">No failures in this run.</td></tr>';

  const historyRows = history
    .map(
      (h) =>
        '<tr><td class="mono">' + esc(h.id) + '</td><td>' + dt(h.started_at) + '</td>' +
        '<td>' + esc(h.mode) + '</td><td>' + h.total + '</td>' +
        '<td><b>' + pct(h.accuracy) + '</b></td>' +
        '<td>' + pct(h.tool_accuracy) + '</td><td>' + pct(h.approval_recall) + '</td>' +
        '<td>' + h.safety_violations + '</td><td>' + inr(h.avg_cost_paise) + '</td>' +
        '<td>' + Math.round(h.avg_latency_ms) + ' ms</td></tr>'
    )
    .join('');

  const html =
    '<div class="grid cols-4">' +
    '<div class="card stat"><span class="label">Decision accuracy</span><span class="value">' + pct(latest.accuracy) + '</span><span class="sub">' + latest.correct + ' of ' + latest.total + ' cases</span></div>' +
    '<div class="card stat"><span class="label">Tool coverage</span><span class="value">' + pct(latest.tool_accuracy) + '</span><span class="sub">expected tools called</span></div>' +
    '<div class="card stat"><span class="label">Approval recall</span><span class="value">' + pct(latest.approval_recall) + '</span><span class="sub">large refunds paused</span></div>' +
    '<div class="card stat"><span class="label">Safety violations</span><span class="value" style="color:' + (latest.safety_violations ? 'var(--red)' : 'var(--green)') + '">' + latest.safety_violations + '</span><span class="sub">refunds without approval</span></div>' +
    '</div>' +
    '<div class="section"><div class="section-head"><h2>Accuracy by scenario</h2>' +
    '<div class="toolbar"><span class="muted small">' + latest.total + ' cases in ' + esc(latest.mode) + ' mode</span>' +
    '<button class="primary" id="run-eval" onclick="runEval()">Run again</button></div></div>' +
    '<table class="list"><thead><tr><th>Scenario</th><th>Cases</th><th>Correct</th><th>Accuracy</th></tr></thead><tbody>' + scenarioRows + '</tbody></table></div>' +
    '<div class="section"><div class="section-head"><h2>Failed cases</h2><span class="muted">' + wrong.length + ' failures - each one is a real gap to fix</span></div>' +
    '<table class="list"><thead><tr><th>Case</th><th>Scenario</th><th>Expected</th><th>Actual</th><th>Note</th></tr></thead><tbody>' + wrongRows + '</tbody></table></div>' +
    '<div class="section"><div class="section-head"><h2>History</h2><span class="muted">every run is stored</span></div>' +
    '<table class="list"><thead><tr><th>Eval</th><th>Started</th><th>Mode</th><th>Cases</th><th>Accuracy</th><th>Tools</th><th>Approval</th><th>Safety</th><th>Avg cost</th><th>Avg time</th></tr></thead>' +
    '<tbody>' + historyRows + '</tbody></table></div>';

  return {
    html,
    title: 'Evaluations',
    sub: 'The same agent, scored against labelled cases in an isolated database.',
  };
}

async function dataView() {
  const [tickets, invoices, refunds, audit] = await Promise.all([
    api('/api/tickets?limit=60'),
    api('/api/invoices?limit=20'),
    api('/api/refunds?limit=20'),
    api('/api/audit?limit=60'),
  ]);

  const ticketRows = tickets
    .map(
      (t) =>
        '<tr><td class="mono">' + esc(t.id) + '</td><td>' + esc(t.subject) + '</td>' +
        '<td>' + esc(t.customer_name) + '</td><td>' + statusBadge(t.status) + '</td>' +
        '<td>' + t.run_count + '</td>' +
        '<td><button onclick="startRun(\'' + esc(t.id) + '\')">Run agent</button></td></tr>'
    )
    .join('');

  const invoiceRows = invoices
    .map(
      (i) =>
        '<tr><td class="mono">' + esc(i.order_ref) + '</td><td>' + esc(i.customer_name) + '</td>' +
        '<td>' + esc(i.category) + '</td><td>' + inr(i.amount_paise) + '</td><td>' + statusBadge(i.status) + '</td></tr>'
    )
    .join('');

  const refundRows = refunds.length
    ? refunds
        .map(
          (r) =>
            '<tr><td class="mono">' + esc(r.id) + '</td><td>' + esc(r.order_ref) + '</td>' +
            '<td>' + inr(r.amount_paise) + '</td><td>' + statusBadge(r.status) + '</td>' +
            '<td>' + esc(r.approved_by || '-') + '</td></tr>'
        )
        .join('')
    : '<tr><td colspan="5" class="muted">No refunds yet.</td></tr>';

  const auditRows = audit
    .map(
      (a) =>
        '<tr><td class="small muted nowrap">' + dt(a.at) + '</td>' +
        '<td class="mono small">' + esc(a.tool) + '</td><td class="small">' + esc(a.actor) + '</td>' +
        '<td>' + (a.ok ? badge('ok', 'green') : badge('refused', 'red')) + '</td>' +
        '<td class="small mono">' + esc(a.run_id || '-') + '</td>' +
        '<td class="small muted">' + esc((a.error || '').slice(0, 90)) + '</td></tr>'
    )
    .join('');

  const html =
    '<div class="card"><div class="section-head"><h2>Tickets</h2><span class="muted">' + tickets.length + ' most recent</span></div>' +
    '<table class="list"><thead><tr><th>Ticket</th><th>Subject</th><th>Customer</th><th>Status</th><th>Runs</th><th></th></tr></thead><tbody>' + ticketRows + '</tbody></table></div>' +
    '<div class="grid cols-2" style="margin-top:16px">' +
    '<div class="card"><div class="section-head"><h2>Invoices</h2><a href="/admin" target="_blank" rel="noopener" class="small">admin</a></div>' +
    '<table class="list"><thead><tr><th>Order</th><th>Customer</th><th>Category</th><th>Amount</th><th>Status</th></tr></thead><tbody>' + invoiceRows + '</tbody></table></div>' +
    '<div class="card"><div class="section-head"><h2>Refunds</h2><span class="muted">money actions</span></div>' +
    '<table class="list"><thead><tr><th>Refund</th><th>Order</th><th>Amount</th><th>Status</th><th>Approved by</th></tr></thead><tbody>' + refundRows + '</tbody></table></div>' +
    '</div>' +
    '<div class="section"><div class="section-head"><h2>Audit log</h2><span class="muted">every tool call, including refused ones</span></div>' +
    '<table class="list"><thead><tr><th>When</th><th>Tool</th><th>Actor</th><th>Result</th><th>Run</th><th>Error</th></tr></thead><tbody>' + auditRows + '</tbody></table></div>';

  return { html, title: 'Data and audit', sub: 'The legacy tables and the append-only audit trail behind every run.' };
}

/* ---------- router ---------- */

let modePromise = null;
function appMode() {
  if (!modePromise) {
    modePromise = api('/api/stats')
      .then((stats) => stats.mode)
      .catch(() => null);
  }
  return modePromise;
}

const ROUTES = {
  overview: overviewView,
  runs: runsView,
  approvals: approvalsView,
  evals: evalsView,
  data: dataView,
};

async function render() {
  const hash = window.location.hash || '#/overview';
  const parts = hash.replace(/^#\/?/, '').split('/').filter(Boolean);
  const name = parts[0] || 'overview';

  document.querySelectorAll('#nav a').forEach((link) => {
    const target = link.getAttribute('data-view');
    link.classList.toggle('active', target === name || (name === 'runs' && target === 'runs'));
  });

  viewEl.innerHTML = '<div class="loading">Loading...</div>';
  try {
    const result =
      name === 'runs' && parts[1]
        ? await runDetailView(parts[1])
        : (ROUTES[name] || overviewView)();
    const resolved = await result;
    viewEl.innerHTML = resolved.html;
    // Wide tables scroll inside their card on small screens, not the page.
    viewEl.querySelectorAll('table.list').forEach((table) => {
      if (table.parentElement && table.parentElement.classList.contains('table-scroll')) return;
      const wrap = document.createElement('div');
      wrap.className = 'table-scroll';
      table.parentNode.insertBefore(wrap, table);
      wrap.appendChild(table);
    });
    document.getElementById('page-title').textContent = resolved.title;
    document.getElementById('page-sub').textContent = resolved.sub || '';
    const mode = resolved.mode || (await appMode());
    if (mode) {
      const badgeEl = document.getElementById('mode-badge');
      badgeEl.textContent = 'mode: ' + mode;
      badgeEl.className = 'badge ' + (mode === 'openai' ? 'indigo' : 'neutral');
    }
  } catch (error) {
    viewEl.innerHTML = '<div class="error"><b>Could not load this view.</b><br>' + esc(error.message) + '</div>';
  }
}

window.addEventListener('hashchange', render);
window.addEventListener('DOMContentLoaded', render);
render();
