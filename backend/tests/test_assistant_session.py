from sqlalchemy import event
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.assistant import service
from app.settings import async_url


async def test_database_connection_is_returned_before_model_starts(
    database_url,
    monkeypatch,
):
    engine = create_async_engine(async_url(database_url), pool_size=1, max_overflow=0)
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    checked_out = 0

    @event.listens_for(engine.sync_engine, "checkout")
    def on_checkout(dbapi_connection, connection_record, connection_proxy):
        nonlocal checked_out
        checked_out += 1

    @event.listens_for(engine.sync_engine, "checkin")
    def on_checkin(dbapi_connection, connection_record):
        nonlocal checked_out
        checked_out -= 1

    async def recording_model(messages):
        # The context query has finished before the model is called.
        assert checked_out == 0
        assert messages == []
        yield "پاسخ آزمایشی"

    monkeypatch.setattr(service, "stream_fake_reply", recording_model)

    try:
        # A nonexistent case ID gives an empty context for this focused test.
        chunks = [chunk async for chunk in service.generate_reply(sessions, -1)]

        assert chunks == ["پاسخ آزمایشی"]
        assert checked_out == 0
    finally:
        await engine.dispose()
