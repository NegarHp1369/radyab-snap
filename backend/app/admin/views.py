"""Build the team's SQLAdmin views without modifying the application's ORM models."""

import logging
import re
from collections.abc import Sequence

from argon2 import PasswordHasher
from sqladmin import Admin, ModelView
from sqladmin._menu import Menu
from sqladmin.exceptions import ModelValidationError
from sqladmin.filters import BooleanFilter, StaticValuesFilter
from sqladmin.forms import WTFORMS_ATTRS
from sqladmin.helpers import get_object_identifier, slugify_class_name
from sqlalchemy import JSON, BigInteger, Boolean, Enum, String, Table, func, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import deferred, registry
from starlette.concurrency import run_in_threadpool
from starlette.exceptions import HTTPException
from starlette.requests import Request
from wtforms import Form

from .forms import build_form, editable_columns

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
    "items": {"merge_reason", "merge_request_id", "merge_request_hash"},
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


class WritableView(TeamView):
    can_create = can_edit = can_delete = True
    private: set[str]

    async def scaffold_form(self, rules: Sequence[str] | None = None) -> type[Form]:
        creating = rules is self._form_create_rules
        columns = [self.model.__table__.c[key] for key in rules or ()]
        return await build_form(self.model, self.session_maker, columns, self.private, creating)

    async def get_form_data_for_edit(self, obj: object) -> dict:
        return {
            WTFORMS_ATTRS.get(key, key): getattr(obj, key)
            for key in self.form_edit_rules
            if key not in self.private
        }

    async def prepare_values(self, data: dict, creating: bool) -> dict:
        allowed = self.form_create_rules if creating else self.form_edit_rules
        values = {key: data[key] for key in allowed if key in data}
        if not creating:
            for name in self.private:
                if values.get(name) in (None, ""):
                    values.pop(name, None)
        if self.model.__table__.name == "users" and data.get("password"):
            password = data["password"]
            if not password.strip():
                raise ModelValidationError(password="Enter a non-blank password.")
            values["password_hash"] = await run_in_threadpool(PasswordHasher().hash, password)
        return values

    async def insert_model(self, request: Request, data: dict) -> object:
        values = await self.prepare_values(data, creating=True)
        try:
            row = await super().insert_model(request, values)
        except SQLAlchemyError as exc:
            raise ModelValidationError(write_error(exc)) from None
        self.log_change(request, "created", get_object_identifier(row))
        return row

    async def update_model(self, request: Request, pk: str, data: dict) -> object:
        values = await self.prepare_values(data, creating=False)
        try:
            row = await super().update_model(request, pk, values)
        except SQLAlchemyError as exc:
            raise ModelValidationError(write_error(exc)) from None
        self.log_change(request, "updated", pk)
        return row

    def log_change(self, request: Request, action: str, identifier: object) -> None:
        logger.info(
            "Team account %r %s %s %r",
            request.session["user_id"],
            action,
            self.identity,
            identifier,
        )


def write_error(exc: SQLAlchemyError) -> str:
    # SQLAdmin otherwise puts driver exceptions, including SQL parameters, in the response.
    code = getattr(getattr(exc, "orig", None), "sqlstate", None)
    return {
        "23001": "This record is still in use. Remove its links before deleting it.",
        "23505": "A record with the same unique value already exists.",
        "23503": "Check the linked records. A referenced record is missing or still in use.",
        "23514": "These values violate a database constraint. Check related fields and status.",
        "23502": "Please complete all required fields.",
    }.get(code, "Could not save the change. Check the values and try again.")


def make_view(models: registry, table: Table) -> type[TeamView]:
    protected = PRIVATE_COLUMNS.get(table.name, set())
    hidden = CREDENTIALS.union(protected)
    columns = [c for c in table.c if c.name.lower() not in hidden]
    keys = [c.key for c in columns]
    pk = list(table.primary_key.columns.keys())
    has_key = bool(pk) and set(pk).issubset(keys)
    name = NAMES.get(table.name, table.name)
    entity = type(name, (), {})
    if has_key:
        # Keep protected data out of SELECTs, including when opening an edit form.
        write_only = protected.intersection(table.c.keys())
        if table.name == "users" and "password_hash" in table.c:
            write_only.add("password_hash")
        models.map_imperatively(
            entity,
            table,
            include_properties=[*keys, *write_only],
            properties={key: deferred(table.c[key], raiseload=True) for key in write_only},
        )
    else:
        # Keep duplicate rows distinct without putting unstable or sensitive keys in URLs.
        row_key = "admin_row_number"
        while row_key in keys:
            row_key = "_" + row_key
        row_id = func.row_number(type_=BigInteger).over().label(row_key)
        rows = select(*columns, row_id).select_from(table).subquery()
        models.map_imperatively(entity, rows, primary_key=[rows.c[row_key]])

    inputs = editable_columns(table, CREDENTIALS) if has_key else []
    base = WritableView if has_key else TeamView
    fields = [getattr(entity, key) for key in keys]

    class TableView(base, model=entity):
        name_plural = (
            "AI Requests" if table.name == "ai_requests" else table.name.replace("_", " ").title()
        )
        can_view_details = has_key
        private = protected
        form_create_rules = [c.key for c in inputs]
        form_edit_rules = [c.key for c in inputs if not c.primary_key]
        can_edit = bool(form_edit_rules)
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
