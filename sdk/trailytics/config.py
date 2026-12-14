"""Trailytics configuration loader backed by environment variables and .env."""

from __future__ import annotations

import os
from dataclasses import dataclass

from dotenv import load_dotenv


@dataclass(frozen=True)
class TrailyticsConfig:
    """Typed runtime configuration for the Trailytics SDK and UI Gateway."""

    endpoint: str
    ui_port: int
    collector_port: int
    project_name: str
    data_dir: str
    gemini_model: str
    gemini_api_key: str


def _parse_port(raw: str | None, default: int) -> int:
    """Safely parse a port integer from an environment string."""
    if not raw:
        return default
    try:
        return int(raw.strip())
    except ValueError:
        return default


def get_config() -> TrailyticsConfig:
    """Load .env and return the current TrailyticsConfig."""
    load_dotenv()
    collector_port = _parse_port(os.getenv("TRAILYTICS_COLLECTOR_PORT"), 6006)
    endpoint = (
        os.getenv("TRAILYTICS_ENDPOINT") or f"http://localhost:{collector_port}"
    ).rstrip("/")
    return TrailyticsConfig(
        endpoint=endpoint,
        ui_port=_parse_port(os.getenv("TRAILYTICS_UI_PORT"), 8000),
        collector_port=collector_port,
        project_name=os.getenv("TRAILYTICS_PROJECT") or "trailytics-prod",
        data_dir=os.getenv("TRAILYTICS_DATA_DIR") or "./.trailytics_data",
        gemini_model=(os.getenv("TRAILYTICS_GEMINI_MODEL") or "gemini-3.5-flash-lite").strip(),
        gemini_api_key=(os.getenv("GEMINI_API_KEY") or "").strip(),
    )
