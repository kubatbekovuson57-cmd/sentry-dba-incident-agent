# 🛡 AI Database Incident Investigator (Sentry Agent Tracing + Zero-Friction Adapter)

Autonomous Principal DBA agent built with **Google GenAI SDK** and **Sentry Python SDK 3.x Agent Tracing**, packaged as an agent-ready skill (`SKILL.md`).

## Key Architecture Highlights
- **Zero-Friction JSON Compression Adapter:** Existing monitoring and DB systems continue emitting standard JSON with zero schema changes. The agent strips redundant syntax on the fly right before LLM inference, cutting token consumption by **62%+**.
- **2027-Proof Model Configuration:** Configure fallback models via `GEMINI_MODELS` environment variable without modifying source code.
- **Deterministic Guardrails + Live EXPLAIN CLI:** Catches `DELETE`/`UPDATE` without `WHERE` and blocking `CREATE INDEX` statements at zero token cost, and parses live `EXPLAIN (ANALYZE, BUFFERS)` plans.
- **Federated Peer:** Connected to [SQL-Guard Agentic Hub](https://github.io).
## Benchmark Progression (Sentry Traces)
- **v1 (Sequential Baseline):** 1,332 tokens — sequential tool calls without caching.
- **v2 (Tool Caching):** 906 tokens (-32%) — eliminated duplicate DB scans.
- **v3 (Parallel Batch + 503 Fallback):** 705 tokens (-47%) — concurrent `ThreadPoolExecutor` batching.
- **v4 (JSON Compression + Concise Output + Zero-Friction Adapter):** 501 tokens (-62%) — internal JSON-to-pipe adapter, deterministic pre-check, and compact Markdown output.
## Quickstart
```bash
pip install -r requirements.txt
export SENTRY_DSN="your_sentry_dsn"
export GEMINI_API_KEY="your_gemini_api_key"
export GEMINI_MODELS="gemini-3.5-flash-lite,gemini-3.5-flash"

# Run benchmark
python agent_benchmark.py

# Analyze a real EXPLAIN file or SQL query
python agent_benchmark.py --explain-file plan.txt
python agent_benchmark.py --query "DELETE FROM transactions;"
```
