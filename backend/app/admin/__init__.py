"""Optional team-only SQLAdmin mount, separate from passenger/operator accounts."""

from pathlib import Path

from fastapi import FastAPI
from sqladmin import Admin
from sqladmin.authentication import login_required
from sqladmin.helpers import object_identifier_values
from sqlalchemy import select, tuple_
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import async_sessionmaker
from starlette.exceptions import HTTPException
from starlette.middleware import Middleware
from starlette.requests import Request
from starlette.responses import PlainTextResponse, RedirectResponse, Response

from app.settings import Settings

from .auth import AdminAuth, AdminBoundary, csrf_token
from .catalog import TeamCatalog
from .views import WritableView, write_error


class TeamAdmin(Admin):
    @login_required
    async def index(self, request: Request) -> Response:
        if not self.views:
            return await self.templates.TemplateResponse(request, "sqladmin/index.html")
        url = request.url_for("admin:list", identity=self.views[0].identity)
        return RedirectResponse(url, status_code=302)

    @login_required
    async def delete(self, request: Request) -> Response:
        # Stock SQLAdmin commits each selected row separately. One failed foreign key
        # must roll back the entire selection, without sending SQL errors to the client.
        view = self._find_model_view(request.path_params["identity"])
        if (
            not isinstance(view, WritableView)
            or not view.can_delete
            or not view.is_accessible(request)
        ):
            raise HTTPException(403)
        pks = request.query_params.get("pks", "").split(",")
        if not all(pks) or len(pks) > 50:
            return PlainTextResponse("Select between 1 and 50 records.", status_code=400)
        try:
            keys = [object_identifier_values(pk, view.model) for pk in pks]
        except (ValueError, TypeError):
            return PlainTextResponse("Invalid record ID.", status_code=400)
        stmt = select(view.model).where(tuple_(*view.pk_columns).in_(keys)).with_for_update()
        try:
            async with self.session_maker.begin() as session:
                rows = (await session.scalars(stmt)).all()
                if len(rows) != len(keys):
                    return PlainTextResponse(
                        "Refresh and select existing records.", status_code=404
                    )
                for row in rows:
                    if not await view.check_can_delete(request, row):
                        raise HTTPException(403)
                    await session.delete(row)
        except SQLAlchemyError as exc:
            return PlainTextResponse(write_error(exc), status_code=409)
        view.log_change(request, "deleted", pks)
        url = request.url_for("admin:list", identity=view.identity)
        return Response(headers={"HX-Redirect": str(url)})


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
