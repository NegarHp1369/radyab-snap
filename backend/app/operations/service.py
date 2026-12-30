from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.accounts.schemas import Identity
from app.models import Case, User

from .schemas import CaseFilters, CaseSummary


async def find_cases(
    db: AsyncSession, operator: Identity, filters: CaseFilters
) -> list[CaseSummary]:
    statement = select(
        Case.id, Case.tracking_code, Case.kind, Case.status, User.display_name.label("assignee")
    ).outerjoin(User, User.id == Case.operator_id)
    if filters.status:
        statement = statement.where(Case.status == filters.status)
    if filters.mine:
        statement = statement.where(Case.operator_id == operator.id)
    if filters.q:
        statement = statement.where(Case.tracking_code.icontains(filters.q, autoescape=True))
    rows = await db.execute(statement.order_by(Case.created_at.desc(), Case.id.desc()))
    return [CaseSummary.model_validate(row) for row in rows.mappings()]
