"""Trailytics SDK: modular AI observability, auto-instrumentation, and evaluation client."""

from __future__ import annotations

import os

from dotenv import load_dotenv

from trailytics.client import Client
from trailytics.config import TrailyticsConfig, get_config
from trailytics.evaluators import (
    BaseEvaluator,
    EvalResult,
    GeminiJudgeEvaluator,
    KeyFactCoverageEvaluator,
    StructuredFormatEvaluator,
)
from trailytics.tracer import init_tracing, track

load_dotenv()
if os.getenv("TRAILYTICS_DISABLE_TRACING", "").strip().lower() not in {"1", "true", "yes", "on"}:
    init_tracing()

__all__ = [
    "track",
    "Client",
    "get_config",
    "TrailyticsConfig",
    "EvalResult",
    "BaseEvaluator",
    "StructuredFormatEvaluator",
    "KeyFactCoverageEvaluator",
    "GeminiJudgeEvaluator",
]
