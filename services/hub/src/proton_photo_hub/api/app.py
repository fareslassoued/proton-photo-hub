"""FastAPI application factory assembling all ``/api/v1/*`` routers and SPA fallback."""

from __future__ import annotations

from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import APIRouter, FastAPI, HTTPException, status
from fastapi.responses import FileResponse

from proton_photo_hub.api.context import HubContext
from proton_photo_hub.api.routes import (
    collections,
    events,
    media,
    pairing,
    people,
    places,
    search,
    sync,
)


def create_app(
    context: HubContext,
    *,
    web_dist_dir: Path | None = None,
    start_scheduler: bool = True,
) -> FastAPI:
    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        if start_scheduler:
            context.scheduler.start()
        try:
            yield
        finally:
            context.scheduler.stop()

    app = FastAPI(
        title="Proton Photo Hub API",
        version="0.1.0",
        lifespan=lifespan,
    )
    app.state.context = context

    api_v1 = APIRouter(prefix="/api/v1")
    api_v1.include_router(sync.router)
    api_v1.include_router(media.router)
    api_v1.include_router(search.router)
    api_v1.include_router(places.router)
    api_v1.include_router(people.router)
    api_v1.include_router(collections.router)
    api_v1.include_router(events.router)
    api_v1.include_router(pairing.router)
    app.include_router(api_v1)

    if web_dist_dir is not None and (web_dist_dir / "index.html").exists():
        resolved_dist = web_dist_dir.resolve()
        index_html = resolved_dist / "index.html"

        @app.get("/{full_path:path}", include_in_schema=False)
        def serve_spa(full_path: str) -> FileResponse:
            if full_path.startswith("api/"):
                raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Not found")
            if full_path:
                candidate = (resolved_dist / full_path).resolve()
                if candidate.is_relative_to(resolved_dist) and candidate.is_file():
                    if candidate == index_html:
                        return FileResponse(index_html, headers={"Cache-Control": "no-cache"})
                    if candidate == resolved_dist / "sw.js":
                        return FileResponse(
                            candidate,
                            media_type="application/javascript",
                            headers={"Cache-Control": "no-cache"},
                        )
                    if candidate == resolved_dist / "manifest.webmanifest":
                        return FileResponse(
                            candidate,
                            media_type="application/manifest+json",
                            headers={"Cache-Control": "no-cache"},
                        )
                    if candidate.is_relative_to(resolved_dist / "assets"):
                        return FileResponse(
                            candidate,
                            headers={"Cache-Control": "public, max-age=31536000, immutable"},
                        )
                    return FileResponse(candidate)
            return FileResponse(index_html, headers={"Cache-Control": "no-cache"})

    return app
