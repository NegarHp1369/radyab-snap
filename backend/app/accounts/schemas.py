from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, SecretStr


class LoginInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    username: str = Field(min_length=1, max_length=256)
    password: SecretStr = Field(min_length=1)


class LoginError(BaseModel):
    detail: str


class Identity(BaseModel):
    id: int
    display_name: str
    role: Literal["passenger", "operator"]


class LoginResult(BaseModel):
    access_token: str = Field(repr=False)
    token_type: Literal["bearer"] = "bearer"
    expires_in: int
    user: Identity
