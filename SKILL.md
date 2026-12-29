---
name: sentry-dba-incident-investigator
description: Principal DBA diagnostic skill for PostgreSQL and MS SQL Server. Compresses real JSON telemetry and EXPLAIN (ANALYZE, BUFFERS) plans into a compact wire format before LLM reasoning, flags destructive SQL without WHERE, and outputs safe non-blocking DDL (CONCURRENTLY / ONLINE = ON) with Sentry Agent Tracing.
version: 1.3.1
license: MIT
---

# Sentry DBA Incident Investigator

## Overview
An autonomous database incident responder built for **zero-friction integration**: existing monitoring tools, Sentry webhooks, and DB exporters continue sending standard JSON or raw `EXPLAIN` plans without schema changes. Before calling the LLM, `compress_real_payload()` parses JSON structures into a flat pipe-delimited table (`|`) and strips comments and redundant whitespace from SQL/EXPLAIN inputs, reporting exact character-reduction metrics on every run.

## When to Invoke
- High database latency, slow SQL queries, or N+1 query storms.
- `EXPLAIN (ANALYZE, BUFFERS)` plans showing `Seq Scan`, high buffer reads, or table bloat.
- Pre-deployment SQL migration audits (`DELETE` / `UPDATE` without `WHERE`, `DROP TABLE`, `TRUNCATE`, or blocking `CREATE INDEX`).

## Key Engineering Guarantees
1. **Real Input Compression (`--explain-file` & `--query`):** Automatically detects JSON objects/arrays and flattens repeated keys, braces, and quotes into pipe-delimited rows (`|`), while compacting raw SQL and `EXPLAIN` text. In the built-in 2-query demo benchmark, parallel batching plus pipe compression reduced token usage by **62%** (501 tokens vs. 1,332 tokens in a sequential baseline); actual savings on user files vary by payload verbosity and are printed on every run.
2. **Deterministic Pre-Flight Guardrails:** Static checks run at zero token cost before LLM inference to flag `DELETE`/`UPDATE` without `WHERE`, `DROP`/`TRUNCATE`, full-table `Seq Scan`, and blocking `CREATE INDEX` statements.
3. **Production-Safe DDL Only:** Recommends non-blocking index creation (`CREATE INDEX CONCURRENTLY` for PostgreSQL and `CREATE INDEX ... WITH (ONLINE = ON)` for MS SQL Server).
4. **Resilient Model Chain:** Configurable `GEMINI_MODELS` fallback chain handles upstream HTTP 503 errors with Sentry breadcrumbs and spans.

## Quick Commands & Worked Examples
Running `python agent_benchmark.py` with no arguments executes the **built-in 2-query demo benchmark**; pass `--explain-file` or `--query` to inspect real workloads:

# 1. Run built-in demo benchmark (simulated 2-query batch, 501 tokens)
python agent_benchmark.py

# 2. Compress and diagnose a real PostgreSQL Seq Scan plan
python agent_benchmark.py --explain-file examples/01_slow_seq_scan.txt

# 3. Compress and resolve a real Sentry N+1 JSON webhook payload
python agent_benchmark.py --explain-file examples/02_sentry_n1_payload.json --json

# 4. Audit a pre-deployment SQL migration for destructive statements
python agent_benchmark.py --explain-file examples/03_dangerous_migration.sql
