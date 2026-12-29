from typing import Literal

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy.engine import URL, make_url


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore", hide_input_in_errors=True)

    database_url: str = "postgresql://radyab:radyab@127.0.0.1:5433/radyab"
    preview_only: bool = False
    llm_mode: Literal["mock", "live"] = "mock"
    admin_origin: str = ""
    admin_accounts: dict[str, SecretStr] = Field(default_factory=dict)


def async_url(value: str) -> URL:
    url = make_url(value)
    if url.drivername not in {"postgres", "postgresql", "postgresql+asyncpg"}:
        raise ValueError("This application requires PostgreSQL")
    if "sslmode" in url.query:
        url = url.update_query_dict({"ssl": url.query["sslmode"]}).difference_update_query(
            ["sslmode"]
        )
    return url.set(drivername="postgresql+asyncpg")
