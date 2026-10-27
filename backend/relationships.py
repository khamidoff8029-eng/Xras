"""Reuse the customer write lock for reference validation and mutation."""
from contextvars import ContextVar
from functools import wraps
from inspect import signature

from fastapi import HTTPException

current_session = ContextVar("relationship_session", default=None)


class SessionCollection:
    def __init__(self, collection, session):
        self.collection, self.session = collection, session

    def __getattr__(self, name):
        operation = getattr(self.collection, name)

        def call(*args, **kwargs):
            kwargs.setdefault("session", self.session)
            return operation(*args, **kwargs)
        return call


class SessionDatabase:
    def __init__(self, database, session):
        self.database, self.session = database, session

    def __getitem__(self, name):
        return SessionCollection(getattr(self.database, name), self.session)

    def __getattr__(self, name):
        if name == "client":
            return self.database.client
        return self[name]


def relationship_write(api, collection, id_parameter=None):
    """Lock before reading references; retries rerun validation against a new snapshot.

    Standalone creates remain compatible. Deletes and reference-bearing updates
    fail closed there, so a permitted create cannot race a reference deletion.
    """
    def decorate(function):
        function_signature = signature(function)

        @wraps(function)
        async def write(*args, **kwargs):
            values = function_signature.bind(*args, **kwargs).arguments
            user = values["user"]
            if id_parameter:
                doc = await api["get_tenant_doc"](collection, values[id_parameter], user)
                customer_id = doc["customer_id"]
            else:
                customer_id = api["resolve_customer_id"](user, values["body"].customer_id)
            if not await api["customer_transactions_supported"]():
                if id_parameter:
                    protected_fields = {
                        "branches": {"active"},
                        "devices": {"branch_id", "current_playlist_id"},
                        "playlists": {"track_ids", "album_ids"},
                        "announcements": {"target_branch_ids", "target_device_ids"},
                        "schedules": {"type", "ref_id", "target_branch_ids", "target_device_ids"},
                    }
                    body = values.get("body")
                    fields = set(body.model_fields_set) if body is not None else set()
                    if body is not None:
                        values_to_write = body.model_dump(exclude_unset=True)
                        if collection == "branches" and user.get("role") == "manager":
                            fields.discard("active")  # Endpoint ignores this field.
                        for field in protected_fields.get(collection, set()):
                            value = values_to_write.get(field)
                            if field in ("branch_id", "current_playlist_id") and not value:
                                value = None
                            old_value = doc.get(field, []) if field == "album_ids" else doc.get(field)
                            if field in fields and value == old_value:
                                fields.discard(field)  # Unchanged full-form fields are safe.
                    if body is None or fields & protected_fields.get(collection, set()):
                        raise HTTPException(503, "Güvenli ilişki değişikliği için MongoDB transaction desteği gerekli")
                return await function(*args, **kwargs)

            async def transaction(session):
                await api["lock_customer_for_write"](customer_id, session)
                return await function(*args, **kwargs)
            return await api["run_customer_transaction"](transaction)
        return write
    return decorate
