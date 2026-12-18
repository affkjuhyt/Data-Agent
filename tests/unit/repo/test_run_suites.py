"""`make test-related` (tests/run_suites.py): a change runs the test files it touches, not its
suites whole, and test paths given in PYTEST_ARGS replace the suite's directory."""

from __future__ import annotations

import importlib.util
import pathlib
import sys

import pytest

pytestmark = [pytest.mark.unit]

_spec = importlib.util.spec_from_file_location(
    "run_suites", pathlib.Path(__file__).parents[2] / "run_suites.py"
)
assert _spec is not None and _spec.loader is not None
rs = importlib.util.module_from_spec(_spec)
# @dataclass looks its module up in sys.modules while the class is made.
sys.modules["run_suites"] = rs
_spec.loader.exec_module(rs)

WORKER = rs.Suite("integration", "worker_agent", "worker-agent")
API = rs.Suite("integration", "api", "api")
FILES = {
    "tests/integration/worker_agent/test_sql.py": (
        "from services.worker_agent import questions\nfrom .test_answers import build\n"
    ),
    "tests/integration/worker_agent/test_answers.py": "from services.worker_agent import questions\n",
    "tests/integration/worker_agent/test_verified.py": (
        "from services.worker_agent.sqlgen.verified import match\n"
    ),
    "tests/integration/worker_agent/test_adventureworks.py": 'SEED = "v3-adventureworks-seed.sql"\n',
    "tests/integration/worker_agent/test_runs.py": "from services.worker_agent import runs\n",
    "tests/integration/worker_agent/test_follow.py": "from .test_sql import Script\n",
    "tests/integration/api/test_qa_answers.py": "async def test_x(): ...\n",
    "tests/integration/api/test_qa_query.py": "async def test_y(): ...\n",
    "tests/integration/api/test_agent.py": "async def test_z(): ...\n",
}


def related(paths: list[str], suite: object) -> tuple[list[str], bool]:
    return rs.related_tests(paths, suite, FILES)


def test_a_changed_module_runs_the_tests_that_import_it() -> None:
    picked, whole = related(["backend/services/worker_agent/sqlgen/verified.py"], WORKER)
    assert picked == ["tests/integration/worker_agent/test_verified.py"] and not whole
    # And, transitively, the tests that borrow from those (test_follow uses test_sql).
    picked, _ = related(["backend/services/worker_agent/questions.py"], WORKER)
    assert picked == [
        "tests/integration/worker_agent/test_answers.py",
        "tests/integration/worker_agent/test_follow.py",
        "tests/integration/worker_agent/test_sql.py",
    ]


def test_an_api_module_runs_the_test_files_named_after_it() -> None:
    picked, whole = related(["backend/services/api/modules/qa/routes.py"], API)
    assert (
        picked
        == [
            "tests/integration/api/test_qa_answers.py",
            "tests/integration/api/test_qa_query.py",
        ]
        and not whole
    )
    assert related(["backend/services/api/modules/qa/routes.py"], WORKER) == ([], False)


def test_a_changed_test_runs_with_the_tests_that_borrow_from_it() -> None:
    picked, _ = related(["tests/integration/worker_agent/test_answers.py"], WORKER)
    assert picked == [
        "tests/integration/worker_agent/test_answers.py",
        "tests/integration/worker_agent/test_follow.py",
        "tests/integration/worker_agent/test_sql.py",
    ]


def test_a_file_a_test_reads_runs_that_test_in_any_suite() -> None:
    picked, whole = related(["deploy/docker/sql/v3-adventureworks-seed.sql"], WORKER)
    assert picked == ["tests/integration/worker_agent/test_adventureworks.py"] and not whole


def test_what_no_import_reaches_runs_the_suite_whole() -> None:
    assert related(["backend/alembic/sql/dataagent.sql"], WORKER)[1] is True
    assert related(["tests/integration/worker_agent/conftest.py"], WORKER)[1] is True
    assert related(["tests/integration/_db.py"], API)[1] is True
    assert related(["docs/BACKLOG.md"], WORKER) == ([], False)


def test_a_docs_change_runs_the_docs_test() -> None:
    repo = rs.Suite("unit", "repo", "dataagent/dev-tools:local")
    assert rs.suites_for_paths(["docs/design/agent.md"], [repo, WORKER]) == [repo]
    files = {rs.DOCS_TEST: "", "tests/unit/repo/test_k8s_manifests.py": ""}
    assert rs.related_tests(["CLAUDE.md"], repo, files) == ([rs.DOCS_TEST], False)


def test_test_paths_in_pytest_args_go_to_their_own_suite() -> None:
    paths, flags = rs.split_targets(
        "-x tests/integration/api/test_qa_answers.py tests/integration/worker_agent/test_sql.py"
    )
    assert flags == ["-x"]
    assert rs.own_targets(API, paths) == ["tests/integration/api/test_qa_answers.py"]
    assert rs.own_targets(WORKER, paths) == ["tests/integration/worker_agent/test_sql.py"]
    assert rs.own_targets(rs.Suite("unit", "api", "api"), paths) == []


def test_a_small_docker_daemon_runs_one_suite_and_two_workers() -> None:
    # 6 GiB, the laptop OrbStack VM that also runs the cluster.
    jobs, workers = rs.fanout_for(6 << 30, 0)
    assert jobs == 1 and workers == "2"
    # An explicit TEST_JOBS is kept; the worker count still drops.
    assert rs.fanout_for(6 << 30, 3) == (3, "2")
    # CI-sized daemon, and a daemon we could not measure, keep the full fan-out.
    assert rs.fanout_for(16 << 30, 0) == (0, "4")
    assert rs.fanout_for(None, 0) == (0, "4")
    unit_api = rs.Suite("unit", "api", "api")
    assert rs.xdist_args(unit_api, "", "2") == ["-n", "2"]
    assert rs.xdist_args(unit_api, "-n 0", "2") == []
    assert rs.xdist_args(rs.Suite("unit", "crawler", "crawler"), "", "2") == []


def test_a_module_importing_a_changed_one_counts_as_changed_transitively() -> None:
    sources = {
        "backend/services/worker_agent/understand/resolver.py": "import re\n",
        "backend/services/worker_agent/questions.py": (
            "from services.worker_agent.understand.resolver import understand\n"
        ),
        "backend/services/worker_agent/runs.py": "from services.worker_agent import questions\n",
        "backend/services/worker_agent/tiles.py": "import json\n",
    }
    assert rs.importers_of(["backend/services/worker_agent/understand/resolver.py"], sources) == [
        "backend/services/worker_agent/questions.py",
        "backend/services/worker_agent/runs.py",
    ]
    assert rs.importers_of(["docs/README.md"], sources) == []
