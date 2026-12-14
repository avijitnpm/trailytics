"""Native Trailytics lifecycle evaluation runner comparing v1 baseline vs. v2 grounded RAG."""

from __future__ import annotations

import json
from collections import defaultdict
from pathlib import Path
from typing import Any

from examples.multi_step_rag import rag_pipeline
from trailytics import (
    Client,
    GeminiJudgeEvaluator,
    KeyFactCoverageEvaluator,
    StructuredFormatEvaluator,
)

_DEFAULT_DATASET_PATH = Path(__file__).resolve().parent / "datasets" / "engineering_qa_v1.jsonl"


def _load_jsonl_examples(path: Path, max_cases: int | None = None) -> list[dict[str, Any]]:
    """Load JSONL evaluation cases from disk."""
    examples: list[dict[str, Any]] = []
    with path.open("r", encoding="utf-8") as fh:
        for line in fh:
            stripped = line.strip()
            if not stripped:
                continue
            examples.append(json.loads(stripped))
            if max_cases is not None and len(examples) >= max_cases:
                break
    return examples


def _aggregate_scores(experiment_result: Any) -> dict[str, float]:
    """Compute mean numeric scores per evaluator from a completed experiment."""
    buckets: dict[str, list[float]] = defaultdict(list)
    eval_runs = (
        experiment_result.get("evaluation_runs", [])
        if isinstance(experiment_result, dict)
        else getattr(experiment_result, "evaluation_runs", [])
    )

    for run in eval_runs:
        ev_name = run.get("name") if isinstance(run, dict) else getattr(run, "name", "unknown")
        res = run.get("result") if isinstance(run, dict) else getattr(run, "result", None)
        if res is None:
            continue
        score = res.get("score") if isinstance(res, dict) else getattr(res, "score", None)
        if score is not None:
            buckets[str(ev_name)].append(float(score))

    return {
        name: round(sum(vals) / len(vals), 4) if vals else 0.0
        for name, vals in buckets.items()
    }


def _print_comparison_scorecard(
    dataset_name: str,
    num_examples: int,
    v1_scores: dict[str, float],
    v2_scores: dict[str, float],
) -> None:
    """Print a clean Trailytics comparison scorecard for v1 vs. v2 experiments."""
    all_metrics = sorted(set(v1_scores) | set(v2_scores))
    print(f"\n=== Trailytics Lifecycle Evaluation Scorecard ({dataset_name}, n={num_examples}) ===")
    header = f"{'Evaluator':<24} | {'v1 Baseline':<12} | {'v2 Grounded':<12} | {'Delta':<10}"
    print(header)
    print("-" * len(header))
    for metric in all_metrics:
        s1 = v1_scores.get(metric, 0.0)
        s2 = v2_scores.get(metric, 0.0)
        delta = s2 - s1
        print(f"{metric:<24} | {s1:<12.4f} | {s2:<12.4f} | {delta:+.4f}")


def run_lifecycle_comparison(
    dataset_name: str = "trailytics-engineering-qa-v1",
    max_cases: int | None = None,
) -> dict[str, Any]:
    """Upload golden dataset, run live v1 vs. v2 Gemini experiments, and print scorecard."""
    examples = _load_jsonl_examples(_DEFAULT_DATASET_PATH, max_cases=max_cases)
    if not examples:
        raise RuntimeError(f"No evaluation examples found in {_DEFAULT_DATASET_PATH}")

    client = Client()
    dataset = client.create_or_get_dataset(
        name=dataset_name,
        examples=examples,
        input_keys=["question"],
        output_keys=["expected_answer"],
        metadata_keys=["required_terms", "expected_doc_id"],
        dataset_description="Technical engineering Q&A benchmark grounded in knowledge_base.py",
    )

    evaluators = [
        StructuredFormatEvaluator(),
        KeyFactCoverageEvaluator(),
        GeminiJudgeEvaluator(),
    ]

    def _task_v1(input: dict[str, Any]) -> dict[str, Any]:
        return rag_pipeline(str(input["question"]), prompt_version="v1")

    def _task_v2(input: dict[str, Any]) -> dict[str, Any]:
        return rag_pipeline(str(input["question"]), prompt_version="v2")

    v1_exp = client.run_experiment(
        dataset=dataset,
        task=_task_v1,
        evaluators=evaluators,
        experiment_name="rag-prompt-v1-baseline",
        experiment_description="Naive ungrounded prompt baseline without context citations",
        concurrency=1,
    )
    v2_exp = client.run_experiment(
        dataset=dataset,
        task=_task_v2,
        evaluators=evaluators,
        experiment_name="rag-prompt-v2-grounded",
        experiment_description="Grounded multi-step RAG prompt with structured sections and [doc_id] citations",
        concurrency=1,
    )

    v1_scores = _aggregate_scores(v1_exp)
    v2_scores = _aggregate_scores(v2_exp)
    _print_comparison_scorecard(dataset_name, len(examples), v1_scores, v2_scores)

    return {
        "dataset_name": dataset_name,
        "dataset_id": str(getattr(dataset, "id", "")),
        "num_examples": len(examples),
        "v1_experiment_id": str(v1_exp.get("experiment_id", "")) if isinstance(v1_exp, dict) else "",
        "v2_experiment_id": str(v2_exp.get("experiment_id", "")) if isinstance(v2_exp, dict) else "",
        "v1_scores": v1_scores,
        "v2_scores": v2_scores,
    }


if __name__ == "__main__":
    run_lifecycle_comparison()
