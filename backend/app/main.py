import asyncio
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import APIRouter, FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.admin import mount_admin
from app.settings import Settings, async_url

WEB = Path(__file__).resolve().parents[2] / "frontend" / "dist"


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
    api = APIRouter(prefix="/api/v1")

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

    # Register business routers here, after the public preview boundary.
    mount_admin(app, config, admin_sessions)
    if (web / "index.html").is_file():

        @app.get("/{path:path}", include_in_schema=False)
        async def frontend(path: str) -> FileResponse:
            if path.split("/", 1)[0] in {"api", "admin"}:
                raise HTTPException(404, "Not found")
            return FileResponse(web / "index.html")

    return app


app = create_app()
