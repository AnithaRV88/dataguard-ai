# 🛡️ DataGuard AI — An Autonomous Data Pipeline Reliability Agent

**Capstone submission for the Kaggle 5-Day AI Agents Intensive: Vibe Coding Course with Google**

## The Problem

Data engineers lose hours every week manually triaging pipeline failures:
a null-value spike breaks a downstream report, a schema change silently
corrupts a metric, a load job goes stale and nobody notices until a
stakeholder complains. Most of this triage follows the same repeatable
pattern — check what changed, compare to what's normal, decide if it's
safe to auto-fix, act, and write it up — which makes it a strong fit for
an autonomous agent rather than a human doing the same five steps by hand
every time.

## What DataGuard Does

DataGuard is an agent that watches a data warehouse table and runs a full
**detect → reason → decide → act → log** loop with no human writing the
diagnosis by hand:

1. **Detects** — pulls live pipeline metrics (row counts, null rates,
   value ranges, load freshness).
2. **Reasons** — compares current metrics against a stored healthy
   baseline to identify what's actually abnormal, not just different.
3. **Decides** — classifies the issue (null spike / schema drift /
   freshness lag) and severity, using its own judgment rather than
   hardcoded thresholds picked by a human in advance.
4. **Requests approval** — before taking any corrective action
   (quarantining rows, triggering a backfill), it must request human
   sign-off. This is a hard governance rule, not a suggestion — the agent
   cannot mutate data unilaterally.
5. **Acts** — once approved, executes the fix.
6. **Logs** — writes a permanent incident report (root cause + action
   taken), building a queryable audit trail / memory of every issue it has
   ever handled.

This is demonstrated on a simulated warehouse (DuckDB) so the whole thing
runs anywhere with no cloud account required, but the tool functions are
written to be swapped for real Snowflake/Databricks/Airflow calls with
minimal changes — the agent's reasoning loop doesn't change at all.

## Architecture

```
┌─────────────────┐      ┌──────────────────────┐      ┌────────────────┐
│  data_sim.py     │      │   agent.py            │      │  app.py         │
│  simulated       │◄────►│   Gemini agent +      │◄────►│  Streamlit UI   │
│  warehouse       │      │   function-calling     │      │  (live demo)    │
│  (DuckDB)        │      │   loop                 │      │                 │
└─────────────────┘      └──────────┬───────────┘      └────────────────┘
                                     │
                          ┌──────────▼───────────┐
                          │  agent_tools.py        │
                          │  get_pipeline_status    │
                          │  compare_to_baseline    │
                          │  request_human_approval │
                          │  quarantine_bad_rows    │
                          │  trigger_backfill       │
                          │  create_incident_report │
                          └────────────────────────┘
```

- **`data_sim.py`** — simulates a warehouse table (`orders`) with a
  healthy 7-day baseline, and can inject 3 realistic anomalies on demand
  for the demo: null spike, schema drift (invalid values), freshness lag.
- **`agent_tools.py`** — the real, executable actions the agent can take.
  Every "tool" is a genuine function against the database, not a mock —
  this is what makes it an agent rather than a chatbot describing what it
  *would* do.
- **`agent.py`** — wires a Gemini model up to those tools via function
  calling, with a system prompt that encodes the governance rule
  (approval required before mutation) and drives the multi-step reasoning
  loop.
- **`app.py`** — Streamlit dashboard to trigger anomalies and watch the
  agent's full reasoning + tool-call trace live, plus the resulting
  incident log.

## How this maps to the course

| Course day | Concept | Where it shows up here |
|---|---|---|
| Day 1 | Vibe coding | Entire project scaffolded and iterated via natural-language-driven development |
| Day 2 | Tools & interoperability | `agent_tools.py` — 6 real function-calling tools the agent chains together |
| Day 3 | Context, memory & skills | `incidents` table = persistent long-term memory the agent writes to and can be queried later; baseline comparison = working context |
| Day 4 | Quality & security | Hard-coded human-approval gate before any destructive action; agent grounded in real tool outputs, not free-floating guesses |
| Day 5 | Prototype to production | Clear separation of simulated-data layer vs. agent logic vs. UI, so swapping in real Snowflake/Airflow connections is a contained change, not a rewrite |

## Setup

```bash
git clone <your-repo-url>
cd dataguard-agent
pip install -r requirements.txt

# Get a free key at https://aistudio.google.com/apikey
export GEMINI_API_KEY=your_key_here

streamlit run app.py
```

Then in the app:
1. Click **"Reset & establish healthy baseline"** in the sidebar.
2. Pick an anomaly (e.g. `null_spike`) and click **"Run today's data load"**.
3. Click **"Run Health Check"** and watch the agent detect, reason,
   request approval, act, and log the incident — all visible in the trace.

## What's next (production path)

- Swap `data_sim.py`'s functions for real connectors (Snowflake Python
  connector, Databricks SQL, or an Airflow REST API call) — the agent and
  tool interface don't need to change.
- Replace the in-memory approval queue with a Slack-based approval flow
  (message the on-call engineer, wait for a thumbs-up reaction).
- Add more anomaly classes (volume spikes, duplicate keys, referential
  integrity breaks) as additional tools.
- Persist incidents to a real table (Snowflake/Postgres) instead of
  DuckDB so the audit trail survives across environments.

## Repo structure

```
dataguard-agent/
├── data_sim.py       # simulated warehouse + anomaly injection
├── agent_tools.py     # tools the agent can call
├── agent.py           # Gemini agent + function-calling loop
├── app.py             # Streamlit demo UI
├── requirements.txt
└── README.md
```
