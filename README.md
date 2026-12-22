# sentry-dba-incident-agent
# 🛡️ AI Database Incident Investigator (with Sentry Agent Tracing)

An autonomous AI DBA agent built with **Google GenAI SDK (`gemini-3.5-flash-lite`)** and instrumented with **Sentry Python SDK 3.x Agent Tracing**. 

This project demonstrates how distributed tracing and AI agent observability uncover hidden bottlenecks—such as redundant tool loops, N+1 LLM round-trips, and upstream `503` provider spikes—and turn them into measurable performance gains.

## 📊 Benchmark Results (Tracked via Sentry)

| Agent Version | Architecture | Token Usage | Execution Time | Key Insight from Sentry Traces |
| :--- | :--- | :--- | :--- | :--- |
| **v1 (Baseline)** | Sequential tool calls, no cache | `1,332 tokens` | `18.63 sec` | Detected redundant `EXPLAIN` calls on the same query ID (`Q-101`). |
| **v2 (Caching)** | Chat session + In-Memory Tool Cache | `906 tokens` (-32%) | `15.79 sec` | Eliminated duplicate DB scans, but hit sequential LLM round-trip latency. |
| **v3 (Resilient Batch)** | Parallel Batch Tool (`ThreadPoolExecutor`) + `503` Fallback | `705 tokens` (-47%) | `14.75 sec`* | Survived a live `503 High Demand` spike via automated model fallback & breadcrumbs. |

*\*Includes live recovery and retry delay during a real upstream `503 UNAVAILABLE` spike.*

## 🚀 Quickstart

1. Install dependencies:
   ```bash
   pip install -r requirements.txt
   ```
2. Set your environment variables:
   ```bash
   export SENTRY_DSN="your_sentry_dsn_here"
   export GEMINI_API_KEY="your_gemini_api_key_here"
   ```
3. Run the benchmark:
   ```bash
   python agent_benchmark.py
   ```

