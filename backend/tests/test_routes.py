"""Keep the HTTP surface aligned with the team's method/path table."""

import re
from pathlib import Path

from fastapi.routing import APIRoute
from httpx import ASGITransport, AsyncClient

from app.main import BUSINESS_ROUTERS, create_app
from app.pending import Pending
from app.settings import Settings

CONTRACT = Path(__file__).resolve().parents[2] / "docs" / "contracts.md"


def test_no_feature_shadows_another_handler():
    # OpenAPI keeps just one operation for a duplicate method/path pair.
    seen = {("GET", "/health"), ("GET", "/ready")}
    for router in BUSINESS_ROUTERS:
        for route in router.routes:
            if not isinstance(route, APIRoute):
                continue
            for method in route.methods:
                # /cases/{id} and /cases/{case_id} match the same URL.
                key = (method, re.sub(r"{\w+}", "{}", route.path))
                assert key not in seen, key
                seen.add(key)
            assert (route.response_model is Pending) == (route.status_code == 501), route.path


def test_api_matches_the_team_contract(tmp_path):
    app = create_app(Settings(_env_file=None), tmp_path)
    rows = re.findall(r"^\| `([A-Z]+) (/[^`]+)` \|", CONTRACT.read_text(), re.M)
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
