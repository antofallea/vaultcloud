from __future__ import annotations

import time
from pathlib import Path

from fastapi import FastAPI, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles

from app.config import get_config_manager
from app.database import get_db
from app.metrics import metrics_registry
from app.routers import auth, disks, files, settings, setup, vpn

WEB_DIR = Path(__file__).resolve().parents[1] / "web"


def create_app() -> FastAPI:
    cfg = get_config_manager().config
    get_db()  # Ensure schema exists at startup

    app = FastAPI(
        title=cfg.server.cloud_name,
        description="VaultCloud - Personal Self-Hosted Cloud with Disk Selector, WireGuard VPN & Mobile App API",
        version="1.0.0",
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=cfg.server.cors_origins or ["*"],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
        expose_headers=["Content-Disposition", "Content-Range", "Accept-Ranges"],
    )

    @app.middleware("http")
    async def prometheus_telemetry_middleware(request: Request, call_next):
        start = time.perf_counter()
        response = await call_next(request)
        elapsed = time.perf_counter() - start
        if request.url.path != "/metrics":
            metrics_registry.observe_request(request.method, request.url.path, response.status_code, elapsed)
        return response

    # Register API routers
    app.include_router(setup.router)
    app.include_router(auth.router)
    app.include_router(files.router)
    app.include_router(disks.router)
    app.include_router(settings.router)
    app.include_router(vpn.router)

    @app.get("/api/health", tags=["system"])
    def health() -> dict[str, str]:
        return {"status": "ok", "service": get_config_manager().config.server.cloud_name}

    @app.get("/metrics", tags=["observability"], include_in_schema=True)
    def prometheus_metrics() -> Response:
        return PlainTextResponse(
            content=metrics_registry.render_prometheus(),
            media_type="text/plain; version=0.0.4; charset=utf-8",
        )

    # Serve Mobile PWA / Admin Web UI
    if WEB_DIR.exists():
        app.mount("/static", StaticFiles(directory=str(WEB_DIR)), name="static")

        @app.get("/manifest.json", include_in_schema=False)
        def pwa_manifest():
            return FileResponse(str(WEB_DIR / "manifest.json"), media_type="application/manifest+json")

        @app.get("/sw.js", include_in_schema=False)
        def pwa_sw():
            return FileResponse(str(WEB_DIR / "sw.js"), media_type="application/javascript")

        @app.get("/", include_in_schema=False)
        def index():
            return FileResponse(str(WEB_DIR / "index.html"))

        @app.get("/{full_path:path}", include_in_schema=False)
        def spa_fallback(full_path: str):
            if full_path.startswith("api/"):
                return JSONResponse(status_code=404, content={"detail": "Endpoint API non trovato"})
            candidate = (WEB_DIR / full_path).resolve()
            try:
                candidate.relative_to(WEB_DIR.resolve())
                if candidate.is_file():
                    return FileResponse(str(candidate))
            except ValueError:
                pass
            return FileResponse(str(WEB_DIR / "index.html"))

    return app


app = create_app()
