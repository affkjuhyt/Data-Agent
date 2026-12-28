"""Every event type written to an outbox is claimed by a handler or is a record nothing reacts to
(libs/contracts/events.RECORD_ONLY), so no row waits unpublished for ever.

The writers are read from the source, not imported: no image imports every service. Worker-agent's
handlers are imported; worker-ingest's, the crawler's and worker-document's, literal dicts, are
read from their source. A write is an
`event_type=` keyword of an `<schema>.Outbox(...)` (or `insert(<schema>.Outbox).values(...)`), an
argument a helper forwards there, or a literal of a routine's `INSERT INTO <schema>.outbox`."""

from __future__ import annotations

import ast
import collections
import pathlib
import re

import pytest

from libs.contracts import events
from services.worker_agent import main

pytestmark = [pytest.mark.unit]

ROOT = pathlib.Path(__file__).parents[3]
OTHER_RELAYS = (
    "backend/services/worker_ingest/worker.py",
    "backend/services/crawler/main.py",
    "backend/services/worker_document/handler.py",
)
EVENT = re.compile(r"[a-z_]+(?:\.[a-z_]+)+")
SKIPPED = (("backend", "alembic"), ("backend", "libs", "dataagent_db", "models"))
# Writes whose type is built at run time, with every value they take.
DYNAMIC = {
    "f'access_request.{row.status}'": {
        "access_request.approved",
        "access_request.narrowed",
        "access_request.rejected",
    },
    "f'data_space_member.{verb}'": {
        "data_space_member.created",
        "data_space_member.updated",
        "data_space_member.removed",
    },
}


def _module_values(tree: ast.Module) -> dict[str, ast.expr]:
    found: dict[str, ast.expr] = {}
    for node in tree.body:
        if isinstance(node, ast.Assign | ast.AnnAssign) and node.value is not None:
            for target in node.targets if isinstance(node, ast.Assign) else [node.target]:
                if isinstance(target, ast.Name):
                    found[target.id] = node.value
    return found


def _name(node: ast.expr) -> str | None:
    return node.id if isinstance(node, ast.Name) else getattr(node, "attr", None)


def _writes_outbox(call: ast.Call) -> bool:
    return "Outbox" in ast.unparse(call.func)


def _params(fn: ast.FunctionDef | ast.AsyncFunctionDef) -> tuple[list[str], set[str]]:
    positional = [a.arg for a in fn.args.posonlyargs + fn.args.args]
    return positional, set(positional) | {a.arg for a in fn.args.kwonlyargs}


class Writers:
    """The event types a set of Python sources and SQL routines write, and what it cannot tell."""

    def __init__(self, sources: dict[str, str], routines: dict[str, str]) -> None:
        self.trees = {path: ast.parse(text) for path, text in sources.items()}
        self.values = {path: _module_values(tree) for path, tree in self.trees.items()}
        self.by_name: dict[str, list[ast.expr]] = collections.defaultdict(list)
        for found in self.values.values():
            for name, value in found.items():
                self.by_name[name].append(value)
        self.functions: dict[tuple[str, str], ast.FunctionDef | ast.AsyncFunctionDef] = {}
        for path, tree in self.trees.items():
            for fn in ast.walk(tree):
                if isinstance(fn, ast.FunctionDef | ast.AsyncFunctionDef):
                    self.functions.setdefault((path, fn.name), fn)
        self.forwarded = self._forwarders()
        self.written: dict[str, set[str]] = collections.defaultdict(set)
        self.unknown: list[str] = []
        for path, tree in self.trees.items():
            self._scan(path, tree)
        for path, text in routines.items():
            for insert in re.finditer(r"INSERT INTO\s+\w+\.outbox\b(.*?);", text, re.S):
                for literal in re.findall(r"'([^']*)'", insert.group(1)):
                    if EVENT.fullmatch(literal):
                        self.written[literal].add(path)

    def _callees(self, path: str, call: ast.Call) -> list[tuple[str, str]]:
        name = _name(call.func)
        if name is None:
            return []
        if (path, name) in self.functions:
            return [(path, name)]
        return [key for key in self.functions if key[1] == name]

    def _argument(self, call: ast.Call, key: tuple[str, str]) -> ast.expr | None:
        parameter = self.forwarded[key]
        for keyword in call.keywords:
            if keyword.arg == parameter:
                return keyword.value
        positional, _ = _params(self.functions[key])
        if parameter not in positional:
            return None
        index = positional.index(parameter) - (positional[:1] in (["self"], ["cls"]))
        if 0 <= index < len(call.args) and not isinstance(call.args[index], ast.Starred):
            return call.args[index]
        return None

    def _forwarders(self) -> dict[tuple[str, str], str]:
        """Functions that pass one of their parameters on as the event type, to a fixed point."""
        forwarded: dict[tuple[str, str], str] = {}
        self.forwarded = forwarded
        grew = True
        while grew:
            grew = False
            for (path, name), fn in self.functions.items():
                if (path, name) in forwarded:
                    continue
                _, names = _params(fn)
                for call in ast.walk(fn):
                    if not isinstance(call, ast.Call):
                        continue
                    passed: list[ast.expr | None] = []
                    if _writes_outbox(call):
                        passed += [k.value for k in call.keywords if k.arg == "event_type"]
                    passed += [
                        self._argument(call, key)
                        for key in self._callees(path, call)
                        if key in forwarded
                    ]
                    hit = next(
                        (a.id for a in passed if isinstance(a, ast.Name) and a.id in names), None
                    )
                    if hit:
                        forwarded[(path, name)] = hit
                        grew = True
                        break
        return forwarded

    def _resolve(
        self, node: ast.expr, path: str, local: dict[str, list[ast.expr]]
    ) -> set[str] | None:
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            return {node.value}
        if isinstance(node, ast.JoinedStr):
            return DYNAMIC.get(ast.unparse(node))
        if isinstance(node, ast.IfExp):
            body, orelse = (
                self._resolve(node.body, path, local),
                self._resolve(node.orelse, path, local),
            )
            return None if body is None or orelse is None else body | orelse
        if isinstance(node, ast.Subscript):
            table = self._candidates(_name(node.value), path, local)
            found = {
                v.value
                for t in table
                if isinstance(t, ast.Dict)
                for v in t.values
                if isinstance(v, ast.Constant) and isinstance(v.value, str)
            }
            return found or None
        found = set()
        for candidate in self._candidates(_name(node), path, local):
            if not (isinstance(candidate, ast.Constant) and isinstance(candidate.value, str)):
                return None
            found.add(candidate.value)
        return found or None

    def _candidates(
        self, name: str | None, path: str, local: dict[str, list[ast.expr]]
    ) -> list[ast.expr]:
        if name is None:
            return []
        if name in local:
            return local[name]
        if name in self.values[path]:
            return [self.values[path][name]]
        return self.by_name.get(name, [])

    def _scan(self, path: str, tree: ast.Module) -> None:
        parents = {child: node for node in ast.walk(tree) for child in ast.iter_child_nodes(node)}
        assigned: dict[ast.AST, dict[str, list[ast.expr]]] = {}
        for call in ast.walk(tree):
            if not isinstance(call, ast.Call):
                continue
            fn = parents.get(call)
            while fn is not None and not isinstance(fn, ast.FunctionDef | ast.AsyncFunctionDef):
                fn = parents.get(fn)
            own = _params(fn)[1] if fn is not None else set()
            local = assigned.setdefault(fn, _assignments(fn)) if fn is not None else {}
            sites = (
                [k.value for k in call.keywords if k.arg == "event_type"]
                if _writes_outbox(call)
                else []
            )
            for key in self._callees(path, call):
                if key in self.forwarded and (argument := self._argument(call, key)) is not None:
                    sites.append(argument)
                    break
            for site in sites:
                if isinstance(site, ast.Name) and site.id in own:
                    continue  # resolved where this forwarder is called
                if isinstance(site, ast.Attribute) and site.attr == "event_type":
                    continue  # the handled event written again (a retry): already claimed
                types = self._resolve(site, path, local)
                if types is None:
                    self.unknown.append(f"{path}:{site.lineno} {ast.unparse(site)}")
                for event_type in types or ():
                    self.written[event_type].add(path)


def _assignments(fn: ast.AST) -> dict[str, list[ast.expr]]:
    found: dict[str, list[ast.expr]] = collections.defaultdict(list)
    for node in ast.walk(fn):
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name):
                    found[target.id].append(node.value)
    return found


def _handled(writers: Writers) -> set[str]:
    """The types some relay dispatches: worker-agent's map, and the other relays' HANDLERS keys,
    each a literal or a constant of its own service."""
    handled = {t for t, handler in main.HANDLERS.items() if handler is not main.acknowledge}
    for path in OTHER_RELAYS:
        service = path.rsplit("/", 1)[0]
        table = writers.values[path]["HANDLERS"]
        assert isinstance(table, ast.Dict)
        for key in table.keys:
            assert key is not None
            name = _name(key)
            values = (
                [key]
                if isinstance(key, ast.Constant)
                else [
                    found[name]
                    for p, found in writers.values.items()
                    if p.startswith(service) and name in found
                ]
            )
            assert len(values) == 1 and isinstance(values[0], ast.Constant), ast.unparse(key)
            handled.add(values[0].value)
    return handled


@pytest.fixture(scope="module")
def repo() -> Writers:
    sources = {
        str(p.relative_to(ROOT)): p.read_text()
        for p in sorted((ROOT / "backend").rglob("*.py"))
        if not any(p.relative_to(ROOT).parts[: len(s)] == s for s in SKIPPED)
    }
    routines = {
        str(p.relative_to(ROOT)): p.read_text()
        for p in sorted((ROOT / "backend" / "schema" / "csdl" / "routines").glob("*.sql"))
    }
    return Writers(sources, routines)


def test_every_write_names_a_type_the_reader_can_tell(repo: Writers) -> None:
    assert repo.unknown == [], "an event type built at run time: list its values in DYNAMIC"


def test_every_written_type_is_handled_or_a_record(repo: Writers) -> None:
    handled = _handled(repo)
    waiting = {t: sorted(where) for t, where in repo.written.items() if EVENT.fullmatch(t)}
    unclaimed = {t: w for t, w in waiting.items() if t not in handled | events.RECORD_ONLY}
    assert not unclaimed, (
        "a handler, or the type in libs/contracts/events.RECORD_ONLY:\n"
        + "\n".join(f"{event_type}\t{where[0]}" for event_type, where in sorted(unclaimed.items()))
    )


def test_a_record_is_written_and_has_no_handler(repo: Writers) -> None:
    handled = _handled(repo)
    assert sorted(events.RECORD_ONLY & handled) == []
    assert sorted(events.RECORD_ONLY - set(repo.written)) == []


def test_a_new_type_nobody_claims_is_caught() -> None:
    sample = """
from libs.dataagent_db.models import qa

def _emit(session, kind, aggregate_id):
    session.add(qa.Outbox(event_type=kind, aggregate_id=aggregate_id))

def handler(session, row):
    _emit(session, "thing.happened", row.id)
    session.add(qa.Outbox(event_type=f"thing.{row.verb}"))
"""
    writers = Writers(
        {"m.py": sample}, {"x.sql": "INSERT INTO qa.outbox (event_type) VALUES ('thing.sealed');"}
    )
    assert set(writers.written) == {"thing.happened", "thing.sealed"}
    assert writers.unknown == ["m.py:9 f'thing.{row.verb}'"]
