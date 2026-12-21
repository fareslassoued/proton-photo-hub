from __future__ import annotations

from pathlib import Path

import httpx
import pytest

from proton_photo_hub.api.app import create_app
from proton_photo_hub.api.context import HubContext
from proton_photo_hub.cli import build_parser
from proton_photo_hub.config import HubSettings
from proton_photo_hub.supervisor import ConnectorSupervisor

REPO_ROOT = Path(__file__).resolve().parents[3]
CONNECTOR_DIR = REPO_ROOT / "services" / "proton-connector"


def test_connector_supervisor_starts_authenticates_and_terminates_cleanly() -> None:
    supervisor = ConnectorSupervisor(connector_dir=CONNECTOR_DIR)
    try:
        info = supervisor.start()
        assert info.url.startswith("http://127.0.0.1:")
        assert len(info.secret) >= 24

        health = httpx.get(f"{info.url}/health", timeout=5.0)
        assert health.status_code == 200
        assert health.json()["status"] == "ok"

        no_secret = httpx.get(f"{info.url}/auth/status", timeout=5.0)
        assert no_secret.status_code == 401

        with_secret = httpx.get(
            f"{info.url}/auth/status",
            headers={"X-Connector-Secret": info.secret},
            timeout=5.0,
        )
        assert with_secret.status_code == 200
    finally:
        proc = supervisor.process
        supervisor.stop()
        if proc is not None:
            assert proc.poll() is not None


@pytest.mark.asyncio
async def test_spa_fallback_serves_web_dist_and_preserves_api_404(tmp_path: Path) -> None:
    dist = tmp_path / "dist"
    dist.mkdir()
    (dist / "index.html").write_text("<html><body>HUB-SPA</body></html>")
    photos = tmp_path / "photos"
    photos.mkdir()

    ctx = HubContext.from_settings(
        HubSettings(
            _env_file=None,
            data_dir=tmp_path / "data",
            source_mode="local_folder",
            local_folder_path=photos,
            ml_backend="stub",
        )
    )
    app = create_app(ctx, web_dist_dir=dist, start_scheduler=False)
    try:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app, client=("127.0.0.1", 52000)),
            base_url="http://127.0.0.1:8787",
        ) as client:
            assert "HUB-SPA" in (await client.get("/")).text
            assert "HUB-SPA" in (await client.get("/people")).text
            assert (await client.get("/api/v1/health")).status_code == 200
            missing_api = await client.get("/api/v1/does-not-exist")
            assert missing_api.status_code == 404
    finally:
        ctx.close()


def test_cli_parser_accepts_serve_options() -> None:
    parser = build_parser()
    args = parser.parse_args(
        [
            "serve",
            "--host",
            "0.0.0.0",
            "--port",
            "9090",
            "--source",
            "local_folder",
            "--local-folder",
            "/tmp/photos",
            "--ml-backend",
            "stub",
            "--web-dist",
            "/tmp/dist",
        ]
    )
    assert args.command == "serve"
    assert args.host == "0.0.0.0"
    assert args.port == 9090
    assert args.source == "local_folder"
    assert args.local_folder == Path("/tmp/photos")
    assert args.ml_backend == "stub"
    assert args.web_dist == Path("/tmp/dist")


def test_connector_supervisor_preserves_existing_path(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    captured_env: dict[str, str] = {}

    class _FakeProc:
        returncode = None

        def poll(self):
            return None

        def terminate(self):
            self.returncode = 0

        def wait(self, timeout: float = 5.0):
            return 0

    def _fake_popen(cmd, cwd, env):
        captured_env.update(env)
        return _FakeProc()

    connector_dir = tmp_path / "proton-connector"
    entry = connector_dir / "dist" / "src" / "index.js"
    entry.parent.mkdir(parents=True)
    entry.write_text("// stub connector entrypoint\n", encoding="utf-8")

    monkeypatch.setenv("PATH", "/home/user/.nvm/versions/node/v24/bin:/usr/bin")
    monkeypatch.setattr("proton_photo_hub.supervisor.subprocess.Popen", _fake_popen)
    monkeypatch.setattr(
        "proton_photo_hub.supervisor.httpx.get",
        lambda url, timeout=0.5: httpx.Response(200, json={"status": "ok"}),
    )
    supervisor = ConnectorSupervisor(connector_dir=connector_dir, data_dir=Path("/tmp/hub-data"))
    try:
        supervisor.start()
        assert "/home/user/.nvm/versions/node/v24/bin" in captured_env["PATH"]
        assert "/usr/local/bin" in captured_env["PATH"]
        assert captured_env["CONNECTOR_DATA_DIR"] == str(Path("/tmp/hub-data").resolve())
    finally:
        supervisor.stop()
