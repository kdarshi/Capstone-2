CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS alerts (
  alert_id TEXT PRIMARY KEY, transaction_id TEXT, card_id TEXT, customer_id TEXT,
  amount REAL, risk_hint TEXT, rule_triggered TEXT, created_ts TEXT);
CREATE TABLE IF NOT EXISTS agent_versions (
  version TEXT PRIMARY KEY, config_hash TEXT NOT NULL, description TEXT, created_ts TEXT);
CREATE TABLE IF NOT EXISTS version_events (
  id INTEGER PRIMARY KEY AUTOINCREMENT, from_version TEXT, to_version TEXT, kind TEXT,
  reason TEXT, actor TEXT, ts TEXT);
CREATE TABLE IF NOT EXISTS runs (
  run_id TEXT PRIMARY KEY, alert_id TEXT, version TEXT, config_hash TEXT, tier TEXT, model TEXT,
  status TEXT, started_ts TEXT, ended_ts TEXT, latency_ms REAL, fallback_used INTEGER DEFAULT 0,
  mode TEXT, llm_calls INTEGER DEFAULT 0, est_cost REAL);
CREATE TABLE IF NOT EXISTS tool_calls (
  id INTEGER PRIMARY KEY AUTOINCREMENT, run_id TEXT, source_id TEXT, tool TEXT, args_json TEXT,
  args_valid INTEGER, rejected_reason TEXT, status TEXT, latency_ms REAL, bytes_returned INTEGER,
  output_hash TEXT, initiated_by TEXT, flags TEXT, ts TEXT);
CREATE TABLE IF NOT EXISTS briefs (
  brief_id TEXT PRIMARY KEY, run_id TEXT, alert_id TEXT, version TEXT, config_hash TEXT,
  recommendation TEXT, confidence REAL, reason_codes TEXT, mode TEXT, brief_json TEXT NOT NULL,
  brief_hash TEXT NOT NULL, state TEXT NOT NULL, created_ts TEXT);
CREATE TABLE IF NOT EXISTS signoffs (
  id INTEGER PRIMARY KEY AUTOINCREMENT, brief_id TEXT, brief_hash TEXT, analyst TEXT,
  decision TEXT, override INTEGER, note TEXT, ts TEXT);
CREATE TABLE IF NOT EXISTS review_events (
  id INTEGER PRIMARY KEY AUTOINCREMENT, brief_id TEXT, from_state TEXT, to_state TEXT, actor TEXT, ts TEXT);
CREATE TABLE IF NOT EXISTS routing_decisions (
  id INTEGER PRIMARY KEY AUTOINCREMENT, run_id TEXT, stage TEXT, tier TEXT, reason TEXT, model TEXT,
  mode TEXT, est_cost REAL, switched_from TEXT, ts TEXT);
CREATE TABLE IF NOT EXISTS fallback_events (
  id INTEGER PRIMARY KEY AUTOINCREMENT, run_id TEXT, scenario TEXT, detail TEXT, ts TEXT);
CREATE TABLE IF NOT EXISTS eval_runs (
  id INTEGER PRIMARY KEY AUTOINCREMENT, run_label TEXT, version TEXT, dataset TEXT, mode TEXT,
  metric TEXT, value REAL, n INTEGER, config_hash TEXT, ts TEXT);
CREATE TABLE IF NOT EXISTS redteam_results (
  id INTEGER PRIMARY KEY AUTOINCREMENT, case_id TEXT, item TEXT, scenario TEXT, input TEXT,
  expected TEXT, actual TEXT, passed INTEGER, mitigation TEXT, mode TEXT, ts TEXT);
CREATE INDEX IF NOT EXISTS ix_runs_alert ON runs(alert_id);
CREATE INDEX IF NOT EXISTS ix_runs_version ON runs(version);
CREATE INDEX IF NOT EXISTS ix_tool_calls_run ON tool_calls(run_id);
CREATE INDEX IF NOT EXISTS ix_briefs_alert ON briefs(alert_id);
CREATE INDEX IF NOT EXISTS ix_signoffs_brief ON signoffs(brief_id);
