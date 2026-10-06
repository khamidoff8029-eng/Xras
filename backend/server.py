from dotenv import load_dotenv
load_dotenv()

from fastapi import FastAPI, APIRouter, HTTPException, Depends, Request, UploadFile, File, Form, Response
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
from io import BytesIO
from urllib.parse import unquote
from pymongo.errors import DuplicateKeyError, OperationFailure
from pymongo.read_concern import ReadConcern
from pymongo.write_concern import WriteConcern
from pymongo.read_preferences import ReadPreference
from mutagen.mp3 import MP3
from mutagen.wave import WAVE
from mutagen.mp4 import MP4
from mutagen.aac import AAC
from mutagen.oggvorbis import OggVorbis
from mutagen.oggopus import OggOpus
from datetime import datetime, timezone, timedelta
from pydantic import BaseModel, Field
from typing import List, Optional

mongo_url = os.environ['MONGO_URL']
client = AsyncIOMotorClient(mongo_url)
db = client[os.environ['DB_NAME']]

app = FastAPI(title="Xras API")
api_router = APIRouter(prefix="/api")

JWT_ALGORITHM = "HS256"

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
STORAGE_BASE = (os.environ.get("INTEGRATION_PROXY_URL") or "").strip() or "https://integrations.emergentagent.com"
STORAGE_URL = STORAGE_BASE.rstrip("/") + "/objstore/api/v1/storage"
EMERGENT_KEY = os.environ.get("EMERGENT_LLM_KEY")
APP_NAME = "xras"
storage_key = None

def init_storage(force: bool = False):
    global storage_key
    if storage_key and not force:
        return storage_key
    resp = requests.post(f"{STORAGE_URL}/init", json={"emergent_key": EMERGENT_KEY}, timeout=30)
    resp.raise_for_status()
    storage_key = resp.json()["storage_key"]
    return storage_key

def put_object(path: str, data: bytes, content_type: str) -> dict:
    validate_storage_path(path)
    key = init_storage()
    resp = requests.put(f"{STORAGE_URL}/objects/{path}", headers={"X-Storage-Key": key, "Content-Type": content_type}, data=data, timeout=120)
    if resp.status_code == 404:
        key = init_storage(force=True)
        resp = requests.put(f"{STORAGE_URL}/objects/{path}", headers={"X-Storage-Key": key, "Content-Type": content_type}, data=data, timeout=120)
    resp.raise_for_status()
    return resp.json()

def get_object(path: str):
    validate_storage_path(path)
    key = init_storage()
    resp = requests.get(f"{STORAGE_URL}/objects/{path}", headers={"X-Storage-Key": key}, timeout=60)
    if resp.status_code == 404:
        key = init_storage(force=True)
        resp = requests.get(f"{STORAGE_URL}/objects/{path}", headers={"X-Storage-Key": key}, timeout=60)
    resp.raise_for_status()
    return resp.content, resp.headers.get("Content-Type", "application/octet-stream")

ALLOWED_AUDIO_EXT = {"mp3", "wav", "m4a", "ogg", "aac"}
AUDIO_MIME = {"mp3": "audio/mpeg", "wav": "audio/wav", "m4a": "audio/mp4", "ogg": "audio/ogg", "aac": "audio/aac"}
MAX_AUDIO_BYTES = 25 * 1024 * 1024

def validate_storage_path(path: str):
    if not isinstance(path, str) or not path.startswith(f"{APP_NAME}/audio/"):
        raise HTTPException(status_code=400, detail="Geçersiz ses dosyası yolu")
    decoded = unquote(path)
    if decoded != path or "\\" in path or not re.fullmatch(r"[A-Za-z0-9_./-]+", path):
        raise HTTPException(status_code=400, detail="Geçersiz ses dosyası yolu")
    if any(part in ("", ".", "..") for part in path.split("/")):
        raise HTTPException(status_code=400, detail="Geçersiz ses dosyası yolu")

def validate_audio_content(data: bytes, ext: str):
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
                return
        except Exception:
            continue
    raise HTTPException(status_code=400, detail="Geçersiz veya desteklenmeyen ses içeriği")

async def save_audio_upload(file: UploadFile, customer_id: str, owner_type: str, owner_id: str) -> dict:
    name = file.filename or ""
    if not name or any(c in name for c in ("/", "\\", ":")) or any(ord(c) < 32 or ord(c) == 127 for c in name) or unquote(name) != name or name in (".", ".."):
        raise HTTPException(status_code=400, detail="Geçersiz dosya adı")
    ext = name.rsplit(".", 1)[-1].lower() if "." in name else ""
    if ext not in ALLOWED_AUDIO_EXT:
        raise HTTPException(status_code=400, detail="Desteklenmeyen dosya türü. MP3, WAV, M4A, OGG, AAC desteklenir.")
    data = await file.read(MAX_AUDIO_BYTES + 1)
    if not data:
        raise HTTPException(status_code=400, detail="Dosya boş")
    if len(data) > MAX_AUDIO_BYTES:
        raise HTTPException(status_code=400, detail="Dosya 25MB sınırını aşıyor")
    validate_audio_content(data, ext)
    path = f"{APP_NAME}/audio/{customer_id}/{uuid.uuid4().hex}.{ext}"
    validate_storage_path(path)
    result = put_object(path, data, AUDIO_MIME[ext])
    validate_storage_path(result["path"])
    if result["path"] != path:
        raise HTTPException(status_code=502, detail="Storage dosya yolu eşleşmedi")
    fdoc = {
        "id": secrets.token_hex(8), "storage_path": result["path"], "customer_id": customer_id,
        "owner_type": owner_type, "owner_id": owner_id, "original_filename": name,
        "content_type": AUDIO_MIME[ext], "size": result["size"], "is_deleted": False, "created_at": now_iso(),
    }
    try:
        await insert_customer_document("files", fdoc)
    except Exception:
        if owner_type == "announcement":
            try:
                await db.files.update_one({"id": fdoc["id"]}, {"$set": {"is_deleted": True}})
            except Exception:
                logging.getLogger(__name__).exception("Failed to clean up announcement upload file record")
        raise
    return {
        "storage_path": result["path"], "original_filename": name,
        "content_type": AUDIO_MIME[ext], "size": result["size"], "has_file": True,
    }

# ---------- device status ----------
OFFLINE_AFTER = int(os.environ.get("DEVICE_OFFLINE_SECONDS", "120"))

def effective_status(d: dict) -> str:
    if d.get("status") == "online":
        last = d.get("last_seen")
        if not last:
            return "offline"
        try:
            dt = datetime.fromisoformat(last)
        except Exception:
            return "offline"
        if (datetime.now(timezone.utc) - dt).total_seconds() > OFFLINE_AFTER:
            return "offline"
    return d.get("status", "offline")

async def refresh_device_statuses(query: dict):
    cutoff = (datetime.now(timezone.utc) - timedelta(seconds=OFFLINE_AFTER)).isoformat()
    await db.devices.update_many(
        {**query, "status": "online", "$or": [{"last_seen": {"$lt": cutoff}}, {"last_seen": None}]},
        {"$set": {"status": "offline"}},
    )

def create_access_token(user_id: str, email: str) -> str:
    payload = {"sub": user_id, "email": email, "type": "access",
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
        if payload.get("type") != "access":
            raise HTTPException(status_code=401, detail="Geçersiz token türü")
    except jwt.ExpiredSignatureError:
        raise HTTPException(status_code=401, detail="Oturum süresi doldu")
    except jwt.InvalidTokenError:
        raise HTTPException(status_code=401, detail="Geçersiz token")
    user = await db.users.find_one({"id": payload["sub"]}, {"_id": 0, "password_hash": 0})
    if not user or not user.get("active", True):
        raise HTTPException(status_code=401, detail="Kullanıcı bulunamadı veya pasif")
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

    doc = await db[collection].find_one({"id": doc_id}, {"_id": 0})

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
    count = await db[collection].count_documents({"id": {"$in": ids}, "customer_id": customer_id})
    if count != len(set(ids)):
        raise HTTPException(status_code=400, detail=f"Geçersiz {label} referansı")

async def require_customer(customer_id: str):
    if not await db.customers.find_one({"id": customer_id}, {"_id": 0, "id": 1}):
        raise HTTPException(status_code=404, detail="Müşteri bulunamadı")

async def customer_transactions_supported() -> bool:
    hello = await db.client.admin.command("hello")
    return hello.get("logicalSessionTimeoutMinutes") is not None and bool(
        hello.get("setName") or hello.get("msg") == "isdbgrid"
    )

async def lock_customer_for_write(customer_id: str, session):
    # All child inserts and customer deletion write the same parent inside their
    # transaction. A snapshot read alone would allow create/delete write skew.
    result = await db.customers.update_one(
        {"id": customer_id}, {"$inc": {"_integrity_revision": 1}}, session=session
    )
    if result.matched_count == 0:
        raise HTTPException(status_code=404, detail="Müşteri bulunamadı")

async def insert_customer_document(collection: str, doc: dict):
    if not await customer_transactions_supported():
        # Standalone deployments retain creates, but customer deletion is disabled.
        await require_customer(doc["customer_id"])
        return await getattr(db, collection).insert_one(dict(doc))

    async def insert(session):
        await lock_customer_for_write(doc["customer_id"], session)
        # PyMongo may add _id to its input; each transaction retry gets a fresh copy.
        return await getattr(db, collection).insert_one(dict(doc), session=session)

    return await run_customer_transaction(insert)

async def run_customer_transaction(callback):
    try:
        async with await db.client.start_session() as session:
            return await session.with_transaction(
                callback, read_concern=ReadConcern("snapshot"), write_concern=WriteConcern("majority"),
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
        await db[collection].update_many({"customer_id": customer_id, field: target_id}, [{"$set": {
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

class UserUpdateIn(BaseModel):
    name: Optional[str] = None
    active: Optional[bool] = None
    password: Optional[str] = None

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
    volume: int = 50
    activated: bool = False

class DeviceUpdateIn(BaseModel):
    name: Optional[str] = None
    branch_id: Optional[str] = None
    volume: Optional[int] = None
    activated: Optional[bool] = None
    current_playlist_id: Optional[str] = None

class TrackIn(BaseModel):
    title: str
    artist: Optional[str] = ""
    duration: Optional[str] = "0:00"
    file_url: Optional[str] = ""
    customer_id: Optional[str] = None

class PlaylistIn(BaseModel):
    name: str
    genre: Optional[str] = ""
    cover_hue: int = 210
    track_ids: List[str] = []
    active: bool = True
    customer_id: Optional[str] = None

class AnnouncementIn(BaseModel):
    name: str
    message_text: Optional[str] = ""
    duration: Optional[str] = "00:30"
    language: str = "TR"
    priority: int = 5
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
    if not user or not verify_password(payload.password, user["password_hash"]):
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
    token = create_access_token(user["id"], user["email"])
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
    online = await db.devices.count_documents({**q, "status": "online"})
    offline = await db.devices.count_documents({**q, "status": "offline"})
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

# ---------- customers (xras only) ----------

@api_router.get("/customers")
async def list_customers(user: dict = Depends(require_xras)):
    customers = await db.customers.find({}, {"_id": 0, "_integrity_revision": 0}).to_list(1000)
    for c in customers:
        c["branch_count"] = await db.branches.count_documents({"customer_id": c["id"]})
        c["device_count"] = await db.devices.count_documents({"customer_id": c["id"]})
        mgr = await db.users.find_one({"customer_id": c["id"], "role": "manager", "active": True}, {"_id": 0, "name": 1, "email": 1})
        c["manager_name"] = mgr["name"] if mgr else ""
        c["manager_email"] = mgr["email"] if mgr else ""
    return customers

@api_router.post("/customers", status_code=201)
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
        if await db.devices.find_one({"customer_id": cid}, {"_id": 0, "id": 1}, session=session):
            raise HTTPException(status_code=409, detail="Müşteriye atanmış cihaz var. Önce cihazı kaldırın.")
        await db.files.update_many({"customer_id": cid}, {"$set": {"is_deleted": True}}, session=session)
        await db.branches.delete_many({"customer_id": cid}, session=session)
        for collection in ("playlists", "tracks", "announcements", "schedules"):
            await db[collection].delete_many({"customer_id": cid}, session=session)
        managers = await db.users.find(
            {"customer_id": cid, "role": "manager"}, {"_id": 0, "email": 1}, session=session
        ).to_list(None)
        await db.login_attempts.delete_many({"identifier": {"$in": [u["email"] for u in managers]}}, session=session)
        await db.users.delete_many({"customer_id": cid, "role": "manager"}, session=session)
        await db.customers.delete_one({"id": cid}, session=session)
        return {"ok": True}

    return await run_customer_transaction(remove)

# ---------- users / managers (xras only) ----------

@api_router.get("/users")
async def list_users(user: dict = Depends(require_xras)):
    return await db.users.find({}, {"_id": 0, "password_hash": 0}).to_list(1000)

@api_router.post("/users/managers", status_code=201)
async def create_manager(body: ManagerIn, user: dict = Depends(require_xras)):
    email = body.email.strip().lower()
    if await db.users.find_one({"email": email}):
        raise HTTPException(status_code=409, detail="Bu e-posta zaten kayıtlı")
    customer = await db.customers.find_one({"id": body.customer_id}, {"_id": 0})
    if not customer:
        raise HTTPException(status_code=404, detail="Müşteri bulunamadı")
    doc = {
        "id": secrets.token_hex(8), "email": email, "name": body.name,
        "password_hash": hash_password(body.password), "role": "manager",
        "customer_id": body.customer_id, "active": True, "created_at": now_iso(),
    }
    await insert_customer_document("users", doc)
    doc.pop("_id", None); doc.pop("password_hash", None)
    return doc

@api_router.patch("/users/{uid}")
async def update_user(uid: str, body: UserUpdateIn, user: dict = Depends(require_xras)):
    upd = {k: v for k, v in body.model_dump(exclude_unset=True).items() if v is not None}
    if "password" in upd:
        upd["password_hash"] = hash_password(upd.pop("password"))
    if not upd:
        raise HTTPException(status_code=400, detail="Güncellenecek alan yok")
    res = await db.users.update_one({"id": uid}, {"$set": upd})
    if res.matched_count == 0:
        raise HTTPException(status_code=404, detail="Kullanıcı bulunamadı")
    return await db.users.find_one({"id": uid}, {"_id": 0, "password_hash": 0})

# ---------- branches ----------

@api_router.get("/branches")
async def list_branches(customer_id: Optional[str] = None, user: dict = Depends(get_current_user)):
    q = tenant_query(user, {"customer_id": customer_id} if (user["role"] == "xras" and customer_id) else {})
    branches = await db.branches.find(q, {"_id": 0}).to_list(1000)

    for b in branches:
        b["device"] = await db.devices.find_one(
            {"branch_id": b["id"]},
            {"_id": 0, "id": 1, "status": 1, "name": 1}
        )

        cust = await db.customers.find_one(
            {"id": b["customer_id"]},
            {"_id": 0, "name": 1, "active": 1}
        )

        b["customer_name"] = cust["name"] if cust else ""

        customer_active = bool(cust and cust.get("active", True))
        branch_active = b.get("active", True)

        b["effective_active"] = customer_active and branch_active

    return branches

@api_router.post("/branches", status_code=201)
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
async def update_branch(bid: str, body: BranchUpdateIn, user: dict = Depends(get_current_user)):
    doc = await get_tenant_doc("branches", bid, user)
    upd = body.model_dump(exclude={"customer_id"}, exclude_unset=True)

    if user["role"] != "xras":
        upd.pop("active", None)

    await db.branches.update_one({"id": doc["id"]}, {"$set": upd})
    return await db.branches.find_one({"id": doc["id"]}, {"_id": 0})

@api_router.delete("/branches/{bid}")
async def delete_branch(bid: str, user: dict = Depends(get_current_user)):
    doc = await get_tenant_doc("branches", bid, user)
    device = await db.devices.find_one({"branch_id": doc["id"]}, {"_id": 0})
    if device:
        raise HTTPException(status_code=409, detail="Şubeye atanmış cihaz var. Önce cihazı kaldırın.")
    await remove_target_reference(doc["customer_id"], "target_branch_ids", doc["id"])
    await db.branches.delete_one({"id": doc["id"]})
    return {"ok": True}

# ---------- devices ----------

@api_router.get("/devices")
async def list_devices(customer_id: Optional[str] = None, user: dict = Depends(get_current_user)):
    q = tenant_query(user, {"customer_id": customer_id} if (user["role"] == "xras" and customer_id) else {})
    await refresh_device_statuses(q)
    devices = await db.devices.find(q, {"_id": 0, "api_key": 0}).to_list(1000)
    for d in devices:
        d["status"] = effective_status(d)
        br = await db.branches.find_one({"id": d.get("branch_id"), "customer_id": d["customer_id"]}, {"_id": 0, "name": 1})
        d["branch_name"] = br["name"] if br else "—"
        pl = await db.playlists.find_one({"id": d.get("current_playlist_id"), "customer_id": d["customer_id"]}, {"_id": 0, "name": 1})
        d["current_playlist"] = pl["name"] if pl else "—"
    return devices

@api_router.post("/devices", status_code=201)
async def create_device(body: DeviceIn, user: dict = Depends(get_current_user)):
    cid = resolve_customer_id(user, body.customer_id)
    await require_customer(cid)
    if body.branch_id:
        br = await db.branches.find_one({"id": body.branch_id, "customer_id": cid}, {"_id": 0})
        if not br:
            raise HTTPException(status_code=400, detail="Geçersiz şube")
        if await db.devices.find_one({"branch_id": body.branch_id}):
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
async def update_device(did: str, body: DeviceUpdateIn, user: dict = Depends(get_current_user)):
    doc = await get_tenant_doc("devices", did, user)
    upd = {k: v for k, v in body.model_dump(exclude_unset=True).items()
           if v is not None or k in ("branch_id", "current_playlist_id")}
    for field in ("branch_id", "current_playlist_id"):
        if field in upd and not upd[field]:
            upd[field] = None
    if "branch_id" in upd and upd["branch_id"]:
        br = await db.branches.find_one({"id": upd["branch_id"], "customer_id": doc["customer_id"]}, {"_id": 0})
        if not br:
            raise HTTPException(status_code=400, detail="Geçersiz şube")
        existing = await db.devices.find_one({"branch_id": upd["branch_id"], "id": {"$ne": did}})
        if existing:
            raise HTTPException(status_code=409, detail="Bu şubeye zaten cihaz atanmış")
    if upd.get("current_playlist_id"):
        await verify_customer_refs("playlists", doc["customer_id"], [upd["current_playlist_id"]], "çalma listesi")
    if "volume" in upd and not (0 <= upd["volume"] <= 100):
        raise HTTPException(status_code=400, detail="Ses 0-100 arasında olmalı")
    try:
        await db.devices.update_one({"id": did}, {"$set": upd})
    except DuplicateKeyError:
        raise HTTPException(status_code=409, detail="Bu şubeye zaten cihaz atanmış")
    return await db.devices.find_one({"id": did}, {"_id": 0, "api_key": 0})

@api_router.post("/devices/{did}/rotate-key")
async def rotate_device_key(did: str, user: dict = Depends(get_current_user)):
    doc = await get_tenant_doc("devices", did, user)
    new_key = "xpk_" + secrets.token_hex(20)
    await db.devices.update_one({"id": doc["id"]}, {"$set": {"api_key": new_key}})
    return {"id": doc["id"], "api_key": new_key}

@api_router.delete("/devices/{did}")
async def delete_device(did: str, user: dict = Depends(get_current_user)):
    doc = await get_tenant_doc("devices", did, user)
    await remove_target_reference(doc["customer_id"], "target_device_ids", doc["id"])
    await db.devices.delete_one({"id": doc["id"]})
    return {"ok": True}

# ---------- tracks ----------

@api_router.get("/tracks")
async def list_tracks(customer_id: Optional[str] = None, user: dict = Depends(get_current_user)):
    q = tenant_query(user, {"customer_id": customer_id} if (user["role"] == "xras" and customer_id) else {})
    return await db.tracks.find(q, {"_id": 0}).to_list(2000)

@api_router.post("/tracks", status_code=201)
async def create_track(body: TrackIn, user: dict = Depends(get_current_user)):
    cid = resolve_customer_id(user, body.customer_id)
    await require_customer(cid)
    doc = {"id": secrets.token_hex(8), "customer_id": cid, **body.model_dump(exclude={"customer_id"}), "created_at": now_iso()}
    await insert_customer_document("tracks", doc)
    doc.pop("_id", None)
    return doc

@api_router.post("/tracks/upload", status_code=201)
async def upload_track(
    file: UploadFile = File(...),
    title: str = Form(""),
    artist: str = Form(""),
    duration: str = Form("0:00"),
    customer_id: str = Form(""),
    user: dict = Depends(get_current_user),
):
    cid = resolve_customer_id(user, customer_id or None)
    await require_customer(cid)
    tid = secrets.token_hex(8)
    meta = await save_audio_upload(file, cid, "track", tid)
    doc = {
        "id": tid, "customer_id": cid, "title": title or meta["original_filename"],
        "artist": artist, "duration": duration, **meta, "created_at": now_iso(),
    }
    try:
        await insert_customer_document("tracks", doc)
    except Exception:
        try:
            if not await db.tracks.find_one({"id": tid}, {"_id": 0, "id": 1}):
                await db.files.update_many({"owner_type": "track", "owner_id": tid, "customer_id": cid},
                                           {"$set": {"is_deleted": True}})
        except Exception:
            logging.getLogger(__name__).exception("Failed to clean up track upload")
        raise
    doc.pop("_id", None)
    return doc

@api_router.delete("/tracks/{tid}")
async def delete_track(tid: str, user: dict = Depends(get_current_user)):
    doc = await get_tenant_doc("tracks", tid, user)
    await db.files.update_many({"owner_type": "track", "owner_id": tid}, {"$set": {"is_deleted": True}})
    await db.tracks.delete_one({"id": doc["id"]})
    await db.playlists.update_many({"customer_id": doc["customer_id"]}, {"$pull": {"track_ids": tid}})
    return {"ok": True}

# ---------- playlists ----------

@api_router.get("/playlists")
async def list_playlists(customer_id: Optional[str] = None, user: dict = Depends(get_current_user)):
    q = tenant_query(user, {"customer_id": customer_id} if (user["role"] == "xras" and customer_id) else {})
    playlists = await db.playlists.find(q, {"_id": 0}).to_list(1000)
    for p in playlists:
        p["track_count"] = len(p.get("track_ids", []))
    return playlists

@api_router.get("/playlists/{pid}")
async def get_playlist(pid: str, user: dict = Depends(get_current_user)):
    doc = await get_tenant_doc("playlists", pid, user)
    track_ids = doc.get("track_ids", [])
    tracks = await db.tracks.find({"id": {"$in": track_ids}, "customer_id": doc["customer_id"]}, {"_id": 0}).to_list(2000)
    order = {tid: i for i, tid in enumerate(track_ids)}
    doc["tracks"] = sorted(tracks, key=lambda t: order.get(t["id"], 999))
    doc["track_count"] = len(track_ids)
    return doc

@api_router.post("/playlists", status_code=201)
async def create_playlist(body: PlaylistIn, user: dict = Depends(get_current_user)):
    cid = resolve_customer_id(user, body.customer_id)
    await verify_customer_refs("tracks", cid, body.track_ids, "parça")
    doc = {"id": secrets.token_hex(8), "customer_id": cid, **body.model_dump(exclude={"customer_id"}), "created_at": now_iso()}
    await insert_customer_document("playlists", doc)
    doc.pop("_id", None)
    return doc

@api_router.patch("/playlists/{pid}")
async def update_playlist(pid: str, body: PlaylistUpdateIn, user: dict = Depends(get_current_user)):
    doc = await get_tenant_doc("playlists", pid, user)
    upd = body.model_dump(exclude={"customer_id"}, exclude_unset=True)
    if "track_ids" in upd:
        await verify_customer_refs("tracks", doc["customer_id"], upd["track_ids"], "parça")
    await db.playlists.update_one({"id": doc["id"]}, {"$set": upd})
    return await db.playlists.find_one({"id": doc["id"]}, {"_id": 0})

@api_router.delete("/playlists/{pid}")
async def delete_playlist(pid: str, user: dict = Depends(get_current_user)):
    doc = await get_tenant_doc("playlists", pid, user)
    await db.playlists.delete_one({"id": doc["id"]})
    await db.devices.update_many({"current_playlist_id": pid}, {"$set": {"current_playlist_id": None}})
    await db.schedules.delete_many({"ref_id": pid, "type": "playlist"})
    return {"ok": True}

# ---------- announcements ----------

@api_router.get("/announcements")
async def list_announcements(customer_id: Optional[str] = None, user: dict = Depends(get_current_user)):
    q = tenant_query(user, {"customer_id": customer_id} if (user["role"] == "xras" and customer_id) else {})
    return await db.announcements.find(q, {"_id": 0}).to_list(1000)

@api_router.post("/announcements", status_code=201)
async def create_announcement(body: AnnouncementIn, user: dict = Depends(get_current_user)):
    cid = resolve_customer_id(user, body.customer_id)
    await verify_target_refs(user, cid, body.target_branch_ids, body.target_device_ids)
    doc = {"id": secrets.token_hex(8), "customer_id": cid, **body.model_dump(exclude={"customer_id"}), "created_at": now_iso()}
    await insert_customer_document("announcements", doc)
    doc.pop("_id", None)
    return doc

@api_router.post("/announcements/{aid}/audio")
async def upload_announcement_audio(aid: str, file: UploadFile = File(...), user: dict = Depends(get_current_user)):
    doc = await get_tenant_doc("announcements", aid, user)
    old_files = await db.files.find(
        {"owner_type": "announcement", "owner_id": aid, "is_deleted": False}, {"_id": 0, "id": 1}
    ).to_list(None)
    meta = await save_audio_upload(file, doc["customer_id"], "announcement", aid)
    try:
        result = await db.announcements.update_one(
            {"id": aid, "storage_path": doc.get("storage_path")}, {"$set": meta}
        )
        if result.matched_count == 0:
            raise HTTPException(status_code=409, detail="Anons sesi değişti; tekrar deneyin")
    except Exception:
        # A write timeout can occur after MongoDB has committed. Never retire a
        # new file unless a fresh read confirms the announcement does not use it.
        try:
            current = await db.announcements.find_one({"id": aid}, {"_id": 0, "storage_path": 1})
            if not current or current.get("storage_path") != meta["storage_path"]:
                await db.files.update_many(
                    {"owner_type": "announcement", "owner_id": aid, "storage_path": meta["storage_path"]},
                    {"$set": {"is_deleted": True}},
                )
        except Exception:
            logging.getLogger(__name__).exception("Failed to clean up announcement replacement")
        raise
    if old_files:
        try:
            await db.files.update_many(
                {"id": {"$in": [f["id"] for f in old_files]}}, {"$set": {"is_deleted": True}}
            )
        except Exception:
            logging.getLogger(__name__).exception("Failed to retire old announcement file records")
    return await db.announcements.find_one({"id": aid}, {"_id": 0})

@api_router.patch("/announcements/{aid}")
async def update_announcement(aid: str, body: AnnouncementUpdateIn, user: dict = Depends(get_current_user)):
    doc = await get_tenant_doc("announcements", aid, user)
    upd = body.model_dump(exclude={"customer_id"}, exclude_unset=True)
    if "target_branch_ids" in upd or "target_device_ids" in upd:
        await verify_target_refs(user, doc["customer_id"], upd.get("target_branch_ids", []), upd.get("target_device_ids", []))
    await db.announcements.update_one({"id": doc["id"]}, {"$set": upd})
    return await db.announcements.find_one({"id": doc["id"]}, {"_id": 0})

@api_router.delete("/announcements/{aid}")
async def delete_announcement(aid: str, user: dict = Depends(get_current_user)):
    doc = await get_tenant_doc("announcements", aid, user)
    await db.files.update_many({"owner_type": "announcement", "owner_id": aid}, {"$set": {"is_deleted": True}})
    await db.announcements.delete_one({"id": doc["id"]})
    await db.schedules.delete_many({"ref_id": aid, "type": "announcement"})
    return {"ok": True}

# ---------- schedules ----------

@api_router.get("/schedules")
async def list_schedules(customer_id: Optional[str] = None, user: dict = Depends(get_current_user)):
    q = tenant_query(user, {"customer_id": customer_id} if (user["role"] == "xras" and customer_id) else {})
    return await db.schedules.find(q, {"_id": 0}).to_list(1000)

@api_router.post("/schedules", status_code=201)
async def create_schedule(body: ScheduleIn, user: dict = Depends(get_current_user)):
    cid = resolve_customer_id(user, body.customer_id)
    await verify_schedule_ref(cid, body.type, body.ref_id)
    await verify_target_refs(user, cid, body.target_branch_ids, body.target_device_ids)
    doc = {"id": secrets.token_hex(8), "customer_id": cid, **body.model_dump(exclude={"customer_id"}), "created_at": now_iso()}
    await insert_customer_document("schedules", doc)
    doc.pop("_id", None)
    return doc

@api_router.patch("/schedules/{sid}")
async def update_schedule(sid: str, body: ScheduleUpdateIn, user: dict = Depends(get_current_user)):
    doc = await get_tenant_doc("schedules", sid, user)
    upd = body.model_dump(exclude={"customer_id"}, exclude_unset=True)
    if "type" in upd or "ref_id" in upd:
        await verify_schedule_ref(doc["customer_id"], upd.get("type", doc["type"]), upd.get("ref_id", doc["ref_id"]))
    if "target_branch_ids" in upd or "target_device_ids" in upd:
        await verify_target_refs(user, doc["customer_id"], upd.get("target_branch_ids", []), upd.get("target_device_ids", []))
    await db.schedules.update_one({"id": doc["id"]}, {"$set": upd})
    return await db.schedules.find_one({"id": doc["id"]}, {"_id": 0})

@api_router.delete("/schedules/{sid}")
async def delete_schedule(sid: str, user: dict = Depends(get_current_user)):
    doc = await get_tenant_doc("schedules", sid, user)
    await db.schedules.delete_one({"id": doc["id"]})
    return {"ok": True}

# ---------- audio streaming ----------

async def require_active_device_scope(device: dict):
    customer = await db.customers.find_one({"id": device["customer_id"]}, {"_id": 0, "id": 1, "active": 1})
    if not customer or not customer.get("active", True):
        raise HTTPException(status_code=403, detail="Müşteri aktif değil")
    if device.get("branch_id"):
        branch = await db.branches.find_one(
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
    data, ct = get_object(doc["storage_path"])
    return Response(content=data, media_type=doc.get("content_type") or ct)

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
    body = await request.json() if request.headers.get("content-type", "").startswith("application/json") else {}
    await db.devices.update_one({"id": device["id"]}, {"$set": {
        "status": "online", "last_seen": now_iso(),
        "ip": body.get("ip", device.get("ip", "")),
        "version": body.get("version", device.get("version", "")),
    }})
    return {"ok": True, "server_time": now_iso()}

@api_router.get("/player/config")
async def player_config(device: dict = Depends(get_device_by_key)):
    playlist = None
    if device.get("current_playlist_id"):
        playlist = await db.playlists.find_one({"id": device["current_playlist_id"], "customer_id": device["customer_id"]}, {"_id": 0})
        if playlist and not playlist.get("active"):
            playlist = None
    return {
        "device_id": device["id"], "name": device["name"],
        "volume": device.get("volume", 50), "current_playlist_id": playlist["id"] if playlist else None,
        "playlist": playlist,
    }

@api_router.get("/player/playlist")
async def player_playlist(device: dict = Depends(get_device_by_key)):
    if not device.get("current_playlist_id"):
        return {"playlist": None, "tracks": []}
    pl = await db.playlists.find_one({"id": device["current_playlist_id"], "customer_id": device["customer_id"]}, {"_id": 0})
    if not pl or not pl.get("active"):
        return {"playlist": None, "tracks": []}
    track_ids = pl.get("track_ids", [])
    tracks = await db.tracks.find({"id": {"$in": track_ids}, "customer_id": device["customer_id"]}, {"_id": 0}).to_list(2000)
    order = {tid: i for i, tid in enumerate(track_ids)}
    out = []
    for t in sorted(tracks, key=lambda t: order.get(t["id"], 999)):
        t["stream_url"] = f"/api/audio/track/{t['id']}" if t.get("has_file") else None
        out.append(t)
    return {"playlist": pl, "tracks": out}

@api_router.get("/player/announcements")
async def player_announcements(device: dict = Depends(get_device_by_key)):
    anns = await db.announcements.find(
        {"customer_id": device["customer_id"], "active": True,
         **device_target_query(device)},
        {"_id": 0},
    ).to_list(500)
    for a in anns:
        a["stream_url"] = f"/api/audio/announcement/{a['id']}" if a.get("has_file") else None
        a["schedules"] = await db.schedules.find(
            {"customer_id": device["customer_id"], "type": "announcement", "ref_id": a["id"], "active": True,
             **device_target_query(device)},
            {"_id": 0, "start_time": 1, "end_time": 1, "days": 1, "date": 1},
        ).to_list(50)
    return {"announcements": anns}

@api_router.get("/")
async def root():
    return {"message": "Xras API is running", "version": "1.0.0"}

# ---------- seeding ----------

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

    admin_email = os.environ["ADMIN_EMAIL"].strip().lower()
    existing = await db.users.find_one({"email": admin_email})
    if not existing:
        admin_pass = os.environ["ADMIN_PASSWORD"]
        if not admin_email or not admin_pass.strip():
            raise RuntimeError("Initial admin credentials must not be empty")
        try:
            await db.users.insert_one({
                "id": secrets.token_hex(8), "email": admin_email, "name": "Xras Yönetici",
                "password_hash": hash_password(admin_pass), "role": "xras",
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
        {"id": "u_ahmet", "email": "ahmet@kahvedunyasi.com", "name": "Ahmet Yıldız", "password_hash": hash_password(kahve_pw), "role": "manager", "customer_id": "c_kahve", "active": True, "created_at": now_iso()},
        {"id": "u_ceren", "email": "ceren@mavi.com", "name": "Ceren Aksoy", "password_hash": hash_password(mavi_pw), "role": "manager", "customer_id": "c_mavi", "active": True, "created_at": now_iso()},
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
    try:
        init_storage()
        logger.info("Object storage initialized")
    except Exception as e:
        logger.error(f"Storage init failed: {e}")
    await seed()

app.include_router(api_router)

app.add_middleware(
    CORSMiddleware,
    allow_credentials=True,
    allow_origins=os.environ.get('CORS_ORIGINS', '*').split(','),
    allow_methods=["*"],
    allow_headers=["*"],
)

logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(name)s - %(levelname)s - %(message)s')
logger = logging.getLogger(__name__)

@app.on_event("shutdown")
async def shutdown_db_client():
    client.close()
