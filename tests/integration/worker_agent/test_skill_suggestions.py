"""UC-03-07: the nightly scan suggests a chain of steps seen in three sessions of two people, never
one person's habit, never what a session held, and not again while it is dismissed
(skill_suggestions.py)."""

from __future__ import annotations

import datetime
import json
import uuid
from typing import Any

import pytest

from services.worker_agent import skill_suggestions
from services.worker_agent.schedules import targets

from .conftest import Seed

pytestmark = [pytest.mark.integration]

CHAIN = [
    (
        "sql",
        {
            "sql": "SELECT vung, ty_le FROM silver.no_xau WHERE ky = '2026-09'",
            "metric": "NPL_RATIO",
        },
    ),
    ("chart", {"type": "line", "x": "vung"}),
    ("text", {"md": "Miền Bắc tăng 0,4 điểm"}),
]


class Bank:
    def __init__(self, seed: Seed) -> None:
        self.seed = seed
        self.org = seed.row(
            "org.organization", code=f"org-{uuid.uuid4().hex[:8]}", name="Ngân hàng"
        )
        self.role = seed.row(
            "org.role", org_id=self.org, code="ASK", name="Ask", capabilities=["ask"]
        )
        keeper = self.person("keeper")
        self.space = seed.row(
            "org.data_space", org_id=self.org, code="DS-TD", name="Tín dụng", steward_id=keeper
        )

    def person(self, name: str, member: bool = True) -> uuid.UUID:
        user = self.seed.row(
            "org.app_user",
            org_id=self.org,
            external_id=f"kc-{name}-{uuid.uuid4().hex[:6]}",
            username=name,
            display_name=name,
        )
        if member and hasattr(self, "space"):
            self.seed.row(
                "org.data_space_member",
                org_id=self.org,
                data_space_id=self.space,
                principal_type="user",
                principal_id=user,
                role_id=self.role,
            )
        return user

    def session(
        self,
        owner: uuid.UUID,
        tiles: list[tuple[str, dict[str, Any]]] = CHAIN,
        params: dict[str, str] | None = None,
        title: str = "Nợ xấu T9",
    ) -> uuid.UUID:
        workspace = self.seed.row(
            "workspace.workspace",
            org_id=self.org,
            data_space_id=self.space,
            owner_id=owner,
            title=title,
            params=json.dumps(params or {}),
        )
        for n, (kind, spec) in enumerate(tiles):
            self.seed.row(
                "workspace.tile",
                org_id=self.org,
                workspace_id=workspace,
                position=n,
                kind=kind,
                title=f"{title} · ô {n + 1}",
                spec=json.dumps(spec),
            )
        return workspace

    def suggestions(self) -> list[tuple[Any, ...]]:
        return self.seed.all(
            "SELECT pattern, session_ids, user_count, status FROM skill.skill_suggestion"
            " WHERE org_id = %s ORDER BY created_at",
            self.org,
        )


@pytest.mark.req("AC-03-07-01")
async def test_a_chain_in_three_sessions_of_two_people_is_suggested_once(seed: Seed) -> None:
    bank = Bank(seed)
    an, binh = bank.person("an"), bank.person("binh")
    # Three sessions of one person: their habit, nothing suggested.
    for _ in range(3):
        bank.session(an)
    assert await skill_suggestions.scan(bank.org) == 0
    assert bank.suggestions() == []
    # A second person's session of the same chain: one suggestion, its sessions and two people.
    theirs = bank.session(binh)
    # Another chain, and a session older than 30 days, are not part of it.
    bank.session(binh, tiles=[("question", {"question": "Dư nợ?"}), ("chart", {"type": "bar"})])
    old = bank.session(an)
    with seed.conn.cursor() as cur:
        cur.execute(
            "UPDATE workspace.workspace SET updated_at = now() - interval '40 days' WHERE id = %s",
            (str(old),),
        )
    assert await skill_suggestions.scan(bank.org) == 1
    [(pattern, sessions, people, status)] = bank.suggestions()
    assert (len(sessions), people, status) == (4, 2, "open")
    assert uuid.UUID(str(sessions[-1])) == theirs and old not in sessions
    assert [s["kind"] for s in pattern["steps"]] == ["sql", "chart"]
    assert pattern["steps"][0]["metric"] == "NPL_RATIO"
    # Run again the same night: the same suggestion, not a second one.
    assert await skill_suggestions.scan(bank.org) == 1
    assert len(bank.suggestions()) == 1
    # The organisation's schedule list has the nightly scan.
    assert any(t.kind == "skill-suggestions" for t in await targets.wanted(bank.org))


@pytest.mark.req("AC-03-07-03")
async def test_a_dismissed_suggestion_is_not_made_again_for_ninety_days(seed: Seed) -> None:
    bank = Bank(seed)
    an, binh = bank.person("an"), bank.person("binh")
    for owner in (an, an, binh):
        bank.session(owner)
    await skill_suggestions.scan(bank.org)
    with seed.conn.cursor() as cur:
        cur.execute(
            "UPDATE skill.skill_suggestion SET status = 'dismissed',"
            " dismissed_until = now() + interval '90 days' WHERE org_id = %s",
            (str(bank.org),),
        )
    bank.session(binh)
    assert await skill_suggestions.scan(bank.org) == 0
    assert [s[3] for s in bank.suggestions()] == ["dismissed"]
    # Ninety days on, the pattern may be suggested again.
    later = datetime.datetime.now(datetime.UTC) + datetime.timedelta(days=91)
    with seed.conn.cursor() as cur:
        cur.execute(
            "UPDATE workspace.workspace SET updated_at = %s WHERE org_id = %s",
            (later - datetime.timedelta(days=1), str(bank.org)),
        )
    assert await skill_suggestions.scan(bank.org, later) == 1


@pytest.mark.req("AC-03-07-04", "AC-03-07-05")
async def test_a_departed_members_session_gives_its_steps_and_nothing_of_its_own(
    seed: Seed,
) -> None:
    bank = Bank(seed)
    an, binh = bank.person("an"), bank.person("binh")
    gone = bank.person("chi")
    bank.session(an, params={"ky": "2026-09"})
    bank.session(binh, params={"ky": "2026-08"})
    left = bank.session(gone, params={"vung_bi_mat": "Chi nhánh 7"}, title="Khách hàng X")
    # Chi has left the Data Space since.
    with seed.conn.cursor() as cur:
        cur.execute("DELETE FROM org.data_space_member WHERE principal_id = %s", (str(gone),))
    assert await skill_suggestions.scan(bank.org) == 1
    [(pattern, sessions, people, _)] = bank.suggestions()
    assert left in [uuid.UUID(str(s)) for s in sessions] and people == 3
    # The steps' shape is there; the departed member's parameter names are not.
    assert [s["kind"] for s in pattern["steps"]] == ["sql", "chart"]
    assert set(pattern["params_schema"]["properties"]) == {"ky"}
    # No session's content: no title, SQL, note or value of any of them.
    text = json.dumps(pattern, ensure_ascii=False)
    for content in ("Khách hàng X", "Nợ xấu T9", "SELECT", "Miền Bắc", "2026-09", "Chi nhánh 7"):
        assert content not in text, content
