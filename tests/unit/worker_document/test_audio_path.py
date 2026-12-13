"""DA-15: a recording read as its transcript (worker_document/audio_path.py): each segment an
element with its times, chunks spanning their segments' stretch, pages of five minutes that hold
speech, the language from the collection's locale, a recording too long or silent refused."""

from __future__ import annotations

from collections.abc import Iterable

import pytest

from services.worker_document import audio_path
from services.worker_document.audio_path import Segment

pytestmark = [pytest.mark.unit, pytest.mark.req("DA-15")]

SAID = [
    Segment(1.2, 4.8, " Chào mọi người, bắt đầu họp giao ban quý ba."),
    Segment(5.0, 9.5, "Doanh thu Internet vùng Pacific tăng mười hai phần trăm."),
    Segment(9.5, 9.6, "   "),
    # After twenty minutes of silence: the next stored page, not the fifth.
    Segment(1210.0, 1215.4, "Anh Nguyễn Văn An gọi số 0912 345 678 để chốt."),
]


def _transcribe(said: list[Segment], duration: float = 1300.0):  # type: ignore[no-untyped-def]
    seen: dict[str, object] = {}

    def transcribe(
        path: str, language: str | None, container: str, longest: int
    ) -> tuple[Iterable[Segment], float]:
        seen["language"] = language
        seen["path"] = path
        seen["container"] = container
        # Lazily, as faster-whisper yields: read while the file is still there.
        return (s for s in said), duration

    return transcribe, seen


def test_segments_become_timed_elements_pages_and_chunks() -> None:
    transcribe, seen = _transcribe(SAID)
    got = audio_path.extract(
        b"ID3\x04\x00",
        locale="vi-VN",
        mask=lambda t: t.replace("0912 345 678", "[SĐT]"),
        title="Giao ban quý 3",
        doc_no=None,
        transcribe=transcribe,
    )
    # The demuxer is the content's, never the name's.
    assert seen["language"] == "vi" and seen["container"] == "mp3"
    assert str(seen["path"]).endswith(".rec")
    assert got.extractor == "whisper" and got.extractor_version.startswith("faster-whisper-")
    assert [(e.kind, e.time_from_ms, e.time_to_ms, e.page_no) for e in got.elements] == [
        ("text", 1200, 4800, 1),
        ("text", 5000, 9500, 1),
        ("text", 1210000, 1215400, 2),
    ]
    # Masked as every element is; the blank segment is dropped.
    assert got.elements[2].text == "Anh Nguyễn Văn An gọi số [SĐT] để chốt."
    assert [e.order_idx for e in got.elements] == [0, 1, 2]
    # Two stored pages: the stretches that hold speech, the clock written before each line.
    assert len(got.pages) == 2
    assert got.pages[0].text.startswith("[00:01] Chào mọi người")
    assert got.pages[1].text.startswith("[20:10] Anh")
    assert got.pages[0].image is None and got.pages[0].ocr_conf is None
    [chunk] = got.chunks
    assert (chunk.time_from_ms, chunk.time_to_ms) == (1200, 1215400)
    assert (chunk.page_from, chunk.page_to) == (1, 2)
    assert "Pacific" in chunk.text and chunk.context_header.startswith("Giao ban quý 3")


def test_a_long_transcript_is_cut_into_chunks_each_with_its_stretch() -> None:
    said = [
        Segment(n * 10.0, n * 10.0 + 9, f"Câu thứ {n} " + "nói về doanh thu. " * 12)
        for n in range(60)
    ]
    transcribe, _ = _transcribe(said, duration=600.0)
    got = audio_path.extract(
        b"ID3\x04", locale=None, mask=str, title=None, doc_no=None, transcribe=transcribe
    )
    children = [c for c in got.chunks if c.embed]
    assert len(children) > 1
    # Each short enough for search_documents to show whole.
    assert all(len(c.text) <= audio_path.CHUNK_CHARS for c in children)
    for c in children:
        assert c.time_from_ms is not None and c.time_to_ms is not None
        assert c.time_from_ms < c.time_to_ms
    # The pieces follow each other in time.
    starts = [c.time_from_ms for c in children]
    assert starts == sorted(starts)


def test_the_language_comes_from_the_locale_or_is_detected() -> None:
    assert audio_path.language_of("vi-VN") == "vi"
    assert audio_path.language_of("en_US") == "en"
    assert audio_path.language_of(None) is None


def test_a_recording_too_long_or_without_speech_is_refused() -> None:
    transcribe, _ = _transcribe(SAID, duration=audio_path.MAX_SECONDS + 1)
    with pytest.raises(ValueError, match="hours"):
        audio_path.extract(
            b"ID3\x04", locale=None, mask=str, title=None, doc_no=None, transcribe=transcribe
        )
    transcribe, _ = _transcribe([Segment(0.0, 1.0, " ")])
    with pytest.raises(ValueError, match="No speech"):
        audio_path.extract(
            b"ID3\x04", locale=None, mask=str, title=None, doc_no=None, transcribe=transcribe
        )


def test_a_file_that_is_no_recording_is_refused_before_it_is_decoded() -> None:
    transcribe, seen = _transcribe(SAID)
    with pytest.raises(ValueError, match="not a recording"):
        audio_path.extract(
            b"#EXTM3U\n#EXT-X-VERSION:3\nhttp://10.0.0.1/x.ts\n",
            locale=None,
            mask=str,
            title=None,
            doc_no=None,
            transcribe=transcribe,
        )
    assert seen == {}


def test_the_clock_reads_past_the_hour() -> None:
    assert audio_path.clock(65_000) == "01:05"
    assert audio_path.clock(3_725_000) == "1:02:05"
