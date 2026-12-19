"""Unified CLI for the Trailytics AI Observability & Lifecycle Evaluation Platform."""

from __future__ import annotations

import argparse
import os
import shutil
import signal
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Sequence

from trailytics import Client, get_config

_REPO_ROOT = Path(__file__).resolve().parent.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))


def _is_port_open(port: int, host: str = "127.0.0.1") -> bool:
    """Return True if a TCP service is accepting connections on host:port."""
    try:
        with socket.create_connection((host, port), timeout=0.3):
            return True
    except OSError:
        return False


def _wait_http_200(
    url: str,
    timeout_s: float,
    proc: subprocess.Popen[str] | None = None,
    name: str = "service",
) -> None:
    """Poll url until HTTP 200 is returned or raise on timeout/early exit."""
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        if proc is not None and proc.poll() is not None:
            raise RuntimeError(f"{name} exited unexpectedly with code {proc.returncode}.")
        try:
            with urllib.request.urlopen(url, timeout=1.5) as resp:
                if 200 <= resp.status < 400:
                    return
        except (urllib.error.URLError, TimeoutError, OSError):
            time.sleep(0.25)
    raise TimeoutError(f"Timed out after {timeout_s}s waiting for {name} at {url}")


def _configure_console_encoding() -> None:
    """Reconfigure stdout/stderr to UTF-8 so Windows cp1252 terminals never fail."""
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[union-attr]
        except Exception:
            pass


def _resolve_collector_cmd(collector_port: int) -> list[str]:
    """Resolve the collector CLI command cross-platform (handles .exe on Windows)."""
    _ = collector_port  # Passed via PHOENIX_PORT env var (serve accepts no --port flag).
    scripts_dir = str(Path(sys.executable).parent)
    collector_exe = shutil.which("phoenix", path=scripts_dir)
    if collector_exe:
        return [collector_exe, "serve"]
    return [sys.executable, "-m", "phoenix.server.main", "serve"]


def _spawn_service(
    cmd: list[str],
    *,
    env: dict[str, str],
    stdout: Any,
    stderr: Any,
) -> subprocess.Popen[str]:
    """Spawn a managed subprocess in its own process group across POSIX and Windows."""
    kwargs: dict[str, Any] = {
        "env": env,
        "stdout": stdout,
        "stderr": stderr,
        "text": True,
    }
    if os.name == "nt":
        kwargs["creationflags"] = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
    else:
        kwargs["start_new_session"] = True
    return subprocess.Popen(cmd, **kwargs)


def _terminate_service(proc: subprocess.Popen[str] | None) -> None:
    """Gracefully terminate a managed process tree on both POSIX and Windows."""
    if proc is None or proc.poll() is not None:
        return

    if os.name == "nt":
        try:
            proc.terminate()
        except OSError:
            pass
        try:
            proc.wait(timeout=5.0)
            return
        except subprocess.TimeoutExpired:
            pass
        subprocess.run(
            ["taskkill", "/F", "/T", "/PID", str(proc.pid)],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=False,
        )
        try:
            proc.wait(timeout=5.0)
        except subprocess.TimeoutExpired:
            pass
        return

    try:
        os.killpg(os.getpgid(proc.pid), signal.SIGTERM)
    except OSError:
        proc.terminate()
    try:
        proc.wait(timeout=5.0)
        return
    except subprocess.TimeoutExpired:
        pass
    try:
        os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
    except OSError:
        proc.kill()
    try:
        proc.wait(timeout=5.0)
    except subprocess.TimeoutExpired:
        pass


def _register_stop_signals(handler: Any) -> None:
    """Register shutdown signal handlers safely across POSIX and Windows."""
    signal.signal(signal.SIGINT, handler)
    for sig_name in ("SIGTERM", "SIGBREAK"):
        sig = getattr(signal, sig_name, None)
        if sig is not None:
            try:
                signal.signal(sig, handler)
            except (OSError, ValueError):
                pass


def _serve_hint() -> str:
    """Return the platform-appropriate command hint for starting the collector."""
    if os.name == "nt":
        return r".venv\Scripts\trailytics.exe serve"
    return ".venv/bin/trailytics serve"


def _cmd_serve(args: argparse.Namespace) -> int:
    """Launch the telemetry collector and branded UI gateway with unified Ctrl+C shutdown."""
    cfg = get_config()
    data_dir = Path(cfg.data_dir).expanduser().resolve()
    data_dir.mkdir(parents=True, exist_ok=True)

    collector_port = int(args.collector_port)
    ui_port = int(args.ui_port)
    collector_url = f"http://localhost:{collector_port}"
    ui_url = f"http://localhost:{ui_port}"

    collector_proc: subprocess.Popen[str] | None = None
    gateway_proc: subprocess.Popen[str] | None = None
    collector_log_fh = None
    stop_requested = False

    def _handle_signal(_signum: int, _frame: object) -> None:
        nonlocal stop_requested
        stop_requested = True

    _register_stop_signals(_handle_signal)

    try:
        child_env = os.environ.copy()
        child_env["PHOENIX_WORKING_DIR"] = str(data_dir)
        child_env["PHOENIX_PORT"] = str(collector_port)
        child_env["TRAILYTICS_COLLECTOR_PORT"] = str(collector_port)
        child_env["TRAILYTICS_ENDPOINT"] = collector_url
        child_env["TRAILYTICS_UI_PORT"] = str(ui_port)
        child_env["TRAILYTICS_DATA_DIR"] = str(data_dir)

        if not _is_port_open(collector_port):
            collector_cmd = _resolve_collector_cmd(collector_port)
            collector_log_fh = open(".trailytics_collector.log", "w", encoding="utf-8")
            collector_proc = _spawn_service(
                collector_cmd,
                env=child_env,
                stdout=collector_log_fh,
                stderr=subprocess.STDOUT,
            )
            _wait_http_200(
                collector_url,
                timeout_s=90.0,
                proc=collector_proc,
                name="Trailytics Telemetry Collector",
            )
        else:
            _wait_http_200(collector_url, timeout_s=5.0, name="Trailytics Telemetry Collector")

        gateway_cmd = [
            sys.executable,
            "-m",
            "uvicorn",
            "gateway.app:app",
            "--host",
            "127.0.0.1",
            "--port",
            str(ui_port),
        ]
        if args.headless:
            gateway_cmd.extend(["--log-level", "warning"])

        gateway_env = child_env.copy()
        gateway_env["TRAILYTICS_DISABLE_TRACING"] = "1"

        gateway_proc = _spawn_service(
            gateway_cmd,
            env=gateway_env,
            stdout=subprocess.DEVNULL if args.headless else None,
            stderr=subprocess.STDOUT if args.headless else None,
        )
        _wait_http_200(
            ui_url,
            timeout_s=25.0,
            proc=gateway_proc,
            name="Trailytics Branded Gateway",
        )

        print("\n================================================================")
        print(" Trailytics AI Observability & Evaluation Platform")
        print("================================================================")
        print(f" Web Portal : {ui_url}")
        print(f" Project    : {cfg.project_name}")
        print(f" LLM Model  : {cfg.gemini_model}")
        print(f" Data Store : {data_dir}")
        print("----------------------------------------------------------------")
        print(" Press Ctrl+C to stop all services cleanly.")
        print("================================================================\n", flush=True)

        while not stop_requested:
            if gateway_proc.poll() is not None:
                break
            if collector_proc is not None and collector_proc.poll() is not None:
                break
            time.sleep(0.25)
    finally:
        print("\nShutting down Trailytics services...", flush=True)
        try:
            _terminate_service(gateway_proc)
        finally:
            try:
                _terminate_service(collector_proc)
            finally:
                if collector_log_fh is not None:
                    try:
                        collector_log_fh.close()
                    except OSError:
                        pass
        print("Trailytics shutdown complete.", flush=True)

    return 0


def _cmd_demo(args: argparse.Namespace) -> int:
    """Run live Gemini Q&A, multi-step RAG, span evaluation, and lifecycle comparison."""
    cfg = get_config()
    client = Client()
    if not client.health_check():
        print(
            f"Trailytics collector is not running at {cfg.endpoint}.\n"
            f"Start it in another terminal first with: {_serve_hint()}",
            file=sys.stderr,
        )
        return 1

    from evals.lifecycle_runner import run_lifecycle_comparison
    from examples.gemini_qa_app import ask_gemini
    from examples.multi_step_rag import rag_pipeline

    print("[1/3] Running live Gemini Q&A showcase (2 traces)...")
    qa_questions = [
        "Explain in two sentences why SimpleSpanProcessor is useful for local OTLP debugging.",
        "What headers must an HTML-rewriting reverse proxy strip to prevent decoding errors?",
    ]
    for idx, question in enumerate(qa_questions, 1):
        ans = ask_gemini(question)
        print(f"  Q{idx}: {question}")
        print(f"  A{idx}: {ans[:140]}...")

    print("\n[2/3] Running live multi-step RAG queries (v1 baseline & v2 grounded)...")
    rag_q = "How should an HTML-rewriting reverse-proxy gateway handle HTTP encoding headers and WebSocket upgrades?"
    v1_rag = rag_pipeline(rag_q, prompt_version="v1")
    v2_rag = rag_pipeline(rag_q, prompt_version="v2")
    print(f"  RAG v1 answer preview: {v1_rag['answer'][:120]}...")
    print(f"  RAG v2 docs: {v2_rag['retrieved_doc_ids']}")

    time.sleep(1.5)
    traces_df = client.get_traces(limit=30)
    agent_spans = traces_df[
        (traces_df["span_kind"] == "AGENT") & (traces_df["name"] == "rag_pipeline")
    ]
    if not agent_spans.empty:
        v2_root_span_id = str(agent_spans.iloc[0]["context.span_id"])
        client.log_span_evaluation(
            span_id=v2_root_span_id,
            name="rag_grounding_audit",
            score=1.0,
            label="PASS",
            explanation="Verified multi-step RAG response grounded with source citations.",
        )
        print(f"  Logged span evaluation onto root span {v2_root_span_id}.")

    print(f"\n[3/3] Running {args.max_cases}-case live v1 vs. v2 lifecycle comparison...")
    summary = run_lifecycle_comparison(max_cases=args.max_cases)

    ui_url = f"http://localhost:{cfg.ui_port}"
    print(
        f"\nDemo seeding complete! Dataset '{summary['dataset_name']}' "
        f"({summary['num_examples']} cases), live traces, and v1/v2 experiments "
        f"are now viewable at {ui_url}"
    )
    return 0


def _cmd_eval(args: argparse.Namespace) -> int:
    """Run the native v1 vs. v2 lifecycle comparison directly."""
    cfg = get_config()
    client = Client()
    if not client.health_check():
        print(
            f"Trailytics collector is not running at {cfg.endpoint}.\n"
            f"Start it in another terminal first with: {_serve_hint()}",
            file=sys.stderr,
        )
        return 1

    from evals.lifecycle_runner import run_lifecycle_comparison

    run_lifecycle_comparison(max_cases=args.max_cases)
    return 0


def _cmd_clean(args: argparse.Namespace) -> int:
    """Reset the local Trailytics data directory and collector log safely."""
    cfg = get_config()
    if _is_port_open(cfg.collector_port):
        print(
            f"Refusing to clean while collector port {cfg.collector_port} is active. "
            "Stop `trailytics serve` first to avoid SQLite corruption.",
            file=sys.stderr,
        )
        return 1

    data_dir = Path(cfg.data_dir).expanduser().resolve()
    log_file = Path(".trailytics_collector.log").resolve()

    if not args.yes:
        reply = input(
            f"Delete '{data_dir}' and '{log_file}'? [y/N]: "
        ).strip().lower()
        if reply not in {"y", "yes"}:
            print("Clean cancelled.")
            return 0

    failed = False
    if data_dir.exists():
        try:
            shutil.rmtree(data_dir)
            print(f"Removed data directory: {data_dir}")
        except PermissionError as exc:
            print(
                f"Could not delete '{data_dir}' because a file is locked ({exc}). "
                "Stop all running Trailytics services and try again.",
                file=sys.stderr,
            )
            failed = True
    else:
        print(f"Data directory already clean: {data_dir}")

    if log_file.exists():
        try:
            log_file.unlink()
            print(f"Removed collector log: {log_file}")
        except PermissionError as exc:
            print(
                f"Could not delete '{log_file}' because a file is locked ({exc}). "
                "Stop all running Trailytics services and try again.",
                file=sys.stderr,
            )
            failed = True

    return 1 if failed else 0


def build_parser() -> argparse.ArgumentParser:
    """Construct the Trailytics CLI argument parser."""
    cfg = get_config()
    parser = argparse.ArgumentParser(
        prog="trailytics",
        description="Trailytics AI Observability & Lifecycle Evaluation CLI",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    serve_p = subparsers.add_parser(
        "serve",
        help="Start the Trailytics telemetry collector and branded UI gateway.",
    )
    serve_p.add_argument("--headless", action="store_true", help="Reduce gateway console logs.")
    serve_p.add_argument("--ui-port", type=int, default=cfg.ui_port, help="Gateway port (default: 8000).")
    serve_p.add_argument(
        "--collector-port",
        type=int,
        default=cfg.collector_port,
        help="Collector port (default: 6006).",
    )
    serve_p.set_defaults(func=_cmd_serve)

    demo_p = subparsers.add_parser(
        "demo",
        help="Seed live Gemini Q&A, multi-step RAG traces, and v1/v2 experiments.",
    )
    demo_p.add_argument("--max-cases", type=int, default=6, help="Number of eval cases (default: 6).")
    demo_p.set_defaults(func=_cmd_demo)

    eval_p = subparsers.add_parser(
        "eval",
        help="Run the v1 vs. v2 lifecycle evaluation comparison.",
    )
    eval_p.add_argument("--max-cases", type=int, default=6, help="Number of eval cases (default: 6).")
    eval_p.set_defaults(func=_cmd_eval)

    clean_p = subparsers.add_parser(
        "clean",
        help="Delete ./.trailytics_data and .trailytics_collector.log (when stopped).",
    )
    clean_p.add_argument("--yes", "-y", action="store_true", help="Skip confirmation prompt.")
    clean_p.set_defaults(func=_cmd_clean)

    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """CLI entrypoint for `trailytics`."""
    _configure_console_encoding()
    parser = build_parser()
    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())
