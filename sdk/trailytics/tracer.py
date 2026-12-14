"""Trailytics OpenTelemetry tracer setup and @track OpenInference decorator."""

from __future__ import annotations

import functools
import json
import logging
import os
import socket
import threading
import time
from typing import Any, Callable, TypeVar
from urllib.parse import urlparse

from opentelemetry import trace
from opentelemetry.trace import Status, StatusCode
from phoenix.otel import register as phoenix_register

from trailytics.auto_instrument import enable_auto_instrumentation
from trailytics.config import get_config

logger = logging.getLogger(__name__)

_F = TypeVar("_F", bound=Callable[..., Any])
_MAX_ATTR_CHARS = 4000
_REARM_INTERVAL_S = 3.0

_init_lock = threading.Lock()
_initialized = False
_last_probe_ts = 0.0
_last_project: str | None = None
_last_endpoint: str | None = None


def _safe_serialize(value: Any, max_len: int = _MAX_ATTR_CHARS) -> str:
    """Safely JSON-serialize a value and truncate cleanly at max_len characters."""
    try:
        serialized = json.dumps(value, default=str, ensure_ascii=False)
    except Exception:
        serialized = repr(value)
    if len(serialized) > max_len:
        return serialized[: max_len - 3] + "..."
    return serialized


def _normalize_attr_value(value: Any) -> str | bool | int | float:
    """Coerce metadata values into OpenTelemetry-compatible scalar attribute types."""
    if isinstance(value, (str, bool, int, float)):
        return value
    return _safe_serialize(value)


def _is_tracing_disabled() -> bool:
    """Return True if tracing is explicitly disabled via TRAILYTICS_DISABLE_TRACING."""
    return os.getenv("TRAILYTICS_DISABLE_TRACING", "").strip().lower() in {
        "1",
        "true",
        "yes",
        "on",
    }


def _is_collector_reachable(endpoint: str, timeout: float = 0.25) -> bool:
    """Perform a fast TCP check so offline processes do not block on OTLP retries."""
    try:
        parsed = urlparse(endpoint)
        host = parsed.hostname
        if not host:
            return False
        port = parsed.port or (443 if parsed.scheme == "https" else 80)
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


def init_tracing(project_name: str | None = None, endpoint: str | None = None) -> None:
    """Idempotently initialize OTLP tracing and auto-instrumentation."""
    global _initialized, _last_probe_ts, _last_project, _last_endpoint
    if _initialized or _is_tracing_disabled():
        return

    with _init_lock:
        if _initialized or _is_tracing_disabled():
            return

        cfg = get_config()
        if project_name:
            _last_project = project_name
        if endpoint:
            _last_endpoint = endpoint

        resolved_project = project_name or _last_project or cfg.project_name
        resolved_endpoint = (endpoint or _last_endpoint or cfg.endpoint).rstrip("/")

        if not resolved_project or not resolved_endpoint:
            logger.warning("Trailytics tracing skipped: missing project or endpoint.")
            return

        _last_probe_ts = time.monotonic()
        if not _is_collector_reachable(resolved_endpoint, timeout=0.25):
            logger.debug(
                "Trailytics collector offline at %s; tracing will auto-arm when reachable.",
                resolved_endpoint,
            )
            return

        traces_endpoint = f"{resolved_endpoint}/v1/traces"
        try:
            tracer_provider = phoenix_register(
                project_name=resolved_project,
                endpoint=traces_endpoint,
                batch=False,
                protocol="http/protobuf",
                verbose=False,
                auto_instrument=False,
            )
            enable_auto_instrumentation(tracer_provider)
            _initialized = True
        except Exception as exc:
            logger.warning("Failed to initialize Trailytics tracing (%s): %s", traces_endpoint, exc)


def _ensure_tracing_throttled() -> None:
    """Attempt lazy tracer initialization at most once every _REARM_INTERVAL_S seconds."""
    if _initialized or _is_tracing_disabled():
        return
    if (time.monotonic() - _last_probe_ts) < _REARM_INTERVAL_S:
        return
    init_tracing()


def track(
    name: str | Callable[..., Any] | None = None,
    kind: str = "CHAIN",
    metadata: dict[str, Any] | None = None,
) -> Any:
    """Decorate a function to emit an OpenInference-compatible OpenTelemetry span."""

    def _decorator(func: _F) -> _F:
        @functools.wraps(func)
        def _wrapper(*args: Any, **kwargs: Any) -> Any:
            _ensure_tracing_throttled()
            tracer = trace.get_tracer("trailytics")
            span_name = name if isinstance(name, str) and name else func.__name__
            span_kind = (kind or "CHAIN").strip().upper()

            with tracer.start_as_current_span(
                span_name,
                record_exception=False,
                set_status_on_exception=False,
            ) as span:
                span.set_attribute("openinference.span.kind", span_kind)
                span.set_attribute(
                    "input.value",
                    _safe_serialize({"args": args, "kwargs": kwargs}),
                )

                if metadata:
                    for key, value in metadata.items():
                        span.set_attribute(
                            f"metadata.{key}",
                            _normalize_attr_value(value),
                        )

                start_time = time.perf_counter()
                try:
                    result = func(*args, **kwargs)
                    span.set_attribute("output.value", _safe_serialize(result))
                    span.set_status(Status(StatusCode.OK))
                    return result
                except Exception as exc:
                    span.record_exception(exc)
                    span.set_status(Status(StatusCode.ERROR, str(exc)))
                    raise
                finally:
                    elapsed_ms = (time.perf_counter() - start_time) * 1000.0
                    span.set_attribute("trailytics.latency_ms", round(elapsed_ms, 4))

        return _wrapper  # type: ignore[return-value]

    if callable(name) and metadata is None:
        return _decorator(name)

    return _decorator
