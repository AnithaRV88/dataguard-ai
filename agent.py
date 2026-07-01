"""
agent.py
The DataGuard agent itself: a Gemini model wired up with function-calling
tools from agent_tools.py. Given a natural-language trigger ("run the daily
health check"), it autonomously:
  1. Inspects pipeline state
  2. Compares against baseline to detect anomalies
  3. Reasons about likely root cause
  4. Requests human approval before any destructive/corrective action
  5. Executes the approved action
  6. Logs an incident report (its memory)

This is the "reason -> decide -> act -> log" loop referenced in the
project writeup, and maps to Day 2 (tools), Day 3 (memory/context),
and Day 4 (guardrails) of the course.

Run: set GEMINI_API_KEY in your environment, then:
    python agent.py
"""

import os
import json
import google.generativeai as genai

import agent_tools as tools

SYSTEM_PROMPT = """You are DataGuard, an autonomous data pipeline reliability
agent. You monitor a data warehouse table called `orders` and are responsible
for detecting and resolving data quality incidents.

Your loop, every time you are triggered:
1. Call get_pipeline_status to see current state.
2. Call compare_to_baseline to see how far current metrics have drifted
   from the known-healthy baseline.
3. Diagnose: decide if there is an issue (null spike, schema drift /
   invalid values, or freshness lag), and how severe it is
   (low / medium / high).
4. If there IS an issue requiring a corrective action (quarantining rows
   or triggering a backfill), you MUST call request_human_approval first,
   explaining the action and why. Do NOT call quarantine_bad_rows or
   trigger_backfill directly without first requesting approval - this is a
   hard governance rule, not a suggestion.
5. Once approval is granted (you will be told the outcome), execute the
   approved action.
6. Always finish by calling create_incident_report to log what you found,
   why you believe it happened (root cause), and what you did about it -
   even if no action was needed (log it as low severity, action_taken
   'monitored, no action required').

Be concise and concrete in your reasoning. Ground every claim in the actual
numbers returned by your tools - never guess at metrics.
"""

FUNCTION_DECLARATIONS = [
    tools.get_pipeline_status,
    tools.compare_to_baseline,
    tools.request_human_approval,
    tools.quarantine_bad_rows,
    tools.trigger_backfill,
    tools.create_incident_report,
]


def build_model():
    api_key = os.environ.get("GEMINI_API_KEY")
    if not api_key:
        raise RuntimeError(
            "Set GEMINI_API_KEY in your environment (get one free at "
            "https://aistudio.google.com/apikey)"
        )
    genai.configure(api_key=api_key)
    model = genai.GenerativeModel(
        model_name="gemini-2.0-flash",
        system_instruction=SYSTEM_PROMPT,
        tools=FUNCTION_DECLARATIONS,
    )
    return model


def run_health_check(auto_approve: bool = True, trace_callback=None):
    """
    Runs one full agent cycle. Returns a trace (list of steps) so the
    Streamlit UI can render the agent's reasoning + tool calls live.

    auto_approve: for demo purposes, automatically approves pending
    actions after the agent requests them (simulates a human clicking
    'approve' in the UI). Set to False if you want to gate manually
    via the Streamlit approval queue instead.
    """
    model = build_model()
    chat = model.start_chat(enable_automatic_function_calling=False)
    trace = []

    def log(step_type, content):
        entry = {"type": step_type, "content": content}
        trace.append(entry)
        if trace_callback:
            trace_callback(entry)

    response = chat.send_message(
        "Run your daily pipeline health check now on the `orders` table."
    )

    # Manual function-calling loop so we can log every step and enforce
    # the human-approval gate transparently.
    max_turns = 10
    for _ in range(max_turns):
        candidate = response.candidates[0]
        function_calls = [
            part.function_call
            for part in candidate.content.parts
            if part.function_call
        ]
        text_parts = [
            part.text for part in candidate.content.parts if part.text
        ]
        for t in text_parts:
            if t.strip():
                log("reasoning", t.strip())

        if not function_calls:
            break

        function_responses = []
        for fc in function_calls:
            fn_name = fc.name
            fn_args = dict(fc.args)
            log("tool_call", {"name": fn_name, "args": fn_args})

            fn = getattr(tools, fn_name, None)
            if fn is None:
                result = {"error": f"unknown tool {fn_name}"}
            else:
                result = fn(**fn_args)
                # demo convenience: auto-approve so the loop completes
                # end-to-end without blocking on a UI click
                if fn_name == "request_human_approval" and auto_approve:
                    rid = result["request_id"]
                    tools.approve_pending(rid, True)
                    result["status"] = "approved (auto-approved for demo)"

            log("tool_result", {"name": fn_name, "result": result})
            function_responses.append(
                genai.protos.Part(
                    function_response=genai.protos.FunctionResponse(
                        name=fn_name, response={"result": json.dumps(result, default=str)}
                    )
                )
            )

        response = chat.send_message(
            genai.protos.Content(parts=function_responses)
        )

    return trace


if __name__ == "__main__":
    for step in run_health_check():
        print(step)
