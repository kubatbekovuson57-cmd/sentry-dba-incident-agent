# AI Database Incident Investigator

Principal DBA diagnostic skill for PostgreSQL and MS SQL Server built with Google GenAI SDK and Sentry Python SDK 2.x, packaged as `SKILL.md`.

## Key Features
- **Live Payload Compression (`--explain-file` & `--query`):** Accepts standard JSON webhooks or raw `EXPLAIN (ANALYZE, BUFFERS)` plans with zero schema changes, converting JSON to a flat pipe-delimited format (`|`) and reporting exact character savings on each run.
- **Configurable Model Chain:** Uses `GEMINI_MODELS` (`gemini-2.5-flash,gemini-2.5-pro` by default) to handle upstream HTTP 503 spikes without code edits.
- **Deterministic Pre-Flight Guardrails:** Flags `DELETE`/`UPDATE` without `WHERE`, `DROP`/`TRUNCATE`, full-table `Seq Scan`, and blocking `CREATE INDEX` statements at zero token cost.

## Benchmark Progression (Built-in 2-Query Demo)
- **v1 (Sequential Baseline):** 1,332 tokens
- **v2 (Tool Caching):** 906 tokens (-32%)
- **v3 (Parallel Batch + 503 Fallback):** 705 tokens (-47%)
- **v4 (Pipe Compression + Concise Output):** 501 tokens (-62%)

## Quickstart
pip install -r requirements.txt
export SENTRY_DSN="your_sentry_dsn"
export GEMINI_API_KEY="your_gemini_api_key"

python agent_benchmark.py
python agent_benchmark.py --explain-file examples/01_slow_seq_scan.txt
python agent_benchmark.py --explain-file examples/02_sentry_n1_payload.json --json
python agent_benchmark.py --explain-file examples/03_dangerous_migration.sql
