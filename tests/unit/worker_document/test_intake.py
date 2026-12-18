"""libs/document_intake tells what a file is by its content first (docs/design/documents.md §2.1):
magic, a zip's directory, an HTML start, then the name; what the platform does not read is
Unsupported."""

from __future__ import annotations

import io
import zipfile

import pytest

from libs import document_intake as di

pytestmark = [pytest.mark.unit]


def _zip(*names: str) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        for name in names:
            archive.writestr(name, "<x/>")
    return buffer.getvalue()


DOCX = _zip("[Content_Types].xml", "word/document.xml")
XLSX = _zip("[Content_Types].xml", "xl/workbook.xml")
PPTX = _zip("[Content_Types].xml", "ppt/presentation.xml")


@pytest.mark.parametrize(
    ("content", "name", "media"),
    [
        (b"%PDF-1.7 ...", "qd.pdf", "pdf"),
        (b"\x89PNG\r\n\x1a\n...", "scan.png", "image"),
        (b"\xff\xd8\xff\xe0...", "scan.jpg", "image"),
        (b"II*\x00...", "scan.tif", "image"),
        (b"RIFF\x00\x00\x00\x00WEBPVP8 ", "scan.webp", "image"),
        (DOCX, "quy-che.docx", "docx"),
        (XLSX, "so-lieu.xlsx", "xlsx"),
        (b"\xef\xbb\xbf<!DOCTYPE html><html>", "trang.html", "html"),
        (b"  <html><body>", "trang.htm", "html"),
        ("Quy chế tín dụng\n".encode(), "ghi-chu.txt", "text"),
        (b"# Tieu de\n", "README.md", "text"),
        (b"From: a@b.vn\nSubject: x\n", "thu.eml", "email"),
    ],
)
def test_a_file_is_what_its_content_says(content: bytes, name: str, media: str) -> None:
    assert di.detect(content, name) == di.Detected(media)


@pytest.mark.parametrize(
    ("content", "name"),
    [
        (PPTX, "slide.pptx"),
        (b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1...", "thu.msg"),
        (b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1...", "cu.doc"),
        (b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1...", "cu.xls"),
        (b"just bytes", "file.bin"),
        (b"just bytes", "no-extension"),
        # A name that claims a kind its content is not.
        (b"just bytes", "fake.pdf"),
        (_zip("other.txt"), "archive.docx"),
    ],
)
def test_what_the_platform_does_not_read_is_unsupported(content: bytes, name: str) -> None:
    found = di.detect(content, name)
    assert isinstance(found, di.Unsupported) and found.reason


@pytest.mark.req("DA-15")
@pytest.mark.parametrize(
    ("content", "name"),
    [
        (b"ID3\x04\x00...", "goi.mp3"),
        (b"\xff\xfb\x90\x64...", "goi.mp3"),
        (b"RIFF\x24\x00\x00\x00WAVEfmt ", "hop.wav"),
        (b"OggS\x00\x02...", "hop.ogg"),
        (b"fLaC\x00...", "hop.flac"),
        (b"\x00\x00\x00\x20ftypM4A \x00", "hop.m4a"),
        (b"\x00\x00\x00\x18ftypisom\x00", "hop.mp4"),
        (b"\x00\x00\x00\x14ftypqt  \x00", "hop.mov"),
        (b"\x1a\x45\xdf\xa3\x01...", "hop.webm"),
    ],
)
def test_a_recording_or_a_video_is_audio(content: bytes, name: str) -> None:
    assert di.detect(content, name) == di.Detected("audio")


@pytest.mark.req("DA-15")
def test_a_picture_or_a_utf16_text_is_not_taken_for_a_recording() -> None:
    assert isinstance(di.detect(b"\x00\x00\x00\x18ftypheic\x00", "anh.heic"), di.Unsupported)
    # FF FE: a UTF-16 text's byte order mark, eleven set bits as an MPEG frame's sync has.
    assert di.detect("Ghi chú".encode("utf-16"), "ghi-chu.txt") == di.Detected("text")
    # A recording named as a PDF is read as what it is, and the name reported.
    assert di.detect(b"ID3\x04\x00", "bien-ban.pdf") == di.Detected("audio", declared="pdf")


def test_a_name_that_says_another_kind_is_read_as_the_content_and_reported() -> None:
    assert di.detect(b"%PDF-1.4", "bao-cao.docx") == di.Detected("pdf", declared="docx")
    assert di.detect(DOCX, "bao-cao.pdf") == di.Detected("docx", declared="pdf")
    # A name that says nothing known: read as the content, nothing to report.
    assert di.detect(b"%PDF-1.4", "bao-cao.dat") == di.Detected("pdf")


def test_a_file_object_is_read_without_moving_it() -> None:
    stream = io.BytesIO(XLSX)
    stream.seek(7)
    assert di.detect(stream, "x.xlsx") == di.Detected("xlsx")
    assert stream.tell() == 0  # left at its start, ready to be stored


def test_a_zip_with_too_many_entries_is_not_walked() -> None:
    # The api reads a zip's directory on its request path: bounded, not built into a set.
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        for n in range(di.MAX_ZIP_ENTRIES + 1):
            archive.writestr(f"f{n}", b"")
        archive.writestr("word/document.xml", "<x/>")
    found = di.detect(buffer.getvalue(), "big.docx")
    assert isinstance(found, di.Unsupported)


def test_a_broken_zip_is_not_a_docx() -> None:
    assert isinstance(di.detect(b"PK\x03\x04 not a zip", "x.docx"), di.Unsupported)
    truncated = DOCX[: len(DOCX) // 2]
    assert isinstance(di.detect(truncated, "x.docx"), di.Unsupported)


@pytest.mark.req("DA-15")
@pytest.mark.parametrize(
    ("head", "container"),
    [
        (b"ID3\x04\x00", "mp3"),
        (b"\xff\xfb\x90\x64", "mp3"),
        (b"\xff\xf1\x50\x80", "aac"),
        (b"RIFF\x24\x00\x00\x00WAVEfmt ", "wav"),
        (b"OggS\x00\x02", "ogg"),
        (b"fLaC\x00", "flac"),
        (b"\x00\x00\x00\x20ftypM4A \x00", "mov"),
        (b"\x1a\x45\xdf\xa3\x01", "matroska"),
        # A playlist names no demuxer: FFmpeg would open the URLs it lists.
        (b"#EXTM3U\n#EXT-X-VERSION:3\n", None),
        (b"ffconcat version 1.0\nfile '/etc/passwd'\n", None),
        (b"\x00\x00\x00\x18ftypheic\x00", None),
    ],
)
def test_a_recording_names_the_one_demuxer_it_is_read_with(
    head: bytes, container: str | None
) -> None:
    assert di.recording_format(head) == container
