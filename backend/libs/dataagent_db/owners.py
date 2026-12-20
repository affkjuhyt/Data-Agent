"""Who answers for a source's ingestion jobs, for the worker that asks or tells them."""

from __future__ import annotations

import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from libs.dataagent_db.models import catalog, org


async def source_owner(
    session: AsyncSession, source: catalog.Source | None, job_created_by: uuid.UUID | None
) -> uuid.UUID | None:
    """Who registered the source, else its Data Space's steward, else whoever made the job.
    `session` reads org (svc_catalog and svc_ingest hold org_read)."""
    if source is not None and source.created_by is not None:
        return source.created_by
    if source is not None:
        steward = await session.scalar(
            select(org.DataSpace.steward_id).where(org.DataSpace.id == source.data_space_id)
        )
        if steward is not None:
            return steward
    return job_created_by
