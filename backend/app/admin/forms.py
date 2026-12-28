"""SQLAdmin forms for reflected columns, with write-only values kept out of edit data."""

from uuid import uuid4

from sqladmin.forms import get_model_form
from sqlalchemy import Boolean, Column, DateTime, Integer, Table, Uuid, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from wtforms import Form, PasswordField, SelectField, StringField
from wtforms.validators import DataRequired, InputRequired, Length, Optional

# Show useful labels without reading private columns in related records.
LABELS = {
    "users": "username",
    "vehicles": "model",
    "cases": "tracking_code",
    "driver_reports": "tracking_code",
    "ai_requests": "model_name",
}
MAX_CHOICES = 200


def editable_columns(table: Table, secrets: set[str]) -> list[Column]:
    return [
        c
        for c in table.c
        if c.key.lower() not in secrets
        and c.identity is None
        and c.computed is None
        and not (c.primary_key and c.server_default is not None)
    ]


def _optional_id(value: str | int | None) -> int | None:
    return None if value in ("", None) else int(value)


async def _choices(session: AsyncSession, column: Column) -> list[tuple] | None:
    # Composite references can include case_id twice. Pick the actual target ID.
    target = next((fk.column for fk in column.foreign_keys if fk.column.primary_key), None)
    if target is None or not isinstance(target.type, Integer):
        return None
    table = target.table
    label = table.c.get(LABELS.get(table.name, ""))
    fields = [target] if label is None else [target, label]
    rows = (
        await session.execute(select(*fields).order_by(target.desc()).limit(MAX_CHOICES + 1))
    ).all()
    if len(rows) > MAX_CHOICES:
        return None  # Use an ID input rather than silently truncating the choices.
    choices = [("", "—")] if column.nullable else [("", "Select a record")]
    choices.extend((row[0], " · ".join(map(str, row))) for row in rows)
    return choices


async def build_form(
    model: type,
    sessions: async_sessionmaker,
    columns: list[Column],
    private: set[str],
    creating: bool,
) -> type[Form]:
    args, overrides = {}, {}
    async with sessions() as session:
        for column in columns:
            name = column.key
            opts = args[name] = {}
            if column.foreign_keys and (choices := await _choices(session, column)):
                overrides[name] = SelectField
                opts.update(choices=choices, coerce=_optional_id)
            if isinstance(column.type, Uuid) and creating and not column.nullable:
                opts["default"] = uuid4
            if column.server_default is not None:
                if isinstance(column.type, Boolean):
                    opts["default"] = str(column.server_default.arg).lower() == "true"
                elif creating:
                    opts.update(
                        validators=[Optional()], description="Blank uses the database default."
                    )
                elif not column.nullable:
                    opts["validators"] = [InputRequired()]
            if column.table.name == "vehicles" and name in {"plate", "model", "color"}:
                overrides[name] = StringField
                opts.update(
                    validators=[DataRequired(), Length(max=100)],
                    filters=[lambda value: value.strip() if value else value],
                )
            if not creating and name in private:
                opts.update(
                    validators=[Optional()],
                    description="Hidden. Leave blank to keep the current value.",
                    render_kw={"class": "form-control", "required": False},
                )
            if isinstance(column.type, DateTime) and column.type.timezone:
                opts["description"] = "UTC. " + opts.get("description", "")

    form = (
        await get_model_form(
            model,
            sessions,
            only=list(args),
            form_include_pk=True,
            form_args=args,
            form_overrides=overrides,
        )
        if args
        else Form
    )
    if model.__table__.name != "users" or "password_hash" not in model.__table__.c:
        return form

    class UserForm(form):
        password = PasswordField(
            "Password",
            validators=[
                InputRequired() if creating else Optional(strip_whitespace=False),
                Length(min=8, max=256),
            ],
            description="At least 8 characters."
            if creating
            else "Leave blank to keep the password.",
            render_kw={"class": "form-control", "autocomplete": "new-password"},
        )

    return UserForm
