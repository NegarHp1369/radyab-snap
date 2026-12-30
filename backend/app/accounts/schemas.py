from typing import Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, SecretStr

type Role = Literal["passenger", "operator"]


class LoginInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    username: str = Field(min_length=1, max_length=256)
    password: SecretStr = Field(min_length=1)


class AccountError(BaseModel):
    detail: str


class Identity(BaseModel):
    id: int
    display_name: str
    role: Role


class LoginResult(BaseModel):
    access_token: str = Field(repr=False)
    token_type: Literal["bearer"] = "bearer"
    expires_in: int
    user: Identity


class LogoutResult(BaseModel):
    status: Literal["ok"] = "ok"


class TripVehicle(BaseModel):
    plate: str
    model: str
    color: str


class TripResult(BaseModel):
    id: int
    origin: str
    destination: str
    ended_at: AwareDatetime
    vehicle: TripVehicle
