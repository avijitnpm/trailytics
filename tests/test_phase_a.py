"""Phase A verification: isolated collector, branded UI gateway, GraphQL proxy, and SDK tracing."""

from __future__ import annotations

import json
import os
import re
import signal
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

from trailytics import Client, track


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


def _wait_http_200(url: str, timeout_s: float = 25.0, proc: subprocess.Popen[str] | None = None) -> None:
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        if proc is not None and proc.poll() is not None:
            raise AssertionError(f"Subprocess exited early ({proc.returncode}) while waiting for {url}")
        try:
            with urllib.request.urlopen(url, timeout=1.5) as resp:
                if resp.status == 200:
                    return
        except (urllib.error.URLError, TimeoutError, OSError):
            time.sleep(0.25)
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


@track(name="phase_a_chain_step", kind="CHAIN", metadata={"phase": "A", "isolated": True})
def sample_chain_op(query: str) -> dict[str, str]:
    """Sample CHAIN-kind traced operation for Phase A verification."""
    return {"answer": f"processed:{query}", "status": "ok"}


def main() -> None:
    import_ts = time.monotonic()
    assert not _is_port_open(6006), "Port 6006 must be free before test_phase_a"
    assert not _is_port_open(8000), "Port 8000 must be free before test_phase_a"

    data_dir = Path("./.trailytics_data")
    pre_existing_data = list(data_dir.rglob("*")) if data_dir.exists() else []
    assert not pre_existing_data, f"Expected ./.trailytics_data to be clean before test, found {pre_existing_data}"

    bin_dir = Path(sys.executable).parent
    collector_bin = bin_dir / "phoenix"
    uvicorn_bin = bin_dir / "uvicorn"

    collector_proc: subprocess.Popen[str] | None = None
    gateway_proc: subprocess.Popen[str] | None = None

    with tempfile.TemporaryDirectory(prefix="trailytics_phase_a_") as tmp_dir:
        log_path = Path(tmp_dir) / "collector.log"
        log_fh = open(log_path, "w", encoding="utf-8")
        try:
            collector_env = os.environ.copy()
            collector_env["PHOENIX_WORKING_DIR"] = tmp_dir

            collector_proc = subprocess.Popen(
                [str(collector_bin), "serve"],
                env=collector_env,
                stdout=log_fh,
                stderr=subprocess.STDOUT,
                text=True,
                start_new_session=True,
            )
            _wait_http_200("http://localhost:6006", timeout_s=45.0, proc=collector_proc)
            print("Collector ready on :6006 (isolated temp PHOENIX_WORKING_DIR).")

            gateway_proc = subprocess.Popen(
                [str(uvicorn_bin), "gateway.app:app", "--host", "127.0.0.1", "--port", "8000"],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.STDOUT,
                text=True,
                start_new_session=True,
            )
            _wait_http_200("http://localhost:8000/", timeout_s=15.0, proc=gateway_proc)
            print("Trailytics Gateway ready on :8000.")

            # 1. Verify branded HTML injection on GET /
            with urllib.request.urlopen("http://localhost:8000/", timeout=5.0) as resp:
                assert resp.status == 200
                html = resp.read().decode("utf-8")
            assert "/_trailytics/trailytics-theme.css" in html, "Missing injected CSS link"
            assert "/_trailytics/trailytics-brand.js" in html, "Missing injected JS script"
            title_match = re.search(r"<title\b[^>]*>(.*?)</title>", html, re.IGNORECASE | re.DOTALL)
            assert title_match and "Trailytics" in title_match.group(1), (
                f"Expected Trailytics in <title>, got: {title_match.group(1) if title_match else None}"
            )
            print("HTML injection verified: title, CSS, and JS present on GET http://localhost:8000/.")

            # 2. Verify all 3 static assets return HTTP 200.
            for asset in (
                "/_trailytics/trailytics-logo.svg",
                "/_trailytics/trailytics-theme.css",
                "/_trailytics/trailytics-brand.js",
            ):
                with urllib.request.urlopen(f"http://localhost:8000{asset}", timeout=5.0) as resp:
                    body = resp.read()
                    assert resp.status == 200 and len(body) > 0, f"Asset {asset} failed"
            print("Static assets verified: logo SVG, theme CSS, and brand JS all returned HTTP 200.")

            # 3. Verify proxied GraphQL query.
            gql_req = urllib.request.Request(
                "http://localhost:8000/graphql",
                data=json.dumps({"query": "{ __typename }"}).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urllib.request.urlopen(gql_req, timeout=5.0) as resp:
                assert resp.status == 200
                gql_json = json.loads(resp.read().decode("utf-8"))
            assert gql_json == {"data": {"__typename": "Query"}}, f"Unexpected GraphQL reply: {gql_json}"
            print(f"Proxied GraphQL query verified: {gql_json}")

            # 4. Verify @track(kind="CHAIN") span ingestion & retrieval via Client.
            elapsed = time.monotonic() - import_ts
            if elapsed < 3.2:
                time.sleep(3.2 - elapsed)

            result = sample_chain_op("phase-a-smoke")
            assert result["status"] == "ok"

            time.sleep(1.5)
            client = Client()
            assert client.health_check() is True
            df = client.get_traces(limit=50)
            assert not df.empty, "Expected trace DataFrame to be non-empty"
            matching = df[df["name"] == "phase_a_chain_step"]
            assert not matching.empty, f"Expected span 'phase_a_chain_step' in traces: {df['name'].tolist()}"
            assert matching.iloc[0]["span_kind"] == "CHAIN", (
                f"Expected span_kind=CHAIN, got {matching.iloc[0]['span_kind']}"
            )
            print(
                f"SDK tracing verified: retrieved {len(matching)} 'phase_a_chain_step' span(s) "
                f"(span_kind={matching.iloc[0]['span_kind']})."
            )
        finally:
            _terminate_pg(gateway_proc)
            _terminate_pg(collector_proc)
            log_fh.close()
            _wait_port_free(8000, timeout_s=10.0)
            _wait_port_free(6006, timeout_s=10.0)

    # 5. Verify ./.trailytics_data remains clean.
    leaked = list(data_dir.rglob("*")) if data_dir.exists() else []
    assert not leaked, f"Test spans leaked into ./.trailytics_data: {leaked}"
    print("Clean port release (:6006, :8000) and isolated ./.trailytics_data verified.")
    print("\nAll Phase A checks passed!")


if __name__ == "__main__":
    main()
