"""
agent_tools.py
The tool functions exposed to the Gemini agent via function calling.
Each function is a real, executable action against the DuckDB warehouse -
not a mock. This is what makes DataGuard an *agent* rather than a chatbot:
it can inspect state and take action, not just describe things.

Day 4 (Quality & Security) guardrail baked in: any destructive or
ambiguous action routes through request_human_approval() first. The agent
is instructed in its system prompt to always call this before quarantining
data or triggering a backfill.
"""

from datetime import datetime
from data_sim import get_conn, load_daily_batch

_incident_counter = {"n": 0}
_pending_approvals = []  # simple in-memory queue the UI can render


def get_pipeline_status(table_name: str = "orders") -> dict:
    """Return current row counts, most recent load date, and null rates
    for key columns in the pipeline table."""
    con = get_conn()
    total_rows = con.execute(f"SELECT COUNT(*) FROM {table_name}").fetchone()[0]
    last_load = con.execute(
        "SELECT MAX(load_date) FROM load_log"
    ).fetchone()[0]
    null_rate_email = con.execute(
        f"SELECT SUM(CASE WHEN customer_email IS NULL THEN 1 ELSE 0 END)*1.0/COUNT(*) FROM {table_name}"
    ).fetchone()[0]
    negative_amount_rate = con.execute(
        f"SELECT SUM(CASE WHEN amount < 0 THEN 1 ELSE 0 END)*1.0/COUNT(*) FROM {table_name}"
    ).fetchone()[0]
    recent_loads = con.execute(
        "SELECT load_date, row_count FROM load_log ORDER BY load_date DESC LIMIT 5"
    ).fetchall()
    con.close()
    return {
        "total_rows": total_rows,
        "last_load_date": str(last_load),
        "days_since_last_load": (datetime.now().date() - last_load).days if last_load else None,
        "null_rate_email": round(null_rate_email or 0, 4),
        "negative_amount_rate": round(negative_amount_rate or 0, 4),
        "recent_loads": [{"date": str(d), "rows": r} for d, r in recent_loads],
    }


def compare_to_baseline() -> dict:
    """Compare current pipeline metrics to the healthy baseline established
    before the demo. Returns deltas so the agent can reason about severity."""
    con = get_conn()
    baseline = dict(con.execute(
        "SELECT metric, value FROM pipeline_baseline"
    ).fetchall())
    current = get_pipeline_status()
    con.close()
    return {
        "baseline_null_rate_email": round(baseline.get("baseline_null_rate_email", 0), 4),
        "current_null_rate_email": current["null_rate_email"],
        "baseline_negative_amount_rate": round(baseline.get("baseline_negative_amount_rate", 0), 4),
        "current_negative_amount_rate": current["negative_amount_rate"],
        "baseline_avg_daily_rows": round(baseline.get("avg_daily_row_count", 0), 1),
        "days_since_last_load": current["days_since_last_load"],
    }


def quarantine_bad_rows(reason: str) -> dict:
    """Move rows matching a known bad pattern (null email or negative
    amount) into orders_quarantine so they don't corrupt downstream
    reporting. Requires prior human approval per governance policy."""
    con = get_conn()
    if "email" in reason.lower():
        condition = "customer_email IS NULL"
    elif "amount" in reason.lower() or "negative" in reason.lower():
        condition = "amount < 0"
    else:
        condition = "customer_email IS NULL OR amount < 0"

    rows = con.execute(f"SELECT * FROM orders WHERE {condition}").fetchall()
    cols = [d[0] for d in con.description]
    n = len(rows)

    for row in rows:
        vals = list(row) + [reason, datetime.now()]
        placeholders = ", ".join(["?"] * len(vals))
        con.execute(
            f"INSERT INTO orders_quarantine VALUES ({placeholders})", vals
        )
    con.execute(f"DELETE FROM orders WHERE {condition}")
    con.close()
    return {"quarantined_rows": n, "condition_used": condition}


def trigger_backfill(days_missing: int = 1) -> dict:
    """Simulates re-running the loader for missing day(s) to resolve a
    freshness/lag issue. Requires prior human approval."""
    con = get_conn()
    last_load = con.execute("SELECT MAX(load_date) FROM load_log").fetchone()[0]
    con.close()
    from datetime import timedelta
    backfilled = []
    for i in range(1, days_missing + 1):
        d = datetime.combine(last_load, datetime.min.time()) + timedelta(days=i)
        load_daily_batch(d, n_rows=200, anomaly=None)
        backfilled.append(str(d.date()))
    return {"backfilled_dates": backfilled}


def request_human_approval(action: str, reason: str) -> dict:
    """Queue an action for human sign-off before it executes. In the demo
    UI this shows as a pending approval card. Returns a request id the
    agent should treat as 'pending' - it must not assume approval."""
    _pending_approvals.append({
        "action": action,
        "reason": reason,
        "requested_at": datetime.now().isoformat(),
        "status": "pending",
    })
    return {"status": "pending_human_review", "request_id": len(_pending_approvals) - 1}


def get_pending_approvals() -> list:
    return _pending_approvals


def approve_pending(request_id: int, approved: bool):
    if 0 <= request_id < len(_pending_approvals):
        _pending_approvals[request_id]["status"] = "approved" if approved else "rejected"
    return _pending_approvals[request_id]


def create_incident_report(issue_type: str, severity: str, summary: str,
                            root_cause: str, action_taken: str) -> dict:
    """Log a permanent incident record - this is the agent's memory of
    what happened and what it did, viewable later as an audit trail."""
    con = get_conn()
    _incident_counter["n"] += 1
    iid = _incident_counter["n"]
    con.execute(
        """INSERT INTO incidents
           (incident_id, created_at, severity, issue_type, summary,
            root_cause, action_taken, status)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
        [iid, datetime.now(), severity, issue_type, summary, root_cause,
         action_taken, "resolved"],
    )
    con.close()
    return {"incident_id": iid, "status": "logged"}


def get_incident_history() -> list:
    con = get_conn()
    rows = con.execute(
        "SELECT incident_id, created_at, severity, issue_type, summary, "
        "root_cause, action_taken FROM incidents ORDER BY incident_id DESC"
    ).fetchall()
    con.close()
    cols = ["incident_id", "created_at", "severity", "issue_type",
            "summary", "root_cause", "action_taken"]
    return [dict(zip(cols, r)) for r in rows]
