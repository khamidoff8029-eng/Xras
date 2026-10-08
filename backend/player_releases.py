"""Public operator-maintained catalog; no update execution or secrets."""
from pathlib import Path
from typing import Literal
from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, HttpUrl, field_validator


class Release(BaseModel):
    model_config = ConfigDict(extra="forbid")
    version: str = Field(pattern=r"^\d{1,4}\.\d{1,4}\.\d{1,4}$")
    channel: Literal["legacy", "modern"]
    architecture: Literal["x86", "x64"]
    url: HttpUrl
    sha256: str = Field(pattern=r"^[a-fA-F0-9]{64}$")
    signer_thumbprint: str = Field(pattern=r"^[a-fA-F0-9]{40}$")

    @field_validator("url")
    @classmethod
    def secure_url(cls, value):
        if value.scheme != "https" or value.username or value.password or value.fragment:
            raise ValueError("Public HTTPS release URL required")
        return value


class Catalog(BaseModel):
    model_config = ConfigDict(extra="forbid")
    protocol: Literal[1]
    releases: list[Release]


def read_releases(path=None):
    path = Path(path) if path else Path(__file__).with_name("player_releases.json")
    try:
        if path.stat().st_size > 65536: raise ValueError()
        return Catalog.model_validate_json(path.read_text(encoding="utf-8")).model_dump(mode="json")
    except (ValueError, OSError):
        raise HTTPException(503, "Player release catalog is unavailable") from None
