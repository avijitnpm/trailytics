"""Technical engineering knowledge base for Trailytics RAG workloads and evals."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class KnowledgeDoc:
    """Single engineering reference document."""

    doc_id: str
    title: str
    domain: str
    content: str


ENGINEERING_DOCS: list[KnowledgeDoc] = [
    KnowledgeDoc(
        doc_id="doc_otel_context",
        title="OpenTelemetry Context Propagation & Span Processors",
        domain="observability",
        content=(
            "OpenTelemetry propagates trace_id and parent_span_id across synchronous and async "
            "boundaries using W3C TraceContext headers (traceparent and tracestate). "
            "SimpleSpanProcessor exports each span immediately upon completion, making it ideal "
            "for local debugging and interactive evaluation loops, whereas BatchSpanProcessor "
            "buffers spans in memory to amortize network overhead in high-throughput production."
        ),
    ),
    KnowledgeDoc(
        doc_id="doc_openinference_kinds",
        title="OpenInference Span Kinds for LLM & Agent Pipelines",
        domain="observability",
        content=(
            "OpenInference standardizes semantic span kinds via the openinference.span.kind "
            "attribute, including AGENT, CHAIN, RETRIEVER, LLM, TOOL, and EVALUATOR. "
            "LLM spans attach input.value, output.value, llm.model_name, and token counts "
            "(llm.token_count.prompt, llm.token_count.completion, llm.token_count.total) for "
            "cost and latency attribution across multi-step agent graphs."
        ),
    ),
    KnowledgeDoc(
        doc_id="doc_rag_grounding",
        title="RAG Hallucination Mitigation & Citation Grounding",
        domain="rag",
        content=(
            "Retrieval-Augmented Generation reduces hallucinations by restricting generation to "
            "verified context chunks returned by a two-stage retrieve-and-rerank pipeline. "
            "Enforcing explicit inline bracketed citations such as [doc_id], structured bullet "
            "sections, and abstention when context is insufficient makes answers auditable "
            "and prevents parametric memory leakage."
        ),
    ),
    KnowledgeDoc(
        doc_id="doc_eval_metrics",
        title="Automated Lifecycle Evaluation & LLM-as-a-Judge",
        domain="mlops",
        content=(
            "Production AI lifecycles combine fast deterministic evaluators (format compliance, "
            "schema validation, and key-fact keyword recall) with LLM-as-a-Judge graders that "
            "score semantic accuracy and groundedness against golden reference datasets. "
            "Running side-by-side experiments across prompt versions quantifies regression "
            "risk before shipping prompt or model updates."
        ),
    ),
    KnowledgeDoc(
        doc_id="doc_gateway_proxy",
        title="Reverse-Proxy Gateways for HTTP & WebSocket Streaming",
        domain="apis",
        content=(
            "When an API gateway rewrites upstream HTML responses to inject custom branding, "
            "it must force accept-encoding: identity upstream and strip hop-by-hop headers "
            "such as content-encoding, content-length, and transfer-encoding to avoid "
            "ERR_CONTENT_DECODING_FAILED in browsers. WebSocket upgrade paths require "
            "bidirectional frame forwarding with subprotocol negotiation."
        ),
    ),
    KnowledgeDoc(
        doc_id="doc_rtos_telemetry",
        title="Embedded RTOS & Edge-to-Cloud Telemetry Ring Buffers",
        domain="embedded",
        content=(
            "Real-time operating systems like FreeRTOS isolate high-frequency ADC sensor sampling "
            "inside deterministic ISR or DMA-backed tasks using lock-free ring buffers. "
            "Edge gateways drain ring buffers in batches over MQTT or HTTP/OTLP, applying "
            "median or Hampel outlier filters before forwarding frames to cloud AI inference."
        ),
    ),
    KnowledgeDoc(
        doc_id="doc_rate_limit_backoff",
        title="Resilient LLM API Clients & Exponential Backoff",
        domain="apis",
        content=(
            "Production LLM integrations protect against HTTP 429 rate-limit bursts and transient "
            "503 errors using bounded retries with exponential backoff (for example 2s, 4s, 8s) "
            "and jitter, combined with concurrency throttling (concurrency=1 on free-tier "
            "evaluation sweeps) to prevent cascading quota exhaustion."
        ),
    ),
    KnowledgeDoc(
        doc_id="doc_dataset_versioning",
        title="Golden Dataset Versioning & Experiment Reproducibility",
        domain="mlops",
        content=(
            "Immutable dataset versioning pairs every input query with reference outputs and "
            "evaluation metadata so experiments remain reproducible across code revisions. "
            "Logging span-level annotations alongside dataset-wide experiment aggregates lets "
            "engineers drill from a regression score directly into the failing trace span."
        ),
    ),
]
