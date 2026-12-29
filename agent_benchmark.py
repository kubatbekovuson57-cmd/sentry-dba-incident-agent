import os
import re
import time
import json
import argparse
import concurrent.futures
import sentry_sdk
from google import genai
from google.genai import types
from google.genai.errors import ServerError

# Initialize Sentry SDK with 100% trace sampling for Agent Observability
sentry_sdk.init(
    dsn=os.getenv("SENTRY_DSN", ""),
    traces_sample_rate=1.0,
)

client = genai.Client(api_key=os.getenv("GEMINI_API_KEY"))

# Configurable model fallback chain
DEFAULT_MODELS = "gemini-2.5-flash,gemini-2.5-pro"
MODELS_CHAIN = [
    m.strip() for m in os.getenv("GEMINI_MODELS", DEFAULT_MODELS).split(",") if m.strip()
]

# --- DETERMINISTIC GUARDRAILS & REAL INPUT COMPRESSION ---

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
    if "DROP TABLE" in text_upper or "TRUNCATE " in text_upper:
        risks.append("CRITICAL: Destructive DDL (DROP/TRUNCATE)")
    return risks or ["OK"]


def _flatten_json_value(val, max_len: int = 320) -> str:
    """Flattens nested dicts/lists into compact pipe/semicolon text without JSON syntax overhead."""
    if val is None:
        return ""
    if isinstance(val, (int, float, bool)):
        return str(val)
    if isinstance(val, str):
        cleaned = re.sub(r"\s+", " ", val).strip()
        return cleaned[:max_len]
    if isinstance(val, list):
        parts = [_flatten_json_value(x, max_len=140) for x in val[:10]]
        return ";".join(p for p in parts if p)[:max_len]
    if isinstance(val, dict):
        parts = []
        for k, v in val.items():
            flat_v = _flatten_json_value(v, max_len=140)
            if flat_v:
                parts.append(f"{k}={flat_v}")
        return ";".join(parts)[:max_len]
    return str(val)[:max_len]


def compress_json_records_for_llm(records: list) -> str:
    """
    Transparent JSON-to-Compact-Pipe adapter:
    Converts a list of JSON objects into a flat pipe-delimited table,
    eliminating repeated keys, braces, quotes, and whitespace.
    """
    if not records:
        return "EMPTY_RECORDS"

    normalized = [r if isinstance(r, dict) else {"value": r} for r in records]
    all_keys = []
    seen = set()
    for item in normalized:
        for k in item.keys():
            if k not in seen:
                seen.add(k)
                all_keys.append(k)

    header = "|".join(k.upper() for k in all_keys)
    lines = [header]
    for item in normalized:
        row = [_flatten_json_value(item.get(k, "")) for k in all_keys]
        lines.append("|".join(row))
    return "\n".join(lines)


def compress_real_payload(raw_text: str) -> tuple[str, dict]:
    """
    Real compression pipeline for user-supplied files or inline inputs:
    1. If valid JSON (dict or list), extracts records and converts to pipe-delimited wire format.
    2. If raw SQL or EXPLAIN (ANALYZE, BUFFERS), strips comments, blank lines, and redundant whitespace.
    Returns (compressed_text, stats_dict).
    """
    original_chars = len(raw_text)
    stripped = raw_text.strip()
    input_format = "raw_sql_or_explain"

    try:
        parsed = json.loads(stripped)
        input_format = "json"
        if isinstance(parsed, list):
            records = parsed
        elif isinstance(parsed, dict):
            for wrapper_key in ("events", "queries", "records", "spans", "items", "data"):
                if isinstance(parsed.get(wrapper_key), list):
                    records = parsed[wrapper_key]
                    break
            else:
                records = [parsed]
        else:
            records = [{"value": parsed}]

        for rec in records:
            if isinstance(rec, dict) and "static_audit" not in rec:
                rec["static_audit"] = ";".join(check_sql_safety_and_plan(json.dumps(rec)))

        compressed = compress_json_records_for_llm(records)
    except (json.JSONDecodeError, TypeError):
        audit = ";".join(check_sql_safety_and_plan(stripped))
        lines = []
        for line in stripped.splitlines():
            line_no_comment = re.sub(r"--.*$", "", line).strip()
            if line_no_comment:
                lines.append(re.sub(r"\s+", " ", line_no_comment))
        compact_body = "\n".join(lines)
        compressed = f"STATIC_AUDIT:{audit}\n{compact_body}"

    compressed = compressed[:3500]
    compressed_chars = len(compressed)
    saved_pct = round(max(0.0, (1.0 - (compressed_chars / max(1, original_chars))) * 100.0), 1)

    stats = {
        "input_format": input_format,
        "original_chars": original_chars,
        "compressed_chars": compressed_chars,
        "char_reduction_pct": saved_pct,
    }
    return compressed, stats


# --- TOOLS ---

def investigate_db_bottlenecks_batch(threshold_ms: int = 500) -> str:
    """Built-in demo benchmark: parallel batch collection with JSON-to-pipe compression."""
    with sentry_sdk.start_span(
        name="tool.investigate_db_bottlenecks_batch",
        attributes={
            "sentry.op": "gen_ai.execute_tool",
            "gen_ai.tool.name": "investigate_db_bottlenecks_batch",
            "execution.mode": "demo_parallel_batch_compressed",
        },
    ):
        time.sleep(0.2)
        slow_queries = [
            {
                "id": "Q-101",
                "query": "SELECT * FROM transactions WHERE user_id = 48291 ORDER BY created_at DESC",
                "duration_ms": 4200,
            },
            {
                "id": "Q-102",
                "query": "SELECT count(*) FROM audit_logs WHERE status = 'PENDING'",
                "duration_ms": 3100,
            },
        ]
        plans = {
            "Q-101": "Seq Scan on transactions (cost=0.00..98432.10 rows=1500000). Missing index on (user_id, created_at).",
            "Q-102": "Seq Scan on audit_logs (cost=0.00..54210.00 rows=800000). Table bloat detected.",
        }

        def fetch_plan(q):
            with sentry_sdk.start_span(name=f"db.parallel_explain.{q['id']}"):
                q["execution_plan"] = plans.get(q["id"], "N/A")
                q["static_audit"] = ";".join(
                    check_sql_safety_and_plan(f"{q['query']} {q['execution_plan']}")
                )
                return q

        with concurrent.futures.ThreadPoolExecutor(max_workers=4) as executor:
            enriched_json = list(executor.map(fetch_plan, slow_queries))

        return compress_json_records_for_llm(enriched_json)


def analyze_real_explain_payload(compressed_payload: str) -> str:
    """Passes pre-compressed JSON/EXPLAIN telemetry and deterministic audit flags to the LLM."""
    with sentry_sdk.start_span(
        name="tool.analyze_real_explain_payload",
        attributes={
            "sentry.op": "gen_ai.execute_tool",
            "gen_ai.tool.name": "analyze_real_explain_payload",
        },
    ):
        return compressed_payload


# --- AGENT ---

def run_resilient_batched_agent(
    incident_prompt: str, custom_payload: str = None, output_json: bool = False
):
    run_mode = "real_input_compressed" if custom_payload else "demo_benchmark"
    compression_stats = None
    prepared_payload = None

    if custom_payload:
        prepared_payload, compression_stats = compress_real_payload(custom_payload)

    with sentry_sdk.start_span(
        name="DBA_Incident_Agent_Token_Optimized",
        attributes={
            "sentry.op": "gen_ai.invoke_agent",
            "gen_ai.agent.name": "DBA-Investigator",
            "agent.run_mode": run_mode,
        },
        parent_span=None,
    ) as root_span:
        if compression_stats:
            root_span.set_attribute("compression.input_format", compression_stats["input_format"])
            root_span.set_attribute("compression.char_reduction_pct", compression_stats["char_reduction_pct"])

        concise_rules = (
            "Respond strictly as a compact Markdown table: | ID | Root Cause | Safe Non-Blocking SQL Fix | Risk |. "
            "Use CREATE INDEX CONCURRENTLY (PG) or WITH (ONLINE = ON) (MSSQL). Zero intro or outro prose."
        )

        if prepared_payload:
            system_msg = f"Principal DBA. Call analyze_real_explain_payload once. {concise_rules}"
            tools_list = [analyze_real_explain_payload]
            final_prompt = f"{incident_prompt}\n{prepared_payload}"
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
                        llm_span.set_attribute(
                            "gen_ai.usage.input_tokens",
                            response.usage_metadata.prompt_token_count,
                        )
                        llm_span.set_attribute(
                            "gen_ai.usage.output_tokens",
                            response.usage_metadata.candidates_token_count,
                        )
                        root_span.set_attribute("total_tokens", total_tokens)

                    if output_json:
                        result_obj = {
                            "status": "ok",
                            "mode": run_mode,
                            "model": model_name,
                            "total_tokens": total_tokens,
                            "remediation_report": response.text,
                        }
                        if compression_stats:
                            result_obj["compression"] = compression_stats
                        return json.dumps(result_obj, ensure_ascii=False, indent=2)

                    header_lines = [
                        f"[Sentry Trace] Mode: {run_mode} | Model: {model_name} | Total Tokens: {total_tokens}"
                    ]
                    if compression_stats:
                        header_lines.append(
                            f"[Compression] Format: {compression_stats['input_format']} | "
                            f"{compression_stats['original_chars']} -> {compression_stats['compressed_chars']} chars "
                            f"(-{compression_stats['char_reduction_pct']}%)"
                        )
                    return "\n".join(header_lines) + "\n\n" + response.text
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
    parser = argparse.ArgumentParser(
        description="AI Database Incident Investigator with Sentry Tracing"
    )
    parser.add_argument(
        "--explain-file",
        type=str,
        help="Path to a real JSON webhook, EXPLAIN (ANALYZE, BUFFERS), or SQL file",
    )
    parser.add_argument(
        "--query",
        type=str,
        help="Inline SQL query, JSON payload, or EXPLAIN snippet to diagnose",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="Output result as standard JSON for downstream pipelines",
    )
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
        else "Run built-in demo benchmark on slow SQL batch."
    )
    print(run_resilient_batched_agent(prompt, custom_payload=payload, output_json=args.json))
    sentry_sdk.flush()
    
