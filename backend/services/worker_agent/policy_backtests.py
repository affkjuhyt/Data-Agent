"""Replay historical query runs for a pending access-policy backtest (AC-11-02-02)."""

from __future__ import annotations

import asyncio
import logging
import uuid
from collections.abc import Sequence
from typing import Any

from sqlalchemy import and_, func, or_, select, update

from libs.dataagent_db import scoped_session, space_schema
from libs.dataagent_db.models import catalog, governance, notify, org
from libs.dataagent_db.models import query as q
from libs.dataagent_db.outbox_relay import Event, Handler
from libs.dataagent_db.policies import Policy, PolicyInForce, policies_held
from libs.sql_guard import SqlRejected, capped, check_read_only, dialect_of, tables_of
from services.worker_agent.query.executor import (
    INTERNAL_WORKSPACE,
    MAX_ROWS,
    _hash,
    driver_for,
    read_workspace,
)
from services.worker_agent.query.executor import (
    ROLE as QUERY_ROLE,
)
from services.worker_agent.query.scope import (
    actor_of,
    apply_output_policies,
    covered_columns,
    rewrite_access_policies,
    rewrite_column_policies,
    roles_and_groups,
)
from services.worker_agent.query.scope import (
    applies as _applies,
)
from services.worker_agent.questions import _internal_workspace_source, secrets

logger = logging.getLogger(__name__)

EVENT_TYPE = "policy.backtest_requested"
IMPACT_WARNING = "policy.impact_warning"
MAX_RUNS = 2_000


def _mentions_table(sql: str, dialect: str, table_name: str) -> bool:
    try:
        names = {name.lower() for _, name in tables_of(check_read_only(sql, dialect), dialect)}
    except SqlRejected:
        return False
    return table_name.lower() in names


# A table a policy holds for: the source its runs name, its dataset, the policy as it holds there.
_Table = tuple[catalog.Source, catalog.Dataset, Policy]


async def _tables(session: Any, held: Sequence[Policy]) -> list[_Table]:
    ds = catalog.Dataset
    datasets = await session.scalars(
        select(ds).where(ds.id.in_([p.dataset_id for p in held]), ds.deleted_at.is_(None))
    )
    policy_of = {p.dataset_id: p for p in held}
    tables: list[_Table] = []
    for dataset in datasets.all():
        source = None
        if space_schema.platform_dataset(dataset):
            source = _internal_workspace_source(dataset.data_space_id, dataset.org_id)
        elif dataset.source_id is not None:
            source = await session.get(catalog.Source, dataset.source_id)
        if source is not None:
            tables.append((source, dataset, policy_of[dataset.id]))
    return tables


def _reads_of(run: q.QueryRun, tables: list[_Table]) -> list[_Table]:
    return [
        table
        for table in tables
        if run.source_id == table[0].id
        and run.data_space_id == table[1].data_space_id
        and _mentions_table(run.sql_generated, dialect_of(table[0].kind), table[1].table_name)
    ]


def _blanking(policy: Policy) -> Policy:
    """A column policy as a mask that empties its columns: what ran may already list them, in the
    subquery of an earlier policy, and would fail were they gone."""
    if policy.kind != "column":
        return policy
    return governance.AccessPolicy(
        dataset_id=policy.dataset_id, kind="mask", columns=policy.columns, mask_method="null"
    )


async def _candidate_hash(
    run: q.QueryRun,
    source: catalog.Source,
    reads: list[tuple[catalog.Dataset, Policy]],
    user: org.AppUser,
    columns_of: dict[uuid.UUID, list[str]],
) -> str:
    dialect = dialect_of(source.kind)
    # What ran, with the asker's policies, row scopes and row cap already in it: the candidate is
    # that and one policy more, so its hash compares with the run's own.
    sql = check_read_only(run.sql_executed, dialect).sql(dialect=dialect)
    datasets = [dataset for dataset, _ in reads]
    # In the SQL, as the executor does: a covered column counts under any alias or expression.
    sql = rewrite_column_policies(
        sql,
        dialect=dialect,
        policies=[_blanking(policy) for _, policy in reads if policy.kind != "row"],
        datasets=datasets,
        source=source,
        columns=columns_of,
    )
    sql = rewrite_access_policies(
        sql,
        dialect=dialect,
        policies=[policy for _, policy in reads if policy.kind == "row"],
        user=user,
        datasets=datasets,
        source=source,
    )
    # The executor's row cap and second lock: a replay is never a bigger read than the run was.
    sql = capped(check_read_only(sql, dialect), dialect, MAX_ROWS + 1)
    timeout_s = int(source.query_timeout_s or 120)
    if source.secret_ref == INTERNAL_WORKSPACE:
        columns, rows = await read_workspace(run.org_id, run.principal_id, sql, timeout_s)
    else:
        credentials = await secrets().read(run.org_id, source.secret_ref)
        # As the run read it: the asker's mapped role, where the source maps one (identity.py).
        role = run.executed_as if run.executed_as not in (None, "", credentials.user) else None
        columns, rows = await asyncio.wait_for(
            driver_for(source.kind)(
                source,
                credentials.user,
                credentials.password,
                sql,
                timeout_s,
                **({"role": role} if role is not None and source.kind == "postgresql" else {}),
            ),
            timeout=timeout_s + 5,
        )
    columns, rows = apply_output_policies(
        columns, rows, [policy for _, policy in reads if policy.kind == "column"]
    )
    # A run cut at its row cap was hashed without the one row read past it.
    return _hash(columns, rows[: run.row_count])


async def _backtest(event: Event) -> None:
    payload = event.payload
    backtest_id = uuid.UUID(str(payload["backtest_id"]))
    requester = payload.get("requested_by")
    if requester is None:
        logger.error("policy backtest %s has no requester", backtest_id)
        return
    requester_id = uuid.UUID(str(requester))
    async with scoped_session(QUERY_ROLE, event.org_id, requester_id) as session:
        backtest = await session.scalar(
            select(governance.PolicyBacktest).where(
                governance.PolicyBacktest.id == backtest_id,
                governance.PolicyBacktest.org_id == event.org_id,
            )
        )
        if backtest is None or backtest.policy_kind != "access":
            return
        policy = await session.scalar(
            select(governance.AccessPolicy).where(
                governance.AccessPolicy.id == backtest.policy_id,
                governance.AccessPolicy.org_id == event.org_id,
            )
        )
        if policy is None:
            return
        # Every dataset it holds for; one that is disabled holds for none, and is replayed on its own.
        held: Sequence[Policy] = await policies_held(session, PolicyInForce.id == policy.id) or [
            policy
        ]
        tables = await _tables(session, held)
        if not tables:
            return
        # Only what ran and answered: a refused, failed or timed-out run has no result to compare,
        # and its SQL was never let through.
        runs = (
            await session.scalars(
                select(q.QueryRun)
                .where(
                    q.QueryRun.org_id == event.org_id,
                    # The text first, so that other tables' runs do not use up MAX_RUNS.
                    or_(
                        *(
                            and_(
                                q.QueryRun.source_id == source.id,
                                q.QueryRun.data_space_id == dataset.data_space_id,
                                func.lower(q.QueryRun.sql_generated).contains(
                                    dataset.table_name.lower(), autoescape=True
                                ),
                            )
                            for source, dataset, _ in tables
                        )
                    ),
                    q.QueryRun.status == "succeeded",
                    # A run at an earlier version read that version's table, not the dataset's.
                    q.QueryRun.route == "live",
                    q.QueryRun.started_at >= backtest.window_from,
                    q.QueryRun.started_at <= backtest.window_to,
                    q.QueryRun.sql_executed != "",
                )
                .order_by(q.QueryRun.started_at)
                .limit(MAX_RUNS)
            )
        ).all()
        replays = [(run, reads) for run in runs if (reads := _reads_of(run, tables))]
        askers = {run.principal_id for run, _ in replays}
        users = {
            u.id: u
            for u in (
                await session.scalars(select(org.AppUser).where(org.AppUser.id.in_(askers)))
            ).all()
        }
        columns_of = await covered_columns(session, held)
        groups = {asker: await roles_and_groups(session, asker) for asker in askers}
    # The session is closed by now: replaying takes longer than a transaction may stay open.
    matched = changed = blocked = 0
    affected: set[uuid.UUID] = set()
    for run, reads in replays:
        user = users.get(run.principal_id)
        actor = actor_of(run.caller_kind, user.kind if user else None)
        if not _applies(policy, run.principal_id, *groups[run.principal_id], actor):
            continue
        matched += 1
        if run.caller_kind == "agent_run":
            affected.add(run.caller_id)
        if user is None:
            blocked += 1
            continue
        try:
            source = reads[0][0]
            candidate = await _candidate_hash(run, source, [r[1:] for r in reads], user, columns_of)
            if candidate != run.result_hash:
                changed += 1
        except Exception:
            logger.exception("policy backtest replay failed for query run %s", run.id)
            blocked += 1
    async with scoped_session("svc_governance", event.org_id, requester_id) as write_session:
        await write_session.execute(
            update(governance.PolicyBacktest)
            .where(governance.PolicyBacktest.id == backtest.id)
            .values(
                matched_count=matched,
                auto_handled_count=matched - blocked,
                blocked_count=blocked,
                changed_result_count=changed,
                affected_agent_ids=list(affected),
            )
        )


async def _impact_warning(event: Event) -> None:
    """Create one safe in-app warning per affected agent owner; retries are idempotent."""
    affected = [uuid.UUID(str(value)) for value in event.payload.get("affected_agent_ids") or []]
    if not affected:
        return
    policy_id = event.payload.get("policy_id", str(event.aggregate_id))
    changed = int(event.payload.get("changed_result_count", 0))
    async with scoped_session("svc_notify", event.org_id) as session:
        for user_id in affected:
            exists = await session.scalar(
                select(notify.Notification.id).where(
                    notify.Notification.source_ref == event.event_id,
                    notify.Notification.user_id == user_id,
                    notify.Notification.kind == "alert",
                )
            )
            if exists:
                continue
            session.add(
                notify.Notification(
                    id=uuid.uuid4(),
                    org_id=event.org_id,
                    user_id=user_id,
                    data_space_id=event.payload.get("data_space_id"),
                    kind="alert",
                    title="Quyền dữ liệu sắp thay đổi",
                    body=f"Policy sẽ làm thay đổi {changed} lượt chạy lịch sử của bạn.",
                    link=f"/admin/policies/{policy_id}",
                    source_ref=event.event_id,
                    priority="high",
                )
            )


HANDLERS: dict[str, Handler] = {
    EVENT_TYPE: _backtest,
    IMPACT_WARNING: _impact_warning,
}
