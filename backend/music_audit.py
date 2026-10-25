"""Feature-local audit intents; no Paket 13 module or administrative endpoints."""
from functools import wraps
from inspect import signature
import logging
from uuid import uuid4
from fastapi import HTTPException


def audited(api, collection, id_parameter=None):
    def decorate(function):
        sig = signature(function)
        @wraps(function)
        async def call(*args, **kwargs):
            values = sig.bind(*args, **kwargs).arguments
            user = values["user"]
            api["tenant_query"](user)
            rid = values.get(id_parameter) if id_parameter else None
            doc = await api["get_tenant_doc"](collection, rid, user) if rid else None
            database = api["scoped_db"]()
            key = uuid4().hex
            try:
                await database.audit_events.insert_one({"_id": key, "kind": "music_management",
                    "actor_id": user.get("id"), "actor_role": user["role"],
                    "customer_id": (doc or {}).get("customer_id", user.get("customer_id")),
                    "resource_type": collection, "resource_id": rid, "action": function.__name__,
                    "outcome": "pending", "created_at": api["now_iso"]()})
            except Exception:
                raise HTTPException(503, "İşlem kaydı oluşturulamadı") from None
            outcome = "failed"
            try:
                result = await function(*args, **kwargs)
                outcome = "success"
                return result
            finally:
                try:
                    await database.audit_events.update_one({"_id": key}, {"$set": {
                        "outcome": outcome, "finished_at": api["now_iso"]()}})
                except Exception:
                    logging.getLogger(__name__).warning("Music audit finalization failed")
        return call
    return decorate
