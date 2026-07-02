"""
app.py
Streamlit dashboard for DataGuard AI. This is what you screen-record for
your submission video: inject an anomaly, click "Run Health Check", and
watch the agent detect -> reason -> request approval -> act -> log, with
its full trace visible.

Run:
    export GEMINI_API_KEY=your_key_here
    streamlit run app.py
"""

import streamlit as st
from datetime import datetime

import data_sim
import agent_tools as tools
from agent import run_health_check

st.set_page_config(page_title="DataGuard AI", page_icon="🛡️", layout="wide")

# Ensure tables exist on every fresh app load (e.g. first visit on Streamlit
# Cloud, where there's no pre-existing .duckdb file). This is safe to call
# every time - it only creates tables if they're missing, it doesn't wipe
# existing data.
data_sim.init_db(reset=False)

st.title("🛡️ DataGuard AI")
st.caption("An autonomous agent that monitors, diagnoses, and repairs data pipeline incidents.")

# ---- Sidebar: pipeline controls (simulate the "upstream world") ----
with st.sidebar:
    st.header("Pipeline Simulator")
    st.write("This stands in for a real Snowflake/Databricks warehouse so the demo runs anywhere.")

    if st.button("🔄 Reset & establish healthy baseline (7 days)"):
        stats = data_sim.establish_baseline()
        st.success(f"Baseline established: {stats['total_rows']} rows loaded across 7 days.")

    st.divider()
    st.subheader("Inject today's load")
    anomaly = st.selectbox(
        "Anomaly to simulate",
        ["none (healthy load)", "null_spike", "schema_drift", "freshness_lag (skip load)"],
    )
    if st.button("📥 Run today's data load"):
        today = datetime.now()
        if anomaly == "freshness_lag (skip load)":
            st.warning("Skipped today's load on purpose — freshness lag now present.")
        else:
            a = None if anomaly == "none (healthy load)" else anomaly
            data_sim.load_daily_batch(today, n_rows=200, anomaly=a)
            st.success(f"Loaded today's batch with anomaly = {a}")

# ---- Main: current pipeline status ----
col1, col2 = st.columns([1, 1])

with col1:
    st.subheader("📊 Current Pipeline Status")
    try:
        status = tools.get_pipeline_status()
        st.metric("Total rows in `orders`", status["total_rows"])
        st.metric("Days since last load", status["days_since_last_load"])
        st.metric("Null rate — customer_email", f"{status['null_rate_email']*100:.1f}%")
        st.metric("Negative amount rate", f"{status['negative_amount_rate']*100:.1f}%")
    except Exception:
        st.info("No pipeline yet — click 'Reset & establish healthy baseline' in the sidebar first.")

with col2:
    st.subheader("🗄️ Quarantine")
    con = data_sim.get_conn()
    try:
        q_count = con.execute("SELECT COUNT(*) FROM orders_quarantine").fetchone()[0]
        st.metric("Rows currently quarantined", q_count)
    except Exception:
        q_count = 0
    con.close()

st.divider()

# ---- Run the agent ----
st.subheader("🤖 Run DataGuard Agent")
if st.button("▶️ Run Health Check", type="primary"):
    trace_area = st.container()
    with trace_area:
        st.write("**Agent trace:**")
        placeholder = st.empty()
        steps_rendered = []

        def render(entry):
            if entry["type"] == "reasoning":
                steps_rendered.append(f"🧠 **Reasoning:** {entry['content']}")
            elif entry["type"] == "tool_call":
                steps_rendered.append(
                    f"🔧 **Calling tool:** `{entry['content']['name']}`"
                    f"({entry['content']['args']})"
                )
            elif entry["type"] == "tool_result":
                steps_rendered.append(
                    f"✅ **Result from** `{entry['content']['name']}`: "
                    f"{entry['content']['result']}"
                )
            placeholder.markdown("\n\n".join(steps_rendered))

        try:
            run_health_check(auto_approve=True, trace_callback=render)
            st.success("Health check complete — see incident log below.")
        except RuntimeError as e:
            st.error(str(e))

st.divider()

# ---- Incident history (agent's memory / audit trail) ----
st.subheader("📋 Incident History (Agent Memory)")
try:
    incidents = tools.get_incident_history()
except Exception as e:
    incidents = []
    st.warning(f"Could not load incident history yet: {e}")

if incidents:
    st.dataframe(incidents, use_container_width=True)
else:
    st.info("No incidents logged yet. Run a health check above.")
