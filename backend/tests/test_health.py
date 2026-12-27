from pathlib import Path

import pytest
from httpx import ASGITransport, AsyncClient

from app.main import create_app
from app.settings import Settings


@pytest.mark.parametrize("endpoint", ["health", "ready"])
async def test_service_responds(endpoint, database_url):
    app = create_app(Settings(database_url=database_url))
    async with app.router.lifespan_context(app):
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            response = await client.get(f"/api/v1/{endpoint}")
            assert response.status_code == 200
            assert response.json() == {"status": "ok"}
            assert (await client.get("/docs")).status_code == 200


async def test_spa_cannot_hide_unknown_api_path_or_failed_readiness(tmp_path: Path):
    (tmp_path / "index.html").write_text("app shell")
    app = create_app(
        Settings(database_url="postgresql://test:secret@127.0.0.1:1/offline"), tmp_path
    )
    async with app.router.lifespan_context(app):
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            assert (await client.get("/")).text == "app shell"
            assert (await client.get("/trips/42")).text == "app shell"
            assert (await client.get("/api/v1/unknown")).status_code == 404
            assert (await client.get("/api/v1/health")).status_code == 200
            response = await client.get("/api/v1/ready")
            assert response.status_code == 503
            assert "secret" not in response.text


async def test_public_preview_exposes_only_the_status_page(tmp_path: Path):
    (tmp_path / "index.html").write_text("private app")
    (tmp_path / "preview.html").write_text("preview")
    app = create_app(Settings(preview_only=True), tmp_path)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        assert (await client.get("/")).text == "preview"
        assert (await client.get("/api/v1/health")).status_code == 200
        for path in ["/docs", "/openapi.json", "/trips", "/api/v1/me", "/index.html"]:
            assert (await client.get(path)).status_code == 404
        assert (await client.post("/api/v1/auth/login")).status_code == 404
