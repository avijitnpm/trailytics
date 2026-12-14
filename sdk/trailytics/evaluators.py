"""Deterministic and Gemini LLM-as-a-Judge evaluators for Trailytics."""

from __future__ import annotations

import json
import re
import time
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any

from trailytics.config import get_config
from trailytics.tracer import track

_CITATION_RE = re.compile(r"\[[a-zA-Z0-9_.-]+\]")
_SECTION_OR_BULLET_RE = re.compile(r"^\s*(?:[-*]|\d+\.|#{1,4}\s|\*\*.+?\*\*)", re.MULTILINE)


@dataclass
class EvalResult:
    """Structured output returned by a Trailytics evaluator."""

    name: str
    score: float
    label: str
    explanation: str = ""
    metadata: dict[str, Any] = field(default_factory=dict)


class BaseEvaluator(ABC):
    """Abstract base class for heuristic and LLM-as-a-Judge evaluators."""

    name: str = "base_evaluator"
    annotator_kind: str = "CODE"

    @abstractmethod
    def evaluate(
        self,
        *,
        input_data: Any,
        output_data: Any,
        expected: Any = None,
        metadata: dict[str, Any] | None = None,
        **kwargs: Any,
    ) -> EvalResult:
        """Score a single traced input/output pair and return an EvalResult."""

    def evaluate_batch(self, records: list[dict[str, Any]]) -> list[EvalResult]:
        """Evaluate a sequence of input/output/expected dictionaries."""
        results: list[EvalResult] = []
        for item in records:
            results.append(
                self.evaluate(
                    input_data=item.get("input"),
                    output_data=item.get("output"),
                    expected=item.get("expected"),
                    metadata=item.get("metadata"),
                )
            )
        return results


def _extract_text(value: Any) -> str:
    """Normalize dict/str task outputs or expected payloads into plain text."""
    if value is None:
        return ""
    if isinstance(value, str):
        return value
    if isinstance(value, dict):
        for key in ("answer", "expected_answer", "question", "output", "text"):
            if key in value and isinstance(value[key], str):
                return value[key]
        return json.dumps(value, default=str)
    return str(value)


class StructuredFormatEvaluator(BaseEvaluator):
    """Verify that responses use structured sections/bullets and bracketed [doc_id] citations."""

    name = "structured_format"
    annotator_kind = "CODE"

    def evaluate(
        self,
        *,
        input_data: Any,
        output_data: Any,
        expected: Any = None,
        metadata: dict[str, Any] | None = None,
        **kwargs: Any,
    ) -> EvalResult:
        _ = (input_data, expected, metadata, kwargs)
        text = _extract_text(output_data)
        bullet_matches = _SECTION_OR_BULLET_RE.findall(text)
        citations = _CITATION_RE.findall(text)

        has_structure = len(bullet_matches) >= 2
        has_citation = len(citations) >= 1

        if has_structure and has_citation:
            return EvalResult(
                name=self.name,
                score=1.0,
                label="PASS",
                explanation=(
                    f"Compliant: {len(bullet_matches)} structured lines and "
                    f"{len(citations)} citation(s) ({citations[0]})."
                ),
            )

        missing: list[str] = []
        if not has_structure:
            missing.append("structured sections/bullets (>=2)")
        if not has_citation:
            missing.append("source citation ([doc_id])")
        return EvalResult(
            name=self.name,
            score=0.0,
            label="FAIL",
            explanation=f"Missing {', '.join(missing)}.",
        )


class KeyFactCoverageEvaluator(BaseEvaluator):
    """Compute factual keyword recall against reference terms in metadata or expected answer."""

    name = "key_fact_coverage"
    annotator_kind = "CODE"

    def evaluate(
        self,
        *,
        input_data: Any,
        output_data: Any,
        expected: Any = None,
        metadata: dict[str, Any] | None = None,
        **kwargs: Any,
    ) -> EvalResult:
        _ = input_data
        meta = metadata or kwargs.get("metadata") or {}
        terms = list(meta.get("required_terms") or [])
        if not terms:
            ref_text = _extract_text(expected)
            terms = [w for w in re.findall(r"[A-Za-z0-9_.-]{5,}", ref_text)][:6]

        if not terms:
            return EvalResult(
                name=self.name,
                score=1.0,
                label="PASS",
                explanation="No required terms specified.",
            )

        out_lower = _extract_text(output_data).lower()
        matched = [t for t in terms if str(t).lower() in out_lower]
        missed = [t for t in terms if str(t).lower() not in out_lower]
        score = round(len(matched) / len(terms), 4)
        label = "PASS" if score >= 0.6 else "FAIL"
        return EvalResult(
            name=self.name,
            score=score,
            label=label,
            explanation=f"Matched {len(matched)}/{len(terms)} terms. Missed: {missed or 'none'}.",
            metadata={"matched": matched, "missed": missed},
        )


class GeminiJudgeEvaluator(BaseEvaluator):
    """Real LLM-as-a-Judge evaluator powered by google-genai Gemini models."""

    name = "gemini_judge"
    annotator_kind = "LLM"

    def __init__(self, model: str | None = None) -> None:
        cfg = get_config()
        self.model = model or cfg.gemini_model
        self._api_key = cfg.gemini_api_key

    @track(name="gemini_judge_eval", kind="EVALUATOR")
    def _judge_call(self, question: str, answer: str, reference: str) -> dict[str, Any]:
        from google import genai

        if not self._api_key:
            self._api_key = get_config().gemini_api_key
        if not self._api_key:
            raise RuntimeError("GEMINI_API_KEY is required for GeminiJudgeEvaluator.")

        client = genai.Client(api_key=self._api_key)
        prompt = (
            "You are a strict technical evaluator grading an engineering RAG assistant.\n"
            "Compare the Candidate Answer against the Reference Answer for the Question.\n"
            "Score from 0.0 to 1.0 based on technical accuracy, completeness, and grounding.\n"
            "Return ONLY valid JSON with keys:\n"
            '  "score": float between 0.0 and 1.0,\n'
            '  "label": "PASS" if score >= 0.7 else "FAIL",\n'
            '  "explanation": concise 1-2 sentence rationale.\n\n'
            f"Question:\n{question}\n\n"
            f"Reference Answer:\n{reference}\n\n"
            f"Candidate Answer:\n{answer}\n"
        )

        last_exc: Exception | None = None
        for delay in (3.0, 6.0, 12.0, 20.0):
            try:
                resp = client.models.generate_content(
                    model=self.model,
                    contents=prompt,
                    config={
                        "response_mime_type": "application/json",
                        "temperature": 0.0,
                    },
                )
                return json.loads(resp.text)
            except Exception as exc:
                last_exc = exc
                msg = str(exc)
                if not any(tok in msg for tok in ("429", "500", "502", "503", "504", "RESOURCE_EXHAUSTED", "UNAVAILABLE")):
                    raise
                time.sleep(delay)

        raise RuntimeError(f"GeminiJudgeEvaluator failed after retries: {last_exc}")

    def evaluate(
        self,
        *,
        input_data: Any,
        output_data: Any,
        expected: Any = None,
        metadata: dict[str, Any] | None = None,
        **kwargs: Any,
    ) -> EvalResult:
        _ = (metadata, kwargs)
        question = _extract_text(input_data)
        answer = _extract_text(output_data)
        reference = _extract_text(expected)

        parsed = self._judge_call(question=question, answer=answer, reference=reference)
        score = max(0.0, min(1.0, float(parsed.get("score", 0.0))))
        label = str(parsed.get("label") or ("PASS" if score >= 0.7 else "FAIL")).upper()
        if label not in {"PASS", "FAIL"}:
            label = "PASS" if score >= 0.7 else "FAIL"
        explanation = str(parsed.get("explanation", ""))
        return EvalResult(
            name=self.name,
            score=round(score, 4),
            label=label,
            explanation=explanation,
        )
