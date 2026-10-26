"""Device-scoped emergency quotas and durable delivery acknowledgements."""
from datetime import datetime, timezone, timedelta
import hashlib
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
from fastapi import Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field, StrictInt, field_validator
from operations import MAX_ATTEMPTS, RETRY_SECONDS, audited


class EmergencyPolicy(BaseModel):
    model_config = ConfigDict(extra="forbid")
    limit: StrictInt = Field(default=50, ge=0, le=10000)
    timezone: str = "Europe/Istanbul"
    locale: str = Field(default="tr-TR", pattern=r"^(tr-TR|en-US)$")
    enabled: bool = True

    @field_validator("timezone")
    @classmethod
    def zone(cls, value):
        try: ZoneInfo(value)
        except (ValueError, ZoneInfoNotFoundError): raise ValueError("Geçerli IANA saat dilimi gerekli") from None
        return value


class EmergencyReserve(BaseModel):
    model_config = ConfigDict(extra="forbid")
    request_id: str = Field(pattern=r"^[a-f0-9]{32}$")
    text_hash: str = Field(pattern=r"^[a-f0-9]{64}$")
    locale: str = Field(pattern=r"^(tr-TR|en-US)$")


class EmergencyTransition(BaseModel):
    model_config = ConfigDict(extra="forbid")
    phase: str = Field(pattern=r"^(start|completed|failed|uncertain)$")


class DeliveryTransition(EmergencyTransition):
    event_id: str = Field(pattern=r"^[a-f0-9]{64}$")
    attempt_id: str = Field(pattern=r"^[a-f0-9]{32}$")


class DeliveryPrepare(BaseModel):
    model_config = ConfigDict(extra="forbid")
    event_id: str = Field(pattern=r"^[a-f0-9]{64}$")
    attempt_id: str = Field(pattern=r"^[a-f0-9]{32}$")


def policy(device):
    return EmergencyPolicy.model_validate(device.get("emergency_policy") or {}).model_dump()


def month_key(device, now):
    return now.astimezone(ZoneInfo(policy(device)["timezone"])).strftime("%Y-%m")


def request_key(device, request_id):
    return hashlib.sha256((device["id"] + ":emergency:" + request_id).encode()).hexdigest()


def utc(value):
    # PyMongo returns naive UTC by default; never interpret it as local time.
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)


def install(api, router):
    def now(): return api["datetime"].now(timezone.utc)
    def db(): return api["scoped_db"]()

    async def fresh(device, session):
        await api["lock_customer_for_write"](device["customer_id"], session)
        current = await db().devices.find_one({"id": device["id"], "api_key": device["api_key"]}, {"_id": 0})
        if not current or not current.get("activated"):
            raise HTTPException(403, "Cihaz aktif değil")
        await api["require_active_device_scope"](current)
        return current

    async def quota(device):
        cfg = policy(device)
        month = month_key(device, now())
        bucket = await db().emergency_months.find_one({"_id": device["id"] + ":" + month}) or {}
        used = bucket.get("used", 0)
        held = await db().emergency_requests.count_documents({"device_id": device["id"], "month": month,
            "status": {"$in": ["reserved", "started"]}, "hold_until": {"$gt": now()}})
        return {**cfg, "month": month, "used": used, "reserved": held, "remaining": max(0, cfg["limit"] - used - held)}

    @router.get("/player/emergency")
    async def emergency_status(device: dict = Depends(api["get_device_by_key"])):
        return await quota(device)

    @router.get("/devices/{did}/emergency")
    async def central_emergency_status(did: str, user: dict = Depends(api["get_current_user"])):
        device = await api["get_tenant_doc"]("devices", did, user)
        return await quota(device)

    @router.patch("/devices/{did}/emergency")
    @audited(api, "devices", "did")
    async def configure_emergency(did: str, body: EmergencyPolicy, user: dict = Depends(api["require_xras"])):
        if user.get("role") != "xras": raise HTTPException(403, "Yalnız XRAS")
        device = await api["get_tenant_doc"]("devices", did, user)
        async def change(session):
            await api["lock_customer_for_write"](device["customer_id"], session)
            await db().devices.update_one({"id": did}, {"$set": {"emergency_policy": body.model_dump()}})
            current = await db().devices.find_one({"id": did}, {"_id": 0})
            return await quota(current)
        return await api["run_customer_transaction"](change)

    @router.post("/player/emergency/reserve")
    async def reserve_emergency(body: EmergencyReserve, device: dict = Depends(api["get_device_by_key"]),
                                user: dict = Depends(api["get_current_user"])):
        if user.get("role") not in ("xras", "manager") or (user.get("role") == "manager" and user.get("customer_id") != device["customer_id"]):
            raise HTTPException(403, "Bu cihaz için personel yetkisi yok")
        async def reserve(session):
            current = await fresh(device, session)
            cfg = policy(current)
            if not cfg["enabled"] or body.locale != cfg["locale"]:
                raise HTTPException(403, "Acil anons devre dışı veya dil uygun değil")
            key = request_key(current, body.request_id)
            existing = await db().emergency_requests.find_one({"_id": key})
            if existing:
                if existing["text_hash"] != body.text_hash or existing["locale"] != body.locale:
                    raise HTTPException(409, "İstek kimliği başka içerikte kullanıldı")
                return {"status": existing["status"], "request_id": body.request_id, "quota": await quota(current)}
            state = await quota(current)
            if state["remaining"] == 0: raise HTTPException(409, "Aylık acil anons hakkı bitti")
            await db().emergency_requests.insert_one({"_id": key, "request_id": body.request_id,
                "device_id": current["id"], "customer_id": current["customer_id"], "staff_id": user["id"],
                "text_hash": body.text_hash, "locale": body.locale, "month": state["month"], "status": "reserved",
                "hold_until": now() + timedelta(seconds=120), "created_at": now()})
            return {"status": "reserved", "request_id": body.request_id, "quota": await quota(current)}
        return await api["run_customer_transaction"](reserve)

    @router.post("/player/emergency/{rid}/state")
    async def emergency_transition(rid: str, body: EmergencyTransition, device: dict = Depends(api["get_device_by_key"])):
        async def transition(session):
            current = await fresh(device, session)
            record = await db().emergency_requests.find_one({"_id": request_key(current, rid)})
            if not record: raise HTTPException(404, "Bu cihaza ait istek bulunamadı")
            status = record["status"]
            if body.phase == "start":
                if status != "reserved": return {"status": status, "can_start": False}
                staff = await db().users.find_one({"id": record["staff_id"]})
                if not staff or not staff.get("active", True) or staff.get("role") not in ("xras", "manager") or (
                    staff.get("role") == "manager" and staff.get("customer_id") != current["customer_id"]):
                    raise HTTPException(403, "Personel yetkisi iptal edildi")
                if not policy(current)["enabled"] or utc(record["hold_until"]) <= now():
                    raise HTTPException(409, "Rezervasyon süresi doldu veya yayın kapatıldı")
                status = "started"
            elif body.phase == "completed":
                if status == "started":
                    bucket_id = current["id"] + ":" + record["month"]
                    bucket = await db().emergency_months.find_one({"_id": bucket_id}) or {}
                    # A very late ACK cannot overdraw a month after its hold expired.
                    if bucket.get("used", 0) < policy(current)["limit"]:
                        await db().emergency_months.update_one({"_id": bucket_id}, {"$inc": {"used": 1},
                            "$setOnInsert": {"customer_id": current["customer_id"], "device_id": current["id"], "month": record["month"]}}, upsert=True)
                        status = "completed"
                    else: status = "completed_unbilled"
                elif status not in ("completed", "completed_unbilled"):
                    raise HTTPException(409, "Tamamlanma durumu uygun değil")
            elif status not in ("completed", "completed_unbilled", "failed", "uncertain"):
                status = body.phase
            await db().emergency_requests.update_one({"_id": record["_id"]}, {"$set": {"status": status, "updated_at": now()}})
            return {"status": status, "can_start": body.phase == "start" and status == "started", "quota": await quota(current)}
        return await api["run_customer_transaction"](transition)

    @router.post("/player/announcements/{aid}/prepare")
    async def prepare_delivery(aid: str, body: DeliveryPrepare, device: dict = Depends(api["get_device_by_key"])):
        async def prepare(session):
            current = await fresh(device, session)
            due = await api["due_announcements"](current, exclude_claimed=False)
            event = next((e for e in due if e["id"] == aid and e["event_id"] == body.event_id), None)
            if not event:
                raise HTTPException(409, "Olay süresi veya hedefi geçersiz")
            key = api["delivery_key"](current["id"], body.event_id)
            record = await db().broadcast_deliveries.find_one({"_id": key})
            if record and record.get("status") not in ("prepared", "retryable"):
                return {"prepared": False}
            if record and record.get("status") == "prepared" and record["attempt_id"] != body.attempt_id and utc(record["hold_until"]) > now():
                return {"prepared": False}
            if record and record.get("attempt_id") == body.attempt_id:
                return {"prepared": record.get("status") == "prepared" and utc(record["hold_until"]) > now()}
            attempts = record.get("attempts", 1) if record else 0
            if attempts >= MAX_ATTEMPTS or (record and record.get("retry_after") and utc(record["retry_after"]) > now()):
                return {"prepared": False}
            await db().broadcast_deliveries.update_one({"_id": key}, {"$set": {
                "customer_id": current["customer_id"], "device_id": current["id"], "announcement_id": aid,
                "event_id": body.event_id, "attempt_id": body.attempt_id, "status": "prepared",
                "attempts": attempts + 1, "prepared_at": now(), "retry_after": None,
                "event_expires_at": datetime.fromisoformat(event["expires_at"]),
                "hold_until": now() + timedelta(seconds=120), "expires_at": now() + timedelta(days=30)}}, upsert=True)
            return {"prepared": True}
        return await api["run_customer_transaction"](prepare)

    @router.post("/player/announcements/{aid}/state")
    async def delivery_transition(aid: str, body: DeliveryTransition, device: dict = Depends(api["get_device_by_key"])):
        async def transition(session):
            current = await fresh(device, session)
            key = api["delivery_key"](current["id"], body.event_id)
            record = await db().broadcast_deliveries.find_one({"_id": key, "announcement_id": aid, "attempt_id": body.attempt_id})
            if not record: raise HTTPException(404, "Teslimat bulunamadı")
            status = record.get("status")
            if body.phase == "start":
                due = await api["due_announcements"](current, exclude_claimed=False)
                if status != "prepared" or utc(record["hold_until"]) <= now() or not any(e["id"] == aid and e["event_id"] == body.event_id for e in due):
                    return {"status": status, "can_start": False}
                status = "started"
            elif body.phase == "completed":
                if status not in ("started", "completed"): raise HTTPException(409, "ACK durumu uygun değil")
                status = "completed"
            elif status not in ("completed", "failed", "uncertain"):
                status = "retryable" if body.phase == "failed" and status in ("prepared", "retryable") else body.phase
            update = {"status": status, "ack_at": now()}
            if body.phase == "start" and status == "started":
                update["started_at"] = record.get("started_at") or now()
            if status == "retryable":
                attempts = record.get("attempts", 1)
                update["retry_after"] = record.get("retry_after") or now() + timedelta(seconds=RETRY_SECONDS[min(max(attempts - 1, 0), 1)])
                if attempts >= MAX_ATTEMPTS:
                    update["status"] = status = "failed"
            await db().broadcast_deliveries.update_one({"_id": key}, {"$set": update})
            return {"status": status, "can_start": body.phase == "start" and status == "started"}
        return await api["run_customer_transaction"](transition)

    api.update({"emergency_status": emergency_status, "configure_emergency": configure_emergency,
        "reserve_emergency": reserve_emergency, "emergency_transition": emergency_transition,
        "prepare_delivery": prepare_delivery, "delivery_transition": delivery_transition})
