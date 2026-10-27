"""Measured music position, carried by the existing one-second command poll."""
from datetime import datetime, timezone
from typing import Optional, Literal
from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, StrictInt, StrictStr, model_validator


class ProgressSample(BaseModel):
    model_config = ConfigDict(extra="forbid")
    session_id: StrictStr = Field(pattern=r"^[a-f0-9]{32}$")
    sequence: StrictInt = Field(ge=0, le=2**53-1)
    track_id: Optional[StrictStr] = Field(default=None, max_length=64, pattern=r"^[A-Za-z0-9_-]+$")
    position_ms: Optional[StrictInt] = Field(default=None, ge=0, le=31*86400000)
    duration_ms: Optional[StrictInt] = Field(default=None, gt=0, le=31*86400000)
    state: Literal["playing", "paused", "stopped", "unknown"]
    program_phase: Optional[Literal['open','closed','prayer_pause','times_missing','storage_error']]=None
    program_status: Optional[StrictStr]=Field(default=None,max_length=240)

    @model_validator(mode="after")
    def valid_position(self):
        if (self.position_ms is None) != (self.duration_ms is None): raise ValueError("Konum ve süre birlikte gerekli")
        if self.position_ms is not None and (not self.track_id or self.position_ms > self.duration_ms):
            raise ValueError("Geçersiz çalma konumu")
        return self


async def save_progress(api, device, sample):
    if sample.track_id and not await api["scoped_db"]().tracks.find_one(
            {"id": sample.track_id, "customer_id": device["customer_id"]}, {"_id": 0, "id": 1}):
        raise HTTPException(422, "Parça bu cihaza ait müşteride bulunamadı")
    # One worker sends polls and ACKs serially. CAS also discards a retried older
    # sample; ordinary heartbeat never writes these fields.
    await api["scoped_db"]().devices.update_one({"id": device["id"], "customer_id": device["customer_id"], "$or": [
        {"playback_progress.session_id": {"$ne": sample.session_id}},
        {"playback_progress.sequence": {"$lt": sample.sequence}}]}, {"$set": {
            "playback_progress": {**sample.model_dump(), "received_at": datetime.now(timezone.utc).isoformat()}}})
