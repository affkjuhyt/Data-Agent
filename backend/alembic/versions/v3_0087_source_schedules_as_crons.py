"""A source activated from the connect screen kept its scan and profile schedules by the screen's
names ('daily_0200', 'weekly_sun_0300', …), which the scheduler drops as unreadable crons: those
sources were never scanned on schedule. The names become the crons the activate route now writes.
Idempotent: a cron is left as it is.

Revision ID: v3_0087
Revises: v3_0086
"""

from alembic import op

revision = "v3_0087"
down_revision = "v3_0086"
branch_labels = None
depends_on = None

PRESETS = {
    "hourly": "0 * * * *",
    "daily_0200": "0 2 * * *",
    "daily_0300": "0 3 * * *",
    "weekly_sun_0200": "0 2 * * 0",
    "weekly_sun_0300": "0 3 * * 0",
    "monthly_1_0300": "0 3 1 * *",
}


def upgrade() -> None:
    op.execute("SET LOCAL ROLE da_owner")
    for column in ("scan_cron", "profile_cron"):
        for name, expression in PRESETS.items():
            op.execute(
                f"UPDATE catalog.source SET {column} = '{expression}' WHERE {column} = '{name}'"
            )
    op.execute("RESET ROLE")


def downgrade() -> None:
    # The names were never readable; going back keeps the crons.
    pass
