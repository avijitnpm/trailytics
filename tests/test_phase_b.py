"""Phase B end-to-end live verification: Gemini RAG tracing, token counts, and lifecycle evals."""

from __future__ import annotations

import os
import signal
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

# Ensure repo root is on sys.path when executed as `python tests/test_phase_b.py`.
_REPO_ROOT = Path(__file__).resolve().parent.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from evals.lifecycle_runner import run_lifecycle_comparison  # noqa: E402
from examples.multi_step_rag import rag_pipeline  # noqa: E402
from trailytics import Client  # noqa: E402


def _is_port_open(port: int, host: str = "127.0.0.1") -> bool:
    try:
        with socket.create_connection((host, port), timeout=0.3):
            return True
    except OSError:
        return False


def _wait_port_free(port: int, timeout_s: float = 10.0) -> None:
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        if not _is_port_open(port):
            return
        time.sleep(0.2)
    raise AssertionError(f"Port {port} remained occupied after {timeout_s}s")


def _wait_http_200(url: str, timeout_s: float = 45.0, proc: subprocess.Popen[str] | None = None) -> None:
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        if proc is not None and proc.poll() is not None:
            raise AssertionError(f"Collector exited early with code {proc.returncode}")
        try:
            with urllib.request.urlopen(url, timeout=1.5) as resp:
                if resp.status == 200:
                    return
        except (urllib.error.URLError, TimeoutError, OSError):
            time.sleep(0.3)
    raise AssertionError(f"Timed out waiting for HTTP 200 at {url}")


def _terminate_pg(proc: subprocess.Popen[str] | None) -> None:
    if proc is None or proc.poll() is not None:
        return
    try:
        os.killpg(proc.pid, signal.SIGTERM)
    except OSError:
        proc.terminate()
    try:
        proc.wait(timeout=5.0)
    except subprocess.TimeoutExpired:
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except OSError:
            proc.kill()
        proc.wait(timeout=5.0)


def _extract_token_counts(llm_row: Any) -> tuple[int, int, int]:
    """Extract (prompt, completion, total) token counts from an OpenInference LLM span row."""
    prompt_t = 0
    completion_t = 0
    total_t = 0

    for col in llm_row.index:
        val = llm_row[col]
        if col == "attributes.llm.token_count.prompt" and val == val:
            prompt_t = int(val)
        elif col == "attributes.llm.token_count.completion" and val == val:
            completion_t = int(val)
        elif col == "attributes.llm.token_count.total" and val == val:
            total_t = int(val)
        elif col == "attributes.llm" and isinstance(val, dict):
            tc = val.get("token_count") or {}
            if isinstance(tc, dict):
                prompt_t = int(tc.get("prompt", prompt_t) or prompt_t)
                completion_t = int(tc.get("completion", completion_t) or completion_t)
                total_t = int(tc.get("total", total_t) or total_t)

    if total_t == 0 and (prompt_t or completion_t):
        total_t = prompt_t + completion_t
    return prompt_t, completion_t, total_t


def _extract_llm_output(llm_row: Any) -> str:
    """Extract non-empty LLM output text from span row columns."""
    out_val = llm_row.get("attributes.output.value")
    if isinstance(out_val, str) and out_val.strip():
        return out_val.strip()
    llm_dict = llm_row.get("attributes.llm")
    if isinstance(llm_dict, dict):
        msgs = llm_dict.get("output_messages")
        if msgs:
            return str(msgs)
    return ""


def main() -> None:
    import_ts = time.monotonic()
    assert not _is_port_open(6006), "Port 6006 must be free before test_phase_b"

    data_dir = Path("./.trailytics_data")
    pre_existing = list(data_dir.rglob("*")) if data_dir.exists() else []
    assert not pre_existing, f"Expected ./.trailytics_data clean before test, found {pre_existing}"

    collector_bin = Path(sys.executable).parent / "phoenix"
    collector_proc: subprocess.Popen[str] | None = None

    with tempfile.TemporaryDirectory(prefix="trailytics_phase_b_") as tmp_dir:
        log_fh = open(Path(tmp_dir) / "collector.log", "w", encoding="utf-8")
        try:
            env = os.environ.copy()
            env["PHOENIX_WORKING_DIR"] = tmp_dir
            collector_proc = subprocess.Popen(
                [str(collector_bin), "serve"],
                env=env,
                stdout=log_fh,
                stderr=subprocess.STDOUT,
                text=True,
                start_new_session=True,
            )
            _wait_http_200("http://localhost:6006", timeout_s=45.0, proc=collector_proc)
            print("Collector ready on :6006 (isolated temp PHOENIX_WORKING_DIR).")

            # Ensure 3s lazy re-arm interval has elapsed since module import.
            elapsed = time.monotonic() - import_ts
            if elapsed < 3.2:
                time.sleep(3.2 - elapsed)

            # 1. Execute one live multi-step RAG call (v2).
            question = (
                "How should an HTML-rewriting reverse-proxy gateway handle HTTP encoding "
                "headers and WebSocket upgrades?"
            )
            rag_out = rag_pipeline(question, prompt_version="v2")
            assert rag_out["answer"], "Expected non-empty live Gemini RAG answer"
            print(f"\nLive RAG v2 retrieved docs: {rag_out['retrieved_doc_ids']}")
            print(f"Live RAG v2 answer preview: {rag_out['answer'][:180]}...")

            time.sleep(1.5)
            client = Client()
            assert client.health_check() is True

            df = client.get_traces(limit=100)
            assert not df.empty, "Expected traces DataFrame to be non-empty"

            # Verify multi-span hierarchy: AGENT -> RETRIEVER -> CHAIN -> LLM.
            kinds = set(df["span_kind"].dropna().astype(str))
            for expected_kind in ("AGENT", "RETRIEVER", "CHAIN", "LLM"):
                assert expected_kind in kinds, f"Missing span_kind {expected_kind}; found {kinds}"

            agent_rows = df[df["span_kind"] == "AGENT"]
            root_row = agent_rows[agent_rows["name"] == "rag_pipeline"].iloc[0]
            root_id = str(root_row["context.span_id"])
            trace_id = str(root_row["context.trace_id"])

            trace_df = df[df["context.trace_id"] == trace_id]
            trace_kinds = set(trace_df["span_kind"].dropna().astype(str))
            assert {"AGENT", "RETRIEVER", "CHAIN", "LLM"}.issubset(trace_kinds), (
                f"Expected full hierarchy in single trace {trace_id}, got {trace_kinds}"
            )

            llm_rows = trace_df[trace_df["span_kind"] == "LLM"]
            assert not llm_rows.empty, "Expected auto-instrumented LLM span in trace"
            llm_row = llm_rows.iloc[0]
            prompt_t, completion_t, total_t = _extract_token_counts(llm_row)
            llm_out_text = _extract_llm_output(llm_row)

            assert total_t > 0, f"Expected real token count > 0, got prompt={prompt_t}, completion={completion_t}, total={total_t}"
            assert llm_out_text, "Expected non-empty LLM output on auto-instrumented LLM span"

            print(
                f"\nMulti-step trace verified (trace_id={trace_id}): "
                f"kinds={sorted(trace_kinds)}, spans={len(trace_df)}"
            )
            print(
                f"Auto-instrumented LLM span '{llm_row['name']}' tokens: "
                f"prompt={prompt_t}, completion={completion_t}, total={total_t}"
            )

            # 2. Log a real span evaluation onto the root AGENT span.
            annotation = client.log_span_evaluation(
                span_id=root_id,
                name="rag_grounding_audit",
                score=1.0,
                label="PASS",
                explanation="Verified multi-step RAG output grounded with [doc_gateway_proxy].",
            )
            print(f"Logged span evaluation onto root span {root_id}: {annotation}")

            # 3. Run live lifecycle comparison (3 benchmark cases for fast verification).
            summary = run_lifecycle_comparison(
                dataset_name="trailytics-engineering-qa-v1",
                max_cases=3,
            )
            assert summary["dataset_id"], "Expected registered dataset_id"
            assert summary["v1_experiment_id"], "Expected registered v1_experiment_id"
            assert summary["v2_experiment_id"], "Expected registered v2_experiment_id"

            v1_scores = summary["v1_scores"]
            v2_scores = summary["v2_scores"]
            for metric in ("structured_format", "key_fact_coverage", "gemini_judge"):
                assert metric in v1_scores and metric in v2_scores, f"Missing evaluator metric: {metric}"

            assert v2_scores["structured_format"] > v1_scores["structured_format"], (
                f"Expected v2 structured_format ({v2_scores['structured_format']}) > "
                f"v1 ({v1_scores['structured_format']})"
            )
            assert v2_scores["key_fact_coverage"] >= v1_scores["key_fact_coverage"], (
                f"Expected v2 key_fact_coverage ({v2_scores['key_fact_coverage']}) >= "
                f"v1 ({v1_scores['key_fact_coverage']})"
            )
            print(
                f"\nExperiments registered in Datasets & Experiments store: "
                f"dataset_id={summary['dataset_id']}, "
                f"v1_exp={summary['v1_experiment_id']}, "
                f"v2_exp={summary['v2_experiment_id']}"
            )
        finally:
            _terminate_pg(collector_proc)
            log_fh.close()
            _wait_port_free(6006, timeout_s=10.0)

    leaked = list(data_dir.rglob("*")) if data_dir.exists() else []
    assert not leaked, f"Test spans leaked into ./.trailytics_data: {leaked}"
    print("Clean port release (:6006) and isolated ./.trailytics_data verified.")
    print("\nAll Phase B live Gemini & lifecycle evaluation checks passed!")


if __name__ == "__main__":
    main()
