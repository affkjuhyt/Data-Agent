"""A forecast's figures, wherever the api shows them, only for a reader the series it learned was
not wider than (libs/forecast_release/readers): its own reader, anyone who reads its tables whole,
or anyone held by exactly the policies it was read under, none of them on the reader's attributes."""

from __future__ import annotations

import datetime
import uuid
from typing import Any

import pytest
from psycopg2.extras import Json

from libs.forecast_release import readers

from .test_forecast import Fx, _ahead, _user, client
from .test_forecast import fx as fx

pytestmark = [pytest.mark.integration, pytest.mark.security]

ROW = "region = 'north'"


def _table(case: Fx) -> uuid.UUID:
    return case.seed.row(
        "catalog.dataset",
        org_id=case.org,
        data_space_id=case.space,
        origin="derived",
        schema_name="bank",
        table_name=f"deposit_{uuid.uuid4().hex[:6]}",
        enabled=True,
    )


def _policy(
    case: Fx, dataset: uuid.UUID, applies_to: dict[str, Any], condition: str = ROW
) -> uuid.UUID:
    return case.seed.row(
        "governance.access_policy",
        org_id=case.org,
        data_space_id=case.space,
        dataset_id=dataset,
        name=f"Chính sách {uuid.uuid4().hex[:4]}",
        kind="row",
        condition_expr=condition,
        applies_to=Json(applies_to),
        status="active",
        simulated_at="2026-09-01T08:00:00Z",
        activated_at="2026-09-01T09:00:00Z",
        activated_by=case.users["steward"],
    )


def _trained(case: Fx, dataset: uuid.UUID, held: list[uuid.UUID]) -> None:
    """The released version's card, as training writes it: read as the owner, on `dataset`,
    under the `held` policies (version 1)."""
    card = {
        "limits": "chuỗi tháng",
        readers.SERIES_TABLES: [str(dataset)],
        readers.READ_AS: str(case.users["owner"]),
        readers.POLICY_HASH: readers.policy_hash(readers.policy(p, 1, ROW) for p in held),
    }
    case.run(
        "UPDATE forecast.model_version SET model_card = %s WHERE id = %s",
        Json(card),
        case.published,
    )


def _scoped(case: Fx, name: str) -> str:
    """A reader whose ask grant is bounded by a row scope."""
    role = case.one("SELECT id FROM org.role WHERE org_id = %s AND code = 'ASK'", case.org)
    user = _user(case.seed, case.org, name, uuid.UUID(role))
    case.seed.row(
        "org.data_space_member",
        org_id=case.org,
        data_space_id=case.space,
        principal_type="user",
        principal_id=user,
        role_id=uuid.UUID(role),
        row_scope=Json({"region": ["north"]}),
    )
    return name


def _figures_routes(case: Fx) -> list[str]:
    job = case.job(status="ready", version=case.published)
    prediction = case.prediction(case.published, _ahead(1), job=job)
    entry = case.ledger(prediction, datetime.date(2026, 6, 1), status="scored", actual=19900)
    return [
        f"/v1/forecasts/{job}",
        f"/v1/forecast-jobs/{job}/workbench",
        f"/v1/forecasts/{job}/events",
        f"/v1/forecast-model-versions/{case.published}",
        f"/v1/forecast-model-versions/{case.published}/backtest",
        f"/v1/forecast-models/{case.model}/predictions",
        f"/v1/forecast-ledger/{entry}",
    ]


async def _statuses(case: Fx, who: str, routes: list[str]) -> dict[str, int]:
    async with client(case) as api:
        return {r: (await api.get(r, headers=case.headers(who))).status_code for r in routes}


async def test_a_reader_bounded_by_a_row_scope_reads_no_figure(fx: Fx) -> None:  # noqa: F811
    dataset = _table(fx)
    _trained(fx, dataset, [])
    routes = _figures_routes(fx)
    assert set((await _statuses(fx, "analyst", routes)).values()) == {200}
    assert set((await _statuses(fx, _scoped(fx, "scoped"), routes)).values()) == {403}


async def test_lists_keep_the_rows_and_leave_the_figures_out(fx: Fx) -> None:  # noqa: F811
    dataset = _table(fx)
    _trained(fx, dataset, [])
    prediction = fx.prediction(fx.published, _ahead(1))
    fx.ledger(prediction, datetime.date(2026, 6, 1), status="scored", actual=19900)
    who = _scoped(fx, "scoped")
    async with client(fx) as api:
        models = await api.get("/v1/forecast-models", headers=fx.headers(who))
        model = await api.get(f"/v1/forecast-models/{fx.model}", headers=fx.headers(who))
        ledger = await api.get(
            "/v1/forecast-ledger",
            params={"forecast_model_id": str(fx.model)},
            headers=fx.headers(who),
        )
        accuracy = await api.get(
            f"/v1/forecast-models/{fx.model}/accuracy", headers=fx.headers(who)
        )
        owner_view = await api.get(f"/v1/forecast-models/{fx.model}", headers=fx.headers("owner"))
    listed = {m["id"]: m for m in models.json()["items"]}
    assert listed[str(fx.model)]["backtest_mase"] is None
    assert model.json()["backtest_mase"] is None
    assert model.json()["current_version"]["model_card"] is None
    assert owner_view.json()["current_version"]["model_card"] is not None
    assert ledger.json()["items"] == [] and ledger.json()["calibration"]["n_scored"] == 0
    assert accuracy.json()["items"] == [] and accuracy.json()["backtest_mase"] is None


async def test_the_same_policies_as_the_owner_read_and_a_wider_set_does_not(fx: Fx) -> None:  # noqa: F811
    dataset = _table(fx)
    everyone = _policy(fx, dataset, {})
    _trained(fx, dataset, [everyone])
    routes = _figures_routes(fx)[:1]
    assert set((await _statuses(fx, "analyst", routes)).values()) == {200}
    _policy(fx, dataset, {"user_ids": [str(fx.users["analyst"])]})
    assert set((await _statuses(fx, "analyst", routes)).values()) == {403}
    # The series' own reader reads whatever holds for others.
    assert set((await _statuses(fx, "owner", routes)).values()) == {200}


async def test_a_policy_on_the_readers_own_attributes_never_matches(fx: Fx) -> None:  # noqa: F811
    dataset = _table(fx)
    branch = _policy(fx, dataset, {}, condition="branch = :user.branch")
    card = {
        readers.SERIES_TABLES: [str(dataset)],
        readers.READ_AS: str(fx.users["owner"]),
        readers.POLICY_HASH: readers.policy_hash([readers.policy(branch, 1, None)]),
    }
    fx.run(
        "UPDATE forecast.model_version SET model_card = %s WHERE id = %s", Json(card), fx.published
    )
    routes = _figures_routes(fx)[:1]
    assert set((await _statuses(fx, "analyst", routes)).values()) == {403}


async def test_a_version_trained_before_its_tables_were_kept_is_judged_on_the_whole_space(
    fx: Fx,  # noqa: F811
) -> None:
    routes = _figures_routes(fx)[:1]
    assert set((await _statuses(fx, "analyst", routes)).values()) == {200}
    _policy(fx, _table(fx), {})  # on a table the series may never have read
    assert set((await _statuses(fx, "analyst", routes)).values()) == {403}


async def test_a_job_shows_no_figure_another_version_served_that_the_reader_may_not_read(
    fx: Fx,  # noqa: F811
) -> None:
    _trained(fx, _table(fx), [])
    narrower = _table(fx)
    _policy(fx, narrower, {})
    card = {
        readers.SERIES_TABLES: [str(narrower)],
        readers.READ_AS: str(fx.users["owner"]),
        readers.POLICY_HASH: readers.policy_hash([]),
    }
    fx.run("UPDATE forecast.model_version SET model_card = %s WHERE id = %s", Json(card), fx.draft)
    job = fx.job(status="ready", version=fx.published)
    fx.prediction(fx.published, _ahead(1), job=job)
    routes = [f"/v1/forecasts/{job}"]
    assert set((await _statuses(fx, "analyst", routes)).values()) == {200}
    fx.prediction(fx.draft, _ahead(2), job=job, experimental=True)
    assert set((await _statuses(fx, "analyst", routes)).values()) == {403}
    assert set((await _statuses(fx, "owner", routes)).values()) == {200}
