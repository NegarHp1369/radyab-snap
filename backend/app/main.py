import asyncio
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import APIRouter, FastAPI, HTTPException
from fastapi.exception_handlers import request_validation_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from starlette.requests import Request
from starlette.responses import JSONResponse

from app.accounts.router import login
from app.accounts.router import router as accounts_router
from app.admin import mount_admin
from app.assistant.router import router as assistant_router
from app.chat.router import router as chat_router
from app.items.router import router as items_router
from app.operations.router import router as operations_router
from app.reservations.router import router as reservations_router
from app.settings import Settings, async_url

WEB = Path(__file__).resolve().parents[2] / "frontend" / "dist"
API_PREFIX = "/api/v1"
BUSINESS_ROUTERS = (
    accounts_router,
    chat_router,
    operations_router,
    items_router,
    reservations_router,
    assistant_router,
)


def create_app(settings: Settings | None = None, web: Path = WEB) -> FastAPI:
    config = settings or Settings()
    admin_sessions = async_sessionmaker(expire_on_commit=False)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        engine = create_async_engine(async_url(config.database_url), pool_pre_ping=True)
        app.state.sessions = async_sessionmaker(engine, expire_on_commit=False)
        admin_sessions.configure(bind=engine)
        try:
            yield
        finally:
            await engine.dispose()

    app = FastAPI(
        title="Radyab Snap",
        lifespan=lifespan,
        openapi_url=None if config.preview_only else "/openapi.json",
    )
    app.state.settings = config

    @app.exception_handler(RequestValidationError)
    async def validation_error(request: Request, exc: RequestValidationError) -> JSONResponse:
        # Missing fields can make FastAPI include the entire submitted password in "input".
        if request.scope.get("endpoint") is login:
            return JSONResponse({"detail": "Invalid login input"}, status_code=422)
        return await request_validation_exception_handler(request, exc)

    api = APIRouter(prefix=API_PREFIX)

    @api.get("/health")
    async def health() -> dict[str, str]:
        return {"status": "ok"}

    @api.get("/ready")
    async def ready() -> dict[str, str]:
        try:
            async with asyncio.timeout(4), app.state.sessions() as db:
                revision = await db.scalar(text("SELECT version_num FROM alembic_version LIMIT 1"))
                if not revision:
                    raise HTTPException(503, "Database unavailable")
        except (SQLAlchemyError, OSError, TimeoutError) as exc:
            raise HTTPException(503, "Database unavailable") from exc
        return {"status": "ok"}

    app.include_router(api)
    if (web / "assets").is_dir():
        app.mount("/assets", StaticFiles(directory=web / "assets"), name="assets")

    if config.preview_only:

        @app.get("/")
        async def preview() -> FileResponse:
            if not (web / "preview.html").is_file():
                raise HTTPException(503, "Preview unavailable")
            return FileResponse(web / "preview.html")

        return app

    # Keep feature routes outside the public preview and ahead of the SPA fallback.
    for router in BUSINESS_ROUTERS:
        app.include_router(router, prefix=API_PREFIX)
    mount_admin(app, config, admin_sessions)
    if (web / "index.html").is_file():

        @app.get("/{path:path}", include_in_schema=False)
        async def frontend(path: str) -> FileResponse:
            if path.split("/", 1)[0] in {"api", "admin"}:
                raise HTTPException(404, "Not found")
            return FileResponse(web / "index.html")

    return app


app = create_app()
