import os
import time
import json
import argparse
import concurrent.futures
import sentry_sdk
from google import genai
from google.genai import types
from google.genai.errors import ServerError

# Initialize Sentry SDK 3.x with 100% trace sampling for Agent Observability
sentry_sdk.init(
    dsn=os.getenv("SENTRY_DSN", ""),
    traces_sample_rate=1.0,
)

client = genai.Client(api_key=os.getenv("GEMINI_API_KEY"))

# Configurable model fallback chain (future-proof through 2027 without code edits)
DEFAULT_MODELS = "gemini-3.5-flash-lite,gemini-3.5-flash-lite,gemini-3.5-flash"
MODELS_CHAIN = [
    m.strip() for m in os.getenv("GEMINI_MODELS", DEFAULT_MODELS).split(",") if m.strip()
]

# --- ZERO-FRICTION JSON ADAPTER & DETERMINISTIC GUARDRAILS ---

def check_sql_safety_and_plan(raw_input: str) -> list:
    """Static pre-check before LLM reasoning to catch critical risks at zero token cost."""
    text_upper = raw_input.upper()
    risks = []
    if ("DELETE FROM" in text_upper or "UPDATE " in text_upper) and "WHERE" not in text_upper:
        risks.append("CRITICAL: Destructive DELETE/UPDATE without WHERE")
    if "SEQ SCAN" in text_upper:
        risks.append("WARNING: Full table Seq Scan detected")
    if "CREATE INDEX" in text_upper and "CONCURRENTLY" not in text_upper and "ONLINE" not in text_upper:
        risks.append("WARNING: Blocking DDL (use CONCURRENTLY / ONLINE=ON)")
    return risks or ["OK"]

def compress_json_records_for_llm(records: list) -> str:
    """
    Transparent JSON-to-Compact-Pipe adapter:
    Upstream DB/Sentry tools keep standard JSON untouched;
    we strip brackets/quotes/repeated keys right before LLM inference.
    """
    lines = ["ID|MS|QUERY|PLAN|STATIC_AUDIT"]
    for item in records:
        audit_str = ";".join(item.get("static_audit", ["OK"]))
        lines.append(
            f"{item.get('id', 'N/A')}|{item.get('duration_ms', 0)}|"
            f"{item.get('query', '')}|{item.get('execution_plan', '')}|{audit_str}"
        )
    return "\n".join(lines)

# --- TOOLS ---

def investigate_db_bottlenecks_batch(threshold_ms: int = 500) -> str:
    """Parallel batch tool with zero-friction JSON compression to minimize token overhead."""
    with sentry_sdk.start_span(
        name="tool.investigate_db_bottlenecks_batch",
        attributes={
            "sentry.op": "gen_ai.execute_tool",
            "gen_ai.tool.name": "investigate_db_bottlenecks_batch",
            "execution.mode": "parallel_batch_compressed",
        },
    ):
        time.sleep(0.5)
        slow_queries = [
            {"id": "Q-101", "query": "SELECT * FROM transactions WHERE user_id = 48291 ORDER BY created_at DESC", "duration_ms": 4200},
            {"id": "Q-102", "query": "SELECT count(*) FROM audit_logs WHERE status = 'PENDING'", "duration_ms": 3100}
        ]
        plans = {
            "Q-101": "Seq Scan on transactions (cost=0.00..98432.10 rows=1500000). Missing index on (user_id, created_at).",
            "Q-102": "Seq Scan on audit_logs (cost=0.00..54210.00 rows=800000). Table bloat detected."
        }

        def fetch_plan(q):
            with sentry_sdk.start_span(name=f"db.parallel_explain.{q['id']}"):
                time.sleep(1.0)
                q["execution_plan"] = plans.get(q["id"], "N/A")
                q["static_audit"] = check_sql_safety_and_plan(f"{q['query']} {q['execution_plan']}")
                return q

        with concurrent.futures.ThreadPoolExecutor(max_workers=4) as executor:
            enriched_json = list(executor.map(fetch_plan, slow_queries))

        return compress_json_records_for_llm(enriched_json)

def analyze_real_explain_payload(explain_text: str) -> str:
    """Analyzes a real EXPLAIN (ANALYZE, BUFFERS) output or raw SQL query."""
    with sentry_sdk.start_span(
        name="tool.analyze_real_explain_payload",
        attributes={
            "sentry.op": "gen_ai.execute_tool",
            "gen_ai.tool.name": "analyze_real_explain_payload",
        },
    ):
        audit = ";".join(check_sql_safety_and_plan(explain_text))
        return f"STATIC_AUDIT:{audit}\nPAYLOAD:\n{explain_text[:3500]}"

# --- AGENTS ---

def run_resilient_batched_agent(incident_prompt: str, custom_payload: str = None, output_json: bool = False):
    with sentry_sdk.start_span(
        name="DBA_Incident_Agent_v4_Token_Optimized",
        attributes={
            "sentry.op": "gen_ai.invoke_agent",
            "gen_ai.agent.name": "DBA-Investigator-v4",
            "agent.version": "4.0-zero-friction-compressed",
        },
        parent_span=None,
    ) as root_span:
        concise_rules = (
            "Respond strictly as a compact Markdown table: | ID | Root Cause | Safe Non-Blocking SQL Fix | Risk |. "
            "Use CREATE INDEX CONCURRENTLY (PG) or WITH (ONLINE = ON) (MSSQL). Zero intro or outro prose."
        )

        if custom_payload:
            system_msg = f"Principal DBA. Call analyze_real_explain_payload once. {concise_rules}"
            tools_list = [analyze_real_explain_payload]
            final_prompt = f"{incident_prompt}\n{custom_payload}"
        else:
            system_msg = f"Principal DBA. Call investigate_db_bottlenecks_batch(500) once. {concise_rules}"
            tools_list = [investigate_db_bottlenecks_batch]
            final_prompt = incident_prompt

        last_error = None
        for attempt, model_name in enumerate(MODELS_CHAIN, 1):
            try:
                config_kwargs = {
                    "system_instruction": system_msg,
                    "tools": tools_list,
                    "temperature": 0.1,
                }
                if "lite" not in model_name.lower():
                    config_kwargs["thinking_config"] = types.ThinkingConfig(thinking_budget=0)

                config = types.GenerateContentConfig(**config_kwargs)

                with sentry_sdk.start_span(
                    name=f"gemini.chat.attempt_{attempt}",
                    attributes={
                        "sentry.op": "gen_ai.chat",
                        "gen_ai.request.model": model_name,
                        "attempt": attempt,
                    },
                ) as llm_span:
                    chat = client.chats.create(model=model_name, config=config)
                    response = chat.send_message(final_prompt)
                    total_tokens = 0
                    if response.usage_metadata:
                        total_tokens = response.usage_metadata.total_token_count
                        llm_span.set_attribute("gen_ai.usage.input_tokens", response.usage_metadata.prompt_token_count)
                        llm_span.set_attribute("gen_ai.usage.output_tokens", response.usage_metadata.candidates_token_count)
                        root_span.set_attribute("total_tokens", total_tokens)
                        if not output_json:
                            print(f"[Sentry Trace] Model: {model_name} | Total Tokens: {total_tokens}")

                    if output_json:
                        return json.dumps({
                            "status": "ok",
                            "model": model_name,
                            "total_tokens": total_tokens,
                            "remediation_report": response.text
                        }, ensure_ascii=False, indent=2)
                    return response.text
            except ServerError as exc:
                last_error = exc
                sentry_sdk.add_breadcrumb(
                    category="llm.fallback",
                    message=f"503 High Demand on {model_name}, switching to fallback",
                    level="warning",
                )
                time.sleep(1.5)
        raise RuntimeError(f"All models in fallback chain failed: {last_error}")

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="AI Database Incident Investigator with Sentry Tracing")
    parser.add_argument("--explain-file", type=str, help="Path to a real EXPLAIN (ANALYZE, BUFFERS) or SQL file")
    parser.add_argument("--query", type=str, help="Inline SQL query or EXPLAIN snippet to diagnose")
    parser.add_argument("--json", action="store_true", help="Output result as standard JSON for downstream pipelines")
    args = parser.parse_args()

    payload = None
    if args.explain_file:
        with open(args.explain_file, "r", encoding="utf-8") as f:
            payload = f.read()
    elif args.query:
        payload = args.query

    prompt = (
        "Audit SQL workload and return non-blocking fix."
        if payload
        else "Diagnose slow SQL batch."
    )
    print(run_resilient_batched_agent(prompt, custom_payload=payload, output_json=args.json))
    sentry_sdk.flush()
