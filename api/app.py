"""FastAPI application entry point for your-learning."""

from contextlib import asynccontextmanager
from pathlib import Path
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

from api.demo_guard import is_blocked_route, is_demo_active
from api.dependencies import get_container, set_container
from api.routes.chat import router as chat_router
from api.routes.documents import router as documents_router
from api.routes.health import router as health_router
from api.routes.llm_settings import router as llm_settings_router
from api.routes.project_studio import router as project_studio_router
from api.routes.users import router as users_router
from api.routes.ws import router as ws_router
from config.settings import settings

FRONTEND_DIST = Path("frontend/dist")


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Initialize container on startup
    container = get_container()
    app.state.container = container
    yield
    # Cleanup durable database clients cleanly on shutdown
    singletons = getattr(container, "_singletons", {})
    for key in ("vector_db", "graph_db"):
        svc = singletons.get(key)
        if svc is not None and hasattr(svc, "close"):
            try:
                svc.close()
            except Exception:
                pass
    set_container(None)


def create_app() -> FastAPI:
    """Create and configure FastAPI application instance."""
    app = FastAPI(
        title="Your Learning - Cognitive AI Studio API",
        description="FastAPI Backend for next-generation multi-agent interactive learning classroom",
        version="1.0.0",
        lifespan=lifespan,
    )

    # CORS configuration for Vite frontend
    app.add_middleware(
        CORSMiddleware,
        allow_origins=[
            "http://localhost:5173",
            "http://127.0.0.1:5173",
            "http://localhost:3000",
            "http://127.0.0.1:3000",
        ],
        allow_origin_regex=r"^https?://.*",
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.middleware("http")
    async def block_demo_mutations(request: Request, call_next):
        if is_demo_active(request.headers) and is_blocked_route(request.method, request.url.path):
            return JSONResponse({"detail": "This action is disabled in the public demo."}, status_code=403)
        return await call_next(request)

    # Include routes
    app.include_router(health_router)
    app.include_router(llm_settings_router)
    app.include_router(documents_router)
    app.include_router(chat_router)
    app.include_router(users_router)
    app.include_router(project_studio_router)
    app.include_router(ws_router)

    assets_dir = Path("storage/assets")
    assets_dir.mkdir(parents=True, exist_ok=True)
    app.mount("/api/assets", StaticFiles(directory=str(assets_dir)), name="assets")

    if (settings.demo_mode or is_demo_active()) and (FRONTEND_DIST / "index.html").exists():
        # Single-origin web demo: the built SPA is served at "/" after all API routes.
        app.mount("/", StaticFiles(directory=str(FRONTEND_DIST), html=True), name="frontend")
        return app

    @app.get("/")
    def root():
        return {
            "name": "Your Learning API",
            "status": "online",
            "docs_url": "/docs",
            "version": "1.0.0",
        }

    return app


app = create_app()


if __name__ == "__main__":
    import uvicorn
    uvicorn.run("api.app:app", host="0.0.0.0", port=8000, reload=True)
