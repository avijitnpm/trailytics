## **Product Requirements Document (PRD): Trailytics**

**Project Title:** Trailytics — Edge-to-Cloud IoT AI Observability & Lifecycle Evaluation System

**Target:** Final-Year Engineering Project (Live Presentation & Viva)

**Timeline:** 20-Hour Execution Sprint

**Core Strategy:** Wrap proven open-source engines (OpenTelemetry, Arize Phoenix, Promptfoo) behind a clean, custom-branded Python SDK (trailytics) and dashboard so 100% of the user-facing experience is custom-built, fast to boot, and zero-Docker.

### **1\. System Architecture & Tech Stack**

| Layer | Technology | Role in Trailytics |
| :---- | :---- | :---- |
| **Custom SDK** | Python (trailytics/) | Exposes @track decorator and Client class; hides all OpenTelemetry/Phoenix internals. |
| **Telemetry Backend** | Arize Phoenix (phoenix serve) | Runs locally on localhost:6006 (SQLite-backed, zero Docker) to ingest and store OTLP spans. |
| **Hardware Metrics** | psutil | Captures real-time CPU % and RAM delta (MB) per traced IoT pipeline stage. |
| **AI Inference** | Gemini / OpenAI API \+ **Offline Mock Mode** | Diagnoses IoT sensor anomalies. Includes a deterministic fallback mode so live demos never fail on bad Wi-Fi or API limits. |
| **Lifecycle Evals** | Promptfoo (npx promptfoo@latest eval) | Runs declarative YAML regression suites comparing v1 (baseline) vs. v2 (improved) AI logic. |
| **Presentation UI** | Streamlit (dashboard.py) | Branded **Trailytics** portal for triggering IoT runs, viewing live traces, hardware telemetry, and v1 vs. v2 eval scorecards. |

### **2\. Functional Requirements**

1. **Zero-Boilerplate SDK (**trailytics**)**  
   * Importing from trailytics import track automatically loads .env and initializes OTLP tracing to TRAILYTICS\_ENDPOINT.  
   * @track(stage="...") captures function inputs, outputs, execution latency (ms), exceptions, and psutil RAM/CPU deltas.  
   * Client().get\_traces() fetches stored spans as a clean Pandas DataFrame without exposing Phoenix imports anywhere outside trailytics/.  
2. **Electronics / IoT Sensor Pipeline (**iot\_pipeline.py**)**  
   * Simulates realistic industrial/edge telemetry payloads (e.g., ESP32 motor vibration, temperature, voltage spikes, noisy sensor faults).  
   * Implements two versioned AI diagnosis pipelines:  
     * v1 **(Baseline):** Naive prompt/logic that struggles with noisy sensor spikes (produces false alarms or misses compound faults).  
     * v2 **(Optimized):** Noise-aware, structured prompt/logic with threshold validation that achieves a significantly higher pass rate.  
3. **Automated Lifecycle Evaluation (**eval\_suite.yaml**)**  
   * Contains 10–12 realistic IoT test cases (normal operation, overheating, bearing vibration fault, voltage sag, sensor noise/dropout).  
   * Evaluates v1 vs. v2 side-by-side and exports results to a structured JSON file (eval\_results.json) for the dashboard.  
4. **Branded Observability Portal (**dashboard.py**)**  
   * **Tab 1 — Live IoT Simulator:** Buttons to fire normal or faulty sensor payloads through v1 or v2 and see instant AI diagnosis \+ trace confirmation.  
   * **Tab 2 — Trace & Hardware Explorer:** Displays live spans pulled via Client().get\_traces(), latency distribution charts, and edge CPU/RAM overhead per stage.  
   * **Tab 3 — Lifecycle Evaluations (**v1 **vs.** v2**):** Triggers Promptfoo (or loads latest eval\_results.json) and renders pass/fail rates, regression metrics, and case-by-case comparisons.

### **3\. Non-Functional & Demo-Safety Constraints**

* **Strict Encapsulation:** No file outside trailytics/ may import phoenix or opentelemetry.  
* **Zero Docker:** Everything must run natively via Python \+ Node (npx).  
* **Demo Fail-Safe:** An OFFLINE\_MODE=true toggle in .env must allow the entire pipeline, tracing, and evaluation suite to run without external internet or API keys if college Wi-Fi drops.  
* **Cold-Boot Speed:** Full stack (phoenix serve \+ streamlit run dashboard.py) must boot in under 15 seconds.

### **4\. Target Repository Structure**

Plaintext

```

trailytics-project/
├── .env.example                 # Config template (endpoint, project name, API keys, OFFLINE_MODE)
├── requirements.txt             # Pinned Python dependencies
├── trailytics/                  # Custom SDK (ONLY place Phoenix/OTel is imported)
│   ├── __init__.py              # Auto-initializes tracing on import; exports track, Client
│   ├── tracer.py                # @track decorator + psutil hardware metrics + OTel setup
│   └── client.py                # Client wrapper around Phoenix spans API
├── iot_pipeline.py              # Simulated ESP32/sensor payloads + v1 & v2 AI diagnosis
├── eval_provider.py             # Bridge script allowing Promptfoo to call iot_pipeline v1/v2
├── eval_suite.yaml              # Promptfoo 10-12 case IoT lifecycle evaluation config
├── dashboard.py                 # Branded Streamlit UI (Trailytics Portal)
└── run_demo.py / start.bat      # One-command launcher & pre-seed script

```

## **Phased Execution Roadmap (For Antigravity** /goal **Loops)**

Each phase is isolated with a strict verification gate. We will execute them one by one—I will generate the exact Antigravity prompt for each phase, and you will paste back Antigravity's report before we move to the next.

| Phase | Target Deliverable | Est. Time | Verification Gate (What Antigravity Must Prove) |
| :---- | :---- | :---- | :---- |
| **Phase 1** | **Environment &** trailytics **SDK** (trailytics/, .env, requirements.txt) | 2–3 hrs | phoenix serve boots; a 10-line test script using from trailytics import track, Client sends a span with CPU/RAM metrics and reads it back as a DataFrame. |
| **Phase 2** | **IoT Pipeline (**v1 **vs.** v2**)** (iot\_pipeline.py) | 3 hrs | Running iot\_pipeline.py processes 5 mock sensor payloads through @track\-decorated stages in both live API mode and OFFLINE\_MODE=true, logging full parent-child traces. |
| **Phase 3** | **Lifecycle Evaluation Suite** (eval\_provider.py, eval\_suite.yaml) | 3 hrs | npx promptfoo@latest eval executes cleanly against v1 and v2, outputs eval\_results.json, and demonstrates a measurable pass-rate jump (e.g., \~50–60% on v1 to \~90%+ on v2). |
| **Phase 4** | **Trailytics Branded Dashboard** (dashboard.py) | 4–5 hrs | Streamlit app boots with zero errors; all 3 tabs work (Live Simulator, Trace/Hardware Explorer, v1 vs. v2 Eval Scorecard) with zero Phoenix branding visible. |
| **Phase 5** | **Demo Hardening & Viva Prep** (Launcher, pre-seeded data, README) | 2–3 hrs | Cold-boot test passes twice; backup demo state is pre-seeded; architecture diagram and viva Q\&A notes are ready. |

