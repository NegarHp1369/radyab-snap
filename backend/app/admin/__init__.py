"""Optional team-only SQLAdmin mount, separate from passenger/operator accounts."""

from pathlib import Path

from fastapi import FastAPI
from sqladmin import Admin
from sqladmin.authentication import login_required
from sqlalchemy.ext.asyncio import async_sessionmaker
from starlette.middleware import Middleware
from starlette.requests import Request
from starlette.responses import RedirectResponse

from app.settings import Settings

from .auth import AdminAuth, AdminBoundary, csrf_token
from .views import register_views


class TeamAdmin(Admin):
    @login_required
    async def index(self, request: Request) -> RedirectResponse:
        return RedirectResponse(request.url_for("admin:list", identity="case"), status_code=302)


def mount_admin(app: FastAPI, config: Settings, sessions: async_sessionmaker) -> None:
    if not config.admin_origin or not config.admin_accounts:
        return

    @app.get("/admin", include_in_schema=False)
    async def admin_root() -> RedirectResponse:
        return RedirectResponse("/admin/")

    panel = TeamAdmin(
        app,
        title="Radyab Admin",
        session_maker=sessions,
        authentication_backend=AdminAuth(config),
        middlewares=[Middleware(AdminBoundary, origin=config.admin_origin)],
        templates_dir=str(Path(__file__).parent / "templates"),
    )
    panel.templates.env.globals["csrf_token"] = csrf_token
    register_views(panel)
