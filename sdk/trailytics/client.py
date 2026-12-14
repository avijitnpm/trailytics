"""Trailytics client wrapper encapsulating trace queries, datasets, and experiments."""

from __future__ import annotations

import logging
import urllib.error
import urllib.request
from typing import Any, Callable, Iterable

import pandas as pd
from phoenix.client import Client as PhoenixClient

from trailytics.config import get_config

logger = logging.getLogger(__name__)


class Client:
    """High-level Trailytics client for querying spans, datasets, experiments, and evals."""

    def __init__(self, endpoint: str | None = None, project_name: str | None = None) -> None:
        """Initialize the Trailytics client from explicit args or config/environment."""
        cfg = get_config()
        self.endpoint = (endpoint if endpoint is not None else cfg.endpoint).rstrip("/")
        self.project_name = project_name if project_name is not None else cfg.project_name
        self._client = PhoenixClient(base_url=self.endpoint) if self.endpoint else None

    def health_check(self) -> bool:
        """Return True if the configured collector endpoint responds within 2 seconds."""
        if not self.endpoint:
            return False

        try:
            req = urllib.request.Request(self.endpoint, method="GET")
            with urllib.request.urlopen(req, timeout=2.0) as resp:
                return 200 <= resp.status < 400
        except (urllib.error.URLError, TimeoutError, ValueError, OSError):
            return False

    def get_traces(self, project_name: str | None = None, limit: int = 100) -> pd.DataFrame:
        """Fetch stored spans for a project as a DataFrame, or empty DataFrame on failure."""
        target_project = project_name or self.project_name
        if self._client is None or not target_project:
            return pd.DataFrame()

        try:
            df = self._client.spans.get_spans_dataframe(
                project_name=target_project,
                limit=limit,
            )
            if df is None or df.empty:
                return pd.DataFrame()
            return df
        except Exception as exc:
            logger.debug("Unable to fetch spans from %s: %s", self.endpoint, exc)
            return pd.DataFrame()

    def create_or_get_dataset(
        self,
        name: str,
        examples: list[dict[str, Any]],
        input_keys: list[str],
        output_keys: list[str],
        metadata_keys: list[str] | None = None,
        dataset_description: str | None = None,
    ) -> Any:
        """Create a dataset in the collector or retrieve/update it if it already exists."""
        if self._client is None:
            raise RuntimeError("Trailytics Client has no endpoint configured.")

        meta_keys = metadata_keys or []
        inputs = [{k: ex[k] for k in input_keys if k in ex} for ex in examples]
        outputs = [{k: ex[k] for k in output_keys if k in ex} for ex in examples]
        metadata = [{k: ex[k] for k in meta_keys if k in ex} for ex in examples]

        try:
            existing = self._client.datasets.get_dataset(dataset=name)
            if existing is not None and len(getattr(existing, "examples", [])) == len(examples):
                return existing
            if existing is not None and len(getattr(existing, "examples", [])) > 0:
                return existing
        except Exception:
            pass

        try:
            return self._client.datasets.create_dataset(
                name=name,
                inputs=inputs,
                outputs=outputs,
                metadata=metadata,
                dataset_description=dataset_description,
                timeout=30,
            )
        except Exception:
            return self._client.datasets.get_dataset(dataset=name)

    def create_dataset(
        self,
        *,
        name: str,
        examples: Any = None,
        dataframe: pd.DataFrame | None = None,
        inputs: Iterable[dict[str, Any]] = (),
        outputs: Iterable[dict[str, Any]] = (),
        metadata: Iterable[dict[str, Any]] = (),
        dataset_description: str | None = None,
        **kwargs: Any,
    ) -> Any:
        """Create or upload a benchmark dataset in the Trailytics backend."""
        if self._client is None:
            raise RuntimeError("Trailytics Client has no endpoint configured.")

        return self._client.datasets.create_dataset(
            name=name,
            examples=examples,
            dataframe=dataframe,
            inputs=inputs,
            outputs=outputs,
            metadata=metadata,
            dataset_description=dataset_description,
            **kwargs,
        )

    def run_experiment(
        self,
        dataset: Any,
        task: Callable[..., Any],
        evaluators: list[Any] | dict[str, Callable[..., Any]],
        experiment_name: str,
        experiment_description: str = "",
        concurrency: int = 1,
    ) -> Any:
        """Run a tracked experiment on a dataset and log evaluation results natively."""
        if self._client is None:
            raise RuntimeError("Trailytics Client has no endpoint configured.")

        _ = concurrency  # Reserved for caller rate-limit configuration; phoenix runs sequentially.

        if isinstance(evaluators, dict):
            evaluator_map = evaluators
        else:
            evaluator_map = {}
            for ev in evaluators:
                if hasattr(ev, "evaluate") and hasattr(ev, "name"):
                    def _make_fn(evaluator_obj: Any) -> Callable[..., dict[str, Any]]:
                        def _eval_fn(
                            input: Any,
                            output: Any,
                            expected: Any,
                            metadata: Any,
                        ) -> dict[str, Any]:
                            res = evaluator_obj.evaluate(
                                input_data=input,
                                output_data=output,
                                expected=expected,
                                metadata=metadata,
                            )
                            return {
                                "score": float(res.score),
                                "label": str(res.label),
                                "explanation": str(res.explanation),
                                "metadata": res.metadata,
                            }

                        return _eval_fn

                    evaluator_map[str(ev.name)] = _make_fn(ev)
                elif callable(ev):
                    ev_name = getattr(ev, "__name__", f"evaluator_{len(evaluator_map)}")
                    evaluator_map[ev_name] = ev

        return self._client.experiments.run_experiment(
            dataset=dataset,
            task=task,
            evaluators=evaluator_map,
            experiment_name=experiment_name,
            experiment_description=experiment_description or None,
            print_summary=False,
            timeout=120,
            retries=3,
        )

    def log_span_evaluation(
        self,
        span_id: str,
        name: str,
        score: float,
        label: str,
        explanation: str = "",
    ) -> Any:
        """Log a single span-level evaluation annotation visible in the Trace Inspector."""
        if self._client is None:
            raise RuntimeError("Trailytics Client has no endpoint configured.")

        return self._client.spans.add_span_annotation(
            span_id=span_id,
            annotation_name=name,
            annotator_kind="CODE",
            score=float(score),
            label=str(label),
            explanation=str(explanation),
            sync=True,
        )

    def log_span_evaluations(
        self,
        *,
        dataframe: pd.DataFrame | None = None,
        span_annotations: Iterable[Any] | None = None,
        span_id: str | None = None,
        annotation_name: str | None = None,
        annotator_kind: str = "CODE",
        score: float | None = None,
        label: str | None = None,
        explanation: str | None = None,
        metadata: dict[str, Any] | None = None,
        sync: bool = False,
    ) -> Any:
        """Log span evaluation annotations via DataFrame, batch list, or single-span fields."""
        if self._client is None:
            raise RuntimeError("Trailytics Client has no endpoint configured.")

        if dataframe is not None:
            return self._client.spans.log_span_annotations_dataframe(
                dataframe=dataframe,
                annotator_kind=annotator_kind,  # type: ignore[arg-type]
                annotation_name=annotation_name,
                sync=sync,
            )

        if span_annotations is not None:
            return self._client.spans.log_span_annotations(
                span_annotations=span_annotations,
                sync=sync,
            )

        if not span_id or not annotation_name:
            raise ValueError(
                "Provide either dataframe, span_annotations, or both span_id and annotation_name."
            )

        return self._client.spans.add_span_annotation(
            span_id=span_id,
            annotation_name=annotation_name,
            annotator_kind=annotator_kind,  # type: ignore[arg-type]
            score=score,
            label=label,
            explanation=explanation,
            metadata=metadata,
            sync=sync,
        )
