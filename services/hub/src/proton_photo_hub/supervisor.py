"""Child-process supervisor for the isolated Node 24 TypeScript Proton Connector sidecar."""

from __future__ import annotations

import secrets
import socket
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path

import httpx


def _find_free_loopback_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


@dataclass(frozen=True)
class RunningConnector:
    url: str
    port: int
    secret: str


class ConnectorSupervisor:
    """Spawns, health-checks, and cleanly stops the TypeScript Proton Connector sidecar."""

    def __init__(
        self,
        *,
        connector_dir: Path,
        host: str = "127.0.0.1",
        port: int | None = None,
        secret: str | None = None,
        node_binary: str = "node",
        data_dir: Path | None = None,
    ) -> None:
        self.connector_dir = connector_dir
        self.host = host
        self.port = port
        self.secret = secret or secrets.token_urlsafe(32)
        self.node_binary = node_binary
        self.data_dir = data_dir
        self.process: subprocess.Popen[bytes] | None = None

    def start(self, *, startup_timeout: float = 10.0) -> RunningConnector:
        entry = self.connector_dir / "dist" / "src" / "index.js"
        if not entry.exists():
            raise FileNotFoundError(
                f"Built Proton connector not found at {entry}. "
                "Run `npm --prefix services/proton-connector run build` first."
            )

        bound_port = self.port if self.port is not None else _find_free_loopback_port()
        url = f"http://{self.host}:{bound_port}"
        import os

        existing_parts = [p for p in os.environ.get("PATH", "").split(os.pathsep) if p]
        for fallback in ("/usr/local/bin", "/usr/bin", "/bin"):
            if fallback not in existing_parts:
                existing_parts.append(fallback)
        merged_env = {
            **os.environ,
            "PATH": os.pathsep.join(existing_parts),
            "CONNECTOR_HOST": self.host,
            "CONNECTOR_PORT": str(bound_port),
            "CONNECTOR_SECRET": self.secret,
        }
        if self.data_dir is not None:
            merged_env["CONNECTOR_DATA_DIR"] = str(self.data_dir.resolve())
        self.process = subprocess.Popen(
            [self.node_binary, str(entry)],
            cwd=str(self.connector_dir),
            env=merged_env,
        )

        deadline = time.monotonic() + startup_timeout
        while time.monotonic() < deadline:
            if self.process.poll() is not None:
                raise RuntimeError(
                    f"Proton connector exited early with code {self.process.returncode}"
                )
            try:
                res = httpx.get(f"{url}/health", timeout=0.5)
                if res.status_code == 200:
                    return RunningConnector(url=url, port=bound_port, secret=self.secret)
            except httpx.HTTPError:
                time.sleep(0.05)

        self.stop()
        raise TimeoutError(f"Proton connector did not become healthy at {url} within timeout")

    def stop(self, *, timeout: float = 5.0) -> None:
        proc = self.process
        if proc is None:
            return
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=timeout)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait(timeout=timeout)
        self.process = None
