"""Phase C verification: unified CLI help check and 2x isolated cold-boot cycles."""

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


def _wait_http_200(
    url: str,
    timeout_s: float = 60.0,
    proc: subprocess.Popen[str] | None = None,
) -> None:
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        if proc is not None and proc.poll() is not None:
            out, _ = proc.communicate()
            raise AssertionError(f"CLI exited early ({proc.returncode}) waiting for {url}:\n{out}")
        try:
            with urllib.request.urlopen(url, timeout=1.5) as resp:
                if resp.status == 200:
                    return
        except (urllib.error.URLError, TimeoutError, OSError):
            time.sleep(0.3)
    raise AssertionError(f"Timed out after {timeout_s}s waiting for HTTP 200 at {url}")


def test_cli_help() -> None:
    """Verify `.venv/bin/trailytics --help` exits 0 and exposes all 4 subcommands."""
    trailytics_bin = str(Path(sys.executable).parent / "trailytics")
    proc = subprocess.run(
        [trailytics_bin, "--help"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, f"trailytics --help failed: {proc.stderr}"
    for subcmd in ("serve", "demo", "eval", "clean"):
        assert subcmd in proc.stdout, f"Missing subcommand '{subcmd}' in --help output"
    print("[CLI Help] Verified `trailytics --help` lists serve, demo, eval, and clean.")


def run_cold_boot_cycle(cycle: int) -> None:
    """Run one full cold-boot cycle of `trailytics serve --headless` in an isolated temp dir."""
    assert not _is_port_open(6006), f"Cycle {cycle}: port 6006 occupied before boot"
    assert not _is_port_open(8000), f"Cycle {cycle}: port 8000 occupied before boot"

    trailytics_bin = str(Path(sys.executable).parent / "trailytics")
    with tempfile.TemporaryDirectory(prefix=f"trailytics_phase_c_{cycle}_") as tmp_dir:
        env = os.environ.copy()
        env["TRAILYTICS_DATA_DIR"] = tmp_dir

        proc = subprocess.Popen(
            [trailytics_bin, "serve", "--headless"],
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
        )
        try:
            _wait_http_200("http://localhost:8000/", timeout_s=60.0, proc=proc)

            with urllib.request.urlopen("http://localhost:8000/", timeout=5.0) as resp:
                assert resp.status == 200
                html = resp.read().decode("utf-8")
            assert "/_trailytics/trailytics-theme.css" in html
            assert "/_trailytics/trailytics-brand.js" in html
            title_match = re.search(r"<title\b[^>]*>(.*?)</title>", html, re.IGNORECASE | re.DOTALL)
            assert title_match and "Trailytics" in title_match.group(1)

            gql_req = urllib.request.Request(
                "http://localhost:8000/graphql",
                data=json.dumps({"query": "{ __typename }"}).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urllib.request.urlopen(gql_req, timeout=5.0) as resp:
                assert resp.status == 200
                gql_json = json.loads(resp.read().decode("utf-8"))
            assert gql_json == {"data": {"__typename": "Query"}}, f"Unexpected GraphQL: {gql_json}"

            proc.send_signal(signal.SIGINT)
            stdout_text, _ = proc.communicate(timeout=15.0)
            assert proc.returncode == 0, (
                f"Cycle {cycle}: expected exit 0 on SIGINT, got {proc.returncode}\n{stdout_text}"
            )
            assert "Trailytics AI Observability & Evaluation Platform" in stdout_text
            lower_banner = stdout_text.lower()
            assert "phoenix" not in lower_banner and "arize" not in lower_banner, (
                f"Vendor name leaked in CLI startup banner:\n{stdout_text}"
            )

            _wait_port_free(6006, timeout_s=10.0)
            _wait_port_free(8000, timeout_s=10.0)
            print(
                f"[Cold Boot {cycle}/2] PASSED — HTTP 200 on :8000, HTML branding + GraphQL OK, "
                "Trailytics-only banner verified, ports :6006 & :8000 released on SIGINT."
            )
        except Exception:
            if proc.poll() is None:
                proc.terminate()
                proc.wait(timeout=5.0)
            raise


def main() -> None:
    data_dir = Path("./.trailytics_data")
    pre_existing = list(data_dir.rglob("*")) if data_dir.exists() else []
    assert not pre_existing, f"Expected ./.trailytics_data clean before test, found {pre_existing}"

    test_cli_help()
    run_cold_boot_cycle(1)
    run_cold_boot_cycle(2)

    leaked = list(data_dir.rglob("*")) if data_dir.exists() else []
    assert not leaked, f"Test data leaked into ./.trailytics_data: {leaked}"
    print("Isolated ./.trailytics_data verified (zero test spans).")
    print("\nAll Phase C CLI & cold-boot checks passed!")


if __name__ == "__main__":
    main()
