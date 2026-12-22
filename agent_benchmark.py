import os
import time
import json
import concurrent.futures
import sentry_sdk
from google import genai
from google.genai import types
from google.genai.errors import ServerError

# Initialize Sentry SDK 3.x with 100% trace sampling for Agent Observability
sentry_sdk.init(
    dsn=os.getenv("SENTRY_DSN", "https://sentry.io"),
    traces_sample_rate=1.0,
)

client = genai.Client(api_key=os.getenv("GEMINI_API_KEY"))

# --- TOOLS ---

def get_slow_queries(threshold_ms: int = 500) -> str:
    with sentry_sdk.start_span(
        name="tool.get_slow_queries",
        attributes={"sentry.op": "gen_ai.execute_tool", "gen_ai.tool.name": "get_slow_queries"},
    ):
        time.sleep(1.8)
        return json.dumps([
            {"id": "Q-101", "query": "SELECT * FROM transactions WHERE user_id = 48291 ORDER BY created_at DESC", "duration_ms": 4200},
            {"id": "Q-102", "query": "SELECT count(*) FROM audit_logs WHERE status = 'PENDING'", "duration_ms": 3100}
        ])

def analyze_execution_plan(query_id: str) -> str:
    with sentry_sdk.start_span(
        name=f"tool.analyze_plan.{query_id}",
        attributes={"sentry.op": "gen_ai.execute_tool", "gen_ai.tool.name": "analyze_execution_plan"},
    ):
        time.sleep(2.2)
        plans = {
            "Q-101": "Seq Scan on transactions (cost=0.00..98432.10 rows=1500000). Missing index on (user_id, created_at).",
            "Q-102": "Seq Scan on audit_logs (cost=0.00..54210.00 rows=800000). Table bloat detected."
        }
        return plans.get(query_id, "Query ID not found.")

def investigate_db_bottlenecks_batch(threshold_ms: int = 500) -> str:
    """Parallel batch tool to eliminate N+1 LLM round-trips and sequential DB locks."""
    with sentry_sdk.start_span(
        name="tool.investigate_db_bottlenecks_batch",
        attributes={
            "sentry.op": "gen_ai.execute_tool",
            "gen_ai.tool.name": "investigate_db_bottlenecks_batch",
            "execution.mode": "parallel_batch",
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
                return q

        with concurrent.futures.ThreadPoolExecutor(max_workers=4) as executor:
            enriched_data = list(executor.map(fetch_plan, slow_queries))

        return json.dumps(enriched_data)

# --- AGENTS ---

def run_resilient_batched_agent(incident_prompt: str):
    with sentry_sdk.start_span(
        name="DBA_Incident_Agent_v3_Parallel_Batch",
        attributes={
            "sentry.op": "gen_ai.invoke_agent",
            "gen_ai.agent.name": "DBA-Investigator-v3",
            "agent.version": "3.0-resilient-batch",
        },
        parent_span=None,
    ) as root_span:
        config = types.GenerateContentConfig(
            system_instruction=(
                "You are a Principal DBA. Call investigate_db_bottlenecks_batch(threshold_ms=500) once "
                "and provide an actionable SQL indexing & maintenance fix plan."
            ),
            tools=[investigate_db_bottlenecks_batch],
            temperature=0.1,
        )

        models_to_try = ["gemini-3.5-flash-lite", "gemini-3.5-flash-lite", "gemini-2.5-pro"]
        for attempt, model_name in enumerate(models_to_try, 1):
            try:
                with sentry_sdk.start_span(
                    name=f"gemini.chat.attempt_{attempt}",
                    attributes={
                        "sentry.op": "gen_ai.chat",
                        "gen_ai.request.model": model_name,
                        "attempt": attempt,
                    },
                ) as llm_span:
                    chat = client.chats.create(model=model_name, config=config)
                    response = chat.send_message(incident_prompt)
                    if response.usage_metadata:
                        llm_span.set_attribute("gen_ai.usage.input_tokens", response.usage_metadata.prompt_token_count)
                        llm_span.set_attribute("gen_ai.usage.output_tokens", response.usage_metadata.candidates_token_count)
                        root_span.set_attribute("total_tokens", response.usage_metadata.total_token_count)
                    return response.text
            except ServerError:
                sentry_sdk.add_breadcrumb(
                    category="llm.fallback",
                    message=f"503 High Demand on {model_name}, switching to fallback",
                    level="warning",
                )
                time.sleep(1.5)

if __name__ == "__main__":
    print(run_resilient_batched_agent("API latency spiked. Find slow SQL queries, inspect plans, and suggest fixes."))
    sentry_sdk.flush()
