"""Twiggy Genie FastAPI entrypoint: Commerce REST API + Remote Streamable HTTP MCP (/mcp) + SPA."""

from __future__ import annotations

import asyncio
import sys
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

# Ensure backend package imports work regardless of working directory
BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.api.routes import auth, cart, chat, orders, profile, restaurants, eval
from app.core.config import FRONTEND_DIST_DIR, get_settings
from app.core.exceptions import TwiggyError
from app.mcp_server.server import build_mcp_asgi_app, mcp
from app.services.simulator import run_order_simulator
from scripts.init_db import init_and_seed


def create_app() -> FastAPI:
    settings = get_settings()
    stop_event = asyncio.Event()
    sim_task: asyncio.Task | None = None

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        nonlocal sim_task
        init_and_seed()
        if settings.enable_order_simulator:
            sim_task = asyncio.create_task(run_order_simulator(stop_event, interval_seconds=5.0))

        async with mcp.session_manager.run():
            yield

        stop_event.set()
        if sim_task:
            sim_task.cancel()
            try:
                await sim_task
            except asyncio.CancelledError:
                pass

    app = FastAPI(
        title="Twiggy Genie API",
        version="1.0.0",
        description=(
            "Twiggy Commerce API, remote Streamable HTTP MCP Server (/mcp), "
            "and Genie streaming AI food-ordering agent."
        ),
        lifespan=lifespan,
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origin_list,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
        expose_headers=["Mcp-Session-Id"],
    )

    @app.exception_handler(TwiggyError)
    async def _twiggy_error_handler(_request: Request, exc: TwiggyError):
        return JSONResponse(status_code=exc.status_code, content=exc.to_dict())

    # REST API routers under /api
    app.include_router(auth.router, prefix="/api")
    app.include_router(eval.router, prefix="/api")
    app.include_router(profile.router, prefix="/api")
    app.include_router(restaurants.router, prefix="/api")
    app.include_router(cart.router, prefix="/api")
    app.include_router(orders.router, prefix="/api")
    app.include_router(chat.router, prefix="/api")

    @app.get("/api/health", tags=["system"])
    def health():
        return {
            "status": "ok",
            "service": "twiggy-genie",
            "mcp_endpoint": "/mcp",
            "transport": "streamable-http",
        }

    # Mount Remote Streamable HTTP MCP Server at /mcp (authenticated with Bearer token)
    app.mount("/mcp", build_mcp_asgi_app())

    # Serve built React frontend SPA when present (for single-link production deployment)
    if FRONTEND_DIST_DIR.exists() and (FRONTEND_DIST_DIR / "index.html").exists():
        assets_dir = FRONTEND_DIST_DIR / "assets"
        if assets_dir.exists():
            app.mount("/assets", StaticFiles(directory=str(assets_dir)), name="assets")

        @app.get("/{full_path:path}", include_in_schema=False)
        def serve_spa(full_path: str):
            if full_path.startswith(("api/", "mcp")):
                return JSONResponse({"error": "Not found"}, status_code=404)
            candidate = FRONTEND_DIST_DIR / full_path
            if full_path and candidate.exists() and candidate.is_file():
                return FileResponse(str(candidate))
            return FileResponse(str(FRONTEND_DIST_DIR / "index.html"))

    return app


app = create_app()
