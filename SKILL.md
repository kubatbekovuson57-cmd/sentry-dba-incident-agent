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
