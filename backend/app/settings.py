from secrets import token_urlsafe
from typing import Literal

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy.engine import URL, make_url


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore", hide_input_in_errors=True)

    database_url: str = "postgresql://radyab:radyab@127.0.0.1:5432/radyab"
    preview_only: bool = False
    jwt_secret: SecretStr = Field(default_factory=lambda: SecretStr(token_urlsafe(32)))
    llm_mode: Literal["mock", "live"] = "mock"
    admin_origin: str = ""
    admin_accounts: dict[str, SecretStr] = Field(default_factory=dict)

    @field_validator("jwt_secret")
    @classmethod
    def validate_signing_key(cls, value: SecretStr) -> SecretStr:
        secret = value.get_secret_value()
        if not secret:
            return SecretStr(token_urlsafe(32))
        if len(secret.strip().encode()) < 32:
            raise ValueError("JWT_SECRET must contain at least 32 bytes")
        return value


def async_url(value: str) -> URL:
    url = make_url(value)
    if url.drivername not in {"postgres", "postgresql", "postgresql+asyncpg"}:
        raise ValueError("This application requires PostgreSQL")
    if "sslmode" in url.query:
        url = url.update_query_dict({"ssl": url.query["sslmode"]}).difference_update_query(
            ["sslmode"]
        )
    return url.set(drivername="postgresql+asyncpg")
