"""HTTP contracts for reservations, delivery, case closure and event history."""

from collections.abc import AsyncIterator
from secrets import token_urlsafe
from uuid import uuid4

import pytest
from argon2 import PasswordHasher
from httpx import ASGITransport, AsyncClient
from pydantic import ValidationError
from sqlalchemy import delete

from app.main import create_app
from app.models import User
from app.reservations.cancel_schemas import CancelReservationInput, CancelReservationResult
from app.reservations.closure_schemas import CloseCaseInput, CloseCaseResult
from app.reservations.delivery_schemas import DeliverItemInput, DeliverItemResult
from app.reservations.event_schemas import CaseEventResult
from app.reservations.schemas import ReserveItemInput, ReserveItemResult
from app.settings import Settings

PATH = "/api/v1/items/8/reservations"
BODY = {"case_id": 14, "reason": "internal evidence", "chat_version": 0}
CANCEL_PATH = "/api/v1/reservations/27/cancel"
CANCEL_BODY = {"reason": "private evidence"}
DELIVER_PATH = "/api/v1/reservations/27/deliver"
CLOSE_PATH = "/api/v1/cases/14/close"


def test_reservation_contract() -> None:
    payload = ReserveItemInput.model_validate({**BODY, "reason": "  internal evidence  "})
    assert payload.model_dump() == BODY
    assert ReserveItemResult(reservation_id=27).model_dump() == {"reservation_id": 27}

    spec = create_app(Settings(_env_file=None, preview_only=False)).openapi()
    route = spec["paths"]["/api/v1/items/{id}/reservations"]["post"]
    result = route["responses"]["201"]["content"]["application/json"]["schema"]
    assert result["$ref"] == "#/components/schemas/ReserveItemResult"
    assert set(route["responses"]) >= {"401", "403", "404", "409", "422"}


@pytest.fixture
async def client(database_url: str, request: pytest.FixtureRequest) -> AsyncIterator[AsyncClient]:
    app = create_app(Settings(_env_file=None, database_url=database_url, preview_only=False))
    async with (
        app.router.lifespan_context(app),
        AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as http,
    ):
        role = getattr(request, "param", "operator")
        if role is None:
            yield http
            return
        password = token_urlsafe()
        user = User(
            username=uuid4().hex,
            display_name=role,
            role=role,
            password_hash=PasswordHasher().hash(password),
        )
        async with app.state.sessions.begin() as db:
            db.add(user)
        try:
            login = await http.post(
                "/api/v1/auth/login", json={"username": user.username, "password": password}
            )
            assert login.status_code == 200
            http.headers["Authorization"] = "Bearer " + login.json()["access_token"]
            yield http
        finally:
            async with app.state.sessions.begin() as db:
                await db.execute(delete(User).where(User.id == user.id))


@pytest.mark.parametrize(
    ("client", "status"), [(None, 401), ("passenger", 403)], indirect=["client"]
)
async def test_only_operators_can_reserve(client: AsyncClient, status: int) -> None:
    response = await client.post(PATH, headers={"Idempotency-Key": str(uuid4())}, json=BODY)
    assert response.status_code == status


async def test_invalid_reservation_never_echoes_private_input(client: AsyncClient) -> None:
    headers = {"Idempotency-Key": str(uuid4())}
    for path, supplied_headers, body in [
        (PATH, {}, BODY),
        (PATH, {"Idempotency-Key": "invalid"}, BODY),
        (PATH.replace("/8/", "/0/"), headers, BODY),
        (PATH, headers, {**BODY, "case_id": 0}),
        (PATH, headers, {**BODY, "case_id": True}),
        (PATH, headers, {"case_id": 14, "reason": "internal evidence"}),
        (PATH, headers, {**BODY, "chat_version": -1}),
        (PATH, headers, {**BODY, "reason": " \t "}),
        (PATH, headers, {**BODY, "reason": "private\x00mark"}),
        (PATH, headers, {**BODY, "reserved_by": 2}),
    ]:
        response = await client.post(path, headers=supplied_headers, json=body)
        assert response.status_code == 422
        assert response.json() == {"detail": "Invalid reservation input"}


def test_cancellation_schemas_keep_the_reason_private() -> None:
    payload = CancelReservationInput(reason="  private evidence  ")
    assert payload.model_dump() == CANCEL_BODY
    assert payload.reason not in repr(payload)
    result = CancelReservationResult(reservation_id=27)
    assert result.model_dump() == {"reservation_id": 27, "status": "cancelled"}


def test_cancellation_contract() -> None:
    spec = create_app(Settings(_env_file=None, preview_only=False)).openapi()
    route = spec["paths"]["/api/v1/reservations/{id}/cancel"]["post"]
    assert {"200", "401", "403", "404", "409", "422"} <= route["responses"].keys()
    result = route["responses"]["200"]["content"]["application/json"]["schema"]
    assert result["$ref"] == "#/components/schemas/CancelReservationResult"
    key = next(p for p in route["parameters"] if p["name"] == "Idempotency-Key")
    assert key["in"] == "header" and key["required"] and key["schema"]["format"] == "uuid"


@pytest.mark.parametrize(
    ("client", "status"), [(None, 401), ("passenger", 403)], indirect=["client"]
)
async def test_only_operators_can_cancel(client: AsyncClient, status: int) -> None:
    response = await client.post(
        CANCEL_PATH, headers={"Idempotency-Key": str(uuid4())}, json=CANCEL_BODY
    )
    assert response.status_code == status


async def test_cancellation_validation_keeps_input_private(client: AsyncClient) -> None:
    headers = {"Idempotency-Key": str(uuid4())}
    for path, supplied_headers, body in [
        (CANCEL_PATH, headers, {"reason": " \t "}),
        (CANCEL_PATH, headers, {}),
        (CANCEL_PATH, headers, {"reason": False}),
        (CANCEL_PATH, headers, {"reason": "private\x00mark"}),
        (CANCEL_PATH, headers, {**CANCEL_BODY, "item_id": 8}),
        (CANCEL_PATH, headers, {**CANCEL_BODY, "ended_by": 2}),
        (CANCEL_PATH, {}, CANCEL_BODY),
        (CANCEL_PATH, {"Idempotency-Key": "invalid"}, CANCEL_BODY),
        (CANCEL_PATH.replace("/27/", "/0/"), headers, CANCEL_BODY),
        (CANCEL_PATH.replace("/27/", f"/{2**63}/"), headers, CANCEL_BODY),
    ]:
        response = await client.post(path, headers=supplied_headers, json=body)
        assert response.status_code == 422
        assert response.json() == {"detail": "Invalid cancellation input"}


def test_delivery_contract() -> None:
    assert DeliverItemInput.model_validate({}).model_dump() == {}
    result = DeliverItemResult(reservation_id=27)
    assert result.model_dump() == {"reservation_id": 27, "status": "delivered"}

    spec = create_app(Settings(_env_file=None, preview_only=False)).openapi()
    route = spec["paths"]["/api/v1/reservations/{id}/deliver"]["post"]
    assert {"200", "401", "403", "404", "409", "422"} <= route["responses"].keys()
    schema = route["responses"]["200"]["content"]["application/json"]["schema"]
    assert schema["$ref"] == "#/components/schemas/DeliverItemResult"
    key = next(p for p in route["parameters"] if p["name"] == "Idempotency-Key")
    assert key["in"] == "header" and key["required"] and key["schema"]["format"] == "uuid"
    assert not route["requestBody"].get("required", False)
    body = route["requestBody"]["content"]["application/json"]["schema"]
    assert body["$ref"] == "#/components/schemas/DeliverItemInput"


@pytest.mark.parametrize(
    ("client", "status"), [(None, 401), ("passenger", 403)], indirect=["client"]
)
async def test_only_operators_can_deliver(client: AsyncClient, status: int) -> None:
    response = await client.post(DELIVER_PATH, headers={"Idempotency-Key": str(uuid4())})
    assert response.status_code == status


async def test_delivery_validation_keeps_input_private(client: AsyncClient) -> None:
    headers = {"Idempotency-Key": str(uuid4())}
    for path, supplied_headers, body in [
        (DELIVER_PATH, headers, {"operator_id": 2}),
        (DELIVER_PATH, headers, {"status": "delivered"}),
        (DELIVER_PATH, headers, {"reservation_id": 28}),
        (DELIVER_PATH, headers, {"reason": "private evidence"}),
        (DELIVER_PATH, headers, []),
        (DELIVER_PATH, {}, {}),
        (DELIVER_PATH, {"Idempotency-Key": "invalid"}, {}),
        (DELIVER_PATH.replace("/27/", "/0/"), headers, {}),
        (DELIVER_PATH.replace("/27/", f"/{2**63}/"), headers, {}),
    ]:
        response = await client.post(path, headers=supplied_headers, json=body)
        assert response.status_code == 422
        assert response.json() == {"detail": "Invalid delivery input"}


def test_close_case_schemas_keep_the_reason_private() -> None:
    payload = CloseCaseInput(reason="  private evidence  ")
    assert payload.model_dump() == {"reason": "private evidence"}
    assert payload.reason not in repr(payload)
    for reservation_id in (None, 27):
        result = CloseCaseResult(case_id=14, cancelled_reservation_id=reservation_id)
        assert result.model_dump() == {
            "case_id": 14,
            "status": "closed",
            "cancelled_reservation_id": reservation_id,
        }


def test_close_case_contract() -> None:
    spec = create_app(Settings(_env_file=None, preview_only=False)).openapi()
    route = spec["paths"]["/api/v1/cases/{id}/close"]["post"]
    assert {"200", "401", "403", "404", "409", "422"} <= route["responses"].keys()
    assert route["requestBody"]["required"]
    body = route["requestBody"]["content"]["application/json"]["schema"]
    assert body["$ref"] == "#/components/schemas/CloseCaseInput"
    result = route["responses"]["200"]["content"]["application/json"]["schema"]
    assert result["$ref"] == "#/components/schemas/CloseCaseResult"
    key = next(p for p in route["parameters"] if p["name"] == "Idempotency-Key")
    assert key["in"] == "header" and key["required"] and key["schema"]["format"] == "uuid"


@pytest.mark.parametrize("client", [None], indirect=True)
async def test_close_case_requires_login(client: AsyncClient) -> None:
    response = await client.post(
        CLOSE_PATH, headers={"Idempotency-Key": str(uuid4())}, json={"reason": "no match"}
    )
    assert response.status_code == 401


async def test_close_case_validation_keeps_reason_private(client: AsyncClient) -> None:
    headers = {"Idempotency-Key": str(uuid4())}
    reason = {"reason": "private evidence"}
    for path, supplied_headers, body in [
        (CLOSE_PATH, headers, None),
        (CLOSE_PATH, headers, {}),
        (CLOSE_PATH, headers, {"reason": None}),
        (CLOSE_PATH, headers, {"reason": False}),
        (CLOSE_PATH, headers, {"reason": "private\x00mark"}),
        (CLOSE_PATH, headers, {**reason, "operator_id": 2}),
        (CLOSE_PATH, headers, {**reason, "reservation_id": 27}),
        (CLOSE_PATH, headers, {**reason, "status": "closed"}),
        (CLOSE_PATH, {}, reason),
        (CLOSE_PATH, {"Idempotency-Key": "invalid"}, reason),
        (CLOSE_PATH.replace("/14/", "/0/"), headers, reason),
        (CLOSE_PATH.replace("/14/", f"/{2**63}/"), headers, reason),
    ]:
        response = await client.post(path, headers=supplied_headers, json=body)
        assert response.status_code == 422
        assert response.json() == {"detail": "Invalid case closure input"}


def test_case_event_history_contract() -> None:
    spec = create_app(Settings(_env_file=None, preview_only=False)).openapi()
    route = spec["paths"]["/api/v1/cases/{id}/events"]["get"]
    assert route["responses"].keys() >= {"200", "401", "403", "404", "422"}
    assert "501" not in route["responses"]
    assert "requestBody" not in route and route["security"]
    assert [(p["in"], p["name"]) for p in route["parameters"]] == [("path", "id")]
    result = route["responses"]["200"]["content"]["application/json"]["schema"]
    assert result["type"] == "array"
    assert result["items"]["$ref"] == "#/components/schemas/CaseEventResult"
    event = spec["components"]["schemas"]["CaseEventResult"]
    assert set(event["properties"]) == {
        "id",
        "case_id",
        "kind",
        "occurred_at",
        "actor",
        "new_operator",
        "reservation_id",
        "reason",
    }
    assert set(event["required"]) == set(event["properties"])
    assert event["properties"]["occurred_at"]["format"] == "date-time"


async def test_history_rejects_malformed_case_id_without_echoing_it(client: AsyncClient) -> None:
    response = await client.get("/api/v1/cases/not-a-case/events")
    assert response.status_code == 422
    assert response.json() == {"detail": "Invalid case ID"}


def test_history_schema_limits_operator_data_and_rejects_inconsistent_events() -> None:
    actor = {"id": 7, "display_name": "Support", "role": "operator"}
    entry = {
        "id": 1,
        "case_id": 14,
        "kind": "reserved",
        "occurred_at": "2026-01-01T10:00:00Z",
        "actor": actor,
        "new_operator": None,
        "reservation_id": 27,
        "reason": "internal evidence",
    }
    result = CaseEventResult.model_validate(
        {
            **entry,
            "actor": {**actor, "username": "internal-login"},
            "request_id": uuid4(),
            "request_hash": "internal-fingerprint",
        }
    )
    assert result.model_dump(mode="json") == entry
    assert entry["reason"] not in repr(result)

    for change in [
        {"occurred_at": "2026-01-01T10:00:00"},
        {"kind": "unknown"},
        {"reservation_id": None},
        {"new_operator": actor},
        {"kind": "delivered"},  # Must not inherit the reservation's reason.
        {"kind": "transferred", "reservation_id": None, "reason": None},
        {
            "kind": "transferred",
            "reservation_id": None,
            "reason": None,
            "new_operator": {**actor, "role": "passenger"},
        },
    ]:
        with pytest.raises(ValidationError):
            CaseEventResult.model_validate({**entry, **change})
