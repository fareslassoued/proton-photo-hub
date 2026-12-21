"""Unified single-command CLI launcher for Proton Photo Hub."""

from __future__ import annotations

import argparse
from pathlib import Path

import uvicorn

from proton_photo_hub.api.app import create_app
from proton_photo_hub.api.context import HubContext
from proton_photo_hub.config import HubSettings
from proton_photo_hub.ml.embeddings import detect_safe_torch_device
from proton_photo_hub.supervisor import ConnectorSupervisor


def _default_repo_root() -> Path:
    return Path(__file__).resolve().parents[4]


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="proton-photo-hub",
        description="Local-first AI hub for encrypted Proton Photos libraries.",
    )
    sub = parser.add_subparsers(dest="command", required=True)
    serve = sub.add_parser("serve", help="Start the local hub, sidecar (if Proton), and web UI.")
    serve.add_argument("--host", default=None)
    serve.add_argument("--port", type=int, default=None)
    serve.add_argument("--source", choices=("proton", "local_folder"), default=None)
    serve.add_argument("--local-folder", type=Path, default=None)
    serve.add_argument("--ml-backend", choices=("real", "stub"), default=None)
    serve.add_argument("--ml-device", choices=("auto", "cpu", "cuda"), default=None)
    serve.add_argument("--web-dist", type=Path, default=None)
    serve.add_argument("--connector-dir", type=Path, default=None)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.command != "serve":
        return 1

    overrides: dict[str, object] = {}
    if args.host is not None:
        overrides["host"] = args.host
    if args.port is not None:
        overrides["port"] = args.port
    if args.source is not None:
        overrides["source_mode"] = args.source
    if args.local_folder is not None:
        overrides["local_folder_path"] = args.local_folder
    if args.ml_backend is not None:
        overrides["ml_backend"] = args.ml_backend
    if args.ml_device is not None:
        overrides["ml_device"] = args.ml_device

    settings = HubSettings(**overrides)
    if settings.ml_backend == "real":
        detect_safe_torch_device(settings.ml_device)
    repo_root = _default_repo_root()
    web_dist = args.web_dist or (repo_root / "web" / "dist")
    connector_dir = args.connector_dir or (repo_root / "services" / "proton-connector")

    supervisor: ConnectorSupervisor | None = None
    connector_url = settings.connector_url
    connector_secret = settings.connector_secret
    ctx: HubContext | None = None

    try:
        if settings.source_mode == "proton" and (not connector_url or not connector_secret):
            supervisor = ConnectorSupervisor(
                connector_dir=connector_dir,
                data_dir=settings.data_dir,
            )
            running = supervisor.start()
            connector_url = running.url
            connector_secret = running.secret

        ctx = HubContext.from_settings(
            settings,
            connector_url=connector_url,
            connector_secret=connector_secret,
        )
        app = create_app(
            ctx,
            web_dist_dir=web_dist if web_dist.exists() else None,
            start_scheduler=True,
        )
        uvicorn.run(app, host=settings.host, port=settings.port)
        return 0
    finally:
        if ctx is not None:
            ctx.close()
        if supervisor is not None:
            supervisor.stop()


if __name__ == "__main__":
    raise SystemExit(main())
