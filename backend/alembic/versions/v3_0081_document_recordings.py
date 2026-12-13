"""A recording or a video is transcribed with its times (DA-15).

document.element and document.chunk get time_from_ms and time_to_ms: where in the recording a
transcript segment, and a chunk cut from them, is said. element.extractor takes 'whisper'
(worker-document's audio_path, faster-whisper). A video is read for its sound, as media 'audio':
the comments say so; the media list itself does not change.

Fresh installs get the same from the generated dataagent.sql; every statement is idempotent.

Revision ID: v3_0081
Revises: v3_0080
"""

import sqlalchemy as sa
from alembic import op

revision = "v3_0081"
down_revision = "v3_0080"
branch_labels = None
depends_on = None

FROM = (
    "Mốc bắt đầu trong bản ghi âm hay video, mili giây; null với tài liệu không có thời gian"
    " (DA-15)"
)
TO = "Mốc kết thúc trong bản ghi âm hay video, mili giây (DA-15)"
MEDIA = "pdf, image, docx, xlsx, text, email, audio (ghi âm; video đọc phần tiếng, DA-15), html"

SQL = f"""
SET LOCAL ROLE da_owner;

ALTER TABLE document.element ADD COLUMN IF NOT EXISTS time_from_ms integer;
ALTER TABLE document.element ADD COLUMN IF NOT EXISTS time_to_ms integer;
ALTER TABLE document.element DROP CONSTRAINT IF EXISTS element_time_check;
ALTER TABLE document.element ADD CONSTRAINT element_time_check
  CHECK (time_to_ms IS NULL OR time_from_ms IS NULL OR time_to_ms >= time_from_ms);
ALTER TABLE document.element DROP CONSTRAINT IF EXISTS element_extractor_check;
ALTER TABLE document.element ADD CONSTRAINT element_extractor_check
  CHECK (extractor IN ('docling','legacy','openpyxl','whisper'));

ALTER TABLE document.chunk ADD COLUMN IF NOT EXISTS time_from_ms integer;
ALTER TABLE document.chunk ADD COLUMN IF NOT EXISTS time_to_ms integer;
ALTER TABLE document.chunk DROP CONSTRAINT IF EXISTS chunk_time_check;
ALTER TABLE document.chunk ADD CONSTRAINT chunk_time_check
  CHECK (time_to_ms IS NULL OR time_from_ms IS NULL OR time_to_ms >= time_from_ms);

COMMENT ON COLUMN document.element.time_from_ms IS '{FROM}';
COMMENT ON COLUMN document.element.time_to_ms IS '{TO}';
COMMENT ON COLUMN document.chunk.time_from_ms IS '{FROM}';
COMMENT ON COLUMN document.chunk.time_to_ms IS '{TO}';
COMMENT ON COLUMN document.element.extractor IS
  'docling, legacy, openpyxl (XLSX, DI-10), whisper (ghi âm, video, DA-15)';
COMMENT ON COLUMN document.collection.media_kinds IS '{MEDIA}';
COMMENT ON COLUMN document.document.media IS
  '{MEDIA}; theo nội dung tệp, không theo đuôi (DI-10, 23/11/2026)';

RESET ROLE;
"""


def upgrade() -> None:
    op.execute(sa.text(SQL))


# Back to v3_0080: a transcript already read keeps its rows, new ones are refused (NOT VALID).
DOWN = """
SET LOCAL ROLE da_owner;

ALTER TABLE document.element DROP COLUMN IF EXISTS time_from_ms;
ALTER TABLE document.element DROP COLUMN IF EXISTS time_to_ms;
ALTER TABLE document.chunk DROP COLUMN IF EXISTS time_from_ms;
ALTER TABLE document.chunk DROP COLUMN IF EXISTS time_to_ms;
ALTER TABLE document.element DROP CONSTRAINT IF EXISTS element_extractor_check;
ALTER TABLE document.element ADD CONSTRAINT element_extractor_check
  CHECK (extractor IN ('docling','legacy','openpyxl')) NOT VALID;

RESET ROLE;
"""


def downgrade() -> None:
    op.execute(sa.text(DOWN))
