from fastapi import APIRouter

from app.pending import Pending

router = APIRouter(tags=["Cases & messages"])


@router.post("/cases", status_code=501)
async def create_case() -> Pending:
    return Pending()


@router.get("/cases/{id}", status_code=501)
async def get_case(id: int) -> Pending:
    return Pending()


@router.get("/cases/{id}/messages", status_code=501)
async def list_messages(id: int, after: int = 0) -> Pending:
    return Pending()


@router.post("/cases/{id}/messages", status_code=501)
async def send_message(id: int) -> Pending:
    return Pending()


@router.post("/cases/{id}/messages/{message_id}/retry", status_code=501)
async def retry_reply(id: int, message_id: int) -> Pending:
    return Pending()
