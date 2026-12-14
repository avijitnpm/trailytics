"""Minimal plug-and-play live Gemini Q&A showcase traced with Trailytics."""

from __future__ import annotations

import time

from google import genai

from trailytics import get_config, track


@track(name="ask_gemini", kind="CHAIN")
def ask_gemini(question: str) -> str:
    """Send a question directly to Gemini with automatic OpenInference LLM tracing."""
    cfg = get_config()
    if not cfg.gemini_api_key:
        raise RuntimeError("GEMINI_API_KEY must be set in .env to run gemini_qa_app.py.")
    client = genai.Client(api_key=cfg.gemini_api_key)
    last_exc: Exception | None = None
    for delay in (2.0, 4.0, 8.0, 12.0):
        try:
            response = client.models.generate_content(
                model=cfg.gemini_model,
                contents=question,
            )
            return (response.text or "").strip()
        except Exception as exc:
            last_exc = exc
            msg = str(exc)
            if not any(tok in msg for tok in ("429", "500", "502", "503", "504", "RESOURCE_EXHAUSTED", "UNAVAILABLE")):
                raise
            time.sleep(delay)
    raise RuntimeError(f"Gemini Q&A call failed after retries: {last_exc}")


if __name__ == "__main__":
    sample_questions = [
        "Explain in two sentences why SimpleSpanProcessor is useful for local OTLP debugging.",
        "What headers must an HTML-rewriting reverse proxy strip to prevent decoding errors?",
    ]
    for idx, q in enumerate(sample_questions, 1):
        print(f"\n[Q{idx}] {q}")
        print(f"[A{idx}] {ask_gemini(q)}")
