"""Multi-step technical RAG pipeline instrumented with Trailytics and live Gemini."""

from __future__ import annotations

import math
import re
import time
from collections import Counter
from typing import Any

from google import genai

from evals.prompts import PROMPT_V1_BASELINE, PROMPT_V2_GROUNDED
from examples.knowledge_base import ENGINEERING_DOCS, KnowledgeDoc
from trailytics import get_config, track

_TOKEN_RE = re.compile(r"[a-z0-9_.-]+")


def _tokenize(text: str) -> list[str]:
    return _TOKEN_RE.findall(text.lower())


def _compute_tfidf_scores(query: str, docs: list[KnowledgeDoc]) -> list[tuple[KnowledgeDoc, float]]:
    """Score knowledge base documents using TF-IDF cosine-like keyword overlap."""
    query_tokens = _tokenize(query)
    if not query_tokens or not docs:
        return [(d, 0.0) for d in docs]

    doc_tokens_list = [_tokenize(f"{d.title} {d.domain} {d.content}") for d in docs]
    num_docs = len(docs)
    df: Counter[str] = Counter()
    for tokens in doc_tokens_list:
        df.update(set(tokens))

    scored: list[tuple[KnowledgeDoc, float]] = []
    for doc, doc_tokens in zip(docs, doc_tokens_list):
        tf = Counter(doc_tokens)
        doc_len = max(1, len(doc_tokens))
        score = 0.0
        for qt in set(query_tokens):
            if tf[qt] > 0:
                idf = math.log((num_docs + 1) / (df[qt] + 1)) + 1.0
                score += (tf[qt] / doc_len) * idf
        scored.append((doc, round(score, 6)))

    scored.sort(key=lambda item: item[1], reverse=True)
    return scored


@track(name="retrieve_documents", kind="RETRIEVER")
def retrieve_documents(query: str, top_k: int = 4) -> list[dict[str, Any]]:
    """Retrieve top-k candidate documents from the engineering knowledge base."""
    ranked = _compute_tfidf_scores(query, ENGINEERING_DOCS)[:top_k]
    return [
        {
            "doc_id": doc.doc_id,
            "title": doc.title,
            "domain": doc.domain,
            "score": score,
            "content": doc.content,
        }
        for doc, score in ranked
    ]


@track(name="rerank_context", kind="CHAIN")
def rerank_context(
    query: str,
    candidates: list[dict[str, Any]],
    rerank_k: int = 2,
) -> list[dict[str, Any]]:
    """Rerank retrieved candidates using exact phrase and term-coverage boosts."""
    query_terms = set(_tokenize(query))
    reranked: list[dict[str, Any]] = []

    for chunk in candidates:
        haystack = f"{chunk['title']} {chunk['content']}".lower()
        chunk_terms = set(_tokenize(haystack))
        overlap = len(query_terms & chunk_terms) / max(1, len(query_terms))
        title_bonus = 0.25 if any(t in chunk["title"].lower() for t in query_terms if len(t) > 3) else 0.0
        combined = round(float(chunk.get("score", 0.0)) + overlap + title_bonus, 4)
        reranked.append({**chunk, "rerank_score": combined})

    reranked.sort(key=lambda item: item["rerank_score"], reverse=True)
    return reranked[:rerank_k]


def _generate_with_retry(prompt: str, model: str, api_key: str) -> str:
    """Call Gemini with exponential backoff (2s, 4s, 8s) on transient 429/API errors."""
    client = genai.Client(api_key=api_key)
    last_exc: Exception | None = None

    for delay in (2.0, 4.0, 8.0):
        try:
            response = client.models.generate_content(
                model=model,
                contents=prompt,
                config={"temperature": 0.1},
            )
            return (response.text or "").strip()
        except Exception as exc:
            last_exc = exc
            msg = str(exc)
            if not any(tok in msg for tok in ("429", "500", "502", "503", "504", "RESOURCE_EXHAUSTED", "UNAVAILABLE")):
                raise
            time.sleep(delay)

    raise RuntimeError(f"Gemini generation failed after retries: {last_exc}")


@track(name="generate_grounded_answer", kind="CHAIN")
def generate_grounded_answer(
    question: str,
    context_chunks: list[dict[str, Any]],
    prompt_version: str = "v2",
) -> str:
    """Generate a response via live Gemini using either v1 baseline or v2 grounded prompt."""
    cfg = get_config()
    if not cfg.gemini_api_key:
        raise RuntimeError("GEMINI_API_KEY must be set in .env for multi_step_rag.")

    if prompt_version == "v1":
        prompt = PROMPT_V1_BASELINE.format(question=question)
    else:
        formatted_context = "\n\n".join(
            f"[{c['doc_id']}] {c['title']}\n{c['content']}" for c in context_chunks
        )
        prompt = PROMPT_V2_GROUNDED.format(context=formatted_context, question=question)

    return _generate_with_retry(prompt=prompt, model=cfg.gemini_model, api_key=cfg.gemini_api_key)


@track(name="rag_pipeline", kind="AGENT")
def rag_pipeline(question: str, prompt_version: str = "v2") -> dict[str, Any]:
    """End-to-end multi-step RAG orchestrator traced as AGENT -> RETRIEVER -> CHAIN -> LLM."""
    candidates = retrieve_documents(question, top_k=4)
    if prompt_version == "v1":
        # v1 baseline skips grounding context in generation while still retrieving candidates.
        reranked = rerank_context(question, candidates, rerank_k=1)
        answer = generate_grounded_answer(question, [], prompt_version="v1")
    else:
        reranked = rerank_context(question, candidates, rerank_k=2)
        answer = generate_grounded_answer(question, reranked, prompt_version="v2")

    return {
        "question": question,
        "prompt_version": prompt_version,
        "retrieved_doc_ids": [c["doc_id"] for c in reranked],
        "answer": answer,
    }


if __name__ == "__main__":
    sample_q = "How should a reverse-proxy gateway handle HTML encoding headers and WebSockets?"
    out = rag_pipeline(sample_q, prompt_version="v2")
    print("Docs:", out["retrieved_doc_ids"])
    print("Answer:\n", out["answer"])
