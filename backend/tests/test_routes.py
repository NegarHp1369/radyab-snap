"""Keep the HTTP surface aligned with the team's method/path table."""

import re
from pathlib import Path

import pytest
from fastapi import APIRouter, FastAPI
from fastapi.routing import APIRoute, iter_route_contexts
from httpx import ASGITransport, AsyncClient

from app.accounts.dependencies import get_current_user
from app.accounts.schemas import Identity
from app.main import API_PREFIX, create_app
from app.pending import Pending
from app.settings import Settings

CONTRACT = Path(__file__).resolve().parents[2] / "docs" / "contracts.md"


def assert_api_routes(app: FastAPI) -> None:
    # OpenAPI keeps just one operation for a duplicate method/path pair.
    seen: dict[tuple[str, str], str] = {}
    for context in iter_route_contexts(app.routes):
        route = context.route
        if not isinstance(route, APIRoute) or not context.path.startswith(f"{API_PREFIX}/"):
            continue
        # /cases/{id} and /cases/{case_id} match the same URL.
        path = re.sub(r"{\w+(?=[:}])", "{", context.path)
        for method in route.methods:
            key = (method, path)
            assert key not in seen, f"duplicate {method}: {seen[key]} and {context.path}"
            seen[key] = context.path
        assert (route.response_model is Pending) == (route.status_code == 501), context.path


def test_no_feature_shadows_another_handler(tmp_path: Path) -> None:
    app = create_app(Settings(_env_file=None, preview_only=False), tmp_path)
    assert_api_routes(app)


def test_duplicate_inside_nested_router_is_detected() -> None:
    parent = APIRouter()
    child = APIRouter(prefix="/cases")

    @child.get("/{id}")
    def first(id: int) -> int:
        return id

    @parent.get("/cases/{case_id}")
    def second(case_id: int) -> int:
        return case_id

    parent.include_router(child)
    app = FastAPI()
    app.include_router(parent, prefix=API_PREFIX)
    with pytest.raises(AssertionError, match="duplicate GET"):
        assert_api_routes(app)


async def test_other_routes_keep_fastapi_validation_errors(tmp_path: Path) -> None:
    app = create_app(Settings(_env_file=None, preview_only=False), tmp_path)
    app.dependency_overrides[get_current_user] = lambda: Identity(
        id=1, display_name="Test", role="passenger"
    )
    async with app.router.lifespan_context(app):
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            response = await client.get("/api/v1/cases/not-an-integer")
    assert response.status_code == 422
    assert response.json()["detail"][0]["loc"] == ["path", "id"]


def test_api_matches_the_team_contract(tmp_path):
    app = create_app(Settings(_env_file=None), tmp_path)
    rows = re.findall(r"^\| `([A-Z]+) (/[^`]+)` \|", CONTRACT.read_text(encoding="utf-8"), re.M)
    expected = {(method, "/api/v1" + path) for method, path in rows}
    assert len(rows) == len(expected)
    actual = {
        (method.upper(), path)
        for path, endpoint in app.openapi()["paths"].items()
        if path.startswith("/api/v1/")
        for method in endpoint
    }
    assert actual == expected


async def test_pending_routes_are_explicit_and_hidden_in_preview(tmp_path):
    (tmp_path / "index.html").write_text("app shell")
    app = create_app(Settings(_env_file=None), tmp_path)
    preview = create_app(Settings(_env_file=None, preview_only=True), tmp_path)
    async with (
        AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client,
        AsyncClient(transport=ASGITransport(app=preview), base_url="http://test") as public,
    ):
        for path, endpoint in app.openapi()["paths"].items():
            if path in {"/api/v1/health", "/api/v1/ready"}:
                continue
            url = re.sub(r"{\w+}", "7", path)
            for method, operation in endpoint.items():
                assert (await public.request(method, url)).status_code == 404
                responses = operation["responses"]
                if "501" not in responses:
                    continue  # Implemented routes get their own feature tests.
                assert not any(code.startswith("2") for code in responses)
                response = await client.request(method, url)
                assert response.status_code == 501, (method, path)
                assert response.json() == {"detail": "Not implemented"}
