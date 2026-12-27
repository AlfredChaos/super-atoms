"""Test harness helpers: spawn the mock MCP server subprocess on a free port."""

from __future__ import annotations

import socket
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path

SPIKE_DIR = Path(__file__).resolve().parent.parent


def free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def wait_for_port(host: str, port: int, timeout: float = 10.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            with socket.create_connection((host, port), timeout=0.25):
                return
        except OSError:
            time.sleep(0.05)
    raise TimeoutError(f"mock MCP server did not listen on {host}:{port} within {timeout}s")


@dataclass
class MockMCPServer:
    port: int
    session_token: str
    process: subprocess.Popen[bytes]

    @property
    def url(self) -> str:
        # FastMCP streamable-http default path is /mcp
        return f"http://127.0.0.1:{self.port}/mcp"

    def stop(self) -> None:
        if self.process.poll() is None:
            self.process.terminate()
            try:
                self.process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self.process.kill()
                self.process.wait(timeout=5)


def start_mock_mcp_server(session_token: str = "mock-session-token") -> MockMCPServer:
    port = free_port()
    process = subprocess.Popen(
        [
            sys.executable,
            str(SPIKE_DIR / "t0_05" / "mock_mcp_server.py"),
            "--port",
            str(port),
            "--session-token",
            session_token,
        ],
        cwd=str(SPIKE_DIR),
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
    )
    try:
        wait_for_port("127.0.0.1", port)
    except Exception:
        process.terminate()
        try:
            _out, err = process.communicate(timeout=5)
        except subprocess.TimeoutExpired:
            process.kill()
            err = b""
        raise RuntimeError(f"mock MCP server failed to start: {err.decode(errors='replace')[:800]}")
    return MockMCPServer(port=port, session_token=session_token, process=process)
