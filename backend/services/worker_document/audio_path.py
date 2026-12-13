"""A recording or a video read as its transcript, with times (DA-15, the survey's video and audio
modality, §3.2).

A meeting, a call, a briefing: what was said is a document like any other, and a question about
it is answered from it with the moment it was said. faster-whisper (MIT; CTranslate2, int8 on the
CPU) transcribes the sound, its voice activity filter skipping the silences; a video is read for
its sound only (PyAV decodes the container), its frames are not looked at.

Each segment Whisper returns is an element of kind `text` with `time_from_ms` and `time_to_ms`,
masked as every element is; the chunks are cut from them by the chunker as any body text, and a
chunk carries the stretch its segments span, which the agent cites ("12:05-13:40"). The pages
the handler stores are five-minute stretches that hold speech, numbered in order: a recording has
no pages, and a stretch of silence is no page that waits for a person.

The model is read from WHISPER_MODEL_DIR (fetched at build time, the cluster has no egress) and
loaded for each recording, not kept: a worker that reads PDFs all day does not hold it.

The sound is decoded here, not by faster-whisper: PyAV opens the file with the one demuxer its
magic names (libs/document_intake.recording_format) and the `file` protocol only. Left to probe,
FFmpeg picks a demuxer by content, an HLS playlist included, and that one fetches the URLs and
files it lists (security review of DA-15). The decoding stops at the longest recording read.
"""

from __future__ import annotations

import os
import tempfile
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

from libs import document_intake
from services.worker_document import chunker
from services.worker_document.docling_adapter import Element
from services.worker_document.docling_path import Extraction
from services.worker_document.processing import ExtractedPage

MODEL_DIR = "/models/whisper/large-v3-turbo"
FASTER_WHISPER = "1.2.1"
# A stored page: this many seconds of the recording.
PAGE_SECONDS = 300
# A recording's chunks are cut shorter than a document's (chunker.MAX_CHARS, 1 600): about a
# minute of speech, which search_documents shows whole (its PASSAGE_CHARS, 600) and cites to the
# minute. Cut at 1 600, a meeting's decision and who owns it fell past what the executor saw and
# it searched again until it gave up (DS-AW, 13/12/2026).
CHUNK_CHARS = 600
MIN_CHUNK_CHARS = 150
# Whisper's input: 16 kHz mono.
RATE = 16_000
# The input a frame may have: telephone to studio rates, a few seconds a frame at most.
MIN_RATE, MAX_RATE = 8_000, 192_000
MAX_FRAME_SECONDS = 10.0
# Longer than this is refused before it is transcribed (WHISPER_MAX_SECONDS). Measured on the
# local cluster's ARM cores, 13/12/2026: beam 5, int8, 45 s of speech took 35 s on 8 threads and
# 51 s on 4; the worker reads one document at a time and holds its claim meanwhile, so two hours
# of recording is about as long as the queue should wait.
MAX_SECONDS = 2 * 3600


@dataclass(frozen=True)
class Segment:
    start: float  # seconds
    end: float
    text: str


class Transcriber(Protocol):
    def __call__(
        self, path: str, language: str | None, container: str, longest: int
    ) -> tuple[Iterable[Segment], float]:
        """The segments said in the file, lazily, and its duration in seconds; `container` is
        the demuxer to read it with, `longest` the seconds past which it is refused."""
        ...


def version() -> str:
    return f"faster-whisper-{FASTER_WHISPER}+{Path(_model_dir()).name}"


def _model_dir() -> str:
    return os.environ.get("WHISPER_MODEL_DIR", MODEL_DIR)


def decode(path: str, container: str, longest: int) -> Any:
    """The file's first audio stream as 16 kHz mono float32 samples, read with `container`'s
    demuxer and no protocol but `file`; ValueError when it has no sound or lasts past `longest`."""
    import av
    import numpy as np

    try:
        source = av.open(path, mode="r", format=container, options={"protocol_whitelist": "file"})
    except (av.FFmpegError, ValueError) as exc:
        raise ValueError(f"The recording cannot be read as {container}: {exc}") from exc
    with source:
        stream = next((s for s in source.streams if s.type == "audio"), None)
        if stream is None:
            raise ValueError("The file has no sound to transcribe")
        resampler = av.AudioResampler(format="s16", layout="mono", rate=RATE)
        parts: list[Any] = []
        heard = 0.0  # seconds of input decoded so far
        try:
            for frame in source.decode(stream):
                # Checked on the input, before resampling: a frame that claims 1 Hz would be
                # stretched 16 000 times by the resampler (security review of DA-15).
                if not MIN_RATE <= (frame.sample_rate or 0) <= MAX_RATE:
                    raise ValueError(f"The recording's sample rate {frame.sample_rate} is not read")
                seconds = frame.samples / frame.sample_rate
                if seconds > MAX_FRAME_SECONDS:
                    raise ValueError("The recording's frames are not of a size that is read")
                heard += seconds
                if heard > longest:
                    raise ValueError(
                        f"The recording lasts more than {longest / 3600:g} hours, the most"
                        " transcribed"
                    )
                for out in resampler.resample(frame):
                    parts.append(out.to_ndarray().reshape(-1))
            for out in resampler.resample(None):
                parts.append(out.to_ndarray().reshape(-1))
        except av.FFmpegError as exc:
            raise ValueError(f"The recording cannot be decoded: {exc}") from exc
    if not parts:
        return np.zeros(0, dtype=np.float32)
    return np.concatenate(parts).astype(np.float32) / 32768.0


def whisper(
    path: str, language: str | None, container: str, longest: int
) -> tuple[Iterable[Segment], float]:
    """faster-whisper on the CPU, int8: beam search, the silences skipped, each segment decoded
    on its own (conditioning on the previous text is what makes Whisper repeat itself)."""
    from faster_whisper import WhisperModel

    audio = decode(path, container, longest)

    model = WhisperModel(
        _model_dir(),
        device="cpu",
        compute_type="int8",
        cpu_threads=int(os.environ.get("WHISPER_THREADS", "4")),
    )
    segments, _info = model.transcribe(
        audio,
        language=language,
        beam_size=5,
        vad_filter=True,
        condition_on_previous_text=False,
    )
    return (Segment(s.start, s.end, s.text) for s in segments), audio.size / RATE


def language_of(locale: str | None) -> str | None:
    """Whisper's language code from the collection's locale ("vi-VN" → "vi"); None lets Whisper
    detect it from the first thirty seconds."""
    if not locale:
        return None
    code = locale.replace("_", "-").split("-")[0].strip().lower()
    return code or None


def extract(
    content: bytes,
    *,
    locale: str | None,
    mask: Callable[[str], str],
    title: str | None,
    doc_no: str | None,
    transcribe: Transcriber | None = None,
) -> Extraction:
    """`transcribe` is faster-whisper (`whisper`) unless one is given."""
    transcribe = transcribe or whisper
    container = document_intake.recording_format(content[: document_intake.HEAD_BYTES])
    if container is None:
        raise ValueError("The file is not a recording of a kind that is read")
    longest = int(os.environ.get("WHISPER_MAX_SECONDS", MAX_SECONDS))
    # The decoder reads a path; the file lives only in this pod's /tmp while it does. Its name
    # carries no suffix of the upload's: the demuxer is chosen above, never from the name.
    with tempfile.NamedTemporaryFile(suffix=".rec") as handle:
        handle.write(content)
        handle.flush()
        segments, duration = transcribe(handle.name, language_of(locale), container, longest)
        if duration > longest:
            raise ValueError(
                f"The recording lasts {duration / 3600:.1f} hours; at most"
                f" {longest / 3600:g} are transcribed"
            )
        said = [s for s in segments if s.text.strip()]
    if not said:
        raise ValueError("No speech was found in the recording")
    stretches = sorted({int(s.start // PAGE_SECONDS) for s in said})
    page_of = {stretch: n for n, stretch in enumerate(stretches, start=1)}
    tag = version()
    elements = [
        Element(
            ref=f"#/segments/{n}",
            order_idx=n,
            kind="text",
            text=mask(s.text.strip()),
            page_no=page_of[int(s.start // PAGE_SECONDS)],
            extractor_version=tag,
            time_from_ms=int(round(s.start * 1000)),
            time_to_ms=max(int(round(s.end * 1000)), int(round(s.start * 1000))),
        )
        for n, s in enumerate(said)
    ]
    pages = [
        ExtractedPage(
            text="\n".join(
                f"[{clock(e.time_from_ms)}] {e.text}" for e in elements if e.page_no == n
            ),
            image=None,
            text_layer=True,
            ocr_conf=None,
            blocks=[],
            images=[],
            width=0.0,
            height=0.0,
        )
        for n in range(1, len(stretches) + 1)
    ]
    return Extraction(
        pages=pages,
        elements=elements,
        tables=[],
        chunks=chunker.chunks_of(
            elements,
            title=title,
            doc_no=doc_no,
            max_chars=CHUNK_CHARS,
            min_chars=MIN_CHUNK_CHARS,
        ),
        extractor_version=tag,
        extractor="whisper",
    )


def clock(ms: int | None) -> str:
    """12:05, or 1:02:05 past the hour."""
    seconds = (ms or 0) // 1000
    hours, rest = divmod(seconds, 3600)
    minutes, secs = divmod(rest, 60)
    return f"{hours}:{minutes:02d}:{secs:02d}" if hours else f"{minutes:02d}:{secs:02d}"
