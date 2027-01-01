from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from fastapi import HTTPException

from app.assistant import preflight


async def test_queued_request_for_authorized_passenger_is_accepted(monkeypatch):
    user = SimpleNamespace(id=1, role="passenger")
    case = SimpleNamespace(id=9, status="ai_active")
    request = SimpleNamespace(status="queued")
    db = SimpleNamespace(scalar=AsyncMock(return_value=request))

    authorized_case = AsyncMock(return_value=(case, None, None))
    monkeypatch.setattr(preflight, "_authorized_case", authorized_case)

    await preflight.validate_stream_request(db, 9, uuid4(), user)

    authorized_case.assert_awaited_once_with(db, 9, user)
    db.scalar.assert_awaited_once()


async def test_operator_cannot_start_passenger_stream(monkeypatch):
    user = SimpleNamespace(id=2, role="operator")
    db = SimpleNamespace(scalar=AsyncMock())

    authorized_case = AsyncMock()
    monkeypatch.setattr(preflight, "_authorized_case", authorized_case)

    with pytest.raises(HTTPException) as error:
        await preflight.validate_stream_request(db, 9, uuid4(), user)

    assert error.value.status_code == 403
    authorized_case.assert_not_awaited()
    db.scalar.assert_not_awaited()


async def test_missing_request_is_rejected(monkeypatch):
    user = SimpleNamespace(id=1, role="passenger")
    case = SimpleNamespace(id=9, status="ai_active")
    db = SimpleNamespace(scalar=AsyncMock(return_value=None))

    monkeypatch.setattr(
        preflight,
        "_authorized_case",
        AsyncMock(return_value=(case, None, None)),
    )

    with pytest.raises(HTTPException) as error:
        await preflight.validate_stream_request(db, 9, uuid4(), user)

    assert error.value.status_code == 404


async def test_request_that_is_not_queued_is_rejected(monkeypatch):
    user = SimpleNamespace(id=1, role="passenger")
    case = SimpleNamespace(id=9, status="ai_active")
    request = SimpleNamespace(status="succeeded")
    db = SimpleNamespace(scalar=AsyncMock(return_value=request))

    monkeypatch.setattr(
        preflight,
        "_authorized_case",
        AsyncMock(return_value=(case, None, None)),
    )

    with pytest.raises(HTTPException) as error:
        await preflight.validate_stream_request(db, 9, uuid4(), user)

    assert error.value.status_code == 409


async def test_case_that_is_no_longer_ai_active_is_rejected(monkeypatch):
    user = SimpleNamespace(id=1, role="passenger")
    case = SimpleNamespace(id=9, status="waiting")
    request = SimpleNamespace(status="queued")
    db = SimpleNamespace(scalar=AsyncMock(return_value=request))

    monkeypatch.setattr(
        preflight,
        "_authorized_case",
        AsyncMock(return_value=(case, None, None)),
    )

    with pytest.raises(HTTPException) as error:
        await preflight.validate_stream_request(db, 9, uuid4(), user)

    assert error.value.status_code == 409
