"""Build the team's SQLAdmin views without modifying the application's ORM models."""

import logging
import re

from sqladmin import Admin, ModelView
from sqladmin._menu import Menu
from sqladmin.filters import BooleanFilter, StaticValuesFilter
from sqladmin.helpers import slugify_class_name
from sqlalchemy import JSON, BigInteger, Boolean, Enum, String, Table, func, select
from sqlalchemy.orm import registry
from starlette.exceptions import HTTPException
from starlette.requests import Request
from wtforms.validators import DataRequired, Length

logger = logging.getLogger(__name__)

# Preserve existing links and menu order. All other tables use their database names.
NAMES = {
    "cases": "Case",
    "case_events": "CaseEvent",
    "items": "Item",
    "reservations": "Reservation",
    "driver_reports": "DriverReport",
    "users": "User",
    "trips": "Trip",
    "vehicles": "Vehicle",
    "messages": "Message",
    "internal_notes": "InternalNote",
    "ai_requests": "AIRequest",
    "chat_summaries": "ChatSummary",
}

PRIVATE_COLUMNS = {
    "cases": {"close_reason"},
    "case_events": {"request_id", "request_hash"},
    "reservations": {"reserve_reason", "cancel_reason"},
    "driver_reports": {"description", "found_location", "private_mark"},
    "trips": {"origin", "destination"},
    "vehicles": {"plate"},
    "messages": {"body", "client_message_id"},
    "internal_notes": {"body", "client_note_id"},
    "ai_requests": {"request_id", "error_code"},
    "chat_summaries": {"model_text", "edited_text"},
}
CREDENTIALS = {
    "password",
    "password_hash",
    "hashed_password",
    "secret",
    "api_key",
    "token",
    "access_token",
    "refresh_token",
    "private_key",
}


class EnumFilter(StaticValuesFilter):
    def __init__(self, column):
        super().__init__(column, [(v, v) for v in column.type.enums])

    async def get_filtered_query(self, query, value, model):
        if value not in {"__all", "", *(v for v, _ in self.values)}:
            raise HTTPException(400, "Invalid filter")
        return await super().get_filtered_query(query, value, model)


class TeamView(ModelView):
    can_create = can_delete = can_edit = can_export = can_import = False
    page_size = 25
    page_size_options = [10, 25, 50]

    def __init__(self):
        self.column_default_sort = [(key, True) for key in self.pk_attr_names]
        super().__init__()

    def get_details_columns(self) -> list[str]:
        return self.get_list_columns()


class VehicleView(TeamView):
    can_edit = True
    form_columns = ["model", "color"]
    form_args = {
        field: {"validators": [DataRequired(), Length(max=100)], "filters": [str.strip]}
        for field in form_columns
    }

    async def update_model(self, request: Request, pk: str, data: dict) -> object:
        if set(data) != {"model", "color"}:
            raise HTTPException(400, "Unexpected vehicle fields")
        vehicle = await super().update_model(request, pk, data)
        logger.info("Team account %r updated vehicle %s", request.session["user_id"], vehicle.id)
        return vehicle


def make_view(models: registry, table: Table) -> type[TeamView]:
    hidden = CREDENTIALS.union(PRIVATE_COLUMNS.get(table.name, ()))
    columns = [c for c in table.c if c.name.lower() not in hidden]
    keys = [c.key for c in columns]
    pk = list(table.primary_key.columns.keys())
    has_key = bool(pk) and set(pk).issubset(keys)
    name = NAMES.get(table.name, table.name)
    entity = type(name, (), {})
    if has_key:
        models.map_imperatively(entity, table, include_properties=keys)
    else:
        # Keep duplicate rows distinct without putting unstable or sensitive keys in URLs.
        row_key = "admin_row_number"
        while row_key in keys:
            row_key = "_" + row_key
        row_id = func.row_number(type_=BigInteger).over().label(row_key)
        rows = select(*columns, row_id).select_from(table).subquery()
        models.map_imperatively(entity, rows, primary_key=[rows.c[row_key]])

    editable = table.name == "vehicles" and pk == ["id"] and {"model", "color"}.issubset(keys)
    base = VehicleView if editable else TeamView
    fields = [getattr(entity, key) for key in keys]

    class TableView(base, model=entity):
        name_plural = (
            "AI Requests" if table.name == "ai_requests" else table.name.replace("_", " ").title()
        )
        can_view_details = has_key
        column_list = fields
        column_sortable_list = [f for f in fields if not isinstance(f.type, JSON)]
        column_searchable_list = [
            f for f in fields if isinstance(f.type, String) and not isinstance(f.type, Enum)
        ]
        column_filters = [EnumFilter(f) for f in fields if isinstance(f.type, Enum)] + [
            BooleanFilter(f) for f in fields if isinstance(f.type, Boolean)
        ]

    if table.name not in NAMES:
        # Keep generated URLs distinct from existing singular routes and quoted SQL names.
        slug = table.name.replace("_", "-")
        reserved = {slugify_class_name(n) for n in NAMES.values()}
        if not re.fullmatch(r"[a-z][a-z0-9_]*", table.name) or slug in reserved:
            slug = "db~" + table.name.encode().hex()
        TableView.identity = slug
    return TableView


def register_views(admin: Admin, tables: list[Table]) -> None:
    models = registry()
    by_name = {table.name: table for table in tables}
    order = [*NAMES, *sorted(by_name.keys() - NAMES.keys())]
    views = [make_view(models, by_name[name]) for name in order if name in by_name]
    # SQLAdmin only provides add_view. Swap the view list and menu together without
    # awaiting, and retain the working snapshot if SQLAdmin rejects a new view.
    previous = admin._views, admin._menu
    admin._views, admin._menu = [], Menu()
    try:
        for view in views:
            admin.add_view(view)
    except Exception:
        admin._views, admin._menu = previous
        raise
