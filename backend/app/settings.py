from secrets import token_urlsafe
from typing import Literal
from urllib.parse import urlsplit

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy.engine import URL, make_url


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore", hide_input_in_errors=True)

    database_url: str = "postgresql://radyab:radyab@127.0.0.1:5432/radyab"
    preview_only: bool = False
    jwt_secret: SecretStr = Field(default_factory=lambda: SecretStr(token_urlsafe(32)))
    llm_mode: Literal["mock", "live"] = "mock"
    llm_api_key: SecretStr = Field(default_factory=lambda: SecretStr(""))
    llm_base_url: str = "https://api.avalai.ir/v1"
    llm_model: str = "deepseek-v4.1-flash"
    llm_max_output_tokens: int = Field(default=256, ge=1, le=256)
    admin_origin: str = ""
    admin_accounts: dict[str, SecretStr] = Field(default_factory=dict)

    @field_validator("llm_base_url", mode="before")
    @classmethod
    def validate_llm_url(cls, value: str) -> str:
        value = value.strip() if value else "https://api.avalai.ir/v1"
        parsed = urlsplit(value)
        if (
            (parsed.scheme, parsed.hostname, parsed.path.rstrip("/"))
            != ("https", "api.avalai.ir", "/v1")
            or parsed.username
            or parsed.password
            or parsed.port
            or parsed.query
            or parsed.fragment
        ):
            raise ValueError("Invalid LLM endpoint")
        return value.rstrip("/")

    @field_validator("llm_model", mode="before")
    @classmethod
    def validate_llm_model(cls, value: str) -> str:
        return value.strip() if value and value.strip() else "deepseek-v4.1-flash"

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
