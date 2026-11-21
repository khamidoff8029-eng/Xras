from dotenv import load_dotenv
load_dotenv()

from fastapi import Query, FastAPI, APIRouter, HTTPException, Depends, Request, UploadFile, File, Form, Response
from fastapi.exceptions import RequestValidationError
from starlette.middleware.cors import CORSMiddleware
from motor.motor_asyncio import AsyncIOMotorClient
import os
import logging
import uuid
import requests
import bcrypt
import jwt
import secrets
import re
import struct
import json
import threading
from io import BytesIO
from urllib.parse import unquote
from pymongo.errors import DuplicateKeyError, OperationFailure
from pymongo.read_concern import ReadConcern
from pymongo.write_concern import WriteConcern
from pymongo.read_preferences import ReadPreference
from mutagen.mp3 import MP3
from track_metadata import TrackMetadataUpdate, metadata as audio_metadata, mp3_info
from audio_file_validation import inspect_file as inspect_large_audio_file
from mutagen.wave import WAVE
from mutagen.mp4 import MP4
from mutagen.aac import AAC
from mutagen.oggvorbis import OggVorbis
from mutagen.oggopus import OggOpus
from datetime import datetime, timezone, timedelta
from pydantic import BaseModel, Field, field_validator, StrictStr, StrictInt, ConfigDict, ValidationError
from typing import List, Optional, Annotated, Literal
import asyncio
import time
from production import validate_config, UploadRoute, UploadLimitMiddleware
from starlette.concurrency import run_in_threadpool, iterate_in_threadpool
from anyio import CancelScope
from starlette.responses import JSONResponse, StreamingResponse
from starlette.background import BackgroundTask
from relationships import current_session, SessionDatabase, relationship_write
import storage_lifecycle
import local_music_storage
import legacy_music_mirror
import broadcast_engine
import operations
import albums
import automation
from release_info import VERSION, release_identity
from operations import audited
import hashlib
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

deployment = validate_config(os.environ)
mongo_url = os.environ['MONGO_URL']
try:
    client = AsyncIOMotorClient(mongo_url, serverSelectionTimeoutMS=5000)
except Exception:
    raise RuntimeError("MongoDB connection configuration is invalid") from None
db = client[os.environ['DB_NAME']]

app = FastAPI(title="Xras API", version=VERSION)


@app.exception_handler(RequestValidationError)
async def safe_validation_error(request: Request, exc: RequestValidationError):
    # Validation responses must not echo passwords or other submitted secrets.
    return JSONResponse(status_code=422, content={"detail": [
        {"loc": list(error["loc"]), "msg": error["msg"], "type": error["type"]}
        for error in exc.errors()
    ]})
api_router = APIRouter(prefix="/api", route_class=UploadRoute)

JWT_ALGORITHM = "HS256"

def scoped_db():
    session = current_session.get()
    return SessionDatabase(db, session) if session is not None else db


# ---------- helpers ----------

def now_iso():
    return datetime.now(timezone.utc).isoformat()

def hash_password(password: str) -> str:
    return bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")

def verify_password(plain: str, hashed: str) -> bool:
    return bcrypt.checkpw(plain.encode("utf-8"), hashed.encode("utf-8"))

def get_jwt_secret() -> str:
    return os.environ["JWT_SECRET"]

# ---------- object storage ----------
STORAGE_BASE = deployment["storage"]
STORAGE_URL = STORAGE_BASE.rstrip("/") + "/objstore/api/v1/storage"
EMERGENT_KEY = os.environ.get("EMERGENT_LLM_KEY")
APP_NAME = "xras"
storage_key = None
_storage_init_lock = threading.RLock()

def init_storage(force: bool = False):
    global storage_key
    with _storage_init_lock:
        if os.environ.get("XRAS_STORAGE_BACKEND") == "local":
            from pathlib import Path
            root = Path(os.environ.get("XRAS_LOCAL_MUSIC_DIR", ""))
            if not root.is_absolute() or root.is_symlink() or not root.is_dir() or not os.access(str(root), os.R_OK | os.W_OK):
                raise RuntimeError("Local audio storage is unavailable")
            storage_key = "local"
            return storage_key
        if storage_key and not force:
            return storage_key
        resp = requests.post(f"{STORAGE_URL}/init", json={"emergent_key": EMERGENT_KEY}, timeout=(5, 10), allow_redirects=False)
        try:
            reject_storage_redirect(resp)
            resp.raise_for_status()
            storage_key = resp.json()["storage_key"]
            return storage_key
        finally:
            resp.close()

def reject_storage_redirect(resp):
    if 300 <= resp.status_code < 400:
        raise HTTPException(status_code=502, detail="Object storage redirect refused")

def put_object(path: str, data: bytes, content_type: str) -> dict:
    validate_storage_path(path)
    if local_music_storage.is_local(path):
        return local_music_storage.put(path, BytesIO(data), len(data))
    if os.environ.get("XRAS_STORAGE_BACKEND") == "local":
        raise HTTPException(400, "Invalid local audio object")
    key = init_storage()
    resp = requests.put(f"{STORAGE_URL}/objects/{path}", headers={"X-Storage-Key": key, "Content-Type": content_type}, data=data, timeout=(5, 120), allow_redirects=False)
    reject_storage_redirect(resp)
    if resp.status_code == 404:
        key = init_storage(force=True)
        resp = requests.put(f"{STORAGE_URL}/objects/{path}", headers={"X-Storage-Key": key, "Content-Type": content_type}, data=data, timeout=(5, 120), allow_redirects=False)
        reject_storage_redirect(resp)
    resp.raise_for_status()
    return resp.json()

def put_object_stream(path, file_obj, content_type, size):
    validate_storage_path(path)
    if local_music_storage.is_local(path):
        return local_music_storage.put(path, file_obj, size)
    if os.environ.get("XRAS_STORAGE_BACKEND") == "local":
        raise HTTPException(400, "Invalid local audio object")
    key = init_storage()

    headers = {
        "X-Storage-Key": key,
        "Content-Type": content_type,
        "Content-Length": str(size),
    }

    for attempt in range(2):
        file_obj.seek(0)
        with requests.put(
            f"{STORAGE_URL}/objects/{path}",
            headers=headers,
            data=file_obj,
            timeout=(10, 900),
            allow_redirects=False,
            stream=True,
        ) as resp:
            reject_storage_redirect(resp)

            if resp.status_code == 404 and attempt == 0:
                key = init_storage(force=True)
                headers["X-Storage-Key"] = key
                continue

            resp.raise_for_status()
            return resp.json()

def get_object(path: str):
    validate_storage_path(path)
    if local_music_storage.is_local(path):
        return local_music_storage.get(path, AUDIO_MIME)
    mirrored = legacy_music_mirror.open_verified(path, AUDIO_MIME)
    if mirrored:
        return mirrored
    if os.environ.get("XRAS_STORAGE_BACKEND") == "local":
        raise HTTPException(status_code=404, detail="Local audio object is unavailable")
    key = init_storage()
    resp = requests.get(f"{STORAGE_URL}/objects/{path}", headers={"X-Storage-Key": key}, timeout=(5, 60), allow_redirects=False, stream=True)
    if resp.status_code == 404:
        resp.close()
        key = init_storage(force=True)
        resp = requests.get(f"{STORAGE_URL}/objects/{path}", headers={"X-Storage-Key": key}, timeout=(5, 60), allow_redirects=False, stream=True)
    try:
        reject_storage_redirect(resp)
        resp.raise_for_status()
        return ObjectStream(resp), resp.headers.get("Content-Type", "application/octet-stream")
    except BaseException:
        resp.close()
        raise


class ObjectStream:
    """64 KiB chunks, read inactivity <=60s; best-effort total budget 5 minutes.

    StreamingResponse advances this synchronous iterator in AnyIO's bounded
    threadpool. The background close also covers client disconnects.
    """
    def __init__(self, response):
        self.response = response
        self.deadline = time.monotonic() + 300

    def __iter__(self):
        try:
            for chunk in self.response.iter_content(chunk_size=64 * 1024):
                if time.monotonic() > self.deadline:
                    raise requests.Timeout("Object stream exceeded operation budget")
                if chunk:
                    yield chunk
        finally:
            self.close()

    def close(self):
        self.response.close()


def delete_object(path: str):
    validate_storage_path(path)
    if local_music_storage.is_local(path):
        return local_music_storage.delete(path)
    if os.environ.get("XRAS_STORAGE_BACKEND") == "local":
        return legacy_music_mirror.delete_local(path)
    key = init_storage()
    resp = requests.delete(f"{STORAGE_URL}/objects/{path}", headers={"X-Storage-Key": key},
                           timeout=(5, 60), allow_redirects=False)
    try:
        reject_storage_redirect(resp)
        if resp.status_code != 404:
            resp.raise_for_status()
    finally:
        resp.close()

ALLOWED_AUDIO_EXT = {"mp3", "wav", "m4a", "ogg", "aac"}
AUDIO_MIME = {"mp3": "audio/mpeg", "wav": "audio/wav", "m4a": "audio/mp4", "ogg": "audio/ogg", "aac": "audio/aac"}
MAX_AUDIO_BYTES = 25 * 1024 * 1024
MAX_TRACK_BYTES = 500 * 1024 * 1024

def validate_storage_path(path: str):
    if not isinstance(path, str) or not path.startswith(f"{APP_NAME}/audio/"):
        raise HTTPException(status_code=400, detail="Geçersiz ses dosyası yolu")
    decoded = unquote(path)
    if decoded != path or "\\" in path or not re.fullmatch(r"[A-Za-z0-9_./-]+", path):
        raise HTTPException(status_code=400, detail="Geçersiz ses dosyası yolu")
    if any(part in ("", ".", "..") for part in path.split("/")):
        raise HTTPException(status_code=400, detail="Geçersiz ses dosyası yolu")

def validate_audio_content(data: bytes, ext: str):
    if ext == "mp3":
        try:
            info = mp3_info(data)
            if info.length > 0 and info.channels > 0 and info.sample_rate > 0:
                return info
        except Exception:
            pass
        raise HTTPException(400, "Geçersiz veya desteklenmeyen MP3 içeriği")
    if ext == "wav":
        try:
            if data[:4] != b"RIFF" or data[8:12] != b"WAVE":
                raise ValueError("Missing WAV container")
            end = struct.unpack_from("<I", data, 4)[0] + 8
            if end > len(data):
                raise ValueError("Truncated WAV container")
            offset = 12
            has_frames = False
            while offset + 8 <= end:
                size = struct.unpack_from("<I", data, offset + 4)[0]
                if offset + 8 + size > end:
                    raise ValueError("Truncated WAV chunk")
                if data[offset:offset + 4] == b"data" and size > 0:
                    has_frames = True
                offset += 8 + size + (size % 2)
            if not has_frames:
                raise ValueError("Missing WAV audio frames")
        except Exception:
            raise HTTPException(status_code=400, detail="Geçersiz WAV ses içeriği")
    parsers = {"mp3": (MP3,), "wav": (WAVE,), "m4a": (MP4,),
               "aac": (AAC,), "ogg": (OggVorbis, OggOpus)}
    for parser in parsers[ext]:
        try:
            audio = parser(BytesIO(data))
            if audio.info.length > 0 and audio.info.channels > 0 and audio.info.sample_rate > 0:
                return audio.info
        except Exception:
            continue
    raise HTTPException(status_code=400, detail="Geçersiz veya desteklenmeyen ses içeriği")

async def inspect_audio_upload(file: UploadFile, max_bytes=MAX_AUDIO_BYTES):
    name = file.filename or ""
    if not name or any(c in name for c in ("/", "\\", ":")) or any(ord(c) < 32 or ord(c) == 127 for c in name) or unquote(name) != name or name in (".", ".."):
        raise HTTPException(status_code=400, detail="Geçersiz dosya adı")

    ext = name.rsplit(".", 1)[-1].lower() if "." in name else ""
    if ext not in ALLOWED_AUDIO_EXT:
        raise HTTPException(status_code=400, detail="Desteklenmeyen dosya türü. MP3, WAV, M4A, OGG, AAC desteklenir.")

    data = await file.read(max_bytes + 1)
    if not data:
        raise HTTPException(status_code=400, detail="Dosya boş")
    if len(data) > max_bytes:
        raise HTTPException(status_code=400, detail="Dosya boyutu sınırı aşıyor")

    info = await run_in_threadpool(validate_audio_content, data, ext)
    detected = await run_in_threadpool(audio_metadata, data, name, ext, info)
    return name, ext, data, detected

async def save_audio_upload(file: UploadFile, customer_id: str, owner_type: str, owner_id: str) -> dict:
    is_track = owner_type == "track"
    if not is_track:
        name, ext, data, detected = await inspect_audio_upload(file)
    if is_track:
        name = file.filename or ""
        if (
            not name
            or any(c in name for c in ("/", "\\", ":"))
            or any(ord(c) < 32 or ord(c) == 127 for c in name)
            or unquote(name) != name
            or name in (".", "..")
        ):
            raise HTTPException(status_code=400, detail="Geçersiz dosya adı")

        ext = name.rsplit(".", 1)[-1].lower() if "." in name else ""
        if ext not in ALLOWED_AUDIO_EXT:
            raise HTTPException(status_code=400, detail="Desteklenmeyen dosya türü")

        # Dosyanın tamamını RAM'e almadan boyutunu kontrol et.
        await file.seek(0)
        size = 0
        while True:
            chunk = await file.read(1024 * 1024)
            if not chunk:
                break
            size += len(chunk)
            if size > MAX_TRACK_BYTES:
                raise HTTPException(status_code=400, detail="Müzik dosyası 500 MiB sınırını aşıyor")

        if size == 0:
            raise HTTPException(status_code=400, detail="Dosya boş")

        await file.seek(0)

        # Small files retain the original path; large parsers use bounded reads.
        if size <= MAX_AUDIO_BYTES:
            await file.seek(0)
            name, ext, data, detected = await inspect_audio_upload(file)
        else:
            try:
                detected = await run_in_threadpool(inspect_large_audio_file, file.file, name, ext, size)
            except Exception:
                raise HTTPException(400, "Geçersiz veya doğrulama sınırını aşan ses dosyası") from None
    local = os.environ.get("XRAS_STORAGE_BACKEND") == "local" or (is_track and os.environ.get("XRAS_LOCAL_MUSIC_DIR"))
    namespace = "__local_music_v1__/" if local else ""
    path = f"{APP_NAME}/audio/{namespace}{customer_id}/{uuid.uuid4().hex}.{ext}"
    validate_storage_path(path)

    await storage_lifecycle.register_candidate(globals(), path, customer_id)

    if is_track and size > MAX_AUDIO_BYTES:
        result = await run_in_threadpool(
            put_object_stream, path, file.file, AUDIO_MIME[ext], size
        )
    else:
        result = await run_in_threadpool(
            put_object, path, data, AUDIO_MIME[ext]
        )

    validate_storage_path(result["path"])
    if result["path"] != path:
        raise HTTPException(status_code=502, detail="Storage dosya yolu eşleşmedi")
    if is_track and size > MAX_AUDIO_BYTES and (type(result.get("size")) is not int or result["size"] != size):
        raise HTTPException(status_code=502, detail="Storage dosya boyutu eşleşmedi")

    fdoc = {
        "id": secrets.token_hex(8),
        "storage_path": result["path"],
        "customer_id": customer_id,
        "owner_type": owner_type,
        "owner_id": owner_id,
        "original_filename": name,
        "content_type": AUDIO_MIME[ext],
        "size": result["size"],
        "is_deleted": False,
        "created_at": now_iso(),
    }

    try:
        await insert_customer_document("files", fdoc)
    except Exception:
        if owner_type == "announcement":
            try:
                await db.files.update_one(
                    {"id": fdoc["id"]},
                    {"$set": {"is_deleted": True}}
                )
            except Exception:
                logging.getLogger(__name__).error(
                    "Failed to clean up announcement upload file record"
                )
        raise

    return {
        "storage_path": result["path"],
        "original_filename": name,
        "content_type": AUDIO_MIME[ext],
        "size": result["size"],
        "has_file": True,
        **({"detected_metadata": detected} if is_track else {}),
    }


# ---------- device status ----------
OFFLINE_AFTER = int(os.environ.get("DEVICE_OFFLINE_SECONDS", "120"))

def effective_status(d: dict) -> str:
    if d.get("activated") is False:
        return "offline"
    if d.get("status") == "online":
        last = d.get("last_seen")
        if not last:
            return "offline"
        try:
            dt = datetime.fromisoformat(last)
            if dt.tzinfo is None or (datetime.now(timezone.utc) - dt).total_seconds() > OFFLINE_AFTER:
                return "offline"
        except Exception:
            return "offline"
    return d.get("status", "offline")

async def refresh_device_statuses(query: dict):
    cutoff = (datetime.now(timezone.utc) - timedelta(seconds=OFFLINE_AFTER)).isoformat()
    await db.devices.update_many(
        {**query, "status": "online", "$or": [{"last_seen": {"$lt": cutoff}}, {"last_seen": None}]},
        {"$set": {"status": "offline"}},
    )


def scoped_device_status(device, customer, branch=None):
    if not customer or not customer.get("active", True):
        return "offline"
    if device.get("branch_id") and (not branch or not branch.get("active", True)):
        return "offline"
    return effective_status(device)


async def device_scope_maps(devices):
    if not devices:
        return {}, {}
    customer_ids = list({d["customer_id"] for d in devices})
    branch_ids = list({d["branch_id"] for d in devices if d.get("branch_id")})
    async def read_branches():
        if not branch_ids:
            return []
        return await db.branches.find({"customer_id": {"$in": customer_ids}, "id": {"$in": branch_ids}},
            {"_id": 0, "id": 1, "customer_id": 1, "active": 1}).to_list(None)
    customers, branches = await asyncio.gather(
        db.customers.find({"id": {"$in": customer_ids}}, {"_id": 0, "id": 1, "active": 1}).to_list(None),
        read_branches(),
    )
    return {c["id"]: c for c in customers}, {(b["customer_id"], b["id"]): b for b in branches}

def create_access_token(user_id: str, email: str, token_version: int = 0) -> str:
    payload = {"sub": user_id, "email": email, "type": "access",
               "token_version": token_version,
               "exp": datetime.now(timezone.utc) + timedelta(hours=24)}
    return jwt.encode(payload, get_jwt_secret(), algorithm=JWT_ALGORITHM)

def public_user(u: dict) -> dict:
    return {
        "id": u["id"], "email": u["email"], "name": u["name"],
        "role": u["role"], "customer_id": u.get("customer_id"),
        "active": u.get("active", True),
    }

async def get_current_user(request: Request) -> dict:
    auth = request.headers.get("Authorization", "")
    token = auth[7:] if auth.startswith("Bearer ") else None
    if not token:
        raise HTTPException(status_code=401, detail="Kimlik doğrulama gerekli")
    try:
        payload = jwt.decode(token, get_jwt_secret(), algorithms=[JWT_ALGORITHM])
        if payload.get("type") != "access" or not payload.get("sub"):
            raise HTTPException(status_code=401, detail="Geçersiz token türü")
    except jwt.ExpiredSignatureError:
        raise HTTPException(status_code=401, detail="Oturum süresi doldu")
    except jwt.InvalidTokenError:
        raise HTTPException(status_code=401, detail="Geçersiz token")
    user = await db.users.find_one({"id": payload["sub"]}, {"_id": 0, "password_hash": 0})
    if not user or not user.get("active", True):
        raise HTTPException(status_code=401, detail="Kullanıcı bulunamadı veya pasif")
    check_token_version(payload, user)
    if user.get("role") not in ("xras", "manager"):
        raise HTTPException(status_code=403, detail="Bu işlem için yetkiniz yok")
    return user

def require_xras(user: dict = Depends(get_current_user)) -> dict:
    if user.get("role") != "xras":
        raise HTTPException(status_code=403, detail="Bu işlem için yetkiniz yok")
    return user

def tenant_query(user: dict, extra: dict = None) -> dict:
    q = dict(extra or {})
    role = user.get("role")

    if role == "xras":
        return q

    if role == "manager":
        customer_id = user.get("customer_id")
        if not customer_id:
            raise HTTPException(status_code=403, detail="Müşteri yetkisi bulunamadı")
        q["customer_id"] = customer_id
        return q

    raise HTTPException(status_code=403, detail="Bu işlem için yetkiniz yok")


def resolve_customer_id(user: dict, body_customer_id: Optional[str]) -> str:
    role = user.get("role")

    if role == "manager":
        customer_id = user.get("customer_id")
        if not customer_id:
            raise HTTPException(status_code=403, detail="Müşteri yetkisi bulunamadı")
        return customer_id

    if role == "xras":
        if not body_customer_id:
            raise HTTPException(status_code=400, detail="customer_id zorunludur")
        return body_customer_id

    raise HTTPException(status_code=403, detail="Bu işlem için yetkiniz yok")


async def get_tenant_doc(collection: str, doc_id: str, user: dict) -> dict:
    role = user.get("role")

    if role not in ("xras", "manager"):
        raise HTTPException(status_code=403, detail="Bu işlem için yetkiniz yok")

    doc = await scoped_db()[collection].find_one({"id": doc_id}, {"_id": 0})

    if not doc:
        raise HTTPException(status_code=404, detail="Kayıt bulunamadı")

    if role == "manager":
        customer_id = user.get("customer_id")
        if not customer_id:
            raise HTTPException(status_code=403, detail="Müşteri yetkisi bulunamadı")

        if doc.get("customer_id") != customer_id:
            raise HTTPException(status_code=404, detail="Kayıt bulunamadı")

    return doc

async def verify_customer_refs(collection: str, customer_id: str, ids: List[str], label: str):
    if not ids:
        return
    count = await scoped_db()[collection].count_documents({"id": {"$in": ids}, "customer_id": customer_id})
    if count != len(set(ids)):
        raise HTTPException(status_code=400, detail=f"Geçersiz {label} referansı")

async def require_customer(customer_id: str):
    if not await scoped_db().customers.find_one({"id": customer_id}, {"_id": 0, "id": 1}):
        raise HTTPException(status_code=404, detail="Müşteri bulunamadı")

async def customer_transactions_supported() -> bool:
    hello = await scoped_db().client.admin.command("hello")
    sharded = hello.get("msg") == "isdbgrid"
    wire_version = hello.get("maxWireVersion", 0)
    return (hello.get("logicalSessionTimeoutMinutes") is not None
            and bool(hello.get("setName") or sharded)
            and type(wire_version) is int and wire_version >= (8 if sharded else 7))

async def lock_customer_for_write(customer_id: str, session):
    # All child inserts and customer deletion write the same parent inside their
    # transaction. A snapshot read alone would allow create/delete write skew.
    result = await scoped_db().customers.update_one(
        {"id": customer_id}, {"$inc": {"_integrity_revision": 1}}, session=session
    )
    if result.matched_count == 0:
        raise HTTPException(status_code=404, detail="Müşteri bulunamadı")

async def insert_customer_document(collection: str, doc: dict):
    async def validate_links():
        await storage_lifecycle.assert_attachable(globals(), doc.get("storage_path"))
        if collection == "tracks": await albums.require_album(globals(), doc.get("album_id"), doc["customer_id"])
    if current_session.get() is not None:
        await validate_links()
        return await scoped_db()[collection].insert_one(dict(doc))
    if not await customer_transactions_supported():
        # Standalone deployments retain creates, but customer deletion is disabled.
        await require_customer(doc["customer_id"])
        await validate_links()
        return await getattr(db, collection).insert_one(dict(doc))

    async def insert(session):
        await lock_customer_for_write(doc["customer_id"], session)
        await validate_links()
        # PyMongo may add _id to its input; each transaction retry gets a fresh copy.
        return await scoped_db()[collection].insert_one(dict(doc), session=session)

    return await run_customer_transaction(insert)


async def customer_write(customer_id, callback):
    if not await customer_transactions_supported():
        # Relationship deletes are refused on standalone, preserving safe uploads.
        await require_customer(customer_id)
        return await callback()
    async def write(session):
        await lock_customer_for_write(customer_id, session)
        return await callback()
    return await run_customer_transaction(write)

async def run_customer_transaction(callback):
    async def scoped_callback(session):
        token = current_session.set(session)
        try:
            return await callback(session)
        finally:
            current_session.reset(token)
    try:
        async with await scoped_db().client.start_session() as session:
            return await session.with_transaction(
                scoped_callback, read_concern=ReadConcern("snapshot"), write_concern=WriteConcern("majority"),
                read_preference=ReadPreference.PRIMARY,
            )
    except OperationFailure as exc:
        if exc.code in (20, 303, 40573):
            raise HTTPException(status_code=503, detail="Güvenli işlem için MongoDB transaction desteği gerekli") from exc
        raise

async def remove_target_reference(customer_id: str, field: str, target_id: str):
    # Removing the final explicit target must not turn targeted content into a broadcast.
    branches = {"$filter": {"input": {"$ifNull": ["$target_branch_ids", []]}, "as": "id",
                            "cond": {"$ne": ["$$id", target_id]}}} if field == "target_branch_ids" else {"$ifNull": ["$target_branch_ids", []]}
    devices = {"$filter": {"input": {"$ifNull": ["$target_device_ids", []]}, "as": "id",
                           "cond": {"$ne": ["$$id", target_id]}}} if field == "target_device_ids" else {"$ifNull": ["$target_device_ids", []]}
    for collection in ("announcements", "schedules"):
        await scoped_db()[collection].update_many({"customer_id": customer_id, field: target_id}, [{"$set": {
            field: branches if field == "target_branch_ids" else devices,
            "active": {"$cond": [{"$and": [{"$eq": [{"$size": branches}, 0]}, {"$eq": [{"$size": devices}, 0]}]},
                                  False, {"$ifNull": ["$active", True]}]},
        }}])

async def verify_branch_refs(user: dict, customer_id: str, branch_ids: List[str]):
    await verify_customer_refs("branches", customer_id, branch_ids, "şube")

async def verify_target_refs(user: dict, customer_id: str, branch_ids: List[str], device_ids: List[str]):
    await verify_branch_refs(user, customer_id, branch_ids)
    await verify_customer_refs("devices", customer_id, device_ids, "cihaz")

async def verify_schedule_ref(customer_id: str, schedule_type: str, ref_id: str):
    if schedule_type not in ("playlist", "announcement"):
        raise HTTPException(status_code=400, detail="type playlist veya announcement olmalı")
    collection = "playlists" if schedule_type == "playlist" else "announcements"
    await verify_customer_refs(collection, customer_id, [ref_id], "zamanlama")

def device_target_query(device: dict) -> dict:
    # Branch and device selections are a union. Broadcast only when BOTH are empty.
    # Missing/null lists in older documents also mean no selection.
    targets = [{"target_device_ids": device["id"]}]
    if device.get("branch_id"):
        targets.append({"target_branch_ids": device["branch_id"]})
    targets.append({"$and": [
        {"$or": [{"target_device_ids": {"$size": 0}}, {"target_device_ids": None}]},
        {"$or": [{"target_branch_ids": {"$size": 0}}, {"target_branch_ids": None}]},
    ]})
    return {"$or": targets}

# ---------- pydantic models ----------

def validate_new_password(value: str) -> str:
    # Keep login compatible with existing hashes; enforce this only on writes.
    if not value.strip() or len(value) < 8:
        raise ValueError("Parola en az 8 karakter olmalı ve yalnız boşluk içermemeli")
    if len(value.encode("utf-8")) > 72:
        raise ValueError("Parola UTF-8 olarak en fazla 72 byte olmalı")
    return value


def check_token_version(payload: dict, user: dict):
    # Missing fields represent the original session generation, without migration.
    version = payload.get("token_version", 0)
    current = user.get("token_version", 0)
    if type(version) is not int or type(current) is not int or version < 0 or version != current:
        raise HTTPException(status_code=401, detail="Oturum geçersiz; yeniden giriş yapın")


def validate_schedule_timing(values: dict):
    for key in ("start_time", "end_time"):
        value = values.get(key)
        if value is None and key == "end_time":
            continue
        if not isinstance(value, str) or not re.fullmatch(r"(?:[01]\d|2[0-3]):[0-5]\d", value):
            raise ValueError("Saat HH:MM biçiminde 00:00–23:59 arasında olmalı")
    if values.get("end_time") and values["end_time"] <= values["start_time"]:
        raise ValueError("Bitiş aynı gün içinde başlangıçtan sonra olmalı")


class LoginIn(BaseModel):
    email: str
    password: str

class CustomerIn(BaseModel):
    name: str
    contact_name: Optional[str] = ""
    contact_email: Optional[str] = ""
    contact_phone: Optional[str] = ""
    active: bool = True

class ManagerIn(BaseModel):
    name: str
    email: str
    password: str
    customer_id: str

    _password_policy = field_validator("password")(validate_new_password)

class UserUpdateIn(BaseModel):
    name: Optional[str] = None
    active: Optional[bool] = None
    password: Optional[str] = None

    @field_validator("password")
    @classmethod
    def password_policy(cls, value):
        return validate_new_password(value) if value is not None else value

class BranchIn(BaseModel):
    name: str
    city: Optional[str] = ""
    address: Optional[str] = ""
    customer_id: Optional[str] = None
    active: bool = True

class DeviceIn(BaseModel):
    name: str
    branch_id: Optional[str] = None
    customer_id: Optional[str] = None
    volume: int = Field(default=50, ge=0, le=100)
    activated: bool = False

class DeviceUpdateIn(BaseModel):
    name: Optional[str] = None
    branch_id: Optional[str] = None
    volume: Optional[int] = Field(default=None, ge=0, le=100)
    activated: Optional[bool] = None
    current_playlist_id: Optional[str] = None

class TrackIn(TrackMetadataUpdate):
    title: StrictStr = Field(min_length=1, max_length=120)
    artist: StrictStr = Field(default="", max_length=120)
    album: str = Field(default="", max_length=120)
    duration: Optional[str] = "0:00"
    file_url: Optional[str] = ""
    customer_id: Optional[str] = None


class PlaylistIn(BaseModel):
    name: str
    genre: Optional[str] = ""
    cover_hue: int = 210
    track_ids: List[str] = []
    album_ids: List[StrictStr] = Field(default_factory=list, max_length=500)
    active: bool = True
    customer_id: Optional[str] = None

class AnnouncementIn(BaseModel):
    name: str
    message_text: Optional[str] = ""
    duration: Optional[str] = "00:30"
    language: str = "TR"
    priority: int = Field(default=5, ge=1, le=10)
    target_branch_ids: List[str] = []
    target_device_ids: List[str] = []
    active: bool = True
    customer_id: Optional[str] = None

class ScheduleIn(BaseModel):
    title: str
    type: str  # playlist | announcement
    ref_id: str
    date: Optional[str] = None
    start_time: str
    end_time: Optional[str] = None
    days: List[str] = []
    target_branch_ids: List[str] = []
    target_device_ids: List[str] = []
    active: bool = True
    customer_id: Optional[str] = None
    timezone: str = "Europe/Istanbul"
    priority: int = Field(default=5, ge=1, le=10)

    @field_validator("timezone")
    @classmethod
    def valid_timezone(cls, value):
        try:
            ZoneInfo(value)
        except (ValueError, ZoneInfoNotFoundError):
            raise ValueError("Geçerli IANA saat dilimi seçin") from None
        return value

    @field_validator("start_time", "end_time")
    @classmethod
    def valid_time(cls, value):
        if value is not None and not re.fullmatch(r"(?:[01]\d|2[0-3]):[0-5]\d", value):
            raise ValueError("Saat HH:MM biçiminde 00:00–23:59 arasında olmalı")
        return value

    @field_validator("date")
    @classmethod
    def valid_date(cls, value):
        if value is not None:
            if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
                raise ValueError("Tarih YYYY-MM-DD biçiminde olmalı")
            datetime.strptime(value, "%Y-%m-%d")
        return value

    @field_validator("days")
    @classmethod
    def valid_days(cls, value):
        if any(day not in ("Pzt", "Sal", "Çar", "Per", "Cum", "Cmt", "Paz") for day in value):
            raise ValueError("Tanınmayan zamanlama günü")
        return list(dict.fromkeys(value))

# PATCH permits omission of create-required fields, but still rejects explicit null.
class CustomerUpdateIn(CustomerIn):
    name: str = Field(default=None)

class BranchUpdateIn(BranchIn):
    name: str = Field(default=None)

class PlaylistUpdateIn(PlaylistIn):
    name: str = Field(default=None)

class AnnouncementUpdateIn(AnnouncementIn):
    name: str = Field(default=None)

class ScheduleUpdateIn(ScheduleIn):
    title: str = Field(default=None)
    type: str = Field(default=None)
    ref_id: str = Field(default=None)
    start_time: str = Field(default=None)

# ---------- auth ----------

class HeartbeatIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    music_control_version: Optional[Literal[1]] = None
    ip: StrictStr = Field(default="", max_length=64)
    version: StrictStr = Field(default="", max_length=64)
    playback_state: Optional[Literal["idle", "playing", "paused", "retrying", "stopped", "error"]] = None
    current_track_artist: Optional[StrictStr] = Field(default=None, max_length=120)
    next_track_title: Optional[StrictStr] = Field(default=None, max_length=120)
    next_track_id: Optional[StrictStr] = Field(default=None, max_length=64, pattern=r"^[A-Za-z0-9_-]+$")
    active_playlist_name: Optional[StrictStr] = Field(default=None, max_length=120)
    current_track_id: Optional[StrictStr] = Field(default=None, max_length=64, pattern=r"^[A-Za-z0-9_-]+$")
    reported_volume: Optional[StrictInt] = Field(default=None, ge=0, le=100)
    last_playback_error: Optional[Literal["download", "playback", "authorization", "unexpected", "no_tracks", "tts", "quota", "ack"]] = None
    current_track_title: Optional[StrictStr] = Field(default=None, max_length=120)
    audio_source: Optional[Literal["music", "announcement", "emergency"]] = None
    music_volume: Optional[StrictInt] = Field(default=None, ge=0, le=100)
    applied_volume_revision: Optional[StrictInt] = Field(default=None, ge=0)



async def validate_manager_device_assignment(customer_id, branch_id, activated, user):
    if user.get("role") != "manager":
        return
    customer = await scoped_db().customers.find_one({"id": customer_id})
    if not customer or not customer.get("active", True):
        raise HTTPException(403, "Pasif müşteri için cihaz yayın yetkisi verilemez")
    if activated and not branch_id:
        raise HTTPException(403, "Manager aktif cihazı aktif bir şubeye atamalı; şubesiz yayın yetkisini yalnız XRAS verebilir")
    if branch_id:
        branch = await scoped_db().branches.find_one({"id": branch_id, "customer_id": customer_id})
        if not branch:
            raise HTTPException(400, "Geçersiz şube")
        if not branch.get("active", True):
            raise HTTPException(403, "Pasif şubeye cihaz atanamaz veya etkinleştirilemez")

@api_router.post("/auth/login")
async def login(payload: LoginIn, request: Request):
    email = payload.email.strip().lower()
    identifier = email
    current_time = datetime.now(timezone.utc)
    attempt = await db.login_attempts.find_one({"identifier": identifier})
    if attempt:
        locked_until = attempt.get("locked_until")
        if isinstance(locked_until, str):
            locked_until = datetime.fromisoformat(locked_until)
        if locked_until and locked_until.tzinfo is None:
            locked_until = locked_until.replace(tzinfo=timezone.utc)
        if attempt.get("count", 0) >= 5 and locked_until and locked_until > current_time:
            raise HTTPException(status_code=429, detail="Çok fazla başarısız deneme. 15 dakika bekleyin.")
        if locked_until and locked_until <= current_time:
            await db.login_attempts.delete_one({"_id": attempt["_id"], "count": attempt.get("count"),
                                                "locked_until": attempt.get("locked_until")})
            attempt = None
        elif isinstance(attempt.get("locked_until"), str):
            await db.login_attempts.update_one(
                {"_id": attempt["_id"], "locked_until": attempt["locked_until"]},
                {"$set": {"locked_until": locked_until}},
            )
            attempt["locked_until"] = locked_until
    user = await db.users.find_one({"email": email}, {"_id": 0})
    if not user or not await run_in_threadpool(verify_password, payload.password, user["password_hash"]):
        update = [{"$set": {
            "identifier": {"$literal": identifier},
            "count": {"$cond": [{"$gt": [{"$ifNull": ["$locked_until", current_time]}, current_time]},
                                  {"$add": [{"$ifNull": ["$count", 0]}, 1]}, 1]},
            "locked_until": {"$cond": [{"$gt": [{"$ifNull": ["$locked_until", current_time]}, current_time]},
                                         "$locked_until", current_time + timedelta(minutes=15)]},
        }}]
        try:
            await db.login_attempts.update_one({"identifier": identifier}, update, upsert=True)
        except DuplicateKeyError:
            await db.login_attempts.update_one({"identifier": identifier}, update)
        raise HTTPException(status_code=401, detail="E-posta veya şifre hatalı")
    if not user.get("active", True):
        raise HTTPException(status_code=403, detail="Hesabınız pasif durumda")
    if attempt:
        await db.login_attempts.delete_one({"_id": attempt["_id"], "count": attempt.get("count"),
                                            "locked_until": attempt.get("locked_until")})
    latest = await db.login_attempts.find_one({"identifier": identifier})
    if latest and latest.get("count", 0) >= 5:
        until = latest.get("locked_until")
        if isinstance(until, str):
            until = datetime.fromisoformat(until)
        if until and until.replace(tzinfo=timezone.utc) > datetime.now(timezone.utc):
            raise HTTPException(status_code=429, detail="Çok fazla başarısız deneme. 15 dakika bekleyin.")
    token = create_access_token(user["id"], user["email"], user.get("token_version", 0))
    return {"access_token": token, "token_type": "bearer", "user": public_user(user)}

@api_router.get("/auth/me")
async def me(user: dict = Depends(get_current_user)):
    return public_user(user)

# ---------- dashboard ----------

@api_router.get("/dashboard/summary")
async def dashboard_summary(customer_id: Optional[str] = None, user: dict = Depends(get_current_user)):
    q = tenant_query(user, {"customer_id": customer_id} if (user["role"] == "xras" and customer_id) else {})
    await refresh_device_statuses(q)
    cust_q = {} if user["role"] == "xras" else {"id": user["customer_id"]}
    if user["role"] == "xras" and customer_id:
        cust_q = {"id": customer_id}
    total_customers = await db.customers.count_documents(cust_q)
    total_branches = await db.branches.count_documents(tenant_query(user, {"customer_id": customer_id} if (user["role"] == "xras" and customer_id) else {}))
    devices = await db.devices.find(q, {"_id": 0, "id": 1, "customer_id": 1, "branch_id": 1,
                                       "activated": 1, "status": 1, "last_seen": 1}).to_list(None)
    customers, branches = await device_scope_maps(devices)
    online = sum(scoped_device_status(d, customers.get(d["customer_id"]),
        branches.get((d["customer_id"], d.get("branch_id")))) == "online" for d in devices)
    offline = len(devices) - online
    active_pl = await db.playlists.count_documents({**q, "active": True})
    sched_ann = await db.announcements.count_documents({**q, "active": True})
    return {
        "total_customers": total_customers,
        "total_branches": total_branches,
        "online_devices": online,
        "offline_devices": offline,
        "active_playlists": active_pl,
        "scheduled_announcements": sched_ann,
    }

# Opt-in pagination keeps legacy JSON arrays; no hidden default truncation.
PageLimit = Annotated[Optional[int], Query(ge=1, le=500)]
PageOffset = Annotated[int, Query(ge=0)]


async def list_page(collection, query, projection, limit=None, offset=0, response=None):
    cursor = collection.find(query, projection).sort("id", 1).skip(offset)
    if limit is not None:
        cursor = cursor.limit(limit)
    if response is not None:
        # These read-only operations do not share a transaction/session.
        items, total = await asyncio.gather(cursor.to_list(None), collection.count_documents(query))
        more = offset + len(items) < total
        response.headers["X-Total-Count"] = str(total)
        response.headers["X-Has-More"] = str(more).lower()
        response.headers["X-Next-Offset"] = str(offset + len(items)) if more else ""
    else:
        items = await cursor.to_list(None)
    return items


# ---------- customers (xras only) ----------

@api_router.get("/customers")
async def list_customers(user: dict = Depends(require_xras), limit: PageLimit = None, offset: PageOffset = 0, response: Response = None):
    customers = await list_page(db.customers, {}, {"_id": 0, "_integrity_revision": 0}, limit, offset, response)
    ids = [c["id"] for c in customers]
    if not ids:
        return customers
    async def read_counts(name):
        return await db[name].aggregate([
            {"$match": {"customer_id": {"$in": ids}}},
            {"$group": {"_id": "$customer_id", "count": {"$sum": 1}}},
        ]).to_list(None)
    branch_counts, device_counts, managers = await asyncio.gather(
        read_counts("branches"), read_counts("devices"),
        db.users.find({"customer_id": {"$in": ids}, "role": "manager", "active": True},
            {"_id": 0, "customer_id": 1, "name": 1, "email": 1}).to_list(None),
    )
    counts = {"branches": {r["_id"]: r["count"] for r in branch_counts},
              "devices": {r["_id"]: r["count"] for r in device_counts}}
    manager_map = {}
    for manager in managers:
        manager_map.setdefault(manager["customer_id"], manager)
    for c in customers:
        c["branch_count"] = counts["branches"].get(c["id"], 0)
        c["device_count"] = counts["devices"].get(c["id"], 0)
        manager = manager_map.get(c["id"], {})
        c["manager_name"] = manager.get("name", "")
        c["manager_email"] = manager.get("email", "")
    return customers

@api_router.post("/customers", status_code=201)
@audited(globals(), "customers")
async def create_customer(body: CustomerIn, user: dict = Depends(require_xras)):
    doc = {"id": secrets.token_hex(8), **body.model_dump(), "created_at": now_iso()}
    await db.customers.insert_one(doc)
    branch_doc = {
    "id": secrets.token_hex(8),
    "customer_id": doc["id"],
    "name": "Merkez Şube",
    "city": "",
    "address": "",
    "active": True,
    "created_at": now_iso(),
    }
    await insert_customer_document("branches", branch_doc)
    doc.pop("_id", None)
    return doc

@api_router.patch("/customers/{cid}")
@audited(globals(), "customers", "cid")
async def update_customer(cid: str, body: CustomerUpdateIn, user: dict = Depends(require_xras)):
    res = await db.customers.update_one({"id": cid}, {"$set": body.model_dump(exclude_unset=True)})
    if res.matched_count == 0:
        raise HTTPException(status_code=404, detail="Müşteri bulunamadı")
    return await db.customers.find_one({"id": cid}, {"_id": 0, "_integrity_revision": 0})

@api_router.delete("/customers/{cid}")
async def delete_customer(cid: str, user: dict = Depends(require_xras)):
    await require_customer(cid)
    if not await customer_transactions_supported():
        raise HTTPException(status_code=503, detail="Güvenli müşteri silme için MongoDB transaction desteği gerekli")

    async def remove(session):
        await lock_customer_for_write(cid, session)
        if await scoped_db().devices.find_one({"customer_id": cid}, {"_id": 0, "id": 1}, session=session):
            raise HTTPException(status_code=409, detail="Müşteriye atanmış cihaz var. Önce cihazı kaldırın.")
        await scoped_db().files.update_many({"customer_id": cid}, {"$set": {"is_deleted": True}}, session=session)
        await scoped_db().branches.delete_many({"customer_id": cid}, session=session)
        for collection in ("playlists", "albums", "automation_calendars", "tracks", "announcements", "schedules", "broadcast_deliveries", "emergency_requests", "emergency_months", "publication_targets"):
            await scoped_db()[collection].delete_many({"customer_id": cid}, session=session)
        managers = await scoped_db().users.find(
            {"customer_id": cid, "role": "manager"}, {"_id": 0, "email": 1}, session=session
        ).to_list(None)
        await scoped_db().login_attempts.delete_many({"identifier": {"$in": [u["email"] for u in managers]}}, session=session)
        await scoped_db().users.delete_many({"customer_id": cid, "role": "manager"}, session=session)
        await scoped_db().customers.delete_one({"id": cid}, session=session)
        await operations.record_success(globals(), user, "delete_customer", "customers", cid, cid)
        return {"ok": True}

    return await run_customer_transaction(remove)

# ---------- users / managers (xras only) ----------

@api_router.get("/customers/{cid}/managers")
async def list_customer_managers(cid: str, user: dict = Depends(require_xras), limit: PageLimit = None, offset: PageOffset = 0, response: Response = None):
    if not await db.customers.find_one({"id": cid}, {"_id": 0, "id": 1}):
        raise HTTPException(status_code=404, detail="Müşteri bulunamadı")
    return await list_page(db.users, {"customer_id": cid, "role": "manager"},
                           {"_id": 0, "id": 1, "name": 1, "email": 1, "active": 1},
                           limit, offset, response)

@api_router.get("/users")
async def list_users(user: dict = Depends(require_xras), limit: PageLimit = None, offset: PageOffset = 0, response: Response = None):
    return await list_page(db.users, {}, {"_id": 0, "password_hash": 0}, limit, offset, response)

@api_router.post("/users/managers", status_code=201)
@audited(globals(), "users")
async def create_manager(body: ManagerIn, user: dict = Depends(require_xras)):
    email = body.email.strip().lower()
    if await db.users.find_one({"email": email}):
        raise HTTPException(status_code=409, detail="Bu e-posta zaten kayıtlı")
    customer = await db.customers.find_one({"id": body.customer_id}, {"_id": 0})
    if not customer:
        raise HTTPException(status_code=404, detail="Müşteri bulunamadı")
    doc = {
        "id": secrets.token_hex(8), "email": email, "name": body.name,
        "password_hash": await run_in_threadpool(hash_password, body.password), "role": "manager",
        "customer_id": body.customer_id, "active": True, "created_at": now_iso(),
    }
    await insert_customer_document("users", doc)
    doc.pop("_id", None); doc.pop("password_hash", None)
    return doc

@api_router.patch("/users/{uid}")
@audited(globals(), "users", "uid")
async def update_user(uid: str, body: UserUpdateIn, user: dict = Depends(require_xras)):
    upd = {k: v for k, v in body.model_dump(exclude_unset=True).items() if v is not None}
    password_changed = "password" in upd
    if "password" in upd:
        upd["password_hash"] = await run_in_threadpool(hash_password, upd.pop("password"))
    if not upd:
        raise HTTPException(status_code=400, detail="Güncellenecek alan yok")
    if password_changed:
        from password_audit import change_user_password
        return await change_user_password(db, uid, upd, user, now_iso)
    change = {"$set": upd}
    res = await db.users.update_one({"id": uid}, change)
    if res.matched_count == 0:
        raise HTTPException(status_code=404, detail="Kullanıcı bulunamadı")
    return await db.users.find_one({"id": uid}, {"_id": 0, "password_hash": 0})

# ---------- branches ----------

@api_router.get("/branches")
async def list_branches(customer_id: Optional[str] = None, user: dict = Depends(get_current_user), limit: PageLimit = None, offset: PageOffset = 0, response: Response = None):
    q = tenant_query(user, {"customer_id": customer_id} if (user["role"] == "xras" and customer_id) else {})
    branches = await list_page(db.branches, q, {"_id": 0}, limit, offset, response)
    if not branches:
        return branches
    customer_ids = list({b["customer_id"] for b in branches})
    devices, customers = await asyncio.gather(db.devices.find(
        {"customer_id": {"$in": customer_ids}, "branch_id": {"$in": [b["id"] for b in branches]}},
        {"_id": 0, "id": 1, "status": 1, "name": 1, "customer_id": 1, "branch_id": 1, "last_seen": 1, "activated": 1}
    ).to_list(None), db.customers.find(
        {"id": {"$in": customer_ids}}, {"_id": 0, "id": 1, "name": 1, "active": 1}
    ).to_list(None))
    device_map = {(d["customer_id"], d["branch_id"]): d for d in devices}
    customer_map = {c["id"]: c for c in customers}
    for b in branches:
        device = device_map.get((b["customer_id"], b["id"]))
        b["device"] = {k: device[k] for k in ("id", "status", "name") if k in device} if device else None
        cust = customer_map.get(b["customer_id"])
        b["customer_name"] = cust.get("name", "") if cust else ""
        b["effective_active"] = bool(cust and cust.get("active", True)) and b.get("active", True)
        if device:
            b["device"]["status"] = scoped_device_status(device, cust, b)
    return branches

@api_router.post("/branches", status_code=201)
@relationship_write(globals(), "branches")
@audited(globals(), "branches")
async def create_branch(body: BranchIn, user: dict = Depends(get_current_user)):
    cid = resolve_customer_id(user, body.customer_id)
    await require_customer(cid)

    active = body.active if user["role"] == "xras" else True

    doc = {
        "id": secrets.token_hex(8),
        "customer_id": cid,
        "name": body.name,
        "city": body.city,
        "address": body.address,
        "active": active,
        "created_at": now_iso(),
    }

    await insert_customer_document("branches", doc)
    doc.pop("_id", None)
    return doc

@api_router.patch("/branches/{bid}")
@relationship_write(globals(), "branches", "bid")
@audited(globals(), "branches", "bid")
async def update_branch(bid: str, body: BranchUpdateIn, user: dict = Depends(get_current_user)):
    doc = await get_tenant_doc("branches", bid, user)
    upd = body.model_dump(exclude={"customer_id"}, exclude_unset=True)

    if user["role"] != "xras":
        upd.pop("active", None)

    await scoped_db().branches.update_one({"id": doc["id"]}, {"$set": upd})
    return await scoped_db().branches.find_one({"id": doc["id"]}, {"_id": 0})

@api_router.delete("/branches/{bid}")
@relationship_write(globals(), "branches", "bid")
@audited(globals(), "branches", "bid")
async def delete_branch(bid: str, user: dict = Depends(get_current_user)):
    doc = await get_tenant_doc("branches", bid, user)
    device = await scoped_db().devices.find_one({"branch_id": doc["id"]}, {"_id": 0})
    if device:
        raise HTTPException(status_code=409, detail="Şubeye atanmış cihaz var. Önce cihazı kaldırın.")
    await remove_target_reference(doc["customer_id"], "target_branch_ids", doc["id"])
    await scoped_db().branches.delete_one({"id": doc["id"]})
    return {"ok": True}

# ---------- devices ----------

@api_router.get("/devices")
async def list_devices(customer_id: Optional[str] = None, user: dict = Depends(get_current_user), limit: PageLimit = None, offset: PageOffset = 0, response: Response = None):
    q = tenant_query(user, {"customer_id": customer_id} if (user["role"] == "xras" and customer_id) else {})
    await refresh_device_statuses(q)
    devices = await list_page(db.devices, q, {"_id": 0, "api_key": 0}, limit, offset, response)
    if not devices:
        return devices
    customers = list({d["customer_id"] for d in devices})
    async def read_related(collection, field):
        ids = list({d[field] for d in devices if d.get(field)})
        if not ids:
            return []
        return await db[collection].find(
            {"customer_id": {"$in": customers}, "id": {"$in": ids}},
            {"_id": 0, "id": 1, "customer_id": 1, "name": 1, "active": 1}
        ).to_list(None)
    branch_rows, playlist_rows, customer_rows = await asyncio.gather(
        read_related("branches", "branch_id"), read_related("playlists", "current_playlist_id"),
        db.customers.find({"id": {"$in": customers}}, {"_id": 0, "id": 1, "active": 1}).to_list(None),
    )
    maps = {"branches": {(r["customer_id"], r["id"]): r for r in branch_rows},
            "playlists": {(r["customer_id"], r["id"]): r for r in playlist_rows}}
    customer_map = {c["id"]: c for c in customer_rows}
    for d in devices:
        branch = maps["branches"].get((d["customer_id"], d.get("branch_id")))
        d["status"] = scoped_device_status(d, customer_map.get(d["customer_id"]), branch)
        d["branch_name"] = branch.get("name", "—") if branch else "—"
        playlist = maps["playlists"].get((d["customer_id"], d.get("current_playlist_id")))
        d["current_playlist"] = playlist.get("name", "—") if playlist else "—"
    return devices

@api_router.post("/devices", status_code=201)
@relationship_write(globals(), "devices")
@audited(globals(), "devices")
async def create_device(body: DeviceIn, user: dict = Depends(get_current_user)):
    cid = resolve_customer_id(user, body.customer_id)
    await require_customer(cid)
    await validate_manager_device_assignment(cid, body.branch_id, body.activated, user)
    if body.branch_id:
        br = await scoped_db().branches.find_one({"id": body.branch_id, "customer_id": cid}, {"_id": 0})
        if not br:
            raise HTTPException(status_code=400, detail="Geçersiz şube")
        if user["role"] == "manager" and not br.get("active", True):
            raise HTTPException(status_code=403, detail="Pasif şubeye cihaz atanamaz")
        if await scoped_db().devices.find_one({"branch_id": body.branch_id}):
            raise HTTPException(status_code=409, detail="Bu şubeye zaten cihaz atanmış")
    api_key = "xpk_" + secrets.token_hex(20)
    doc = {
        "id": secrets.token_hex(8), "device_uid": "WIN-PLAYER-" + secrets.token_hex(3).upper(),
        "customer_id": cid, "branch_id": body.branch_id, "name": body.name,
        "status": "offline", "ip": "", "version": "", "last_seen": None,
        "current_playlist_id": None, "volume": body.volume, "activated": body.activated,
        "api_key": api_key, "created_at": now_iso(),
    }
    try:
        await insert_customer_document("devices", doc)
    except DuplicateKeyError:
        raise HTTPException(status_code=409, detail="Bu şubeye zaten cihaz atanmış")
    out = {k: v for k, v in doc.items() if k not in ("_id",)}
    return out  # api_key returned once

@api_router.patch("/devices/{did}")
@relationship_write(globals(), "devices", "did")
@audited(globals(), "devices", "did")
async def update_device(did: str, body: DeviceUpdateIn, user: dict = Depends(get_current_user)):
    doc = await get_tenant_doc("devices", did, user)
    upd = {k: v for k, v in body.model_dump(exclude_unset=True).items()
           if v is not None or k in ("branch_id", "current_playlist_id")}
    for field in ("branch_id", "current_playlist_id"):
        if field in upd and not upd[field]:
            upd[field] = None
    if ("branch_id" in upd and upd["branch_id"] != doc.get("branch_id")) or (
            upd.get("activated") is True and not doc.get("activated")):
        await validate_manager_device_assignment(doc["customer_id"], upd.get("branch_id", doc.get("branch_id")),
                                                 upd.get("activated", doc.get("activated", False)), user)
    if "branch_id" in upd and upd["branch_id"] != doc.get("branch_id") and user["role"] == "manager":
        if doc.get("branch_id"):
            source = await scoped_db().branches.find_one({"id": doc["branch_id"], "customer_id": doc["customer_id"]})
            if not source or not source.get("active", True):
                raise HTTPException(status_code=403, detail="Pasif şubedeki cihazı yalnız XRAS taşıyabilir")
    if "branch_id" in upd and upd["branch_id"]:
        br = await scoped_db().branches.find_one({"id": upd["branch_id"], "customer_id": doc["customer_id"]}, {"_id": 0})
        if not br:
            raise HTTPException(status_code=400, detail="Geçersiz şube")
        if user["role"] == "manager" and not br.get("active", True):
            raise HTTPException(status_code=403, detail="Pasif şubeye cihaz atanamaz")
        existing = await scoped_db().devices.find_one({"branch_id": upd["branch_id"], "id": {"$ne": did}})
        if existing:
            raise HTTPException(status_code=409, detail="Bu şubeye zaten cihaz atanmış")
    if upd.get("current_playlist_id"):
        await verify_customer_refs("playlists", doc["customer_id"], [upd["current_playlist_id"]], "çalma listesi")
    if "volume" in upd and not (0 <= upd["volume"] <= 100):
        raise HTTPException(status_code=400, detail="Ses 0-100 arasında olmalı")
    if "volume" in upd:
        upd["volume_revision"] = doc.get("volume_revision", 0) + 1
    try:
        await scoped_db().devices.update_one({"id": did}, {"$set": upd})
    except DuplicateKeyError:
        raise HTTPException(status_code=409, detail="Bu şubeye zaten cihaz atanmış")
    return await scoped_db().devices.find_one({"id": did}, {"_id": 0, "api_key": 0})

@api_router.post("/devices/{did}/rotate-key")
@audited(globals(), "devices", "did")
async def rotate_device_key(did: str, user: dict = Depends(get_current_user)):
    doc = await get_tenant_doc("devices", did, user)
    new_key = "xpk_" + secrets.token_hex(20)
    await db.devices.update_one({"id": doc["id"]}, {"$set": {"api_key": new_key}})
    return {"id": doc["id"], "api_key": new_key}

@api_router.delete("/devices/{did}")
@relationship_write(globals(), "devices", "did")
@audited(globals(), "devices", "did")
async def delete_device(did: str, user: dict = Depends(get_current_user)):
    doc = await get_tenant_doc("devices", did, user)
    if user.get("role") == "manager" and doc.get("branch_id"):
        source = await scoped_db().branches.find_one({"id": doc["branch_id"], "customer_id": doc["customer_id"]})
        if not source or not source.get("active", True):
            raise HTTPException(403, "Pasif şubedeki cihazı yalnız XRAS silebilir")
    await remove_target_reference(doc["customer_id"], "target_device_ids", doc["id"])
    await scoped_db().devices.delete_one({"id": doc["id"]})
    await scoped_db().broadcast_deliveries.delete_many({"device_id": doc["id"], "customer_id": doc["customer_id"]})
    await scoped_db().emergency_requests.delete_many({"device_id": doc["id"], "customer_id": doc["customer_id"]})
    await scoped_db().emergency_months.delete_many({"device_id": doc["id"], "customer_id": doc["customer_id"]})
    return {"ok": True}

# ---------- tracks ----------

@api_router.get("/tracks")
async def list_tracks(customer_id: Optional[str] = None, user: dict = Depends(get_current_user), limit: PageLimit = None, offset: PageOffset = 0, response: Response = None):
    q = tenant_query(user, {"customer_id": customer_id} if (user["role"] == "xras" and customer_id) else {})
    return await list_page(db.tracks, q, {"_id": 0}, limit, offset, response)

@api_router.post("/tracks", status_code=201)
@relationship_write(globals(), "tracks")
@audited(globals(), "tracks")
async def create_track(body: TrackIn, user: dict = Depends(get_current_user)):
    cid = resolve_customer_id(user, body.customer_id)
    await require_customer(cid)
    doc = {"id": secrets.token_hex(8), "customer_id": cid, **body.model_dump(exclude={"customer_id"}), "created_at": now_iso()}
    await insert_customer_document("tracks", doc)
    doc.pop("_id", None)
    return doc

@api_router.post("/tracks/upload", status_code=201)
@audited(globals(), "tracks")
async def upload_track(
    file: UploadFile = File(...),
    title: Annotated[Optional[str], Form()] = None,
    artist: Annotated[Optional[str], Form()] = None,
    duration: str = Form("0:00"),
    customer_id: str = Form(""),
    user: dict = Depends(get_current_user),
    album: Annotated[Optional[str], Form()] = None,
    album_id: Annotated[Optional[str], Form()] = None,
):
    cid = resolve_customer_id(user, customer_id or None)
    await require_customer(cid)
    # Validate user-provided values before any object storage operation.
    overrides = {k: v for k, v in {"title": title, "artist": artist, "album": album}.items() if v is not None and (k != "title" or v.strip())}
    try:
        overrides = TrackMetadataUpdate(**overrides).model_dump(exclude_unset=True)
    except ValidationError:
        raise HTTPException(422, "Parça adı, sanatçı ve albüm en fazla 120 karakter olmalı") from None
    await albums.require_album(globals(), album_id, cid)
    tid = secrets.token_hex(8)
    meta = await save_audio_upload(file, cid, "track", tid)
    detected = meta.pop("detected_metadata", {})
    doc = {
        "id": tid, "customer_id": cid, **detected, **overrides, **({"album_id": album_id} if album_id else {}),
        **meta, "created_at": now_iso(),
    }
    try:
        await insert_customer_document("tracks", doc)
    except Exception:
        try:
            if not await db.tracks.find_one({"id": tid}, {"_id": 0, "id": 1}):
                await db.files.update_many({"owner_type": "track", "owner_id": tid, "customer_id": cid},
                                           {"$set": {"is_deleted": True}})
        except Exception:
            logging.getLogger(__name__).error("Failed to clean up track upload")
        raise
    doc.pop("_id", None)
    return doc

@api_router.post("/tracks/metadata")
async def preview_track_metadata(file: UploadFile = File(...), user: dict = Depends(get_current_user)):
    tenant_query(user)
    _, _, _, detected = await inspect_audio_upload(file)
    return detected

@api_router.patch("/tracks/{tid}")
@relationship_write(globals(), "tracks", "tid")
@audited(globals(), "tracks", "tid")
async def update_track_metadata(tid: str, body: TrackMetadataUpdate, user: dict = Depends(get_current_user)):
    doc = await get_tenant_doc("tracks", tid, user)
    values = body.model_dump(exclude_unset=True)
    if "album_id" in values: await albums.require_album(globals(), values["album_id"], doc["customer_id"])
    if not values: raise HTTPException(422, "Değiştirilecek bilgi gerekli")
    await scoped_db().tracks.update_one({"id": tid, "customer_id": doc["customer_id"]}, {"$set": values})
    current = {**doc, **values}
    await scoped_db().devices.update_many({"customer_id": doc["customer_id"], "current_track_id": tid},
        {"$set": {"current_track_title": current["title"], "current_track_artist": current.get("artist", "")}})
    await scoped_db().devices.update_many({"customer_id": doc["customer_id"], "next_track_id": tid},
        {"$set": {"next_track_title": current["title"]}})
    return await scoped_db().tracks.find_one({"id": tid, "customer_id": doc["customer_id"]}, {"_id": 0})

@api_router.delete("/tracks/{tid}")
@relationship_write(globals(), "tracks", "tid")
@audited(globals(), "tracks", "tid")
async def delete_track(tid: str, user: dict = Depends(get_current_user)):
    doc = await get_tenant_doc("tracks", tid, user)
    await scoped_db().files.update_many({"owner_type": "track", "owner_id": tid, "customer_id": doc["customer_id"]}, {"$set": {"is_deleted": True}})
    await scoped_db().tracks.delete_one({"id": doc["id"]})
    await scoped_db().playlists.update_many({"customer_id": doc["customer_id"]}, {"$pull": {"track_ids": tid}})
    return {"ok": True}

# ---------- playlists ----------

@api_router.get("/playlists")
async def list_playlists(customer_id: Optional[str] = None, user: dict = Depends(get_current_user), limit: PageLimit = None, offset: PageOffset = 0, response: Response = None):
    q = tenant_query(user, {"customer_id": customer_id} if (user["role"] == "xras" and customer_id) else {})
    playlists = await list_page(db.playlists, q, {"_id": 0}, limit, offset, response)
    await albums.annotate_playlist_counts(globals(), playlists)
    return playlists

@api_router.get("/playlists/{pid}")
async def get_playlist(pid: str, user: dict = Depends(get_current_user)):
    doc = await get_tenant_doc("playlists", pid, user)
    doc["tracks"] = await albums.resolved_tracks(globals(), doc)
    doc["track_count"] = len(doc["tracks"])
    return doc

@api_router.post("/playlists", status_code=201)
@relationship_write(globals(), "playlists")
@audited(globals(), "playlists")
async def create_playlist(body: PlaylistIn, user: dict = Depends(get_current_user)):
    cid = resolve_customer_id(user, body.customer_id)
    await verify_customer_refs("albums", cid, body.album_ids, "album")
    await verify_customer_refs("tracks", cid, body.track_ids, "parça")
    doc = {"id": secrets.token_hex(8), "customer_id": cid, **body.model_dump(exclude={"customer_id"}), "created_at": now_iso()}
    await insert_customer_document("playlists", doc)
    doc.pop("_id", None)
    return doc

@api_router.patch("/playlists/{pid}")
@relationship_write(globals(), "playlists", "pid")
@audited(globals(), "playlists", "pid")
async def update_playlist(pid: str, body: PlaylistUpdateIn, user: dict = Depends(get_current_user)):
    doc = await get_tenant_doc("playlists", pid, user)
    upd = body.model_dump(exclude={"customer_id"}, exclude_unset=True)
    if "album_ids" in upd:
        await verify_customer_refs("albums", doc["customer_id"], upd["album_ids"], "album")
    if "track_ids" in upd:
        await verify_customer_refs("tracks", doc["customer_id"], upd["track_ids"], "parça")
    await scoped_db().playlists.update_one({"id": doc["id"]}, {"$set": upd})
    return await scoped_db().playlists.find_one({"id": doc["id"]}, {"_id": 0})

@api_router.delete("/playlists/{pid}")
@relationship_write(globals(), "playlists", "pid")
@audited(globals(), "playlists", "pid")
async def delete_playlist(pid: str, user: dict = Depends(get_current_user)):
    doc = await get_tenant_doc("playlists", pid, user)
    await scoped_db().playlists.delete_one({"id": doc["id"]})
    await scoped_db().devices.update_many({"current_playlist_id": pid, "customer_id": doc["customer_id"]}, {"$set": {"current_playlist_id": None}})
    await scoped_db().schedules.delete_many({"ref_id": pid, "type": "playlist", "customer_id": doc["customer_id"]})
    return {"ok": True}

# ---------- announcements ----------

class BroadcastIn(BaseModel):
    request_id: str = Field(pattern=r"^[A-Za-z0-9_-]{1,64}$")


@api_router.post("/announcements/{aid}/broadcast")
@relationship_write(globals(), "announcements", "aid")
@audited(globals(), "announcements", "aid")
async def broadcast_announcement(aid: str, body: BroadcastIn, user: dict = Depends(get_current_user)):
    doc = await get_tenant_doc("announcements", aid, user)
    customer = await scoped_db().customers.find_one({"id": doc["customer_id"]})
    if not customer or not customer.get("active", True) or not doc.get("active", True):
        raise HTTPException(403, "Müşteri ve anons aktif olmalı")
    previous = await operations.find_publication_request(globals(), doc, body.request_id)
    if previous:
        return {"queued": True, "broadcast_id": body.request_id,
                "broadcast_at": operations.instant(previous["sent_at"]).isoformat(),
                "catchup_seconds": broadcast_engine.CATCHUP_SECONDS}
    if current_session.get() is None:
        # Atomic request identity + announcement update require the existing tenant lock.
        # Do not publish partially on a standalone database or failed transaction probe.
        raise HTTPException(503, "Güvenli yayın için MongoDB transaction desteği gerekli")
    if not doc.get("has_file") or not doc.get("storage_path"):
        raise HTTPException(400, "Önce anons ses dosyasını yükleyin")
    await verify_target_refs(user, doc["customer_id"], doc.get("target_branch_ids", []), doc.get("target_device_ids", []))
    if doc.get("broadcast_id") != body.request_id:
        await scoped_db().announcements.update_one({"id": aid}, {"$set": {
            "broadcast_id": body.request_id, "broadcast_at": now_iso()}})
        doc = await scoped_db().announcements.find_one({"id": aid}, {"_id": 0})
    await operations.capture_targets(globals(), doc)
    return {"queued": True, "broadcast_id": doc["broadcast_id"], "broadcast_at": doc["broadcast_at"],
            "catchup_seconds": broadcast_engine.CATCHUP_SECONDS}

@api_router.get("/announcements")
async def list_announcements(customer_id: Optional[str] = None, user: dict = Depends(get_current_user), limit: PageLimit = None, offset: PageOffset = 0, response: Response = None):
    q = tenant_query(user, {"customer_id": customer_id} if (user["role"] == "xras" and customer_id) else {})
    return await list_page(db.announcements, q, {"_id": 0}, limit, offset, response)

@api_router.post("/announcements", status_code=201)
@relationship_write(globals(), "announcements")
@audited(globals(), "announcements")
async def create_announcement(body: AnnouncementIn, user: dict = Depends(get_current_user)):
    cid = resolve_customer_id(user, body.customer_id)
    await verify_target_refs(user, cid, body.target_branch_ids, body.target_device_ids)
    doc = {"id": secrets.token_hex(8), "customer_id": cid, **body.model_dump(exclude={"customer_id"}), "created_at": now_iso()}
    await insert_customer_document("announcements", doc)
    doc.pop("_id", None)
    return doc

@api_router.post("/announcements/{aid}/audio")
@audited(globals(), "announcements", "aid")
async def upload_announcement_audio(aid: str, file: UploadFile = File(...), user: dict = Depends(get_current_user)):
    doc = await get_tenant_doc("announcements", aid, user)
    old_files = await scoped_db().files.find(
        {"owner_type": "announcement", "owner_id": aid, "customer_id": doc["customer_id"], "is_deleted": False}, {"_id": 0, "id": 1}
    ).to_list(None)
    meta = await save_audio_upload(file, doc["customer_id"], "announcement", aid)
    async def attach():
        await get_tenant_doc("announcements", aid, user)
        await storage_lifecycle.assert_attachable(globals(), meta["storage_path"])
        result = await scoped_db().announcements.update_one(
            {"id": aid, "storage_path": doc.get("storage_path")}, {"$set": meta}
        )
        if result.matched_count == 0:
            raise HTTPException(status_code=409, detail="Anons sesi değişti; tekrar deneyin")
        if old_files:
            await scoped_db().files.update_many(
                {"id": {"$in": [f["id"] for f in old_files]}}, {"$set": {"is_deleted": True}}
            )
    try:
        await customer_write(doc["customer_id"], attach)
    except Exception:
        # A write timeout can occur after MongoDB has committed. Never retire a
        # new file unless a fresh read confirms the announcement does not use it.
        try:
            current = await scoped_db().announcements.find_one({"id": aid}, {"_id": 0, "storage_path": 1})
            if current and current.get("storage_path") == meta["storage_path"]:
                operations.confirm_write()  # Unique upload path proves this write was applied.
            else:
                await scoped_db().files.update_many(
                    {"owner_type": "announcement", "owner_id": aid, "storage_path": meta["storage_path"]},
                    {"$set": {"is_deleted": True}},
                )
        except Exception:
            logging.getLogger(__name__).error("Failed to clean up announcement replacement")
        raise
    return await scoped_db().announcements.find_one({"id": aid}, {"_id": 0})

@api_router.patch("/announcements/{aid}")
@relationship_write(globals(), "announcements", "aid")
@audited(globals(), "announcements", "aid")
async def update_announcement(aid: str, body: AnnouncementUpdateIn, user: dict = Depends(get_current_user)):
    doc = await get_tenant_doc("announcements", aid, user)
    upd = body.model_dump(exclude={"customer_id"}, exclude_unset=True)
    if "target_branch_ids" in upd or "target_device_ids" in upd:
        await verify_target_refs(user, doc["customer_id"], upd.get("target_branch_ids", doc.get("target_branch_ids", [])), upd.get("target_device_ids", doc.get("target_device_ids", [])))
    await scoped_db().announcements.update_one({"id": doc["id"]}, {"$set": upd})
    return await scoped_db().announcements.find_one({"id": doc["id"]}, {"_id": 0})

@api_router.delete("/announcements/{aid}")
@relationship_write(globals(), "announcements", "aid")
@audited(globals(), "announcements", "aid")
async def delete_announcement(aid: str, user: dict = Depends(get_current_user)):
    doc = await get_tenant_doc("announcements", aid, user)
    await scoped_db().files.update_many({"owner_type": "announcement", "owner_id": aid, "customer_id": doc["customer_id"]}, {"$set": {"is_deleted": True}})
    await scoped_db().announcements.delete_one({"id": doc["id"]})
    await scoped_db().broadcast_deliveries.delete_many({"announcement_id": aid, "customer_id": doc["customer_id"]})
    await scoped_db().schedules.delete_many({"ref_id": aid, "type": "announcement", "customer_id": doc["customer_id"]})
    return {"ok": True}

# ---------- schedules ----------

@api_router.get("/schedules")
async def list_schedules(customer_id: Optional[str] = None, user: dict = Depends(get_current_user), limit: PageLimit = None, offset: PageOffset = 0, response: Response = None):
    q = tenant_query(user, {"customer_id": customer_id} if (user["role"] == "xras" and customer_id) else {})
    return await list_page(db.schedules, q, {"_id": 0}, limit, offset, response)


@api_router.get("/storage/usage")
async def storage_usage(customer_id: Optional[str] = None, user: dict = Depends(get_current_user)):
    cid = resolve_customer_id(user, customer_id)
    await require_customer(cid)
    return await storage_lifecycle.usage(scoped_db(), cid)


async def run_storage_gc(*, execute=False, provider_delete_confirmed=False, now=None, batch_size=100):
    # No public destructive endpoint and no automatic startup worker.
    return await storage_lifecycle.collect(globals(), execute=execute,
        provider_delete_confirmed=provider_delete_confirmed, now=now, batch_size=batch_size)

@api_router.post("/schedules", status_code=201)
@relationship_write(globals(), "schedules")
@audited(globals(), "schedules")
async def create_schedule(body: ScheduleIn, user: dict = Depends(get_current_user)):
    try:
        validate_schedule_timing(body.model_dump())
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    cid = resolve_customer_id(user, body.customer_id)
    await verify_schedule_ref(cid, body.type, body.ref_id)
    await verify_target_refs(user, cid, body.target_branch_ids, body.target_device_ids)
    doc = {"id": secrets.token_hex(8), "customer_id": cid, **body.model_dump(exclude={"customer_id"}), "created_at": now_iso()}
    await insert_customer_document("schedules", doc)
    doc.pop("_id", None)
    return doc

@api_router.patch("/schedules/{sid}")
@relationship_write(globals(), "schedules", "sid")
@audited(globals(), "schedules", "sid")
async def update_schedule(sid: str, body: ScheduleUpdateIn, user: dict = Depends(get_current_user)):
    doc = await get_tenant_doc("schedules", sid, user)
    upd = body.model_dump(exclude={"customer_id"}, exclude_unset=True)
    if any(key in upd for key in ("start_time", "end_time", "date", "days")):
        try:
            validate_schedule_timing({**doc, **upd})
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
    if "type" in upd or "ref_id" in upd:
        await verify_schedule_ref(doc["customer_id"], upd.get("type", doc["type"]), upd.get("ref_id", doc["ref_id"]))
    if "target_branch_ids" in upd or "target_device_ids" in upd:
        await verify_target_refs(user, doc["customer_id"], upd.get("target_branch_ids", doc.get("target_branch_ids", [])), upd.get("target_device_ids", doc.get("target_device_ids", [])))
    await scoped_db().schedules.update_one({"id": doc["id"]}, {"$set": upd})
    return await scoped_db().schedules.find_one({"id": doc["id"]}, {"_id": 0})

@api_router.delete("/schedules/{sid}")
@relationship_write(globals(), "schedules", "sid")
@audited(globals(), "schedules", "sid")
async def delete_schedule(sid: str, user: dict = Depends(get_current_user)):
    doc = await get_tenant_doc("schedules", sid, user)
    await scoped_db().schedules.delete_one({"id": doc["id"]})
    return {"ok": True}

# ---------- audio streaming ----------

async def require_active_device_scope(device: dict):
    customer = await scoped_db().customers.find_one({"id": device["customer_id"]}, {"_id": 0, "id": 1, "active": 1})
    if not customer or not customer.get("active", True):
        raise HTTPException(status_code=403, detail="Müşteri aktif değil")
    if device.get("branch_id"):
        branch = await scoped_db().branches.find_one(
            {"id": device["branch_id"], "customer_id": device["customer_id"]},
            {"_id": 0, "id": 1, "active": 1},
        )
        if not branch or not branch.get("active", True):
            raise HTTPException(status_code=403, detail="Şube aktif değil")

async def get_audio_principal(request: Request) -> dict:
    key = request.headers.get("X-Device-Key", "")
    if key:
        device = await db.devices.find_one({"api_key": key}, {"_id": 0})
        if not device or not device.get("activated"):
            raise HTTPException(status_code=401, detail="Geçersiz cihaz anahtarı")
        await require_active_device_scope(device)
        return {"kind": "device", "customer_id": device["customer_id"],
                "device_id": device["id"], "branch_id": device.get("branch_id")}
    auth = request.headers.get("Authorization", "")
    token = auth[7:] if auth.startswith("Bearer ") else None
    if not token:
        raise HTTPException(status_code=401, detail="Kimlik doğrulama gerekli")
    try:
        payload = jwt.decode(token, get_jwt_secret(), algorithms=[JWT_ALGORITHM])
    except jwt.InvalidTokenError:
        raise HTTPException(status_code=401, detail="Geçersiz token")
    if payload.get("type") != "access" or not payload.get("sub"):
        raise HTTPException(status_code=401, detail="Geçersiz token")
    user = await db.users.find_one({"id": payload["sub"]}, {"_id": 0, "password_hash": 0})
    if not user or not user.get("active", True):
        raise HTTPException(status_code=401, detail="Kullanıcı bulunamadı")
    check_token_version(payload, user)
    if user.get("role") not in ("xras", "manager"):
        raise HTTPException(status_code=403, detail="Bu işlem için yetkiniz yok")
    if user["role"] == "manager" and not user.get("customer_id"):
        raise HTTPException(status_code=403, detail="Müşteri yetkisi bulunamadı")
    return {"kind": "user", "customer_id": user.get("customer_id"), "role": user["role"]}

def check_audio_access(principal: dict, owner_customer_id: str):
    if principal.get("kind") == "user" and principal.get("role") == "xras":
        return
    if principal.get("kind") not in ("user", "device") or (
        principal.get("kind") == "user" and principal.get("role") != "manager"
    ):
        raise HTTPException(status_code=403, detail="Bu işlem için yetkiniz yok")
    if not principal.get("customer_id") or principal["customer_id"] != owner_customer_id:
        raise HTTPException(status_code=404, detail="Ses dosyası bulunamadı")

async def stream_owner_file(collection: str, doc_id: str, owner_type: str, principal: dict):
    doc = await db[collection].find_one({"id": doc_id}, {"_id": 0})
    if not doc or not doc.get("storage_path"):
        raise HTTPException(status_code=404, detail="Ses dosyası bulunamadı")
    check_audio_access(principal, doc["customer_id"])
    if owner_type == "announcement" and principal.get("kind") == "device":
        if not doc.get("active", True):
            raise HTTPException(status_code=404, detail="Ses dosyası bulunamadı")
        branches = doc.get("target_branch_ids", [])
        devices = doc.get("target_device_ids", [])
        if (branches or devices) and principal.get("branch_id") not in branches and principal.get("device_id") not in devices:
            raise HTTPException(status_code=404, detail="Ses dosyası bulunamadı")
    frec = await db.files.find_one({
        "owner_type": owner_type, "owner_id": doc_id, "customer_id": doc["customer_id"],
        "storage_path": doc["storage_path"], "is_deleted": False,
    }, {"_id": 0})
    if not frec:
        raise HTTPException(status_code=404, detail="Ses dosyası bulunamadı")
    data, ct = await run_in_threadpool(get_object, doc["storage_path"])
    if owner_type == "track" and isinstance(data, ObjectStream):
        data.deadline = time.monotonic() + 900
    async def chunks():
        try:
            async for chunk in iterate_in_threadpool(data):
                yield chunk
        finally:
            with CancelScope(shield=True):
                await run_in_threadpool(data.close)
    return StreamingResponse(chunks(), media_type=doc.get("content_type") or ct,
                             background=BackgroundTask(data.close))

@api_router.get("/audio/track/{tid}")
async def stream_track(tid: str, principal: dict = Depends(get_audio_principal)):
    return await stream_owner_file("tracks", tid, "track", principal)

@api_router.get("/audio/announcement/{aid}")
async def stream_announcement(aid: str, principal: dict = Depends(get_audio_principal)):
    return await stream_owner_file("announcements", aid, "announcement", principal)

# ---------- windows player api ----------

async def get_device_by_key(request: Request) -> dict:
    key = request.headers.get("X-Device-Key", "")
    if not key:
        raise HTTPException(status_code=401, detail="Cihaz anahtarı gerekli")
    device = await db.devices.find_one({"api_key": key}, {"_id": 0})
    if not device:
        raise HTTPException(status_code=401, detail="Geçersiz cihaz anahtarı")
    if not device.get("activated"):
        raise HTTPException(status_code=403, detail="Cihaz aktif değil")
    await require_active_device_scope(device)
    return device

@api_router.post("/player/heartbeat")
async def player_heartbeat(request: Request, device: dict = Depends(get_device_by_key)):
    body = {}
    content_type = request.headers.get("content-type", "").lower()
    if content_type and not content_type.startswith("application/json"):
        raise HTTPException(415, "Heartbeat JSON olmalı")
    if content_type.startswith("application/json"):
        data = bytearray()
        async for chunk in request.stream():
            data.extend(chunk)
            if len(data) > 4096:
                raise HTTPException(413, "Heartbeat isteği çok büyük")
        try:
            body = HeartbeatIn.model_validate(json.loads(data)).model_dump(exclude_unset=True)
        except (ValueError, ValidationError, UnicodeError, RecursionError):
            raise HTTPException(422, "Geçersiz heartbeat verisi") from None
    ids = [body.get(field) for field in ("current_track_id", "next_track_id") if body.get(field)]
    names = await db.tracks.find({"customer_id": device["customer_id"], "id": {"$in": ids}},
        {"_id": 0, "id": 1, "title": 1, "artist": 1}).to_list(None) if ids else []
    by_id = {track["id"]: track for track in names}
    current = by_id.get(body.get("current_track_id"))
    if current:
        body.update(current_track_title=(current.get("title") or "")[:120], current_track_artist=(current.get("artist") or "")[:120])
    upcoming = by_id.get(body.get("next_track_id"))
    if upcoming: body["next_track_title"] = (upcoming.get("title") or "")[:120]
    await db.devices.update_one({"id": device["id"]}, {"$set": {
        "status": "online", "last_seen": now_iso(),
        **{field: None for field in ("playback_state", "current_track_id", "reported_volume", "last_playback_error", "current_track_title", "current_track_artist", "next_track_title", "next_track_id", "active_playlist_name", "music_control_version", "audio_source", "music_volume", "applied_volume_revision")},
        **body,
    }})
    return {"ok": True, "server_time": now_iso(), "track_metadata": names}

@api_router.get("/player/config")
async def player_config(device: dict = Depends(get_device_by_key)):
    customer = await scoped_db().customers.find_one({"id": device["customer_id"]}, {"_id": 0, "name": 1})
    branch = await scoped_db().branches.find_one({"id": device.get("branch_id"), "customer_id": device["customer_id"]}, {"_id": 0, "name": 1}) if device.get("branch_id") else None
    playlist, schedule_id = await effective_playlist(device)
    valid_for = 300
    if playlist and playlist.get("schedule_expires_at"):
        valid_for = max(1, min(300, int((datetime.fromisoformat(playlist["schedule_expires_at"]) - datetime.now(timezone.utc)).total_seconds())))
    return {
        "automation": await automation.effective(globals(), device),
        "device_id": device["id"], "name": device["name"],
        "volume": device.get("volume", 50), "current_playlist_id": playlist["id"] if playlist else None,
        "playlist": playlist,
        "schedule_id": schedule_id,
        "valid_for_seconds": valid_for,
        "volume_revision": device.get("volume_revision", 0),
        "customer_id": device["customer_id"], "customer_name": (customer or {}).get("name"),
        "branch_id": device.get("branch_id"), "branch_name": (branch or {}).get("name"),
    }


@api_router.get("/player/releases")
async def player_releases(device: dict = Depends(get_device_by_key)):
    from player_releases import read_releases
    return read_releases()

@api_router.get("/player/playlist")
async def player_playlist(device: dict = Depends(get_device_by_key)):
    pl, schedule_id = await effective_playlist(device)
    if not pl or not pl.get("active"):
        return {"playlist": None, "tracks": []}
    tracks = await albums.resolved_tracks(globals(), pl)
    out = []
    for t in tracks:
        t["stream_url"] = f"/api/audio/track/{t['id']}" if t.get("has_file") else None
        out.append(t)
    return {"playlist": pl, "tracks": out, "schedule_id": schedule_id}


async def effective_playlist(device, instant=None):
    now = instant or datetime.now(timezone.utc)
    schedules = await scoped_db().schedules.find({"customer_id": device["customer_id"],
        "type": "playlist", "active": True, **device_target_query(device)}, {"_id": 0}).to_list(None)
    due = [(s, broadcast_engine.schedule_window(s, now)) for s in schedules]
    due = sorted(((s, w) for s, w in due if w), key=lambda item: broadcast_engine.playlist_rank(*item))
    for schedule, window in due:
        playlist = await scoped_db().playlists.find_one({"id": schedule["ref_id"],
            "customer_id": device["customer_id"], "active": True}, {"_id": 0})
        if playlist:
            playlist["schedule_expires_at"] = window[1].isoformat()
            return playlist, schedule["id"]
    playlist = None
    if device.get("current_playlist_id"):
        playlist = await scoped_db().playlists.find_one({"id": device["current_playlist_id"],
            "customer_id": device["customer_id"], "active": True}, {"_id": 0})
    return playlist, None


def delivery_key(device_id, event_id):
    return hashlib.sha256((device_id + ":" + event_id).encode()).hexdigest()


async def due_announcements(device, instant=None, exclude_claimed=True, announcements=None, schedules=None):
    now = instant or datetime.now(timezone.utc)
    database = scoped_db()
    if announcements is None:
        announcements = await database.announcements.find({"customer_id": device["customer_id"],
            "active": True, **device_target_query(device)}, {"_id": 0}).to_list(None)
    by_id = {a["id"]: a for a in announcements if a.get("has_file") and a.get("storage_path")}
    if schedules is None:
        schedules = await database.schedules.find({"customer_id": device["customer_id"], "type": "announcement",
            "active": True, **device_target_query(device)}, {"_id": 0}).to_list(None)
    candidates = []
    for announcement in by_id.values():
        window = broadcast_engine.manual_window(announcement, now)
        if window:
            candidates.append((announcement, "manual:" + announcement["broadcast_id"], window, broadcast_engine.priority(announcement)))
    for schedule in schedules:
        announcement = by_id.get(schedule.get("ref_id"))
        window = broadcast_engine.schedule_window(schedule, now)
        if announcement and window:
            # Two overlapping schedules of the same content/start are one occurrence.
            identity = "schedule:" + window[0].isoformat()
            candidates.append((announcement, identity, window, broadcast_engine.priority(schedule, broadcast_engine.priority(announcement))))
    events = []
    for announcement, source, window, priority in candidates:
        event_id = hashlib.sha256((announcement["id"] + ":" + source).encode()).hexdigest()
        events.append({"id": announcement["id"], "name": announcement.get("name", "Anons"),
            "event_id": event_id, "priority": priority, "starts_at": window[0].isoformat(),
            "expires_at": window[1].isoformat(), "stream_url": "/api/audio/announcement/" + announcement["id"], "has_file": True})
    if events and exclude_claimed:
        keys = [delivery_key(device["id"], e["event_id"]) for e in events]
        claimed = await database.broadcast_deliveries.find({"_id": {"$in": keys}}, {"_id": 1, "status": 1, "retry_after": 1}).to_list(None)
        keys = {d["_id"] for d in claimed if d.get("status") not in ("prepared", "retryable") or (
            operations.instant(d.get("retry_after")) and operations.instant(d["retry_after"]) > now)}
        events = [e for e in events if delivery_key(device["id"], e["event_id"]) not in keys]
    ordered = sorted(events, key=lambda e: (-e["priority"], e["starts_at"], e["event_id"]))
    unique = {}
    for event in ordered:
        unique.setdefault(event["event_id"], event)
    return list(unique.values())


class AnnouncementClaimIn(BaseModel):
    event_id: str = Field(pattern=r"^[a-f0-9]{64}$")


@api_router.post("/player/announcements/{aid}/claim")
async def claim_announcement(aid: str, body: AnnouncementClaimIn, device: dict = Depends(get_device_by_key)):
    async def consume(session):
        await lock_customer_for_write(device["customer_id"], session)
        current = await scoped_db().devices.find_one({"id": device["id"], "api_key": device["api_key"]}, {"_id": 0})
        if not current or not current.get("activated"):
            raise HTTPException(403, "Cihaz aktif değil")
        await require_active_device_scope(current)
        events = await due_announcements(current, exclude_claimed=False)
        event = next((e for e in events if e["id"] == aid and e["event_id"] == body.event_id), None)
        if not event:
            raise HTTPException(409, "Anons olayı artık geçerli değil")
        key = delivery_key(current["id"], body.event_id)
        if await scoped_db().broadcast_deliveries.find_one({"_id": key}):
            return {"claimed": False}
        await scoped_db().broadcast_deliveries.insert_one({"_id": key, "customer_id": current["customer_id"],
            "device_id": current["id"], "announcement_id": aid, "event_id": body.event_id,
            "claimed_at": now_iso(), "expires_at": datetime.now(timezone.utc) + timedelta(days=30)})
        return {"claimed": True}
    return await run_customer_transaction(consume)

@api_router.get("/player/announcements")
async def player_announcements(device: dict = Depends(get_device_by_key)):
    anns = await db.announcements.find(
        {"customer_id": device["customer_id"], "active": True,
         **device_target_query(device)},
        {"_id": 0},
    ).to_list(None)
    schedules = await db.schedules.find(
        {"customer_id": device["customer_id"], "type": "announcement",
         "ref_id": {"$in": [a["id"] for a in anns]}, "active": True, **device_target_query(device)},
        {"_id": 0},
    ).to_list(None)
    schedule_map = {}
    for item in schedules:
        ref_id = item["ref_id"]
        schedule_map.setdefault(ref_id, []).append({k: v for k, v in item.items() if k != "ref_id"})
    for a in anns:
        a["stream_url"] = f"/api/audio/announcement/{a['id']}" if a.get("has_file") else None
        a["schedules"] = schedule_map.get(a["id"], [])
    return {"announcements": anns, "events": await due_announcements(device, announcements=anns, schedules=schedules), "server_time": now_iso()}

@api_router.get("/")
async def root():
    return {"message": "Xras API is running", **release_identity()}

@api_router.get("/release")
async def public_release():
    return release_identity()

# ---------- seeding ----------

async def ensure_query_index(collection, keys, name):
    """Reuse equivalent legacy indexes; never replace or tighten uniqueness."""
    key_list = [(keys, 1)] if isinstance(keys, str) else keys
    try:
        indexes = await collection.list_indexes().to_list(None)
    except OperationFailure as exc:
        if exc.code != 26:
            raise
        indexes = []
    for existing in indexes:
        if list(existing["key"].items()) == key_list:
            return
        if existing.get("name") == name:
            logging.getLogger(__name__).warning("Query index name conflict; operator review required")
            return
    try:
        await collection.create_index(key_list, name=name)
    except OperationFailure as exc:
        if exc.code not in (85, 86):
            raise
        logging.getLogger(__name__).warning("Query index conflict; operator review required")

async def seed():
    await db.users.create_index("email", unique=True)
    await db.users.create_index("id", unique=True)
    await db.customers.create_index("id", unique=True)
    await db.branches.create_index("id", unique=True)
    await db.devices.create_index("id", unique=True)
    await db.devices.create_index("api_key", unique=True)
    await db.devices.create_index("branch_id", unique=True, name="one_device_per_branch",
                                  partialFilterExpression={"branch_id": {"$type": "string", "$gt": ""}})
    await db.login_attempts.create_index("identifier", unique=True, name="login_identifier_unique")
    await db.login_attempts.create_index("locked_until", expireAfterSeconds=0)
    # Additive non-unique indexes; existing unique/partial-unique rules stay intact.
    for collection in ("branches", "devices", "tracks", "albums", "playlists", "announcements", "schedules", "files"):
        await ensure_query_index(db[collection], [("customer_id", 1), ("id", 1)], "tenant_id_page")
    await ensure_query_index(db.users, [("customer_id", 1), ("role", 1), ("active", 1)], "tenant_managers")
    await ensure_query_index(db.devices, [("customer_id", 1), ("current_playlist_id", 1)], "tenant_playlist_assignment")
    await ensure_query_index(db.devices, [("customer_id", 1), ("status", 1), ("last_seen", 1)], "tenant_device_status")
    await ensure_query_index(db.schedules, [("customer_id", 1), ("type", 1), ("ref_id", 1), ("active", 1)], "tenant_schedule_ref")
    await ensure_query_index(db.files, [("storage_path", 1), ("is_deleted", 1)], "object_references")
    await ensure_query_index(db.files, [("customer_id", 1), ("owner_type", 1), ("owner_id", 1)], "tenant_file_owner")
    await ensure_query_index(db.storage_gc, [("state", 1), ("not_before", 1)], "gc_due")
    await ensure_query_index(db.storage_gc, "storage_path", "gc_path")
    await ensure_query_index(db.broadcast_deliveries, [("customer_id", 1), ("device_id", 1)], "tenant_delivery_device")
    await db.broadcast_deliveries.create_index("expires_at", expireAfterSeconds=0, name="delivery_expiry")
    await db.albums.create_index("id", unique=True)
    await ensure_query_index(db.tracks, [("customer_id", 1), ("album_id", 1), ("created_at", 1)], "tenant_album_tracks")
    await operations.ensure_indexes(globals())
    await ensure_query_index(db.emergency_requests, [("device_id", 1), ("month", 1), ("status", 1), ("hold_until", 1)], "device_month_holds")
    await ensure_query_index(db.emergency_requests, [("customer_id", 1), ("device_id", 1)], "tenant_emergency_requests")
    await ensure_query_index(db.emergency_months, [("customer_id", 1), ("device_id", 1)], "tenant_emergency_months")
    for collection in ("tracks", "announcements"):
        await ensure_query_index(db[collection], "storage_path", "live_object_path")

    admin_email = os.environ["ADMIN_EMAIL"].strip().lower()
    existing = await db.users.find_one({"email": admin_email})
    if not existing:
        admin_pass = os.environ["ADMIN_PASSWORD"]
        try:
            validate_new_password(admin_pass)
        except ValueError:
            raise RuntimeError("Initial admin password does not meet the password policy") from None
        if not admin_email:
            raise RuntimeError("Initial admin email must not be empty")
        try:
            await db.users.insert_one({
                "id": secrets.token_hex(8), "email": admin_email, "name": "Xras Yönetici",
                "password_hash": await run_in_threadpool(hash_password, admin_pass), "role": "xras",
                "customer_id": None, "active": True, "created_at": now_iso(),
            })
        except DuplicateKeyError:
            # Another worker may have initialized the admin; preserve its password.
            if not await db.users.find_one({"email": admin_email}, {"_id": 0, "id": 1}):
                raise

    return

    if await db.customers.count_documents({}) > 0:
        return

    custs = [
        {"id": "c_kahve", "name": "Kahve Dünyası", "contact_name": "Ahmet Yıldız", "contact_email": "ahmet@kahvedunyasi.com", "contact_phone": "+90 212 555 01 23", "active": True, "created_at": now_iso()},
        {"id": "c_mavi", "name": "Mavi Giyim", "contact_name": "Ceren Aksoy", "contact_email": "ceren@mavi.com", "contact_phone": "+90 216 555 02 34", "active": True, "created_at": now_iso()},
        {"id": "c_pasa", "name": "Paşabahçe", "contact_name": "Murat Demir", "contact_email": "murat@pasabahce.com", "contact_phone": "+90 232 555 03 45", "active": True, "created_at": now_iso()},
        {"id": "c_tekno", "name": "Teknosa", "contact_name": "Elif Kaya", "contact_email": "elif@teknosa.com", "contact_phone": "+90 312 555 04 56", "active": True, "created_at": now_iso()},
    ]
    await db.customers.insert_many(custs)

    kahve_pw = os.environ.get("SEED_KAHVE_PASSWORD")
    mavi_pw = os.environ.get("SEED_MAVI_PASSWORD")
    if not kahve_pw or not mavi_pw:
        logger.warning("Seed manager passwords not set in env; generating random credentials")
    kahve_pw = kahve_pw or secrets.token_urlsafe(16)
    mavi_pw = mavi_pw or secrets.token_urlsafe(16)

    await db.users.insert_many([
        {"id": "u_ahmet", "email": "ahmet@kahvedunyasi.com", "name": "Ahmet Yıldız", "password_hash": await run_in_threadpool(hash_password, kahve_pw), "role": "manager", "customer_id": "c_kahve", "active": True, "created_at": now_iso()},
        {"id": "u_ceren", "email": "ceren@mavi.com", "name": "Ceren Aksoy", "password_hash": await run_in_threadpool(hash_password, mavi_pw), "role": "manager", "customer_id": "c_mavi", "active": True, "created_at": now_iso()},
    ])

    branches = [
        {"id": "b_nis", "customer_id": "c_kahve", "name": "Nişantaşı Şubesi", "city": "İstanbul", "address": "Teşvikiye Cd. No:12", "active": True, "created_at": now_iso()},
        {"id": "b_moda", "customer_id": "c_kahve", "name": "Kadıköy Moda", "city": "İstanbul", "address": "Moda Cd. No:44", "active": True, "created_at": now_iso()},
        {"id": "b_bagdat", "customer_id": "c_kahve", "name": "Bağdat Caddesi", "city": "İstanbul", "address": "Bağdat Cd. No:210", "active": True, "created_at": now_iso()},
        {"id": "b_alsancak", "customer_id": "c_mavi", "name": "Alsancak İzmir", "city": "İzmir", "address": "Kıbrıs Şehitleri Cd.", "active": True, "created_at": now_iso()},
        {"id": "b_kizilay", "customer_id": "c_mavi", "name": "Kızılay Ankara", "city": "Ankara", "address": "Atatürk Blv. No:99", "active": True, "created_at": now_iso()},
        {"id": "b_zorlu", "customer_id": "c_pasa", "name": "Zorlu Center", "city": "İstanbul", "address": "Zorlu AVM K2", "active": True, "created_at": now_iso()},
        {"id": "b_panora", "customer_id": "c_tekno", "name": "Panora Ankara", "city": "Ankara", "address": "Panora AVM", "active": True, "created_at": now_iso()},
        {"id": "b_bursa", "customer_id": "c_tekno", "name": "Forum Bursa", "city": "Bursa", "address": "Forum AVM", "active": True, "created_at": now_iso()},
    ]
    await db.branches.insert_many(branches)

    tracks = [
        {"id": "t1", "customer_id": "c_kahve", "title": "Morning Brew", "artist": "Acoustic Collective", "duration": "3:24", "file_url": "", "created_at": now_iso()},
        {"id": "t2", "customer_id": "c_kahve", "title": "Golden Hour", "artist": "Lounge Masters", "duration": "4:12", "file_url": "", "created_at": now_iso()},
        {"id": "t3", "customer_id": "c_kahve", "title": "Espresso Nights", "artist": "Jazz Quartet", "duration": "3:56", "file_url": "", "created_at": now_iso()},
        {"id": "t4", "customer_id": "c_kahve", "title": "Slow Sunday", "artist": "Acoustic Collective", "duration": "4:45", "file_url": "", "created_at": now_iso()},
        {"id": "t5", "customer_id": "c_mavi", "title": "Retail Pulse", "artist": "Pop Factory", "duration": "3:10", "file_url": "", "created_at": now_iso()},
        {"id": "t6", "customer_id": "c_mavi", "title": "Summer Walk", "artist": "Pop Factory", "duration": "3:33", "file_url": "", "created_at": now_iso()},
        {"id": "t7", "customer_id": "c_pasa", "title": "Ambient Drift", "artist": "Chill Waves", "duration": "5:02", "file_url": "", "created_at": now_iso()},
        {"id": "t8", "customer_id": "c_tekno", "title": "Digital Horizon", "artist": "Electro Beats", "duration": "3:48", "file_url": "", "created_at": now_iso()},
    ]
    await db.tracks.insert_many(tracks)

    playlists = [
        {"id": "p_acoustic", "customer_id": "c_kahve", "name": "Acoustic Lounge", "genre": "Akustik", "cover_hue": 32, "track_ids": ["t1", "t2", "t4"], "active": True, "created_at": now_iso()},
        {"id": "p_jazz", "customer_id": "c_kahve", "name": "Classic Jazz Evening", "genre": "Caz", "cover_hue": 44, "track_ids": ["t3"], "active": True, "created_at": now_iso()},
        {"id": "p_retail", "customer_id": "c_mavi", "name": "Retail Pop 2026", "genre": "Pop", "cover_hue": 190, "track_ids": ["t5", "t6"], "active": True, "created_at": now_iso()},
        {"id": "p_chill", "customer_id": "c_pasa", "name": "Chill Ambient", "genre": "Ambient", "cover_hue": 160, "track_ids": ["t7"], "active": True, "created_at": now_iso()},
        {"id": "p_electro", "customer_id": "c_tekno", "name": "Electronic Beats", "genre": "Elektronik", "cover_hue": 260, "track_ids": ["t8"], "active": True, "created_at": now_iso()},
    ]
    await db.playlists.insert_many(playlists)

    devices = [
        {"id": "d1", "device_uid": "WIN-PLAYER-01", "customer_id": "c_kahve", "branch_id": "b_nis", "name": "Nişantaşı Player", "status": "online", "ip": "192.168.1.21", "version": "1.4.2", "last_seen": now_iso(), "current_playlist_id": "p_acoustic", "volume": 65, "activated": True, "api_key": "xpk_" + secrets.token_hex(20), "created_at": now_iso()},
        {"id": "d2", "device_uid": "WIN-PLAYER-02", "customer_id": "c_kahve", "branch_id": "b_moda", "name": "Moda Player", "status": "online", "ip": "192.168.1.22", "version": "1.4.2", "last_seen": now_iso(), "current_playlist_id": "p_jazz", "volume": 55, "activated": True, "api_key": "xpk_" + secrets.token_hex(20), "created_at": now_iso()},
        {"id": "d3", "device_uid": "WIN-PLAYER-03", "customer_id": "c_kahve", "branch_id": "b_bagdat", "name": "Bağdat Player", "status": "offline", "ip": "192.168.1.23", "version": "1.4.1", "last_seen": None, "current_playlist_id": None, "volume": 0, "activated": True, "api_key": "xpk_" + secrets.token_hex(20), "created_at": now_iso()},
        {"id": "d4", "device_uid": "WIN-PLAYER-04", "customer_id": "c_mavi", "branch_id": "b_alsancak", "name": "Alsancak Player", "status": "online", "ip": "10.0.5.11", "version": "1.4.2", "last_seen": now_iso(), "current_playlist_id": "p_retail", "volume": 70, "activated": True, "api_key": "xpk_" + secrets.token_hex(20), "created_at": now_iso()},
        {"id": "d5", "device_uid": "WIN-PLAYER-05", "customer_id": "c_mavi", "branch_id": "b_kizilay", "name": "Kızılay Player", "status": "offline", "ip": "10.0.5.13", "version": "1.4.0", "last_seen": None, "current_playlist_id": None, "volume": 0, "activated": False, "api_key": "xpk_" + secrets.token_hex(20), "created_at": now_iso()},
        {"id": "d6", "device_uid": "WIN-PLAYER-06", "customer_id": "c_pasa", "branch_id": "b_zorlu", "name": "Zorlu Player", "status": "online", "ip": "172.16.4.31", "version": "1.4.2", "last_seen": now_iso(), "current_playlist_id": "p_chill", "volume": 50, "activated": True, "api_key": "xpk_" + secrets.token_hex(20), "created_at": now_iso()},
        {"id": "d7", "device_uid": "WIN-PLAYER-07", "customer_id": "c_tekno", "branch_id": "b_panora", "name": "Panora Player", "status": "offline", "ip": "10.10.1.10", "version": "1.3.9", "last_seen": None, "current_playlist_id": None, "volume": 0, "activated": False, "api_key": "xpk_" + secrets.token_hex(20), "created_at": now_iso()},
        {"id": "d8", "device_uid": "WIN-PLAYER-08", "customer_id": "c_tekno", "branch_id": "b_bursa", "name": "Bursa Player", "status": "online", "ip": "10.10.1.11", "version": "1.4.2", "last_seen": now_iso(), "current_playlist_id": "p_electro", "volume": 62, "activated": True, "api_key": "xpk_" + secrets.token_hex(20), "created_at": now_iso()},
    ]
    await db.devices.insert_many(devices)

    announcements = [
        {"id": "a1", "customer_id": "c_kahve", "name": "Kapanış Anonsu 15 Dk", "message_text": "Mağazamız 15 dakika içinde kapanacaktır.", "duration": "00:22", "language": "TR", "priority": 8, "target_branch_ids": ["b_nis", "b_moda", "b_bagdat"], "target_device_ids": [], "active": True, "created_at": now_iso()},
        {"id": "a2", "customer_id": "c_kahve", "name": "Yeni Ürün Duyurusu", "message_text": "Yeni sezon kahvelerimizi deneyin.", "duration": "00:35", "language": "TR", "priority": 5, "target_branch_ids": ["b_nis", "b_moda"], "target_device_ids": [], "active": True, "created_at": now_iso()},
        {"id": "a3", "customer_id": "c_mavi", "name": "Kampanya %20 İndirim", "message_text": "Tüm ürünlerde %20 indirim.", "duration": "00:28", "language": "TR", "priority": 9, "target_branch_ids": ["b_alsancak", "b_kizilay"], "target_device_ids": [], "active": True, "created_at": now_iso()},
        {"id": "a4", "customer_id": "c_tekno", "name": "Servis Duyurusu", "message_text": "Teknik servis noktası 2. kattadır.", "duration": "00:19", "language": "TR", "priority": 4, "target_branch_ids": ["b_bursa"], "target_device_ids": [], "active": True, "created_at": now_iso()},
    ]
    await db.announcements.insert_many(announcements)

    schedules = [
        {"id": "s1", "customer_id": "c_kahve", "title": "Sabah Kahvesi Playlisti", "type": "playlist", "ref_id": "p_acoustic", "date": None, "start_time": "08:00", "end_time": "11:00", "days": ["Pzt", "Sal", "Çar", "Per", "Cum"], "target_branch_ids": ["b_nis", "b_moda", "b_bagdat"], "target_device_ids": [], "active": True, "created_at": now_iso()},
        {"id": "s2", "customer_id": "c_kahve", "title": "Kapanış Anonsu", "type": "announcement", "ref_id": "a1", "date": None, "start_time": "21:45", "end_time": None, "days": ["Pzt", "Sal", "Çar", "Per", "Cum", "Cmt", "Paz"], "target_branch_ids": ["b_nis", "b_moda", "b_bagdat"], "target_device_ids": [], "active": True, "created_at": now_iso()},
        {"id": "s3", "customer_id": "c_mavi", "title": "Retail Prime Time", "type": "playlist", "ref_id": "p_retail", "date": None, "start_time": "10:00", "end_time": "20:00", "days": ["Pzt", "Sal", "Çar", "Per", "Cum", "Cmt", "Paz"], "target_branch_ids": ["b_alsancak", "b_kizilay"], "target_device_ids": [], "active": True, "created_at": now_iso()},
        {"id": "s4", "customer_id": "c_tekno", "title": "Elektronik Vardiya", "type": "playlist", "ref_id": "p_electro", "date": None, "start_time": "18:00", "end_time": "23:00", "days": ["Pzt", "Sal", "Çar", "Per", "Cum"], "target_branch_ids": ["b_bursa"], "target_device_ids": [], "active": True, "created_at": now_iso()},
    ]
    await db.schedules.insert_many(schedules)
    logging.getLogger(__name__).info("Xras seed complete")

@app.on_event("startup")
async def startup():
    validate_config(os.environ)
    try:
        await client.admin.command("ping")
    except Exception:
        raise RuntimeError("MongoDB is unavailable at startup") from None
    try:
        await run_in_threadpool(init_storage)
        logger.info("Object storage initialized")
    except Exception:
        logger.error("Object storage initialization failed; readiness will be unavailable")
    await seed()

@app.get("/api/health/live")
async def liveness():
    return {"status": "alive"}

_readiness_lock = asyncio.Lock()
_readiness_checked = 0.0
_readiness_storage = False

@app.get("/api/health/ready")
async def readiness():
    global _readiness_checked, _readiness_storage
    checks = {"config": False, "database": False, "storage": False}
    try:
        config = validate_config(os.environ)
        checks["config"] = True
        if config["production"]:
            checks["transactions"] = False
            try:
                checks["transactions"] = await asyncio.wait_for(customer_transactions_supported(), 5)
            except Exception:
                pass
    except RuntimeError:
        pass
    try:
        await asyncio.wait_for(client.admin.command("ping"), 5)
        checks["database"] = True
    except Exception:
        pass
    async with _readiness_lock:
        if time.monotonic() - _readiness_checked >= 30:
            try:
                await run_in_threadpool(init_storage, True)
                _readiness_storage = bool(storage_key)
            except Exception:
                _readiness_storage = False
            _readiness_checked = time.monotonic()
        checks["storage"] = _readiness_storage
    ready = all(checks.values())
    return JSONResponse({"status": "ready" if ready else "unavailable", "checks": checks}, status_code=200 if ready else 503)

from player_controls import install as install_player_controls
install_player_controls(globals(), api_router)
from music_controls import install as install_music_controls
install_music_controls(globals(), api_router)
automation.install(globals(), api_router)
albums.install(globals(), api_router)
operations.install(globals(), api_router)
app.include_router(api_router)

app.add_middleware(UploadLimitMiddleware)
app.add_middleware(
    CORSMiddleware,
    # Panel and Player use explicit Bearer/X-Device-Key headers, not cookies.
    allow_credentials=False,
    allow_origins=deployment["cors"],
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["X-Total-Count", "X-Has-More", "X-Next-Offset"],
)

logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(name)s - %(levelname)s - %(message)s')
logger = logging.getLogger(__name__)

@app.on_event("shutdown")
async def shutdown_db_client():
    client.close()
