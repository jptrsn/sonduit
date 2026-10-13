"""Sonduit FastAPI application factory and Ingress path handling."""

from collections.abc import Awaitable, Callable
from pathlib import Path

from fastapi import FastAPI, Request
from starlette.responses import Response
from starlette.staticfiles import StaticFiles

from app.api.health import router as health_router

INGRESS_PATH_HEADER = "X-Ingress-Path"

STATIC_DIR = Path(__file__).parent / "static"


def normalize_ingress_path(raw: str) -> str:
    """Normalize the X-Ingress-Path header to a bare prefix ("" means root)."""
    path = raw.strip()
    if not path.startswith("/"):
        path = f"/{path}"
    return path.rstrip("/")


def create_app() -> FastAPI:
    application = FastAPI(title="Sonduit", version="1.0.0")

    @application.middleware("http")
    async def resolve_ingress_path(
        request: Request,
        call_next: Callable[[Request], Awaitable[Response]],
    ) -> Response:
        prefix = normalize_ingress_path(request.headers.get(INGRESS_PATH_HEADER, ""))
        request.state.ingress_path = prefix
        path = request.scope["path"]
        if prefix and (path == prefix or path.startswith(prefix + "/")):
            request.scope["path"] = path[len(prefix) :] or "/"
        return await call_next(request)

    application.include_router(health_router, prefix="/api")
    if STATIC_DIR.is_dir():
        application.mount("/", StaticFiles(directory=STATIC_DIR, html=True), name="static")

    return application
