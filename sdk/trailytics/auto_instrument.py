"""Automatic OpenInference instrumentation helpers for Trailytics."""

from __future__ import annotations

import logging
import threading
from typing import Any

from openinference.instrumentation.google_genai import GoogleGenAIInstrumentor

logger = logging.getLogger(__name__)

_instrument_lock = threading.Lock()
_instrumented = False


def enable_auto_instrumentation(tracer_provider: Any) -> bool:
    """Idempotently enable automatic tracing for supported LLM SDKs."""
    global _instrumented
    if _instrumented:
        return True

    with _instrument_lock:
        if _instrumented:
            return True
        try:
            instrumentor = GoogleGenAIInstrumentor()
            if getattr(instrumentor, "is_instrumented_by_opentelemetry", False):
                _instrumented = True
                return True
            instrumentor.instrument(tracer_provider=tracer_provider)
            _instrumented = True
            return True
        except Exception as exc:
            logger.warning("Auto-instrumentation setup warning (google-genai): %s", exc)
            return False
