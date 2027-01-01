"""Bounded, case-isolated summaries of public conversation messages."""

from datetime import UTC, datetime
from uuid import uuid4

import sqlalchemy as sa
from fastapi import HTTPException
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.accounts.schemas import Identity
from app.chat.service import _authorized_case
from app.models import AIRequest, ChatSummary, Message

from .token_usage import conversation_tokens, text_tokens

SYSTEM = "گفت‌وگو را برای کارشناس خلاصه کن: مشخصات، ابهام و یک سؤال پیشنهادی."


class SummaryResult(BaseModel):
    id: int
    case_id: int
    source_chat_version: int
    model_text: str
    stale: bool


def _clip(text: str, limit: int, *, tail: bool = False) -> str:
    low, high = 0, len(text)
    while low < high:
        mid = (low + high + 1) // 2
        candidate = text[-mid:] if tail else text[:mid]
        if text_tokens(candidate) <= limit:
            low = mid
        else:
            high = mid - 1
    return (text[-low:] if tail else text[:low]).strip() if low else ""


def build_input(messages: list[tuple[str, str]]) -> list[str]:
    if not messages:
        return [SYSTEM]
    last_passenger = next(
        (i for i in range(len(messages) - 1, -1, -1) if messages[i][0] == "passenger"),
        len(messages) - 1,
    )
    initial = messages[0][1]
    if text_tokens(initial) > 50:
        initial = _clip(initial, 25) + " … " + _clip(initial, 24, tail=True)
    selected = {0: initial}
    if last_passenger:
        selected[last_passenger] = _clip(messages[last_passenger][1], 50, tail=True)
    last_index = len(messages) - 1
    if last_index not in selected:
        selected[last_index] = _clip(messages[last_index][1], 20, tail=True)
    for index in range(len(messages) - 1, 0, -1):
        if index in selected:
            continue
        candidate = {**selected, index: messages[index][1]}
        if conversation_tokens([SYSTEM, *[candidate[i] for i in sorted(candidate)]]) <= 180:
            selected = candidate
    context = [SYSTEM, *[selected[i] for i in sorted(selected)]]
    if conversation_tokens(context) > 180:
        raise ValueError("Summary context exceeds budget")
    return context


async def generate_summary(messages: list[str]) -> str:
    first = messages[1] if len(messages) > 1 else "اطلاعاتی ثبت نشده است"
    return (
        f"مشخصات اولیه: {first}\nاطلاعات گفت‌وگو: {' '.join(messages[2:])}\n"
        "ابهام: جزئیات تأییدنشده باید بررسی شوند.\n"
        "سؤال پیشنهادی: آیا نشانهٔ دیگری از وسیله به خاطر دارید؟"
    )


async def list_summaries(db: AsyncSession, case_id: int, user: Identity) -> list[SummaryResult]:
    async with db.begin():
        case, _, _ = await _authorized_case(db, case_id, user, write=True)
        rows = (
            await db.execute(
                sa.select(AIRequest, ChatSummary)
                .join(ChatSummary, ChatSummary.ai_request_id == AIRequest.id)
                .where(AIRequest.case_id == case_id, AIRequest.purpose == "summary")
                .order_by(AIRequest.id.desc())
            )
        ).all()
        return [
            SummaryResult(
                id=job.id,
                case_id=case_id,
                source_chat_version=job.source_chat_version,
                model_text=summary.model_text,
                stale=job.source_chat_version != case.chat_version,
            )
            for job, summary in rows
        ]


async def create_summary(
    sessions: async_sessionmaker[AsyncSession], case_id: int, user: Identity, mode: str
) -> SummaryResult:
    if mode != "mock":
        raise HTTPException(503, "Summary model is unavailable")
    async with sessions.begin() as db:
        case, _, _ = await _authorized_case(db, case_id, user, write=True)
        messages = list(
            (
                await db.execute(
                    sa.select(Message.sender, Message.body)
                    .where(
                        Message.case_id == case_id,
                        Message.status == "complete",
                        Message.sender.in_(("passenger", "operator", "assistant")),
                    )
                    .order_by(Message.seq_no)
                )
            )
            .tuples()
            .all()
        )
        context = build_input(messages)
        job = AIRequest(
            case_id=case_id,
            request_id=uuid4(),
            purpose="summary",
            attempt_no=1,
            source_chat_version=case.chat_version,
            status="streaming",
            model_name="fake",
            input_tokens=conversation_tokens(context),
            started_at=datetime.now(UTC),
        )
        db.add(job)
        await db.flush()
        job_id = job.id
    try:
        result = await generate_summary(context)
        if not result.strip():
            raise ValueError("Empty summary")
    except Exception:
        async with sessions.begin() as db:
            await db.execute(
                sa.update(AIRequest)
                .where(AIRequest.id == job_id)
                .values(
                    status="failed", finished_at=datetime.now(UTC), error_code="generation_failed"
                )
            )
        raise HTTPException(503, "Summary model is unavailable") from None
    try:
        async with sessions.begin() as db:
            case, _, _ = await _authorized_case(db, case_id, user, write=True)
            job = await db.get(AIRequest, job_id)
            job.status = "succeeded"
            job.output_tokens = text_tokens(result)
            job.finished_at = datetime.now(UTC)
            db.add(ChatSummary(ai_request_id=job_id, model_text=result, status="draft"))
            return SummaryResult(
                id=job_id,
                case_id=case_id,
                source_chat_version=job.source_chat_version,
                model_text=result,
                stale=job.source_chat_version != case.chat_version,
            )
    except HTTPException:
        async with sessions.begin() as db:
            await db.execute(
                sa.update(AIRequest)
                .where(AIRequest.id == job_id)
                .values(status="failed", finished_at=datetime.now(UTC), error_code="access_changed")
            )
        raise
