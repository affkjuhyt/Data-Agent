"""DA-15: doc_ingest on a recording, on the V3 database: its segments are elements with their
times (extractor whisper), its chunks carry the stretch they span, the document is ready; a
recording without speech fails, said. The last test runs the real faster-whisper of the image
(its model fetched at build time) on a tone: decoding, voice activity filter and model load."""

from __future__ import annotations

import io
import math
import os
import struct
import wave
from collections.abc import Iterable

import pytest

from services.worker_document import audio_path, handler
from services.worker_document.audio_path import Segment

from .conftest import Seed
from .test_handler import event
from .test_handler_tables import Files, upload

pytestmark = [pytest.mark.integration, pytest.mark.req("DA-15")]


@pytest.fixture(autouse=True)
def files(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(handler, "MinIOClient", Files)
    Files.uploads = []


def tone(seconds: float = 3.0) -> bytes:
    """A WAV of a pure 440 Hz tone: sound, no speech."""
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(16_000)
        frames = (
            struct.pack("<h", int(8000 * math.sin(2 * math.pi * 440 * n / 16_000)))
            for n in range(int(16_000 * seconds))
        )
        w.writeframes(b"".join(frames))
    return buffer.getvalue()


async def test_a_recording_is_its_timed_transcript(
    seed: Seed, monkeypatch: pytest.MonkeyPatch
) -> None:
    said = [
        Segment(0.5, 4.0, "Mở đầu cuộc họp giao ban."),
        Segment(4.2, 9.8, "Doanh thu vùng Pacific năm 2013 là bốn triệu tám trăm nghìn đô."),
        Segment(400.0, 404.5, "Kết thúc."),
    ]

    def transcribe(
        path: str, language: str | None, container: str, longest: int
    ) -> tuple[Iterable[Segment], float]:
        assert container == "mp3"
        return iter(said), 405.0

    monkeypatch.setattr(audio_path, "whisper", transcribe)
    u = upload(seed, "audio", "giao-ban.mp3")
    Files.content = b"ID3\x04\x00"
    await handler.process_document(event(u))

    assert seed.one("SELECT status FROM document.document WHERE id = %s", u.document) == "ready"
    elements = seed.all(
        "SELECT kind, extractor, page_no, time_from_ms, time_to_ms FROM document.element"
        " WHERE document_id = %s ORDER BY order_idx",
        u.document,
    )
    assert elements == [
        ("text", "whisper", 1, 500, 4000),
        ("text", "whisper", 1, 4200, 9800),
        ("text", "whisper", 2, 400000, 404500),
    ]
    chunks = seed.all(
        "SELECT kind, time_from_ms, time_to_ms, page_from, page_to FROM document.chunk"
        " WHERE document_id = %s",
        u.document,
    )
    assert chunks == [("section", 500, 404500, 1, 2)]
    assert seed.one("SELECT page_count FROM document.document WHERE id = %s", u.document) == 2


async def test_a_recording_without_speech_fails_with_the_reason(seed: Seed) -> None:
    pytest.importorskip("faster_whisper")
    if not os.path.isdir(audio_path._model_dir()):
        pytest.skip("the whisper model is fetched into the image, not into a checkout")
    u = upload(seed, "audio", "tieng-on.wav")
    Files.content = tone()
    await handler.process_document(event(u))
    status, error = seed.one(  # type: ignore[misc]
        "SELECT status, error FROM document.document WHERE id = %s", u.document
    )
    assert status == "failed" and "No speech" in error


async def test_a_playlist_behind_a_recordings_magic_is_never_followed(seed: Seed) -> None:
    """Security review of DA-15: the file is read with the demuxer its magic names, the `file`
    protocol only; a playlist after an ID3 header is no sound, not a list of URLs to fetch."""
    pytest.importorskip("av")
    u = upload(seed, "audio", "goi.mp3")
    Files.content = b"ID3\x04\x00\x00\x00\x00\x00\x00#EXTM3U\n#EXTINF:1,\nhttp://10.0.0.1/a.ts\n"
    await handler.process_document(event(u))
    status, error = seed.one(  # type: ignore[misc]
        "SELECT status, error FROM document.document WHERE id = %s", u.document
    )
    assert status == "failed" and "http" not in error


def test_a_rate_out_of_bounds_is_refused_before_it_is_resampled(tmp_path: object) -> None:
    """Security review of DA-15: a frame that claims a tiny sample rate would be stretched by
    the resampler; the rate is checked on the input."""
    pytest.importorskip("av")
    import pathlib

    path = pathlib.Path(str(tmp_path)) / "slow.rec"
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(100)
        w.writeframes(b"\x00\x01" * 1000)
    path.write_bytes(buffer.getvalue())
    with pytest.raises(ValueError, match="sample rate"):
        audio_path.decode(str(path), "wav", 3600)
