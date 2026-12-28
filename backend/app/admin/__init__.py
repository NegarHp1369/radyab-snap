"""Optional team-only SQLAdmin mount, separate from passenger/operator accounts."""

from pathlib import Path

from fastapi import FastAPI
from sqladmin import Admin
from sqladmin.authentication import login_required
from sqlalchemy.ext.asyncio import async_sessionmaker
from starlette.middleware import Middleware
from starlette.requests import Request
from starlette.responses import RedirectResponse, Response

from app.settings import Settings

from .auth import AdminAuth, AdminBoundary, csrf_token
from .catalog import TeamCatalog


class TeamAdmin(Admin):
    @login_required
    async def index(self, request: Request) -> Response:
        if not self.views:
            return await self.templates.TemplateResponse(request, "sqladmin/index.html")
        url = request.url_for("admin:list", identity=self.views[0].identity)
        return RedirectResponse(url, status_code=302)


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
        authorization_backend=TeamCatalog(),
        middlewares=[Middleware(AdminBoundary, origin=config.admin_origin)],
        templates_dir=str(Path(__file__).parent / "templates"),
    )
    panel.templates.env.globals["csrf_token"] = csrf_token
