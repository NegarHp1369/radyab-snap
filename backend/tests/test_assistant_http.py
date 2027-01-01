from secrets import token_urlsafe
from uuid import uuid4

from httpx import ASGITransport, AsyncClient

from app.main import create_app
from app.settings import Settings


async def test_stream_requires_authentication(database_url, tmp_path):
    app = create_app(
        Settings(
            _env_file=None,
            database_url=database_url,
            preview_only=False,
            jwt_secret=token_urlsafe(),
        ),
        tmp_path,
    )

    async with app.router.lifespan_context(app):
        async with AsyncClient(
            transport=ASGITransport(app=app),
            base_url="http://test",
        ) as client:
            response = await client.get(
                "/api/v1/cases/1/stream",
                params={"request_id": str(uuid4())},
            )

    assert response.status_code == 401
