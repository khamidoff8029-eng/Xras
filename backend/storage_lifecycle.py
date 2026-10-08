"""Delayed, opt-in object GC. No production storage is accessed on import/startup."""
from datetime import datetime, timedelta, timezone
import secrets

from fastapi import HTTPException
from starlette.concurrency import run_in_threadpool

DEFAULT_GRACE_SECONDS = 24 * 60 * 60


async def register_candidate(api, path, customer_id, *, now=None, grace_seconds=DEFAULT_GRACE_SECONDS):
    api["validate_storage_path"](path)
    timestamp = now or datetime.now(timezone.utc)
    await api["db"].storage_gc.update_one(
        {"storage_path": path}, {"$setOnInsert": {
            "id": secrets.token_hex(8), "customer_id": customer_id, "state": "pending",
            "discovered_at": timestamp.isoformat(),
            "not_before": (timestamp + timedelta(seconds=max(0, grace_seconds))).isoformat(),
        }}, upsert=True,
    )


async def assert_attachable(api, path):
    if not path:
        return
    candidate = await api["scoped_db"]().storage_gc.find_one({"storage_path": path})
    if candidate and candidate.get("state") in ("deleting", "deleted"):
        raise HTTPException(409, "Ses dosyası kullanıma kapatıldı; yeniden yükleyin")


async def referenced(database, path):
    for name in ("tracks", "announcements"):
        if await database[name].find_one({"storage_path": path}, {"id": 1}):
            return True
    # Conservatively protect active file records, including ambiguous uploads.
    return bool(await database.files.find_one({"storage_path": path, "is_deleted": False}, {"id": 1}))


async def collect(api, *, execute=False, provider_delete_confirmed=False, now=None, batch_size=100):
    """Operator-invoked only; execution requires a confirmed provider DELETE contract.

    Discover retired legacy files with a fresh grace period. Claim and recheck
    under the same customer transaction lock as attachments; DELETE stays outside
    retryable transactions. Failed/deferred deletes retain a retryable claim.
    """
    if execute and not provider_delete_confirmed:
        raise HTTPException(503, "Storage DELETE sözleşmesi doğrulanmadan GC çalıştırılamaz")
    timestamp = now or datetime.now(timezone.utc)
    database = api["db"]
    retired = await database.files.find({"is_deleted": True, "gc_registered": {"$ne": True}}).limit(batch_size).to_list(None)
    for file in retired:
        path = file.get("storage_path")
        if path:
            await register_candidate(api, path, file["customer_id"], now=timestamp)
            await database.files.update_one({"_id": file["_id"]}, {"$set": {"gc_registered": True}})
    candidates = await database.storage_gc.find({
        "state": {"$in": ["pending", "deleting"]}, "not_before": {"$lte": timestamp.isoformat()},
    }).sort([("last_checked_at", 1), ("not_before", 1)]).limit(batch_size).to_list(None)
    results = {"eligible": 0, "protected": 0, "deleted": 0, "failed": 0, "dry_run": not execute}
    if execute and not await api["customer_transactions_supported"]():
        raise HTTPException(503, "Güvenli GC için MongoDB transaction desteği gerekli")
    for candidate in candidates:
        path = candidate["storage_path"]
        api["validate_storage_path"](path)
        # Protected/failed objects must not monopolize the front of every batch.
        await database.storage_gc.update_one({"id": candidate["id"]}, {
            "$set": {"last_checked_at": timestamp.isoformat()},
        })
        if not execute:
            if await referenced(database, path):
                results["protected"] += 1
            else:
                results["eligible"] += 1
            continue

        async def claim(session):
            scoped = api["scoped_db"]()
            customer = await scoped.customers.find_one({"id": candidate["customer_id"]})
            if customer:
                await api["lock_customer_for_write"](candidate["customer_id"], session)
            if await referenced(scoped, path):
                return False
            result = await scoped.storage_gc.update_one(
                {"id": candidate["id"], "state": {"$in": ["pending", "deleting"]}},
                {"$set": {"state": "deleting", "claimed_at": timestamp.isoformat()}},
            )
            return bool(result.matched_count)

        if not await api["run_customer_transaction"](claim):
            results["protected"] += 1
            continue
        results["eligible"] += 1
        try:
            await run_in_threadpool(api["delete_object"], path)
            await database.storage_gc.update_one({"id": candidate["id"]}, {"$set": {
                "state": "deleted", "deleted_at": timestamp.isoformat(),
            }})
            results["deleted"] += 1
        except Exception:
            # No exception/URI/credential strings in persisted diagnostics.
            results["failed"] += 1
    return results


async def usage(database, customer_id):
    files = await database.files.find({"customer_id": customer_id}, {
        "_id": 0, "storage_path": 1, "size": 1, "is_deleted": 1,
    }).to_list(None)
    active, retired, unknown = {}, {}, 0
    for file in files:
        path = file.get("storage_path")
        if not path:
            continue
        size = file.get("size")
        if not isinstance(size, int) or size < 0:
            unknown += 1
            size = 0
        target = retired if file.get("is_deleted") else active
        target[path] = max(size, target.get(path, 0))
    for path in active:
        retired.pop(path, None)
    return {"customer_id": customer_id, "active_bytes": sum(active.values()),
            "active_objects": len(active), "retired_record_bytes": sum(retired.values()),
            "unknown_size_records": unknown, "quota_bytes": None,
            "measurement": "database_records_not_provider_billing"}
