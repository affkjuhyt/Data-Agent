"""OCR overloaded at step 2: a Temporal retry does not repeat step 1 (AC-05-02-03)."""

from __future__ import annotations

import subprocess

import pytest

from services.worker_document.ingest_steps import OcrOverloaded, run_doc_ingest
from services.worker_document.processing import ocr_page, ocr_service_overloaded

pytestmark = pytest.mark.unit


@pytest.mark.req("AC-05-02-03")
async def test_an_overloaded_ocr_retry_skips_step_1_and_finishes_ready() -> None:
    calls = {"receive": 0, "ocr": 0}
    checkpoint: dict = {}

    async def receive() -> str:
        calls["receive"] += 1
        return "original"

    async def ocr(original: str) -> str:
        assert original == "original"
        calls["ocr"] += 1
        if calls["ocr"] == 1:
            raise OcrOverloaded("OCR service overloaded")
        return "page text"

    async def finish(text: str) -> str:
        assert text == "page text"
        return "ready"

    with pytest.raises(OcrOverloaded):
        await run_doc_ingest(receive, ocr, finish, checkpoint)
    assert calls == {"receive": 1, "ocr": 1}
    assert 1 in checkpoint and "status" not in checkpoint

    assert await run_doc_ingest(receive, ocr, finish, checkpoint) == "ready"
    assert calls == {"receive": 1, "ocr": 2}


@pytest.mark.req("AC-05-02-03")
def test_an_overloaded_ocr_process_is_retried_not_stored_as_an_empty_page(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def refuse(*_args: object, **_kwargs: object) -> subprocess.CompletedProcess[bytes]:
        raise subprocess.CalledProcessError(1, "tesseract", stderr=b"server overloaded, try again")

    monkeypatch.setattr(subprocess, "run", refuse)
    assert ocr_service_overloaded("server overloaded, try again")
    with pytest.raises(OcrOverloaded):
        ocr_page(b"png")
