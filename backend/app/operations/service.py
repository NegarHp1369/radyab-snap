from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession

from app.accounts.schemas import Identity
from app.accounts.service import invalid_credentials
from app.models import Case, InternalNote, User

from .schemas import NoteCreate, NoteResult

_notes = select(
    InternalNote.id,
    InternalNote.case_id,
    InternalNote.author_id,
    User.display_name.label("author_name"),
    InternalNote.client_note_id,
    InternalNote.body,
    InternalNote.created_at,
).join(User, User.id == InternalNote.author_id)


async def _check_access(db: AsyncSession, operator: Identity, case_id: int) -> None:
    # Authentication finished its own transaction. Keep the account valid during this one.
    active = await db.scalar(
        select(User.id)
        .where(User.id == operator.id, User.is_active, User.role == "operator")
        .with_for_update(read=True)
    )
    if active is None:
        raise invalid_credentials()
    # Notes are shared by all operators, independent of the current assignee.
    case = await db.scalar(
        select(Case.id).where(Case.id == case_id).with_for_update(read=True, key_share=True)
    )
    if case is None:
        raise HTTPException(404, "Case not found")


async def list_notes(db: AsyncSession, operator: Identity, case_id: int) -> list[NoteResult]:
    async with db.begin():
        await _check_access(db, operator, case_id)
        rows = await db.execute(
            _notes.where(InternalNote.case_id == case_id).order_by(
                InternalNote.created_at, InternalNote.id
            )
        )
        return [NoteResult.model_validate(row) for row in rows.mappings()]


async def create_note(
    db: AsyncSession, operator: Identity, case_id: int, payload: NoteCreate
) -> NoteResult:
    key = dict(case_id=case_id, author_id=operator.id, client_note_id=payload.client_note_id)
    async with db.begin():
        await _check_access(db, operator, case_id)
        try:
            await db.execute(
                insert(InternalNote)
                .values(**key, body=payload.body)
                .on_conflict_do_nothing(index_elements=list(key))
            )
        except DBAPIError:
            # A driver error can include the confidential bound parameter.
            raise HTTPException(503, "Could not store note") from None
        # A separate statement sees the winner after ON CONFLICT waited for its commit.
        result = await db.execute(
            _notes.where(
                InternalNote.case_id == case_id,
                InternalNote.author_id == operator.id,
                InternalNote.client_note_id == payload.client_note_id,
            )
        )
        note = NoteResult.model_validate(result.mappings().one())
        if note.body != payload.body:
            raise HTTPException(409, "Note identifier already used")
        return note
