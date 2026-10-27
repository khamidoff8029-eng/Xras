"""Additive operational views. No worker, migration, secrets or automatic replay."""
from datetime import datetime, timedelta, timezone
from functools import wraps
from inspect import signature
import hashlib
import logging
import secrets
from contextvars import ContextVar

from fastapi import Depends, HTTPException, Query
from pydantic import BaseModel, Field

MAX_ATTEMPTS = 3
RETRY_SECONDS = (5, 15)
AUDIT_REVIEW_DAYS = 180
TARGET_REVIEW_DAYS = 30
write_confirmation = ContextVar("operation_write_confirmation", default=False)


def confirm_write():
    """Called only after the writer reconciles its own unique write with a fresh read."""
    write_confirmation.set(True)


async def verify_update(api, collection, resource_id, body, user):
    """Verify committed PATCH postconditions; never replay or inspect secret fields."""
    if not resource_id or body is None or not hasattr(body, "model_dump"):
        return False
    desired = body.model_dump(exclude_unset=True)
    if any(field in desired for field in ("password", "api_key", "token", "password_hash")):
        return False
    desired.pop("customer_id", None)
    if not desired:
        return False
    query = {"id": resource_id} if collection == "customers" else api["tenant_query"](user, {"id": resource_id})
    try:
        # Outside an ambiguous/aborted transaction, read the committed state.
        current = await api["db"][collection].find_one(query, {"_id": 0, **{field: 1 for field in desired}})
        return current is not None and all(current.get(field) == value for field, value in desired.items())
    except Exception:
        return False


async def ensure_indexes(api):
    # Non-unique, non-TTL: no backfill, deletion, or change to existing uniqueness.
    specifications = {
        "audit_events": [
            ([("customer_id", 1), ("created_at", -1), ("_id", -1)], "audit_tenant_time"),
            ([("created_at", -1), ("_id", -1)], "audit_time"),
            ([("customer_id", 1), ("outcome", 1), ("created_at", 1)], "audit_pending_tenant"),
            ([("outcome", 1), ("created_at", 1)], "audit_pending"),
            ([("retention_review_at", 1)], "audit_retention_review"),
        ],
        "publication_targets": [
            ([("customer_id", 1), ("announcement_id", 1), ("sent_at", -1)], "targets_announcement_time"),
            ([("customer_id", 1), ("sent_at", -1)], "targets_tenant_time"),
            ([("sent_at", -1)], "targets_time"),
            ([("retention_review_at", 1)], "targets_retention_review"),
        ],
        "broadcast_deliveries": [
            ([("customer_id", 1), ("event_id", 1), ("device_id", 1)], "delivery_event_device"),
            ([("customer_id", 1), ("announcement_id", 1), ("ack_at", -1), ("_id", -1)], "delivery_announcement_time"),
            ([("customer_id", 1), ("ack_at", -1)], "delivery_tenant_time"),
            ([("ack_at", -1)], "delivery_time"),
        ],
    }
    for name, indexes in specifications.items():
        for keys, index_name in indexes:
            await api["ensure_query_index"](api["db"][name], keys, index_name)


async def retention_review(api, timestamp):
    """Read-only archive review, including legacy dates; deliberately no purge API."""
    result = {}
    for name, days, date_field in (("audit_events", AUDIT_REVIEW_DAYS, "created_at"),
                                   ("publication_targets", TARGET_REVIEW_DAYS, "sent_at")):
        cutoff = timestamp - timedelta(days=days)
        condition = {"$or": [
            {"retention_review_at": {"$lte": timestamp}},
            {"retention_review_at": {"$exists": False},
             date_field: {"$lte": cutoff.isoformat() if name == "audit_events" else cutoff}},
        ]}
        if name == "audit_events":
            condition["outcome"] = {"$in": ["success", "failed"]}
        result[name] = {"review_days": days, "archive_candidates": await api["db"][name].count_documents(condition),
                        "automatic_deletion": False}
    return result


class DeviceTelemetryIn(BaseModel):
    device_ids: list[str] = Field(min_length=1, max_length=500)


async def record_success(api, user, action, collection, resource_id, customer_id):
    await api["scoped_db"]().audit_events.insert_one({"_id": secrets.token_hex(16),
        "actor_id": user.get("id"), "actor_role": user["role"], "customer_id": customer_id,
        "resource_id": resource_id, "resource_type": collection, "action": action,
        "outcome": "success", "created_at": api["now_iso"](), "finished_at": api["now_iso"](),
        "retention_review_at": instant(api["now_iso"]()) + timedelta(days=AUDIT_REVIEW_DAYS)})


def instant(value):
    if isinstance(value, str):
        try:
            value = datetime.fromisoformat(value)
        except ValueError:
            return None
    if not isinstance(value, datetime):
        return None
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)


def delivery_view(record, now):
    raw = record.get("status")
    deadline = instant(record.get("event_expires_at"))
    status = raw or "uncertain"  # Old claim protocol has no completion ACK.
    if status in ("prepared", "retryable") and deadline and now >= deadline:
        status = "expired"
    if status == "prepared" and not deadline and instant(record.get("hold_until")) and now >= instant(record["hold_until"]):
        status = "uncertain"
    started = instant(record.get("started_at") or record.get("ack_at"))
    if status == "started" and started and now >= started + timedelta(seconds=720):
        status = "uncertain"  # Observation only; do not change or replay the record.
    return {"id": record["_id"], "device_id": record["device_id"],
            "announcement_id": record["announcement_id"], "event_id": record["event_id"],
            "status": status, "attempts": record.get("attempts", 0),
            "updated_at": record.get("ack_at") or record.get("prepared_at") or record.get("claimed_at"),
            "retry_after": record.get("retry_after"),
            "retryable": status == "retryable" and record.get("attempts", 0) < MAX_ATTEMPTS
                         and bool(deadline and now < deadline)}


def audited(api, collection, id_parameter=None):
    """Intent first; no request bodies/keys/passwords. Join an existing transaction.

    Non-transactional endpoints retain their contract: a finalization failure
    leaves a visible pending intent rather than reporting a false rollback.
    """
    def decorate(function):
        sig = signature(function)

        @wraps(function)
        async def call(*args, **kwargs):
            values = sig.bind(*args, **kwargs).arguments
            user = values["user"]
            api["tenant_query"](user)  # Refuse unrecognized/unscoped roles.
            database = api["scoped_db"]()
            resource_id = values.get(id_parameter) if id_parameter else None
            before = None
            if resource_id:
                query = {"id": resource_id}
                if collection != "customers":
                    query = api["tenant_query"](user, query)
                before = await database[collection].find_one(query, {"_id": 0, "id": 1, "customer_id": 1})
            body = values.get("body")
            cid = user.get("customer_id") or (before or {}).get("customer_id") or values.get("customer_id")
            if collection == "customers":
                cid = resource_id
            if not cid and body is not None:
                cid = getattr(body, "customer_id", None)
            entry = {"_id": secrets.token_hex(16), "actor_id": user.get("id"), "actor_role": user["role"],
                     "customer_id": cid, "resource_id": resource_id, "resource_type": collection,
                     "action": function.__name__, "outcome": "pending", "created_at": api["now_iso"](),
                     "retention_review_at": instant(api["now_iso"]()) + timedelta(days=AUDIT_REVIEW_DAYS)}
            try:
                await database.audit_events.insert_one(entry.copy())
            except Exception:
                raise HTTPException(503, "Denetim kaydı oluşturulamadı; işlem uygulanmadı") from None
            confirmation_token = write_confirmation.set(False)
            try:
                result = await function(*args, **kwargs)  # Never retry a business operation here.
            except Exception as exc:
                verified = write_confirmation.get()
                write_confirmation.reset(confirmation_token)
                if not verified and not isinstance(exc, HTTPException) and function.__name__.startswith("update_"):
                    verified = await verify_update(api, collection, resource_id, body, user)
                try:
                    await database.audit_events.update_one({"_id": entry["_id"]}, {"$set": {
                        "outcome": "success" if verified else ("failed" if isinstance(exc, HTTPException) and exc.status_code < 500 else "uncertain"),
                        "http_status": getattr(exc, "status_code", 500),
                        "finished_at": api["now_iso"]()}})
                except Exception:
                    logging.getLogger(__name__).warning("Audit intent finalization failed")
                raise
            write_confirmation.reset(confirmation_token)
            update = {"outcome": "success", "finished_at": api["now_iso"]()}
            if isinstance(result, dict):
                update["resource_id"] = result.get("id") or resource_id
                update["customer_id"] = result.get("customer_id") or cid
                if collection == "customers":
                    update["customer_id"] = update["resource_id"]
            try:
                await database.audit_events.update_one({"_id": entry["_id"]}, {"$set": update})
            except Exception:
                logging.getLogger(__name__).warning("Audit intent finalization failed")
            return result
        return call
    return decorate


async def capture_targets(api, announcement):
    """Snapshot manual targets, idempotently, inside the existing broadcast transaction."""
    database = api["scoped_db"]()
    devices = await database.devices.find({"customer_id": announcement["customer_id"], "activated": True},
                                         {"_id": 0, "id": 1, "branch_id": 1}).to_list(None)
    ids = [d["id"] for d in devices if api["broadcast_engine"].targets_match(announcement, d)]
    event_id = hashlib.sha256((announcement["id"] + ":manual:" + announcement["broadcast_id"]).encode()).hexdigest()
    snapshot_id = publication_request_key(announcement["customer_id"], announcement["broadcast_id"])
    created = instant(announcement["broadcast_at"])
    await database.publication_targets.update_one({"_id": snapshot_id}, {"$setOnInsert": {
        "event_id": event_id,
        "request_id": announcement["broadcast_id"],
        "customer_id": announcement["customer_id"], "announcement_id": announcement["id"],
        "device_ids": ids, "sent_at": created, "event_expires_at": created + timedelta(seconds=300),
        "retention_review_at": created + timedelta(days=TARGET_REVIEW_DAYS)}}, upsert=True)


def publication_request_key(customer_id, request_id):
    # _id's built-in unique index also prevents reuse across announcements in a tenant.
    return hashlib.sha256((customer_id + ":request:" + request_id).encode()).hexdigest()


async def find_publication_request(api, announcement, request_id):
    collection = api["scoped_db"]().publication_targets
    record = await collection.find_one({"_id": publication_request_key(announcement["customer_id"], request_id)})
    if not record:
        # Read legacy Package 13 snapshots by their indexed deterministic _id; no migration.
        event_id = hashlib.sha256((announcement["id"] + ":manual:" + request_id).encode()).hexdigest()
        legacy_id = hashlib.sha256((announcement["customer_id"] + ":" + event_id).encode()).hexdigest()
        record = await collection.find_one({"_id": legacy_id})
    if record and record.get("customer_id") != announcement["customer_id"]:
        raise HTTPException(409, "Yayın talebi kapsamı doğrulanamadı")
    if record and record.get("announcement_id") != announcement["id"]:
        raise HTTPException(409, "Bu talep kimliği başka bir anonsa ait")
    return record


def install(api, router):
    def now():
        return api["datetime"].now(timezone.utc)

    async def observations(user):
        query = api["tenant_query"](user)
        devices = await api["db"].devices.find(query, {"_id": 0, "api_key": 0}).sort("id", 1).limit(501).to_list(None)
        limited = len(devices) > 500
        devices = devices[:500]
        customers, branches = await api["device_scope_maps"](devices)
        alerts = []
        eligible = set()
        for d in devices:
            customer = customers.get(d["customer_id"])
            branch = branches.get((d["customer_id"], d.get("branch_id")))
            # Disabled scopes are intentional, not connectivity incidents.
            if not d.get("activated") or not customer or not customer.get("active", True) or (
                    d.get("branch_id") and (not branch or not branch.get("active", True))):
                continue
            eligible.add(d["id"])
            if api["scoped_device_status"](d, customer, branch) != "online":
                alerts.append({"id": "offline:" + d["id"], "kind": "device_offline", "severity": "warning",
                               "device_id": d["id"], "name": d.get("name"), "last_seen": d.get("last_seen")})
            elif d.get("last_playback_error"):
                alerts.append({"id": "playback:" + d["id"], "kind": "playback_error", "severity": "critical",
                               "device_id": d["id"], "name": d.get("name"), "error_code": d["last_playback_error"]})
        records = await api["db"].broadcast_deliveries.find({**query, "status": {"$ne": "completed"}},
                                                          {"attempt_id": 0}).sort("ack_at", -1).limit(101).to_list(None)
        limited = limited or len(records) > 100
        for record in records[:100]:
            view = delivery_view(record, now())
            if view["status"] in ("failed", "uncertain", "expired", "retryable"):
                alerts.append({"id": "delivery:" + view["id"], "kind": "delivery_error", "severity": "critical",
                               "device_id": view["device_id"], "announcement_id": view["announcement_id"],
                               "status": view["status"], "attempts": view["attempts"]})
        publications = await api["db"].publication_targets.find({**query,
            "event_expires_at": {"$lte": now()}, "sent_at": {"$gte": now() - timedelta(days=1)}}).sort("sent_at", -1).limit(21).to_list(None)
        limited = limited or len(publications) > 20
        publications = publications[:20]
        target_sets = {p["_id"]: set(p["device_ids"]) & eligible for p in publications}
        matches = [{"customer_id": p["customer_id"], "event_id": p["event_id"],
                    "device_id": {"$in": sorted(target_sets[p["_id"]])}} for p in publications if target_sets[p["_id"]]]
        counts = await api["db"].broadcast_deliveries.aggregate([
            {"$match": {"$or": matches}},
            {"$group": {"_id": {"customer_id": "$customer_id", "event_id": "$event_id"}, "count": {"$sum": 1}}},
        ]).to_list(None) if matches else []
        received_counts = {(r["_id"]["customer_id"], r["_id"]["event_id"]): r["count"] for r in counts}
        for publication in publications:
            target_ids = target_sets[publication["_id"]]
            received = received_counts.get((publication["customer_id"], publication["event_id"]), 0)
            if received < len(target_ids):
                alerts.append({"id": "publication:" + publication["_id"], "kind": "delivery_error",
                               "severity": "critical", "device_id": "Hedef cihazlar",
                               "announcement_id": publication["announcement_id"], "status": "expired",
                               "missing_devices": len(target_ids) - received})
        pending = await api["db"].audit_events.count_documents({**query, "outcome": {"$in": ["pending", "uncertain"]},
            "created_at": {"$lt": (now() - timedelta(minutes=1)).isoformat()}})
        if pending:
            alerts.append({"id": "audit-pending", "kind": "audit_pending", "severity": "critical",
                           "name": "İşlem geçmişi", "pending_count": pending})
        return alerts, limited

    @router.get("/operations/status")
    async def operation_status(user: dict = Depends(api["get_current_user"])):
        api["tenant_query"](user)
        health = await api["readiness"]()
        import json
        health_data = json.loads(health.body)
        alerts, limited = await observations(user)
        # Readiness contains booleans only, never provider/connection details.
        return {"health": health_data, "alerts": alerts, "truncated": limited, "checked_at": api["now_iso"]()}

    @router.get("/operations/audit")
    async def audit_history(user: dict = Depends(api["get_current_user"]),
                            limit: int = Query(50, ge=1, le=100), offset: int = Query(0, ge=0)):
        rows = await api["db"].audit_events.find(api["tenant_query"](user), {
            "_id": 0, "actor_id": 1, "actor_role": 1, "customer_id": 1, "resource_id": 1,
            "resource_type": 1, "action": 1, "outcome": 1, "created_at": 1, "finished_at": 1, "http_status": 1}).sort(
            [("created_at", -1), ("_id", -1)]).skip(offset).limit(limit).to_list(None)
        return rows

    @router.get("/operations/retention")
    async def review_retention(user: dict = Depends(api["require_xras"])):
        if user.get("role") != "xras":
            raise HTTPException(403, "Yalnız XRAS")
        return await retention_review(api, now())

    @router.post("/operations/device-telemetry")
    async def device_telemetry(body: DeviceTelemetryIn, user: dict = Depends(api["get_current_user"])):
        query = api["tenant_query"](user, {"id": {"$in": list(set(body.device_ids))}})
        projection = {"_id": 0, "id": 1, "customer_id": 1, "branch_id": 1, "activated": 1,
                      "status": 1, "last_seen": 1, "volume": 1, "ip": 1, "last_playback_error": 1,
                      "reported_volume": 1, "volume_revision": 1, "applied_volume_revision": 1,
                      "playback_state": 1, "audio_source": 1, "current_track_title": 1, "current_track_id": 1,
                      "music_control_version": 1, "music_command": 1, "active_playlist_name": 1,
                      "current_track_artist": 1, "next_track_title": 1}
        projection["playback_progress"] = 1
        rows = await api["db"].devices.find(query, projection).to_list(None)
        customers, branches = await api["device_scope_maps"](rows)
        for d in rows:
            d["status"] = api["scoped_device_status"](d, customers.get(d["customer_id"]),
                branches.get((d["customer_id"], d.get("branch_id"))))
            if d.get("playback_progress"):
                d["telemetry_server_time"] = now().isoformat()
        return rows  # Read-only, no device keys or arbitrary tenant selection.

    @router.get("/announcements/{aid}/deliveries")
    async def delivery_history(aid: str, user: dict = Depends(api["get_current_user"]),
                               limit: int = Query(50, ge=1, le=100), offset: int = Query(0, ge=0)):
        doc = await api["get_tenant_doc"]("announcements", aid, user)
        query = {"customer_id": doc["customer_id"], "announcement_id": aid}
        records = await api["db"].broadcast_deliveries.find(query, {"attempt_id": 0}).sort(
            [("ack_at", -1), ("_id", -1)]).skip(offset).limit(limit).to_list(None)
        rows = [delivery_view(r, now()) for r in records]
        # A separate target snapshot cannot block legacy claim or prepare protocols.
        targets = await api["db"].publication_targets.find(query).sort("sent_at", -1).limit(1).to_list(None)
        sent = None
        if targets:
            t = targets[0]
            history_expired = now() >= instant(t["sent_at"]) + timedelta(days=30)
            ids = t["device_ids"][offset:offset + limit]
            claimed = await api["db"].broadcast_deliveries.find({**query, "event_id": t["event_id"],
                                                               "device_id": {"$in": ids}}).to_list(None)
            by_device = {r["device_id"]: r for r in claimed}
            sent = {"event_id": t["event_id"], "total": len(t["device_ids"]), "offset": offset,
                    "rows": [delivery_view(by_device[d], now()) if d in by_device else {
                        "id": api["delivery_key"](d, t["event_id"]), "device_id": d, "announcement_id": aid,
                        "event_id": t["event_id"], "status": "unavailable" if history_expired else (
                            "expired" if now() >= instant(t["event_expires_at"]) else "sent"),
                        "attempts": 0, "retryable": False} for d in ids]}
        return {"records": rows, "latest_publication": sent, "offset": offset, "limit": limit}

    api.update(operation_status=operation_status, audit_history=audit_history, delivery_history=delivery_history,
               device_telemetry=device_telemetry, review_retention=review_retention)
