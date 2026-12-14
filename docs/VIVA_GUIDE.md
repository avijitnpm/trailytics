# ⚡ Trailytics — 3-Minute Live Demo & Viva Guide

## Pre-Demo Launch (One Command)
1. Start the Trailytics platform from the project root:
   ```bash
   ./start.sh
   ```
2. Wait ~7 seconds for the startup banner (`Web Portal : http://localhost:8000`).
3. Open **`http://localhost:8000`** in your browser. Pre-seeded live Gemini traces and the full 6-case `v1` vs. `v2` experiment are already loaded from `./.trailytics_data`.

---

## 3-Minute Live Demo Script (`http://localhost:8000`)

### Minute 1 — Trace Waterfall & Real LLM Telemetry
1. In the Trailytics UI at **`http://localhost:8000`**, click into project **`trailytics-prod`**.
2. Open a **`rag_pipeline`** trace to inspect the full multi-span waterfall:
   - **`AGENT`** (`rag_pipeline`)
   - **`RETRIEVER`** (`retrieve_documents`) — TF-IDF candidate scoring over `knowledge_base.py`
   - **`CHAIN`** (`rerank_context` and `generate_grounded_answer`)
   - **`LLM`** (`GenerateContent`) — auto-captured by `openinference-instrumentation-google-genai`
3. Click the **`LLM`** span to show **real prompt & completion text**, **model name** (`gemini-3.5-flash-lite`), and **token usage** (`prompt`, `completion`, `total`).
4. Click the root **`AGENT`** span and show the **`rag_grounding_audit`** span annotation (`PASS`, score `1.0`) logged via `Client().log_span_evaluation(...)`.

### Minute 2 — Lifecycle Evaluations (`v1` vs. `v2`)
1. Open **Datasets & Experiments** from the left navigation sidebar and select **`trailytics-engineering-qa-v1`** (`6` benchmark cases).
2. Compare **`rag-prompt-v1-baseline`** vs. **`rag-prompt-v2-grounded`** side-by-side across all 3 evaluators:
   - **`structured_format`:** `0.0000` (`v1`) → **`1.0000` (`v2`, `+1.0000`)**
   - **`key_fact_coverage`:** `0.4583` (`v1`) → **`0.9583` (`v2`, `+0.5000`)**
   - **`gemini_judge` (LLM-as-a-Judge):** `0.9667` (`v1`) → **`1.0000` (`v2`, `+0.0333`)**
3. Click an individual row to show `v1`'s unformatted single-paragraph answer next to `v2`'s structured bullet points with `[doc_id]` citations.

### Minute 3 — Live Plug-and-Play Tracing
1. Open a second terminal and run:
   ```bash
   .venv/bin/python examples/gemini_qa_app.py
   ```
2. Switch back to **`http://localhost:8000`** (`trailytics-prod` Traces tab) and refresh within 2 seconds to show the brand-new **`ask_gemini` (`CHAIN` → `LLM`)** spans streaming in live.
3. To stop all services after Q&A, press **`Ctrl+C`** in the terminal running `./start.sh`.

---

## 8 Concise Viva Q&As

**Q1: Why build on OpenTelemetry and OpenInference instead of inventing a custom trace schema?**  
OpenTelemetry provides vendor-neutral context propagation (`traceparent`), span lifecycle management, and OTLP export, while OpenInference standardizes AI semantic attributes (`openinference.span.kind`, `input.value`, `output.value`, `llm.token_count.*`). Wrapping both inside `sdk/trailytics/` means application code stays completely decoupled from the storage backend.

**Q2: Why use a FastAPI reverse-proxy gateway instead of forking the upstream React UI?**  
Maintaining a forked React + GraphQL monorepo adds massive build complexity and breaks upstream upgrades. Our zero-build `gateway/` reverse-proxy (`FastAPI` + `httpx` + `websockets`) injects Trailytics SVG/CSS/DOM branding and strips external vendor links at the HTTP edge in ~200 lines of Python with full GraphQL and WebSocket support.

**Q3: How does the gateway rewrite HTML safely without breaking browser rendering or subscriptions?**  
`gateway/app.py` forces `accept-encoding: identity` upstream so HTML payloads arrive uncompressed for `<title>`/CSS/JS rewriting in `injector.py`, strips hop-by-hop headers (`content-encoding`, `content-length`, `transfer-encoding`) to prevent `ERR_CONTENT_DECODING_FAILED`, rewrites `Location` redirects, and bridges WebSocket upgrades via `websockets`.

**Q4: How does Trailytics capture Gemini prompts, responses, and token counts without modifying `genai` calls?**  
During `init_tracing()`, `sdk/trailytics/auto_instrument.py` registers `GoogleGenAIInstrumentor().instrument(tracer_provider=tracer_provider)`. Every `client.models.generate_content(...)` call is automatically wrapped as a child `LLM` span inheriting the active `@track` parent context (`AGENT` or `CHAIN`).

**Q5: Why combine deterministic evaluators with an LLM-as-a-Judge?**  
Deterministic evaluators (`StructuredFormatEvaluator`, `KeyFactCoverageEvaluator`) are fast, zero-cost, and strict on format/citations/terminology (`0.0000` → `1.0000` on format), while `GeminiJudgeEvaluator` grades semantic correctness and groundedness against golden reference answers. Together they catch both structural regressions and subtle meaning errors.

**Q6: How do you prevent unit tests from polluting presentation demo data?**  
`trailytics serve` isolates its SQLite database in `TRAILYTICS_DATA_DIR` (`./.trailytics_data` via `PHOENIX_WORKING_DIR`). All automated tests (`test_phase_a.py`, `test_phase_b.py`, `test_phase_c.py`) override `PHOENIX_WORKING_DIR` / `TRAILYTICS_DATA_DIR` with `tempfile.TemporaryDirectory()`, keeping `./.trailytics_data` strictly reserved for real demo traces and experiments.

**Q7: What happens if an application imports `trailytics` before `trailytics serve` starts?**  
`init_tracing()` runs a 0.25s TCP reachability check so offline imports never hang on OTLP retries. Once the collector boots, `@track` runs a 3-second throttled check (`_ensure_tracing_throttled()`) and automatically arms tracing on the next call.

**Q8: How would this architecture scale from a local laptop demo to multi-node production?**  
Only environment configuration changes: point `TRAILYTICS_ENDPOINT` to a managed OTLP collector backed by PostgreSQL (instead of local SQLite), switch `SimpleSpanProcessor` (`batch=False`) to `BatchSpanProcessor` (`batch=True`) for high throughput, and deploy `gateway.app:app` behind standard TLS ingress.
