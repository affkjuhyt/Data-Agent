"""What a document file is, by its content first and its name second (DI-10, DOCUMENT_INTELLIGENCE_SPEC §2.2).

An extension says what a file claims to be; its first bytes say what it is. `detect` reads the
magic of a PDF, an image or a recording, the central directory of a zip (word/document.xml is a
DOCX, xl/workbook.xml an XLSX), the start of an HTML page, and only then falls back to the
extension (plain text, Markdown, email). A recording and a video are both `audio` (DA-15): a
video is read for its sound. A kind the platform does not read (PowerPoint, Outlook .msg, legacy
.doc and .xls) is `Unsupported`, answered 415 at upload rather than accepted and failed later. A file whose extension names another kind than its content is read as its
content says, and the mismatch is reported (a field_mismatch issue).

Standard library only: the api checks an upload with it, the worker reads with it.
"""

from __future__ import annotations

import io
import os
import struct
from dataclasses import dataclass
from typing import BinaryIO

# The bytes read to decide. A zip's central directory sits at its end: it is read by seeking to
# its end record (_zip_kind), never by loading the whole upload.
HEAD_BYTES = 8192

_MAGIC: tuple[tuple[bytes, str], ...] = (
    (b"%PDF-", "pdf"),
    (b"\x89PNG\r\n\x1a\n", "image"),
    (b"\xff\xd8\xff", "image"),
    (b"II*\x00", "image"),
    (b"MM\x00*", "image"),
)
# Old Office binaries (.doc, .xls, .ppt, .msg) are OLE compound files: none is read.
_OLE = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"

BY_EXTENSION: dict[str, str] = {
    ".pdf": "pdf",
    ".png": "image",
    ".jpg": "image",
    ".jpeg": "image",
    ".tif": "image",
    ".tiff": "image",
    ".webp": "image",
    ".docx": "docx",
    ".xlsx": "xlsx",
    ".html": "html",
    ".htm": "html",
    ".txt": "text",
    ".md": "text",
    ".eml": "email",
    # DA-15: recordings, and videos read for their sound.
    ".mp3": "audio",
    ".wav": "audio",
    ".m4a": "audio",
    ".aac": "audio",
    ".ogg": "audio",
    ".oga": "audio",
    ".opus": "audio",
    ".flac": "audio",
    ".mp4": "audio",
    ".mov": "audio",
    ".webm": "audio",
    ".mkv": "audio",
}
# Named here so the answer says which kind it is rather than "unknown".
UNSUPPORTED_EXTENSIONS = frozenset({".pptx", ".ppt", ".msg", ".doc", ".xls", ".zip"})


@dataclass(frozen=True)
class Detected:
    media: str
    # What the name claimed when it differs from the content (a field_mismatch issue).
    declared: str | None = None


@dataclass(frozen=True)
class Unsupported:
    extension: str
    reason: str


def extension(file_name: str) -> str:
    return os.path.splitext(file_name or "")[1].lower()


def detect(content: bytes | BinaryIO, file_name: str) -> Detected | Unsupported:
    """`content` is the file's bytes, or a seekable binary file (left at its start)."""
    ext = extension(file_name)
    by_name = BY_EXTENSION.get(ext)
    stream: BinaryIO = io.BytesIO(content) if isinstance(content, bytes | bytearray) else content
    try:
        kind = _by_content(stream)
    finally:
        stream.seek(0)
    if kind == "unsupported":
        return Unsupported(ext or "?", "an Office binary (doc, xls, ppt, msg) is not read")
    if kind is None:
        if ext in UNSUPPORTED_EXTENSIONS or by_name is None:
            return Unsupported(
                ext or "?", f"files of type {ext or 'without extension'} are not read"
            )
        # No magic: text, Markdown and email are known by their name only.
        if by_name not in ("text", "email", "html"):
            return Unsupported(ext, f"the content is not a {by_name} file")
        return Detected(by_name)
    return Detected(kind, declared=by_name if by_name is not None and by_name != kind else None)


def _by_content(stream: BinaryIO) -> str | None:
    stream.seek(0)
    head = stream.read(HEAD_BYTES)
    for magic, kind in _MAGIC:
        if head.startswith(magic):
            return kind
    if head.startswith(b"RIFF") and head[8:12] == b"WEBP":
        return "image"
    if recording := _recording(head):
        return recording
    if head.startswith(_OLE):
        return "unsupported"
    if head.startswith(b"PK\x03\x04"):
        return _zip_kind(stream)
    text = head.lstrip(b"\xef\xbb\xbf \t\r\n").lower()
    if text.startswith((b"<!doctype html", b"<html")):
        return "html"
    return None


# The magic of a recording or a video's container (DA-15). ISO media (MP4, M4A, MOV) says `ftyp`
# at byte 4, then its brand; Matroska and WebM are EBML; an MP3 without a tag starts on a frame,
# an AAC stream on an ADTS header. Only their second bytes are taken: FF FE is a UTF-16 text's
# byte order mark, not a frame.
# ISO media brands that are pictures (HEIF, AVIF), not recordings.
_PICTURE_BRANDS = frozenset({b"heic", b"heix", b"hevc", b"mif1", b"msf1", b"avif", b"avis"})
# MPEG-1/2/2.5 layer III with and without CRC, and ADTS (MPEG-4 and MPEG-2 AAC).
_FRAME_SECOND_BYTES = frozenset({0xFB, 0xFA, 0xF3, 0xF2, 0xE3, 0xE2, 0xF1, 0xF0, 0xF9, 0xF8})


def _recording(head: bytes) -> str | None:
    return "audio" if recording_format(head) is not None else None


def recording_format(head: bytes) -> str | None:
    """The FFmpeg demuxer a recording's first bytes name (mp3, aac, wav, ogg, flac, mov,
    matroska), None for anything else. worker-document opens the file with this demuxer only:
    left to probe, FFmpeg picks one by content, an HLS playlist or a concat list included, and
    those open other files and URLs (security review of DA-15)."""
    if head.startswith(b"ID3"):
        return "mp3"
    if head.startswith(b"OggS"):
        return "ogg"
    if head.startswith(b"fLaC"):
        return "flac"
    if head.startswith(b"\x1a\x45\xdf\xa3"):
        return "matroska"
    if head.startswith(b"RIFF") and head[8:12] == b"WAVE":
        return "wav"
    if head[4:8] == b"ftyp":
        return None if head[8:12] in _PICTURE_BRANDS else "mov"
    if len(head) >= 2 and head[0] == 0xFF and head[1] in _FRAME_SECOND_BYTES:
        # Layer III frames are MP3; the others of the set are ADTS (AAC).
        return "mp3" if head[1] & 0x06 == 0x02 else "aac"
    return None


# A zip's central directory is read by hand, bounded: this runs on the api's request path
# (security review), so a directory of millions of entries is not walked, nor built into a set.
MAX_ZIP_ENTRIES = 10_000
MAX_DIRECTORY_BYTES = 4 * 1024 * 1024
_EOCD = b"PK\x05\x06"
_ENTRY = b"PK\x01\x02"


def _zip_kind(stream: BinaryIO) -> str | None:
    """docx, xlsx, unsupported (a PowerPoint) or None, from the zip's central directory: the
    end record found in the last 64 KiB, at most MAX_ZIP_ENTRIES entries and MAX_DIRECTORY_BYTES
    read, stopping at the first name that decides. A ZIP64 archive (over 65 535 entries or 4 GiB,
    far past an upload) or a malformed one is None."""
    size = stream.seek(0, os.SEEK_END)
    tail_size = min(size, 22 + 65_535)
    stream.seek(size - tail_size)
    tail = stream.read(tail_size)
    at = tail.rfind(_EOCD)
    if at < 0 or len(tail) - at < 22:
        return None
    _sig, _disk, _cd_disk, _here, entries, cd_size, cd_offset, _comment = struct.unpack(
        "<4s4H2LH", tail[at : at + 22]
    )
    if entries == 0xFFFF or cd_size == 0xFFFFFFFF or cd_offset == 0xFFFFFFFF:
        return None
    if entries > MAX_ZIP_ENTRIES or cd_size > MAX_DIRECTORY_BYTES or cd_offset + cd_size > size:
        return None
    stream.seek(cd_offset)
    directory = stream.read(cd_size)
    pos = 0
    for _ in range(entries):
        if directory[pos : pos + 4] != _ENTRY or pos + 46 > len(directory):
            return None
        name_len, extra_len, comment_len = struct.unpack("<3H", directory[pos + 28 : pos + 34])
        name = directory[pos + 46 : pos + 46 + name_len].decode("utf-8", "replace")
        if name == "word/document.xml":
            return "docx"
        if name == "xl/workbook.xml":
            return "xlsx"
        if name.startswith("ppt/"):
            return "unsupported"
        pos += 46 + name_len + extra_len + comment_len
    return None
