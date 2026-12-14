# ⚡ Trailytics — AI Observability & Lifecycle Evaluation Platform

**Trailytics** is a zero-Docker, production-structured AI Observability and Lifecycle Evaluation Platform built on OpenTelemetry, OpenInference, `google-genai`, and a custom FastAPI reverse-proxy UI gateway.

## What Trailytics Does

- **One-Line Auto-Instrumentation & `@track` SDK (`sdk/trailytics/`):** Automatically captures live Gemini API calls (prompts, completions, model names, and prompt/completion/total token counts) alongside semantic `@track(kind=...)` spans (`AGENT`, `RETRIEVER`, `CHAIN`, `LLM`, `EVALUATOR`).
- **Zero-Build Branded UI Gateway (`gateway/`):** Reverse-proxies HTTP, GraphQL, and WebSocket traffic on `http://localhost:8000`, rewriting HTML/SVG/CSS/JS on the fly with Trailytics branding and stripping external vendor clutter.
- **Native Lifecycle Evaluations (`evals/`):** Uploads versioned JSONL golden datasets (`trailytics-engineering-qa-v1`) and compares prompt/pipeline revisions (`v1` baseline vs. `v2` grounded RAG) using deterministic evaluators (`StructuredFormatEvaluator`, `KeyFactCoverageEvaluator`) and live LLM-as-a-Judge (`GeminiJudgeEvaluator`).
- **Unified CLI (`cli/`):** Single-command `trailytics serve`, `trailytics demo`, `trailytics eval`, and `trailytics clean` workflows backed by an isolated SQLite store in `./.trailytics_data`.

## Layered Architecture

```text
+-------------------------------------------------------------------+
| 4. Trailytics Branded UI Gateway (gateway/app.py on :8000)        |
|    FastAPI HTTP/GraphQL/WebSocket reverse proxy + HTML injector   |
+---------------------------------+---------------------------------+
                                  | HTTP / WS (:6006)
+---------------------------------v---------------------------------+
| 3. Local OTLP Telemetry Collector (PHOENIX_WORKING_DIR=./.trailytics_data) |
|    SQLite span store, span annotations, datasets & experiments    |
+---------------------------------^---------------------------------+
                                  | OTLP HTTP (/v1/traces)
+---------------------------------|---------------------------------+
| 2. Modular Trailytics SDK (sdk/trailytics/)                       |
|    @track(kind=...) + OpenInference GoogleGenAIInstrumentor + Client|
+---------------------------------^---------------------------------+
                                  |
+---------------------------------|---------------------------------+
| 1. Live AI Workloads & Evals (examples/ & evals/)                 |
|    gemini_qa_app.py | multi_step_rag.py | lifecycle_runner.py     |
+-------------------------------------------------------------------+
```

## Quickstart

### 1. Setup Environment
```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/pip install -e . --no-deps
cp .env.example .env
# Set GEMINI_API_KEY in .env
```

### 2. Launch the Trailytics Platform
```bash
./start.sh
```
Open **`http://localhost:8000`** in your browser. Press **`Ctrl+C`** in the terminal to stop all services cleanly.

### 3. Seed or Trigger Live Traces & Evaluations (Second Terminal)
```bash
# Run full live demo (Q&A traces + multi-step RAG + 6-case v1 vs. v2 experiment)
.venv/bin/trailytics demo

# Run only the lifecycle evaluation comparison
.venv/bin/trailytics eval

# Reset the local database when stopped
.venv/bin/trailytics clean --yes
```

## Minimal SDK Example (10 Lines)

```python
from google import genai
from trailytics import get_config, track

@track(name="ask_gemini", kind="CHAIN")
def ask_gemini(question: str) -> str:
    cfg = get_config()
    client = genai.Client(api_key=cfg.gemini_api_key)
    resp = client.models.generate_content(model=cfg.gemini_model, contents=question)
    return (resp.text or "").strip()
```

## Project Structure

```text
.
├── pyproject.toml                  # Editable package & `trailytics` console script
├── requirements.txt                # Runtime dependencies
├── start.sh                        # One-command launcher (`trailytics serve`)
├── cli/
│   └── main.py                     # `serve`, `demo`, `eval`, `clean` subcommands
├── sdk/trailytics/
│   ├── config.py                   # Typed env config (`get_config()`)
│   ├── tracer.py                   # `@track(kind=...)` + lazy re-arming OTLP setup
│   ├── auto_instrument.py          # Idempotent `google-genai` OpenInference hook
│   ├── client.py                   # `Client` for traces, datasets, experiments, evals
│   └── evaluators.py               # `StructuredFormat`, `KeyFactCoverage`, `GeminiJudge`
├── gateway/
│   ├── app.py                      # FastAPI HTTP/GraphQL/WebSocket reverse proxy
│   ├── injector.py                 # HTML `<title>`, favicon, CSS, JS injection
│   └── static/                     # SVG logo, CSS theme, DOM rebranding script
├── examples/
│   ├── knowledge_base.py           # 8 technical engineering reference docs
│   ├── gemini_qa_app.py            # Minimal plug-and-play Gemini Q&A app
│   └── multi_step_rag.py           # Multi-span RAG (`AGENT -> RETRIEVER -> CHAIN -> LLM`)
├── evals/
│   ├── datasets/engineering_qa_v1.jsonl # 6 golden technical Q&A benchmark cases
│   ├── prompts.py                  # `PROMPT_V1_BASELINE` vs. `PROMPT_V2_GROUNDED`
│   └── lifecycle_runner.py         # Uploads dataset & runs v1 vs. v2 experiments
└── tests/
    ├── test_phase_a.py             # Gateway proxy, HTML injection & SDK isolation test
    ├── test_phase_b.py             # Live Gemini RAG tracing & 3-case eval test
    └── test_phase_c.py             # CLI help & 2x isolated cold-boot verification
```
