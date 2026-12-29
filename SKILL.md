---
name: sentry-dba-incident-investigator
description: Zero-friction Principal DBA diagnostic skill for PostgreSQL and MS SQL. Accepts standard JSON or EXPLAIN (ANALYZE, BUFFERS), compresses payloads internally to cut LLM token usage by 62%, blocks destructive SQL without WHERE, and outputs safe non-blocking DDL (CONCURRENTLY / ONLINE = ON) with Sentry Agent Tracing.
version: 1.2.0
license: MIT
---

# Sentry DBA Incident Investigator

## Overview
An autonomous database incident responder designed for **zero-friction integration**: existing monitoring tools, Sentry webhooks, and DB exporters continue sending standard JSON without any schema modifications. Internal adapters compress JSON payloads on the fly before LLM reasoning and optionally return standard JSON back to downstream pipelines.

## When to Invoke
- High database latency, slow SQL queries, or N+1 query storms.
- `EXPLAIN (ANALYZE, BUFFERS)` plans showing `Seq Scan`, high buffer reads, or table bloat.
- Pre-deployment SQL migration audits (`DELETE` / `UPDATE` without `WHERE`, blocking `CREATE INDEX`).

## Key Engineering Guarantees
1. **Zero-Friction Integration:** Works directly with existing JSON telemetry and `EXPLAIN` outputs—no infrastructure changes required for DBA teams.
2. **Ultra-Lean Token Efficiency:** Parallel batch collection + internal JSON-to-compact-wire compression + zero-thinking fast path cuts token consumption by **62%** (from 1,332 down to 501 tokens) compared to naive sequential agents.
3. **Production-Safe DDL Only:** Always recommends `CREATE INDEX CONCURRENTLY` (PostgreSQL) and `CREATE INDEX ... WITH (ONLINE = ON)` (MS SQL Server).
4. **Resilient & Future-Proof:** Configurable `GEMINI_MODELS` fallback chain survives upstream HTTP 503 spikes and model upgrades through 2027 without code edits.
## Connected Ecosystem
Federated partner node to [SQL-Guard Agentic Hub](https://kubatbekovuson57-cmd.github.io/agentic-sql-guard/) for interactive B-Tree TCO modeling, PII leak attestation, and Human-in-the-Loop approval gates.
## Quick Commands & Worked Examples
The archive includes ready-to-run reference payloads inside `examples/`:
```bash
# 1. Run built-in parallel batch benchmark (501 tokens / -62% savings)
python agent_benchmark.py

# 2. Diagnose a real 12.5M-row PostgreSQL Seq Scan plan
python agent_benchmark.py --explain-file examples/01_slow_seq_scan.txt

# 3. Compress & resolve a standard Sentry N+1 JSON webhook payload
python agent_benchmark.py --explain-file examples/02_sentry_n1_payload.json --json

# 4. Audit a dangerous pre-deployment SQL migration
python agent_benchmark.py --explain-file examples/03_dangerous_migration.sql
```
