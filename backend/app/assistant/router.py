from fastapi import APIRouter

from app.pending import Pending

router = APIRouter(tags=["Assistant & summaries"])


@router.get("/cases/{id}/stream", status_code=501)
async def stream_reply(id: int) -> Pending:
    return Pending()


@router.post("/cases/{id}/stream/cancel", status_code=501)
async def cancel_stream(id: int) -> Pending:
    return Pending()


@router.get("/cases/{id}/summaries", status_code=501)
async def list_summaries(id: int) -> Pending:
    return Pending()


@router.post("/cases/{id}/summaries", status_code=501)
async def create_summary(id: int) -> Pending:
    return Pending()


@router.patch("/summaries/{id}", status_code=501)
async def review_summary(id: int) -> Pending:
    return Pending()
