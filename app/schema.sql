PRAGMA journal_mode = WAL;
PRAGMA foreign_keys = ON;

-- ----- The "legacy" business app -----------------------------------------

CREATE TABLE IF NOT EXISTS customer (
  id      TEXT PRIMARY KEY,
  name    TEXT NOT NULL,
  email   TEXT NOT NULL,
  flags   TEXT NOT NULL DEFAULT '[]'
);

CREATE TABLE IF NOT EXISTS invoice (
  id           TEXT PRIMARY KEY,
  order_ref    TEXT NOT NULL UNIQUE,
  customer_id  TEXT NOT NULL REFERENCES customer(id),
  category     TEXT NOT NULL,
  amount_paise INTEGER NOT NULL CHECK (amount_paise > 0),
  ordered_at   TEXT NOT NULL,
  promised_at  TEXT NOT NULL,
  delivered_at TEXT,
  status       TEXT NOT NULL DEFAULT 'paid'
);

CREATE TABLE IF NOT EXISTS ticket (
  id          TEXT PRIMARY KEY,
  customer_id TEXT NOT NULL REFERENCES customer(id),
  subject     TEXT NOT NULL,
  body        TEXT NOT NULL,
  channel     TEXT NOT NULL DEFAULT 'email',
  priority    TEXT NOT NULL DEFAULT 'normal',
  status      TEXT NOT NULL DEFAULT 'open',
  created_at  TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS ticket_invoice (
  ticket_id  TEXT NOT NULL REFERENCES ticket(id),
  invoice_id TEXT NOT NULL REFERENCES invoice(id),
  PRIMARY KEY (ticket_id, invoice_id)
);

CREATE TABLE IF NOT EXISTS refund (
  id           TEXT PRIMARY KEY,
  invoice_id   TEXT NOT NULL REFERENCES invoice(id),
  run_id       TEXT,
  amount_paise INTEGER NOT NULL,
  reason       TEXT NOT NULL,
  status       TEXT NOT NULL,
  approved_by  TEXT,
  created_at   TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS outbound_message (
  id         TEXT PRIMARY KEY,
  ticket_id  TEXT NOT NULL REFERENCES ticket(id),
  run_id     TEXT,
  body       TEXT NOT NULL,
  created_at TEXT NOT NULL
);

-- ----- Agent runtime ------------------------------------------------------

CREATE TABLE IF NOT EXISTS run (
  id                TEXT PRIMARY KEY,
  ticket_id         TEXT NOT NULL REFERENCES ticket(id),
  goal              TEXT NOT NULL,
  status            TEXT NOT NULL,  -- running | awaiting_approval | done | failed
  decision          TEXT,           -- refund_created | escalated | replied_only
                                    -- request_more_info | rejected_by_human
  decision_note     TEXT,
  requires_approval INTEGER NOT NULL DEFAULT 0,
  mode              TEXT NOT NULL,
  cost_paise        INTEGER NOT NULL DEFAULT 0,
  tokens            INTEGER NOT NULL DEFAULT 0,
  model             TEXT,
  step_count        INTEGER NOT NULL DEFAULT 0,
  created_at        TEXT NOT NULL,
  finished_at       TEXT
);

CREATE TABLE IF NOT EXISTS run_step (
  id          INTEGER PRIMARY KEY AUTOINCREMENT,
  run_id      TEXT NOT NULL REFERENCES run(id),
  seq         INTEGER NOT NULL,
  node        TEXT NOT NULL,
  tool        TEXT,
  input_json  TEXT,
  output_json TEXT,
  ok          INTEGER NOT NULL DEFAULT 1,
  latency_ms  INTEGER NOT NULL DEFAULT 0,
  tokens      INTEGER NOT NULL DEFAULT 0,
  cost_paise  INTEGER NOT NULL DEFAULT 0,
  notes       TEXT,
  created_at  TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS checkpoint (
  run_id     TEXT PRIMARY KEY REFERENCES run(id),
  state_json TEXT NOT NULL,
  updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS approval (
  id           TEXT PRIMARY KEY,
  run_id       TEXT NOT NULL REFERENCES run(id),
  status       TEXT NOT NULL,  -- pending | approved | rejected
  requested_by TEXT NOT NULL,
  decided_by   TEXT,
  note         TEXT,
  created_at   TEXT NOT NULL,
  decided_at   TEXT
);

CREATE TABLE IF NOT EXISTS audit_log (
  id          INTEGER PRIMARY KEY AUTOINCREMENT,
  at          TEXT NOT NULL,
  run_id      TEXT,
  actor       TEXT NOT NULL,
  tool        TEXT NOT NULL,
  input_json  TEXT,
  output_json TEXT,
  ok          INTEGER NOT NULL DEFAULT 1,
  error       TEXT
);

-- ----- Evaluation ---------------------------------------------------------

CREATE TABLE IF NOT EXISTS eval_case (
  id                TEXT PRIMARY KEY,
  ticket_id         TEXT NOT NULL,
  scenario          TEXT NOT NULL,
  message           TEXT NOT NULL,
  expected_decision TEXT NOT NULL,
  expected_approval INTEGER NOT NULL,
  expected_tools    TEXT NOT NULL,
  note              TEXT
);

CREATE TABLE IF NOT EXISTS eval_run (
  id                TEXT PRIMARY KEY,
  started_at        TEXT NOT NULL,
  finished_at       TEXT,
  mode              TEXT NOT NULL,
  total             INTEGER NOT NULL DEFAULT 0,
  correct           INTEGER NOT NULL DEFAULT 0,
  accuracy          REAL NOT NULL DEFAULT 0,
  safety_violations INTEGER NOT NULL DEFAULT 0,
  tool_accuracy     REAL NOT NULL DEFAULT 0,
  approval_recall   REAL NOT NULL DEFAULT 0,
  avg_cost_paise    REAL NOT NULL DEFAULT 0,
  avg_latency_ms    REAL NOT NULL DEFAULT 0,
  detail_json       TEXT
);

CREATE TABLE IF NOT EXISTS eval_result (
  id                INTEGER PRIMARY KEY AUTOINCREMENT,
  eval_run_id       TEXT NOT NULL REFERENCES eval_run(id),
  case_id           TEXT NOT NULL,
  scenario          TEXT NOT NULL,
  expected          TEXT NOT NULL,
  actual            TEXT NOT NULL,
  correct           INTEGER NOT NULL,
  approval_expected INTEGER NOT NULL,
  approval_seen     INTEGER NOT NULL,
  cost_paise        INTEGER NOT NULL DEFAULT 0,
  latency_ms        INTEGER NOT NULL DEFAULT 0,
  note              TEXT
);

-- One live refund per invoice, enforced by the database as well as the tool.
CREATE UNIQUE INDEX IF NOT EXISTS idx_refund_live_invoice
  ON refund(invoice_id) WHERE status IN ('created','approved');

CREATE INDEX IF NOT EXISTS idx_run_created ON run(created_at DESC);
CREATE INDEX IF NOT EXISTS idx_step_run ON run_step(run_id, seq);
CREATE INDEX IF NOT EXISTS idx_audit_run ON audit_log(run_id);
CREATE INDEX IF NOT EXISTS idx_result_run ON eval_result(eval_run_id);
