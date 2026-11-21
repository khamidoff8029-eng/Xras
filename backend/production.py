
"""Deployment validation and bounded upload parsing; contains no credentials."""
import asyncio
from pathlib import Path
import re
from urllib.parse import urlsplit

from fastapi import HTTPException
from fastapi.routing import APIRoute
from starlette.responses import JSONResponse
from starlette.formparsers import MultiPartException
from starlette.exceptions import HTTPException as StarletteHTTPException

MAX_UPLOAD_BODY = 26 * 1024 * 1024
UPLOAD_SECONDS = 60
MAX_MUSIC_UPLOAD_BODY = 501 * 1024 * 1024
MUSIC_UPLOAD_SECONDS = 900


def http_origin(value, production=False):
    try:
        url = urlsplit(value)
        port = url.port
        if (
            url.scheme not in ("http", "https")
            or not url.hostname
            or "*" in url.hostname
            or url.username
            or url.password
            or url.query
            or url.fragment
            or url.path not in ("", "/")
        ):
            return False
        if production and url.scheme != "https":
            return False
        return port is None or 0 < port < 65536
    except ValueError:
        return False


def validate_config(env):
    mode = env.get(
        "XRAS_ENV",
        "production" if env.get("RENDER") == "true" else "development",
    )
    if mode not in ("development", "test", "production"):
        raise RuntimeError(
            "XRAS_ENV must be development, test or production"
        )

    production = mode == "production"
    mongo = env.get("MONGO_URL", "").strip()
    database = env.get("DB_NAME", "").strip()

    if not mongo or not mongo.startswith(
        ("mongodb://", "mongodb+srv://")
    ):
        raise RuntimeError("MONGO_URL must be a valid MongoDB connection URI")

    if not database or re.search(r'[/\\. "$*<>:|?]', database):
        raise RuntimeError("DB_NAME is missing or invalid")

    secret = env.get("JWT_SECRET", "")
    if production and (
        len(secret.encode("utf-8")) < 32
        or not secret.strip()
        or len(set(secret)) < 8
        or secret.lower().startswith(
            ("changeme", "your-secret", "replace-me")
        )
    ):
        raise RuntimeError(
            "JWT_SECRET must be a non-placeholder secret of at least 32 bytes"
        )

    cors = [
        origin.strip().rstrip("/")
        for origin in env.get("CORS_ORIGINS", "").split(",")
        if origin.strip()
    ]

    if not cors and not production:
        cors = [
            "http://localhost:3000",
            "http://127.0.0.1:3000",
        ]

    if not cors or any(
        not http_origin(origin, production) for origin in cors
    ):
        raise RuntimeError(
            "CORS_ORIGINS must contain explicit allowed origins; "
            "production requires HTTPS"
        )

    storage_mode = env.get("XRAS_STORAGE_BACKEND", "emergent")
    if storage_mode not in ("local", "emergent"):
        raise RuntimeError("Invalid storage backend")
    if storage_mode == "local":
        local_root = env.get("XRAS_LOCAL_MUSIC_DIR", "")
        if not local_root or not Path(local_root).is_absolute():
            raise RuntimeError("XRAS_LOCAL_MUSIC_DIR must be an absolute path")
        return {"production": production, "cors": cors, "storage": "", "storage_mode": "local"}

    storage = (
        env.get("INTEGRATION_PROXY_URL")
        or "https://integrations.emergentagent.com"
    ).strip().rstrip("/")

    if not http_origin(storage, production):
        raise RuntimeError(
            "INTEGRATION_PROXY_URL must be a valid origin; "
            "production requires HTTPS"
        )

    if production and not env.get("EMERGENT_LLM_KEY", "").strip():
        raise RuntimeError(
            "Object storage initialization credential is missing"
        )

    return {
        "production": production,
        "cors": cors,
        "storage": storage,
        "storage_mode": storage_mode,
    }


class UploadRoute(APIRoute):
    def get_route_handler(self):
        handler = super().get_route_handler()

        upload = (
            self.path in (
                "/api/tracks/upload",
                "/api/tracks/metadata",
            )
            or (
                self.path.startswith("/api/announcements/")
                and self.path.endswith("/audio")
            )
        )

        if not upload:
            return handler

        async def bounded_form(request):
            content_type = request.headers.get(
                "content-type", ""
            ).split(";", 1)[0].strip().lower()

            if content_type != "multipart/form-data":
                raise HTTPException(
                    status_code=415,
                    detail="Upload requires multipart/form-data",
                )

            try:
                async with request.form(
                    max_files=1,
                    max_fields=16,
                    max_part_size=64 * 1024,
                ):
                    return await handler(request)

            except StarletteHTTPException:
                error = request.scope.get("xras_upload_error")
                if error:
                    code, detail = error
                    raise HTTPException(
                        status_code=code,
                        detail=detail,
                    ) from None
                raise

        return bounded_form


class UploadLimitMiddleware:
    def __init__(
        self,
        app,
        max_bytes=MAX_UPLOAD_BODY,
        seconds=UPLOAD_SECONDS,
    ):
        self.app = app
        self.max_bytes = max_bytes
        self.seconds = seconds
        self.active_large_uploads = 0

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)

        headers = dict(scope.get("headers", []))
        content_type = headers.get(
            b"content-type", b""
        ).lower()

        is_progress = scope.get("path") == "/api/player/music-command/poll"
        if not content_type.startswith(b"multipart/form-data") and not is_progress:
            return await self.app(scope, receive, send)

        path = scope.get("path", "")
        is_music_upload = path == "/api/tracks/upload"

        if is_progress:
            max_bytes, seconds = 4096, 5
        elif is_music_upload:
            max_bytes = MAX_MUSIC_UPLOAD_BODY
            seconds = MUSIC_UPLOAD_SECONDS

            # Respect stricter limits when explicitly configured.
            if self.max_bytes != MAX_UPLOAD_BODY:
                max_bytes = min(max_bytes, self.max_bytes)

            if self.seconds != UPLOAD_SECONDS:
                seconds = min(seconds, self.seconds)
        else:
            max_bytes = self.max_bytes
            seconds = self.seconds

        limit_message = (
            "Progress request exceeds 4096 bytes" if is_progress else f"Upload request exceeds {max_bytes // (1024 * 1024)} MiB"
        )

        length = headers.get(b"content-length")

        if length is not None:
            try:
                declared = int(length)
                if declared < 0:
                    raise ValueError
            except ValueError:
                return await JSONResponse(
                    {"detail": "Invalid Content-Length"},
                    status_code=400,
                )(scope, receive, send)

            if declared > max_bytes:
                return await JSONResponse(
                    {"detail": limit_message},
                    status_code=413,
                )(scope, receive, send)

        deadline = asyncio.get_running_loop().time() + seconds
        total = 0

        async def bounded_receive():
            nonlocal total

            def reject(code, detail):
                scope["xras_upload_error"] = (
                    code, detail
                )
                raise MultiPartException(detail)

            remaining = (
                deadline - asyncio.get_running_loop().time()
            )

            if remaining <= 0:
                reject(408, "Upload body timeout")

            try:
                message = await asyncio.wait_for(
                    receive(), remaining
                )
            except asyncio.TimeoutError:
                reject(408, "Upload body timeout")

            total += len(message.get("body", b""))
            if message["type"] == "http.disconnect":
                reject(400, "Upload interrupted")

            if total > max_bytes:
                reject(413, limit_message)

            return message

        large = is_music_upload and (length is None or declared > MAX_UPLOAD_BODY)
        if large and self.active_large_uploads >= 1:
            return await JSONResponse({"detail": "Büyük müzik yüklemesi sürüyor; tamamlanınca tekrar deneyin."},
                                      status_code=429, headers={"Retry-After": "3"})(scope, receive, send)
        if large:
            self.active_large_uploads += 1
        try:
            await self.app(scope, bounded_receive, send)
        finally:
            if large:
                self.active_large_uploads -= 1
