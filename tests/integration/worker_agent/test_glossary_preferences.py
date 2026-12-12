"""AC-07-09-05: a reading a person chose for a term holds in their own questions only; a period
close, a shared session or a report reads the term as the Data Space defines it
(agentic/glossary.load with personal off, engine.prepare)."""

from __future__ import annotations

import json
import uuid

import pytest

from libs.dataagent_db import scoped_session
from services.worker_agent.agentic import glossary

from .conftest import Seed

pytestmark = [pytest.mark.integration]


@pytest.mark.req("AC-07-09-05")
async def test_a_personal_reading_is_left_out_of_what_others_read(seed: Seed) -> None:
    org = seed.row("org.organization", code=f"org-{uuid.uuid4().hex[:8]}", name="Ngân hàng")
    ac01 = seed.row("org.app_user", org_id=org, external_id="kc-1", username="u1", display_name="U")
    space = seed.row("org.data_space", org_id=org, code="DS-TD", name="Tín dụng", steward_id=ac01)
    term = seed.row(
        "context.glossary_term",
        org_id=org,
        data_space_id=space,
        term="miền Bắc",
        term_norm="mien bac",
        definition="Các chi nhánh phía Bắc.",
        meanings=json.dumps(["Hà Nội và Hải Phòng", "Mọi tỉnh từ Thanh Hoá trở ra"]),
        default_meaning=1,
        status="active",
    )
    # AC01 reads "miền Bắc" as Hà Nội and Hải Phòng for their own questions.
    seed.row(
        "context.user_term_pref",
        org_id=org,
        data_space_id=space,
        user_id=ac01,
        glossary_term_id=term,
        meaning_index=0,
    )
    async with scoped_session("svc_qa", org, ac01) as session:
        own = await glossary.load(session, space, ac01)
        shared = await glossary.load(session, space, ac01, personal=False)
    [mine] = own
    assert mine.chosen == 0
    assert "[người hỏi đã chọn nghĩa 1]" in glossary.render("miền Bắc", own)
    # In a report, a period close or an answer shared with AC02: the Data Space's meaning.
    [theirs] = shared
    assert theirs.chosen is None and theirs.default == 1
    assert "[mặc định nghĩa 2]" in glossary.render("miền Bắc", shared)
    assert glossary.readings("Dư nợ miền Bắc", shared)[0]["value"] == "Mọi tỉnh từ Thanh Hoá trở ra"
