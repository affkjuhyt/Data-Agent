"""The pending rows of two event types no longer written, which nothing ever claimed.

`answer.sealed` repeated the receipt (qa.answer_receipt) and `dataset.snapshot_created` the snapshot
row (catalog.dataset_snapshot); no handler read either, so their rows waited unpublished for ever.
Only pending rows go: a published or dead one is history. Nothing to restore on downgrade.

Revision ID: v3_0111
Revises: v3_0110
"""

from alembic import op

revision = "v3_0111"
down_revision = "v3_0110"
branch_labels = None
depends_on = None

UP = """
SET LOCAL ROLE da_owner;
DELETE FROM qa.outbox
 WHERE event_type = 'answer.sealed' AND published_at IS NULL AND dead_at IS NULL;
DELETE FROM catalog.outbox
 WHERE event_type = 'dataset.snapshot_created' AND published_at IS NULL AND dead_at IS NULL;
RESET ROLE;
"""


def upgrade() -> None:
    op.execute(UP)


def downgrade() -> None:
    pass
