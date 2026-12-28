"""Temporary response for routes whose feature is still under development."""

from typing import Literal

from pydantic import BaseModel


class Pending(BaseModel):
    detail: Literal["Not implemented"] = "Not implemented"
