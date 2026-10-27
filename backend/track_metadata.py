"""Bounded display metadata; never evaluates tags or uses them as paths."""
from io import BytesIO
import math
import re
import unicodedata
from typing import Optional
from mutagen.id3 import ID3
from mutagen.mp3 import MPEGInfo
from pydantic import BaseModel, ConfigDict, StrictStr, Field, field_validator

MAX_TAG_BYTES = 1024 * 1024
MAX_TEXT = 120


def text(value):
    value = unicodedata.normalize("NFC", str(value or ""))
    return " ".join("".join(c for c in value if unicodedata.category(c) not in ("Cc", "Cf")).split())[:MAX_TEXT]


def filename_title(name):
    stem = re.split(r"[/\\]", name or "")[-1].rsplit(".", 1)[0]
    return text(re.sub(r"[_]+", " ", stem)) or "İsimsiz parça"


def mp3_info(data):
    # MPEG parsing does not decode ID3 frames/artwork. Damaged metadata must
    # not prevent otherwise valid MPEG frames from being played.
    try:
        return MPEGInfo(BytesIO(data))
    except Exception:
        if not data.startswith(b"ID3"): raise
        return MPEGInfo(BytesIO(data), offset=10)


def metadata(data, name, ext, info):
    result = {"title": filename_title(name), "artist": "", "album": ""}
    if ext == "mp3":
        try:
            header = data[:10]
            if header[:3] == b"ID3" and len(header) == 10 and not any(b & 128 for b in header[6:10]):
                size = 10 + sum(b << shift for b, shift in zip(header[6:10], (21, 14, 7, 0)))
                if size <= min(len(data), MAX_TAG_BYTES):
                    tags = ID3(BytesIO(data[:size]))
                    for field, key in (("title", "TIT2"), ("artist", "TPE1"), ("album", "TALB")):
                        frame = tags.get(key)
                        values = getattr(frame, "text", [])
                        value = text(values[0]) if values else ""
                        if value: result[field] = value
            elif data[-128:-125] == b"TAG":
                for field, start, end in (("title", 3, 33), ("artist", 33, 63), ("album", 63, 93)):
                    value = text(data[-128:][start:end].decode("latin1").strip("\x00 "))
                    if value: result[field] = value
        except Exception:
            pass  # Tags are optional; actual audio validation is separate.
    length = float(info.length)
    if not math.isfinite(length) or length <= 0: raise ValueError("Invalid duration")
    seconds = max(1, round(length))
    result["duration_seconds"] = round(length, 3)
    result["duration"] = (f"{seconds // 3600}:{seconds // 60 % 60:02}:{seconds % 60:02}" if seconds >= 3600
                          else f"{seconds // 60}:{seconds % 60:02}")
    return result


class TrackMetadataUpdate(BaseModel):
    album_id: Optional[StrictStr] = Field(default=None, max_length=64, pattern=r"^[A-Za-z0-9_-]+$")
    model_config = ConfigDict(extra="forbid")
    title: Optional[StrictStr] = Field(default=None, min_length=1, max_length=MAX_TEXT)
    artist: Optional[StrictStr] = Field(default=None, max_length=MAX_TEXT)
    album: Optional[StrictStr] = Field(default=None, max_length=MAX_TEXT)

    @field_validator("title", "artist", "album")
    @classmethod
    def display_text(cls, value, info):
        if value is None: raise ValueError("Metin gerekli")
        if any(unicodedata.category(c) in ("Cc", "Cf") for c in value): raise ValueError("Kontrol karakteri kullanılamaz")
        value = value.strip()
        if info.field_name == "title" and not value: raise ValueError("Parça adı gerekli")
        return value
