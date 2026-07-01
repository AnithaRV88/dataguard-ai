"""
data_sim.py
Simulates a data pipeline: a DuckDB warehouse with an `orders` table that
gets loaded daily. Supports injecting realistic anomalies on demand so the
agent has something real to detect and fix during a live demo.

This stands in for a real Snowflake/Databricks pipeline so the whole
capstone can run locally with zero cloud setup.
"""

import duckdb
import random
import string
from datetime import datetime, timedelta

DB_PATH = "data/warehouse.duckdb"

REGIONS = ["US-WEST", "US-EAST", "US-CENTRAL", "EU", "APAC"]


def get_conn():
    import os
    dir_name = os.path.dirname(DB_PATH)
    if dir_name:
        os.makedirs(dir_name, exist_ok=True)
    return duckdb.connect(DB_PATH)


def init_db(reset: bool = False):
    """Create the orders table, baseline stats table, quarantine table,
    and incidents table. Call with reset=True to wipe and start fresh."""
    con = get_conn()
    if reset:
        con.execute("DROP TABLE IF EXISTS orders")
        con.execute("DROP TABLE IF EXISTS orders_quarantine")
        con.execute("DROP TABLE IF EXISTS pipeline_baseline")
        con.execute("DROP TABLE IF EXISTS incidents")
        con.execute("DROP TABLE IF EXISTS load_log")

    con.execute("""
        CREATE TABLE IF NOT EXISTS orders (
            order_id VARCHAR,
            customer_id VARCHAR,
            order_date TIMESTAMP,
            amount DOUBLE,
            region VARCHAR,
            customer_email VARCHAR,
            load_batch_date DATE
        )
    """)

    con.execute("""
        CREATE TABLE IF NOT EXISTS orders_quarantine (
            order_id VARCHAR,
            customer_id VARCHAR,
            order_date TIMESTAMP,
            amount DOUBLE,
            region VARCHAR,
            customer_email VARCHAR,
            load_batch_date DATE,
            quarantine_reason VARCHAR,
            quarantined_at TIMESTAMP
        )
    """)

    con.execute("""
        CREATE TABLE IF NOT EXISTS pipeline_baseline (
            metric VARCHAR,
            value DOUBLE,
            updated_at TIMESTAMP
        )
    """)

    con.execute("""
        CREATE TABLE IF NOT EXISTS incidents (
            incident_id INTEGER,
            created_at TIMESTAMP,
            severity VARCHAR,
            issue_type VARCHAR,
            summary VARCHAR,
            root_cause VARCHAR,
            action_taken VARCHAR,
            status VARCHAR
        )
    """)

    con.execute("""
        CREATE TABLE IF NOT EXISTS load_log (
            load_date DATE,
            row_count INTEGER,
            loaded_at TIMESTAMP
        )
    """)
    con.close()


def _rand_email(valid=True):
    if not valid:
        return None
    name = "".join(random.choices(string.ascii_lowercase, k=8))
    return f"{name}@example.com"


def load_daily_batch(load_date: datetime, n_rows: int = 200,
                      anomaly: str = None):
    """
    Simulates one day's pipeline load landing in the warehouse.

    anomaly:
      None            -> healthy load
      "null_spike"     -> customer_email null rate spikes to ~70%
      "schema_drift"   -> amount column silently arrives as a string-coded
                          value (simulated via out-of-range/garbage values)
      "freshness_lag"  -> this call is simply skipped by the caller;
                          included here for symmetry/documentation
    """
    con = get_conn()
    rows = []
    for i in range(n_rows):
        order_id = f"ORD-{load_date.strftime('%Y%m%d')}-{i:05d}"
        customer_id = f"CUST-{random.randint(1000, 9999)}"
        order_ts = load_date + timedelta(minutes=random.randint(0, 1439))
        amount = round(random.uniform(15, 450), 2)
        region = random.choice(REGIONS)

        valid_email = True
        if anomaly == "null_spike":
            valid_email = random.random() > 0.70  # ~70% become null
        email = _rand_email(valid_email)

        if anomaly == "schema_drift" and random.random() < 0.35:
            # simulate a bad upstream cast: amount becomes negative/garbage
            amount = -999.0

        rows.append((order_id, customer_id, order_ts, amount, region,
                      email, load_date.date()))

    con.executemany(
        """INSERT INTO orders
           (order_id, customer_id, order_date, amount, region,
            customer_email, load_batch_date)
           VALUES (?, ?, ?, ?, ?, ?, ?)""",
        rows,
    )
    con.execute(
        "INSERT INTO load_log VALUES (?, ?, ?)",
        [load_date.date(), n_rows, datetime.now()],
    )
    con.close()


def establish_baseline():
    """Run ~7 days of healthy loads and store baseline stats the agent
    will compare against later."""
    init_db(reset=True)
    start = datetime.now() - timedelta(days=8)
    for d in range(7):
        load_daily_batch(start + timedelta(days=d), n_rows=200, anomaly=None)

    con = get_conn()
    total = con.execute("SELECT COUNT(*) FROM orders").fetchone()[0]
    null_rate = con.execute(
        "SELECT SUM(CASE WHEN customer_email IS NULL THEN 1 ELSE 0 END)*1.0/COUNT(*) FROM orders"
    ).fetchone()[0]
    avg_daily_rows = con.execute(
        "SELECT AVG(row_count) FROM load_log"
    ).fetchone()[0]
    neg_amount_rate = con.execute(
        "SELECT SUM(CASE WHEN amount < 0 THEN 1 ELSE 0 END)*1.0/COUNT(*) FROM orders"
    ).fetchone()[0]

    baseline_rows = [
        ("avg_daily_row_count", avg_daily_rows, datetime.now()),
        ("baseline_null_rate_email", null_rate, datetime.now()),
        ("baseline_negative_amount_rate", neg_amount_rate, datetime.now()),
    ]
    con.execute("DELETE FROM pipeline_baseline")
    con.executemany(
        "INSERT INTO pipeline_baseline VALUES (?, ?, ?)", baseline_rows
    )
    con.close()
    return {"total_rows": total, "null_rate": null_rate,
            "avg_daily_rows": avg_daily_rows}


if __name__ == "__main__":
    stats = establish_baseline()
    print("Baseline established:", stats)
