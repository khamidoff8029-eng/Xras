"""Tenant scoped, at-most-once remote music commands."""
from datetime import datetime, timezone, timedelta
from typing import Literal, Optional
from uuid import uuid4
from fastapi import Depends, HTTPException
from pydantic import BaseModel, ConfigDict, StrictInt, Field
from operations import audited
from playback_progress import ProgressSample, save_progress


class MusicCommand(BaseModel):
    model_config = ConfigDict(extra="forbid")
    action: Literal["play", "pause", "next", "previous", "volume"]
    volume: Optional[StrictInt] = Field(default=None, ge=0, le=100)


class MusicAck(BaseModel):
    model_config = ConfigDict(extra="forbid")
    status: Literal["applied", "failed"]
    progress: Optional[ProgressSample] = None


def install(api, router):
    def db(): return api["scoped_db"]()
    def now(): return datetime.now(timezone.utc).isoformat()

    @router.post("/devices/{did}/music")
    @audited(api, "devices", "did")
    async def send(did: str, body: MusicCommand, user: dict = Depends(api["get_current_user"])):
        if user.get("role") not in ("xras", "manager"):
            raise HTTPException(403, "Yetkisiz")
        device = await api["get_tenant_doc"]("devices", did, user)
        await api["require_active_device_scope"](device)
        if not device.get("activated"):
            raise HTTPException(409, "Cihaz pasif")
        try:
            seen = datetime.fromisoformat(device.get("last_seen", ""))
            if seen.tzinfo is None: seen = seen.replace(tzinfo=timezone.utc)
            online = seen > datetime.now(timezone.utc) - timedelta(seconds=api["OFFLINE_AFTER"])
        except (TypeError, ValueError): online = False
        if not online: raise HTTPException(409, "Cihaz çevrimdışı")
        if device.get("music_control_version") != 1:
            raise HTTPException(409, "Player müzik kontrol güncellemesi gerekli")
        if body.action == "volume" and body.volume is None:
            raise HTTPException(422, "Ses gerekli")
        fresh = (datetime.now(timezone.utc)-timedelta(seconds=10)).isoformat()
        progress = device.get('playback_progress') or {}
        capable = progress.get('transition_protocol')==1 and progress.get('received_at','')>fresh
        timeout = 900 if capable and body.action in ('next','previous') else 60
        command = {"id": uuid4().hex, **body.model_dump(), "status": "pending", 'issued_at':now(), 'timeout_seconds':timeout,
                   "expires_at": (datetime.now(timezone.utc) + timedelta(seconds=timeout)).isoformat()}
        if body.action == "volume": command["base_volume_revision"] = device.get("volume_revision", 0)
        result = await db().devices.update_one({"id": did, "customer_id": device["customer_id"], "$or": [
            {"music_command": {"$exists": False}},
            {"music_command.status": {"$in": ["applied", "failed"]}},
            {"music_command.action": {"$in": ["next", "previous"]}, 'playback_progress.transition_protocol':1,
             'playback_progress.received_at':{'$gt':fresh}},
            {"music_command.expires_at": {"$lte": now()}}]}, {"$set": {"music_command": command}})
        if not result.modified_count: raise HTTPException(409, "Önceki komutun sonucu bekleniyor")
        return command

    @router.get("/player/music-command")
    async def claim(device: dict = Depends(api["get_device_by_key"])):
        # Claim before delivery: a lost response or crash never repeats next/previous.
        command = device.get("music_command") or {}
        if command.get("status") != "pending" or command.get("expires_at", "") <= now():
            return {"command": None}
        result = await db().devices.update_one({"id": device["id"], "music_command.id": command["id"],
            "music_command.status": "pending", "music_command.expires_at": {"$gt": now()}},
            {"$set": {"music_command.status": "dispatched"}})
        return {"command": command if result.modified_count else None}

    @router.post("/player/music-command/{cid}/ack")
    async def ack(cid: str, body: MusicAck, device: dict = Depends(api["get_device_by_key"])):
        if body.progress is not None:
            await save_progress(api, device, body.progress)
        update = {"$set": {"music_command.status": body.status}}
        command = device.get("music_command") or {}
        query = {"id": device["id"], "music_command.id": cid, "music_command.status": "dispatched"}
        if command.get("id") == cid and command.get("action") == "volume" and body.status == "applied":
            update["$set"]["volume"] = command["volume"]
            update["$inc"] = {"volume_revision": 1}
            revision = command.get("base_volume_revision", 0)
            revision_query = {"volume_revision": revision}
            if revision == 0:
                revision_query = {"$or": [{"volume_revision": 0}, {"volume_revision": {"$exists": False}}]}
            result = await db().devices.update_one({**query, **revision_query}, update)
            if not result.modified_count:
                # A later panel volume change wins over a delayed Player ACK.
                await db().devices.update_one(query, {"$set": {"music_command.status": "failed"}})
        else:
            await db().devices.update_one(query, update)
        return {"ok": True}

    @router.post("/player/music-command/poll")
    async def poll(body: ProgressSample, device: dict = Depends(api["get_device_by_key"])):
        await save_progress(api, device, body)
        return {**(await claim(device)), "progress_supported": True, 'preparation_supported':True}

    api.update({"send_music_command": send, "claim_music_command": claim, "ack_music_command": ack,
                "poll_music_progress": poll})
