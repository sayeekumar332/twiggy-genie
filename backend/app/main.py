from contextlib import asynccontextmanager
from pathlib import Path
from typing import Optional

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse
from sqlalchemy import func, select
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker

from .api import router
from .chat_api import default_llm_factory, router as chat_router
from .db import SessionLocal, engine as default_engine
from .errors import ServiceError
from .mcp_app import BearerAuthMiddleware, build_mcp
from .models import Base, Restaurant
from .tracking import router as tracking_router
from .seed import seed

WEB_DIR = Path(__file__).resolve().parents[2] / "web"


def create_app(session_factory: Optional[sessionmaker] = None, engine: Optional[Engine] = None) -> FastAPI:
    """Build the app: REST under /api, the MCP server at /mcp, health at /health.

    The defaults use DATABASE_URL; tests pass their own in-memory engine."""
    session_factory = session_factory or SessionLocal
    engine = engine or default_engine
    mcp = build_mcp(session_factory)
    mcp_asgi = BearerAuthMiddleware(mcp.streamable_http_app(), session_factory)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        # Create tables and load the dataset on first start, so a fresh deploy just works.
        Base.metadata.create_all(engine)
        with Session(engine) as session:
            if not session.scalar(select(func.count()).select_from(Restaurant)):
                seed(session)
        async with mcp.session_manager.run():
            yield

    app = FastAPI(title="Twiggy Commerce API + MCP", lifespan=lifespan)
    app.state.session_factory = session_factory
    app.state.mcp = mcp
    app.state.llm_factory = default_llm_factory   # tests swap in a scripted fake
    app.include_router(tracking_router)   # before `router`: /orders/{id}/stream must not be shadowed
    app.include_router(router)
    app.include_router(chat_router)

    @app.exception_handler(ServiceError)
    async def service_error_handler(request: Request, exc: ServiceError):
        return JSONResponse(status_code=exc.http_status, content=exc.to_dict())

    # HEAD too: uptime monitors probe with HEAD, and an unmatched method would fall
    # through to the MCP mount below and come back 401.
    @app.api_route("/health", methods=["GET", "HEAD"])
    def health() -> dict:
        return {"status": "ok"}

    @app.get("/", include_in_schema=False)
    def home():
        return FileResponse(WEB_DIR / "index.html")

    app.mount("/", mcp_asgi)  # last: only /mcp is served here, everything above wins
    return app


app = create_app()
