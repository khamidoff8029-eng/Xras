"""Seekable audio validation with bounded parser reads, including large tracks."""
import math
import struct

from mutagen.aac import AAC
from mutagen.mp3 import MPEGInfo
from mutagen.mp4 import MP4
from mutagen.oggopus import OggOpus
from mutagen.oggvorbis import OggVorbis
from mutagen.wave import WAVE

from track_metadata import MAX_TAG_BYTES, metadata


class BoundedAudioFile:
    def __init__(self, source):
        self.source = source
        self.remaining = 16 * 1024 * 1024

    def read(self, size=-1):
        if size < 0:
            # Ogg asks for read() after seeking near EOF. Resolve its bounded
            # tail length instead of allowing a whole large-file allocation.
            position = self.source.tell()
            self.source.seek(0, 2)
            size = max(0, self.source.tell() - position)
            self.source.seek(position)
        if size > 1024 * 1024 or size > self.remaining:
            raise ValueError("Audio parser read budget exceeded")
        result = self.source.read(size)
        self.remaining -= len(result)
        return result

    def seek(self, *args): return self.source.seek(*args)
    def tell(self): return self.source.tell()


def inspect_file(source, name, extension, size):
    if extension == "wav":
        source.seek(0)
        header = source.read(12)
        if len(header) != 12 or header[:4] != b"RIFF" or header[8:] != b"WAVE":
            raise ValueError("Invalid WAV header")
        end = struct.unpack_from("<I", header, 4)[0] + 8
        if end > size: raise ValueError("Truncated WAV container")
        offset, frames = 12, False
        for _ in range(4096):
            if offset + 8 > end: break
            source.seek(offset)
            chunk = source.read(8)
            if len(chunk) != 8: raise ValueError("Truncated WAV chunk")
            length = struct.unpack_from("<I", chunk, 4)[0]
            if offset + 8 + length > end: raise ValueError("Truncated WAV frames")
            if chunk[:4] == b"data" and length: frames = True
            offset += 8 + length + length % 2
        else: raise ValueError("Too many WAV chunks")
        if not frames: raise ValueError("Missing WAV frames")

    parsers = {"mp3": (MPEGInfo,), "wav": (WAVE,), "m4a": (MP4,),
               "ogg": (OggVorbis, OggOpus), "aac": (AAC,)}
    info = None
    for parser in parsers[extension]:
        source.seek(0)
        try:
            parsed = parser(BoundedAudioFile(source))
            candidate = parsed if extension == "mp3" else parsed.info
            if (math.isfinite(candidate.length) and candidate.length > 0
                    and candidate.channels > 0 and candidate.sample_rate > 0):
                info = candidate
                break
        except Exception:
            continue
    if info is None: raise ValueError("Invalid or over-budget audio content")
    # Optional ID3 parsing stays under the existing 1 MiB metadata budget.
    data = b""
    if extension == "mp3":
        source.seek(0)
        data = source.read(min(size, MAX_TAG_BYTES))
        if size > MAX_TAG_BYTES:
            source.seek(-128, 2)
            data += source.read(128)
    detected = metadata(data, name, extension, info)
    source.seek(0)
    return detected
