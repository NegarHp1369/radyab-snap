from fastapi import APIRouter

from app.pending import Pending

router = APIRouter(tags=["Accounts & trips"])


@router.post("/auth/login", status_code=501)
async def login() -> Pending:
    return Pending()


@router.post("/auth/logout", status_code=501)
async def logout() -> Pending:
    return Pending()


@router.get("/me", status_code=501)
async def current_user() -> Pending:
    return Pending()


@router.get("/trips", status_code=501)
async def list_trips() -> Pending:
    return Pending()
