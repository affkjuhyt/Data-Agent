"""Python the model writes over the turn's datasets, run apart from the worker (after DataAgent's
PythonExecutor): a static check of the code, then a child interpreter with no environment, a
temporary directory, CPU and memory limits and a wall-clock timeout.

The code sees each dataset as a pandas DataFrame named by its id (`d1`, `d2`, …) and must leave
its answer in `result` (a DataFrame, a Series, a dict or a number). What it prints comes back too.
AL-05: it may also write SQL over the same datasets, `sql("SELECT … FROM d1 JOIN d2 …")`, run by
DuckDB with its configuration locked (libs/code_sandbox/duck.py) and answered as a DataFrame.
The numbers it computes are deterministic computations over figures already fetched, so they are
traced like any other dataset cell (worker_agent/agentic/verify.py); the model still never
states one itself.

This runs inside the python-sandbox service (services/python_sandbox), a pod with no network
out, no secrets and a read-only filesystem: the checks here are the inner layers, the pod the
boundary. A worker may still run it in place with AGENT_PYTHON_SANDBOX=local.
"""

from __future__ import annotations

import ast
import asyncio
import contextlib
import functools
import json
import logging
import os
import shutil
import signal
import sys
import tempfile
from dataclasses import dataclass
from typing import Any

from libs.code_sandbox import duck

logger = logging.getLogger(__name__)

ALLOWED_IMPORTS = {
    "pandas",
    "numpy",
    "math",
    "statistics",
    "datetime",
    "json",
    "re",
    "collections",
    "itertools",
    "functools",
    "decimal",
}
FORBIDDEN_NAMES = {
    "open",
    "exec",
    "eval",
    "compile",
    "__import__",
    "globals",
    "locals",
    "vars",
    "input",
    "breakpoint",
    "getattr",
    "setattr",
    "delattr",
    "memoryview",
    "exit",
    "quit",
    "help",
}
# Attributes that read or write files, reach the network or evaluate strings.
FORBIDDEN_ATTR_PREFIXES = (
    "read_",
    "to_csv",
    "to_excel",
    "to_json",
    "to_parquet",
    "to_pickle",
    "to_sql",
    "to_hdf",
    "to_feather",
    "to_html",
    "to_latex",
    "to_clipboard",
    "to_markdown",
    "to_stata",
    "to_orc",
    "to_xml",
    "to_gbq",
)
# AL-06: statistical inference, four tests of scipy.stats and nothing else of scipy, imported by
# name only (`from scipy.stats import pearsonr`): scipy.io reads files, scipy is never whole.
# SCIPY_STATS=off takes them away (the spec's rollback).
STATS_FUNCTIONS = frozenset({"pearsonr", "spearmanr", "ttest_ind", "mannwhitneyu"})


def stats_enabled() -> bool:
    return os.environ.get("SCIPY_STATS", "on").strip().lower() != "off"


# pandas and numpy are imported whole (`import pandas as pd`), never a submodule or a name from
# them, so a reader of files or the network cannot be reached by a bare name.
WHOLE_ONLY = {"pandas", "numpy"}
FORBIDDEN_ATTRS = {
    # Frames and code objects lead back to the runner's globals.
    "f_back",
    "f_globals",
    "f_locals",
    "f_builtins",
    "f_code",
    "gi_frame",
    "gi_code",
    "cr_frame",
    "cr_code",
    "ag_frame",
    "ag_code",
    "tb_frame",
    "tb_next",
    # Modules an allowed module holds as an attribute (datetime.sys, json.decoder.re → …).
    "sys",
    "os",
    "modules",
    "builtins",
    "importlib",
    "decoder",
    "encoder",
    "scanner",
    "savetxt",
    "savez",
    "savez_compressed",
    "dump",
    "dumps",
    "loadtxt",
    "genfromtxt",
    "fromregex",
    "DataSource",
    "ExcelFile",
    "ExcelWriter",
    "HDFStore",
    "f2py",
    "compat",
    "core",
    "api",
    "util",
    "plotting",
    "style",
    "memmap",
    "eval",
    "query",
    "io",
    "system",
    "popen",
    "load",
    "save",
    "fromfile",
    "tofile",
    "ctypeslib",
    "lib",
    "testing",
}

TIMEOUT_S = 20
CPU_S = 15
MEMORY_BYTES = 1024 * 1024 * 1024
# AL-05: DuckDB reserves address space it does not use, more with each thread (duck.CONNECT holds
# them to one of each kind; with its defaults, 32 cores need 12 GiB). Code that calls sql()
# runs with this much address space, and with RLIMIT_DATA, which counts the writable memory a
# process maps (the reservation is not), held to SQL_DATA_BYTES: whatever the code allocates, in
# pandas or numpy, stays under the pod's limit, so naming sql() buys no memory (security review of
# AL-05). Code that does not call sql() keeps the 1 GiB above and gets no DuckDB.
SQL_ADDRESS_BYTES = 8 * 1024 * 1024 * 1024
SQL_DATA_BYTES = 1536 * 1024 * 1024
MAX_RESULT_ROWS = 2000
MAX_STDOUT = 4000


@dataclass(frozen=True)
class Limits:
    """What one run may take: wall-clock seconds, CPU seconds, address space."""

    timeout_s: int = TIMEOUT_S
    cpu_s: int = CPU_S
    memory_bytes: int = MEMORY_BYTES

    def view(self) -> dict[str, Any]:
        """As a skill version stores and shows them (BR-94): vCPU, MiB, seconds, no network."""
        return {
            "cpu": max(round(self.cpu_s / self.timeout_s), 1),
            "memory_mb": self.memory_bytes // 1024**2,
            "timeout_s": self.timeout_s,
            "network": False,
        }


# A skill's Python step (UC-03-01, BR-94): 2 vCPU for 120 seconds, 4 GiB, no network. Also the most
# any caller may ask of the sandbox: limits_of never grants more.
SKILL_LIMITS = Limits(timeout_s=120, cpu_s=240, memory_bytes=4 * 1024**3)
# What the server process itself keeps of the pod (python, pandas, the request it holds).
POD_HEADROOM_BYTES = 512 * 1024**2
CGROUP_MEMORY = "/sys/fs/cgroup/memory.max"


def _pod_room() -> int | None:
    """The memory a child may take inside this container's cgroup, or None outside one. An
    address-space limit above the pod's own would let the OOM killer, not the step's limit, end a
    run, and it may pick the server (security review of UC-03-01)."""
    try:
        with open(CGROUP_MEMORY) as f:
            raw = f.read().strip()
    except OSError:
        return None
    return max(int(raw) - POD_HEADROOM_BYTES, MEMORY_BYTES // 4) if raw.isdigit() else None


def limits_of(raw: Any, default: Limits | None = None) -> Limits:
    """Limits from a skill version's sandbox_limits ({cpu, memory_mb, timeout_s}) or a request,
    each capped at SKILL_LIMITS; what is absent or not positive keeps `default`'s."""
    base = default or Limits()
    if not isinstance(raw, dict):
        return base

    def number(key: str) -> float | None:
        value = raw.get(key)
        if isinstance(value, bool) or not isinstance(value, int | float) or value <= 0:
            return None
        return float(value)

    timeout = number("timeout_s")
    timeout_s = int(min(timeout, SKILL_LIMITS.timeout_s)) if timeout else base.timeout_s
    cpu = number("cpu")
    cpu_s = int(min(cpu, 2) * timeout_s) if cpu else min(base.cpu_s, SKILL_LIMITS.cpu_s)
    memory = number("memory_mb")
    memory_bytes = (
        int(min(memory * 1024**2, SKILL_LIMITS.memory_bytes)) if memory else base.memory_bytes
    )
    room = _pod_room()
    if room is not None:
        memory_bytes = min(memory_bytes, room)
    return Limits(timeout_s=timeout_s, cpu_s=cpu_s, memory_bytes=memory_bytes)


class CodeRejected(ValueError):
    pass


def _forbidden_name(name: str) -> bool:
    # A leading underscore reaches a module's private imports (collections._sys, …).
    return (
        (name.startswith("_") and name != "_")
        or "__" in name
        or name in FORBIDDEN_NAMES
        or name in FORBIDDEN_ATTRS
        or name.startswith(FORBIDDEN_ATTR_PREFIXES)
    )


def check(code: str) -> None:
    """CodeRejected when the code imports, calls or reaches what the sandbox does not allow."""
    try:
        tree = ast.parse(code)
    except SyntaxError as exc:
        raise CodeRejected(f"lỗi cú pháp dòng {exc.lineno}: {exc.msg}") from exc
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                top = alias.name.split(".")[0]
                if top not in ALLOWED_IMPORTS or (top in WHOLE_ONLY and "." in alias.name):
                    raise CodeRejected(f"không được import {alias.name}")
        elif isinstance(node, ast.ImportFrom) and node.module == "scipy.stats" and not node.level:
            for alias in node.names:
                if not stats_enabled() or alias.name not in STATS_FUNCTIONS:
                    raise CodeRejected(
                        f"không được import {alias.name} từ scipy.stats; chỉ "
                        + ", ".join(sorted(STATS_FUNCTIONS))
                    )
                if alias.asname and _forbidden_name(alias.asname):
                    raise CodeRejected(f"không được đặt tên {alias.asname}")
        elif isinstance(node, ast.ImportFrom):
            module = node.module or ""
            top = module.split(".")[0]
            if top not in ALLOWED_IMPORTS or top in WHOLE_ONLY or node.level:
                raise CodeRejected(f"không được import từ {module}")
            for alias in node.names:
                if _forbidden_name(alias.name) or _forbidden_name(alias.asname or ""):
                    raise CodeRejected(f"không được import {alias.name}")
        elif isinstance(node, ast.Name) and _forbidden_name(node.id):
            raise CodeRejected(f"không được dùng {node.id}")
        elif isinstance(node, ast.Attribute):
            if (
                node.attr.startswith("_")
                or node.attr in FORBIDDEN_ATTRS
                or node.attr.startswith(FORBIDDEN_ATTR_PREFIXES)
            ):
                raise CodeRejected(f"không được dùng .{node.attr}")
        elif isinstance(node, ast.Constant) and isinstance(node.value, str) and "__" in node.value:
            raise CodeRejected("không được dùng chuỗi có '__'")


# Runs in the child: builds the DataFrames, runs the code with a narrowed builtins and import,
# and prints one JSON line with the result.
RUNNER = r"""
import builtins, io, json, re, sys, contextlib
import pandas as pd, numpy as np
try:
    import duckdb
except ImportError:
    duckdb = None
ALLOWED = set(json.loads(sys.argv[1]))
DUCK = json.loads(sys.argv[3])
# AL-06: scipy.stats is imported here, before the audit hook: its own imports reach modules the
# hook refuses (multiprocessing). The code may then import its four tests by name.
if DUCK.get("stats"):
    import scipy.stats
payload = json.loads(sys.stdin.read())
def make_import(allowed, real_import):
    def guarded_import(name, globals=None, locals=None, fromlist=(), level=0):
        # Only the analysis code imports through this: a library's own imports use its
        # module's builtins, not these, so nothing outside the list is let through here.
        if level or name.split(".")[0] not in allowed:
            raise ImportError("import not allowed: " + name)
        return real_import(name, globals, locals, fromlist, level)
    return guarded_import
guarded_import = make_import(frozenset(ALLOWED), builtins.__import__)
del make_import
safe = {k: getattr(builtins, k) for k in dir(builtins) if k not in json.loads(sys.argv[2])}
safe["__import__"] = guarded_import
env = {"__builtins__": safe, "pd": pd, "np": np}
for name, ds in payload["datasets"].items():
    frame = pd.DataFrame(ds["rows"], columns=ds["columns"])
    for col in frame.columns:
        converted = pd.to_numeric(frame[col], errors="coerce")
        if converted.notna().sum() == frame[col].notna().sum():
            frame[col] = converted
    env[name] = frame
# AL-05: sql() over the datasets, on a DuckDB connection configured and locked before the code
# runs (duck.SETTINGS). The code gets the function, never the connection: it lives in the
# closure, and the static check refuses every name with "__".
if duckdb is not None and DUCK["enabled"]:
    def make_sql(con, bad):
        def sql(query):
            if not isinstance(query, str):
                raise TypeError("sql() takes one SQL string")
            hit = bad.search(query)
            if hit:
                raise PermissionError("sandbox: SQL may not use " + hit.group(0).strip())
            return con.sql(query).df()
        return sql
    connection = duckdb.connect(":memory:", config=DUCK["connect"])
    for statement in DUCK["settings"]:
        connection.execute(statement)
    for name in payload["datasets"]:
        connection.register(name, env[name])
    env["sql"] = make_sql(connection, re.compile(DUCK["forbidden"], re.IGNORECASE))
    del make_sql, connection
# The boundary the static check cannot be: an audit hook (which Python code cannot remove) that
# refuses writes, reads outside the interpreter's own libraries, processes, sockets and the
# loading of modules that reach the system, from here on.
def install_guard():
    # The policy lives in this closure's frozen values, never in a global the analysis code
    # could rebind; the factory and its names are deleted before the code runs.
    import os
    libs = tuple(
        os.path.realpath(p)
        for p in sys.path
        if p and ("site-packages" in p or os.path.realpath(p).startswith(os.path.realpath(sys.base_prefix)))
    )
    sep = os.sep
    realpath, fsdecode = os.path.realpath, os.fsdecode
    read_only = os.O_RDONLY
    access_mode = getattr(os, "O_ACCMODE", 3)
    write_flags = os.O_CREAT | os.O_TRUNC | os.O_APPEND | os.O_EXCL
    denied_events = ("os.system", "os.exec", "os.spawn", "os.posix_spawn", "os.fork",
        "os.forkpty", "os.kill", "os.remove", "os.rename", "os.rmdir", "os.mkdir", "os.chmod",
        "os.chown", "os.link", "os.symlink", "os.truncate", "os.utime", "os.putenv",
        "os.unsetenv", "os.chdir", "subprocess.", "socket.", "ctypes.", "shutil.", "urllib.",
        "http.", "ftplib.", "smtplib.", "sqlite3.", "pty.", "fcntl.", "resource.", "pickle.",
        "glob.", "tempfile.", "webbrowser.", "sys.settrace", "sys.setprofile", "code.", "mmap.",
        "sys.addaudithook")
    denied_modules = frozenset({"subprocess", "socket", "_socket", "ssl", "ctypes", "_ctypes",
        "multiprocessing", "pty", "shutil", "urllib", "http", "ftplib", "smtplib", "asyncio",
        "signal", "importlib", "pickle", "_pickle", "marshal", "mmap", "sqlite3", "tempfile",
        "webbrowser", "pathlib"})

    def inside(path):
        real = realpath(fsdecode(path))
        return any(real == lib or real.startswith(lib + sep) for lib in libs)

    def guard(event, args):
        if event == "open":
            path, mode = args[0], args[1] or "r"
            flags = args[2] if len(args) > 2 and isinstance(args[2], int) else 0
            writing = (
                any(m in str(mode) for m in "wax+")
                or (flags & access_mode) != read_only
                or flags & write_flags
            )
            if writing or not isinstance(path, (str, bytes)) or not inside(path):
                raise PermissionError("sandbox: no file access")
        elif event in ("os.listdir", "os.scandir"):
            # importlib lists the library folders when a library imports lazily; nothing else.
            target = args[0] if args and isinstance(args[0], (str, bytes)) else "."
            if not inside(target):
                raise PermissionError("sandbox: no file access")
        elif event == "import" and str(args[0]).split(".")[0] in denied_modules:
            raise ImportError("sandbox: import not allowed")
        elif event.startswith(denied_events):
            raise PermissionError("sandbox: " + event + " not allowed")

    sys.addaudithook(guard)
code_object = compile(payload["code"], "<analysis>", "exec")
install_guard()
del install_guard, safe
out = io.StringIO()
error = None
try:
    with contextlib.redirect_stdout(out):
        exec(code_object, env)
except Exception as exc:
    error = type(exc).__name__ + ": " + str(exc)[:500]
result = env.get("result")
def plain(v):
    if isinstance(v, (np.integer,)): return int(v)
    if isinstance(v, (np.floating,)): return None if np.isnan(v) else float(v)
    if isinstance(v, float) and v != v: return None
    if isinstance(v, (pd.Timestamp,)): return v.isoformat()
    if isinstance(v, (str, int, float, bool)) or v is None: return v
    return str(v)
shape = None
if error is None and result is not None:
    if isinstance(result, pd.Series):
        result = result.reset_index()
    if isinstance(result, pd.DataFrame):
        if not isinstance(result.index, pd.RangeIndex):
            result = result.reset_index()
        cols = [str(c) for c in result.columns]
        rows = [[plain(v) for v in r] for r in result.itertuples(index=False, name=None)]
        shape = {"columns": cols, "rows": rows[:MAXROWS], "truncated": len(rows) > MAXROWS}
    elif isinstance(result, dict):
        shape = {"columns": ["chỉ tiêu", "giá trị"], "rows": [[str(k), plain(v)] for k, v in result.items()], "truncated": False}
    else:
        shape = {"columns": ["giá trị"], "rows": [[plain(result)]], "truncated": False}
print(json.dumps({"error": error, "result": shape, "stdout": out.getvalue()[-STDOUT:]}, ensure_ascii=False))
""".replace("MAXROWS", str(MAX_RESULT_ROWS)).replace("STDOUT", str(MAX_STDOUT))


@dataclass
class Execution:
    ok: bool
    columns: list[str]
    rows: list[list[Any]]
    truncated: bool
    stdout: str
    error: str | None
    # False when the code never reached a sandbox (the service refused the connection or answered
    # an error status): the tool is down, the code is not wrong (client.run).
    reached: bool = True


def uses_stats(code: str) -> bool:
    """Whether the code imports from scipy.stats (the static check has held it to four tests)."""
    try:
        tree = ast.parse(code)
    except SyntaxError:
        return False
    return any(isinstance(n, ast.ImportFrom) and n.module == "scipy.stats" for n in ast.walk(tree))


def uses_sql(code: str) -> bool:
    """Whether the code calls sql(): it then gets DuckDB and the address space DuckDB needs."""
    try:
        tree = ast.parse(code)
    except SyntaxError:
        return False
    return any(isinstance(n, ast.Name) and n.id == "sql" for n in ast.walk(tree))


def _limits(
    memory: int = MEMORY_BYTES, data: int | None = None, cpu: int = CPU_S
) -> None:  # pragma: no cover
    import resource

    resource.setrlimit(resource.RLIMIT_CPU, (cpu, cpu))
    # macOS refuses RLIMIT_AS; the pod's memory limit still applies there.
    with contextlib.suppress(ValueError, OSError):
        resource.setrlimit(resource.RLIMIT_AS, (memory, memory))
        if data is not None:
            resource.setrlimit(resource.RLIMIT_DATA, (data, data))
    os.setsid()


_NO_NETWORK: list[str] | None = None
_PROBE = asyncio.Lock()


async def _no_network() -> list[str]:
    """`unshare -rn` before the interpreter when this host lets an unprivileged process open a
    network namespace with no interface; else nothing (the static check still applies). Probed
    once per worker."""
    global _NO_NETWORK
    async with _PROBE:
        if _NO_NETWORK is not None:
            return _NO_NETWORK
        found: list[str] = []
        unshare = shutil.which("unshare")
        if unshare:
            probe = await asyncio.create_subprocess_exec(
                unshare,
                "-rn",
                "true",
                stdout=asyncio.subprocess.DEVNULL,
                stderr=asyncio.subprocess.DEVNULL,
            )
            if await probe.wait() == 0:
                found = [unshare, "-rn"]
        if not found:
            # The audit hook still refuses sockets; the namespace is the layer below it.
            logger.warning("analysis sandbox: no network namespace on this host")
        _NO_NETWORK = found
    return _NO_NETWORK


async def run(
    code: str, datasets: dict[str, dict[str, Any]], limits: Limits | None = None
) -> Execution:
    check(code)
    limits = limits or Limits()
    with_sql = uses_sql(code)
    payload = json.dumps({"code": code, "datasets": datasets}, ensure_ascii=False, default=str)
    with tempfile.TemporaryDirectory(prefix="analysis-") as cwd:
        proc = await asyncio.create_subprocess_exec(
            *(await _no_network()),
            sys.executable,
            "-I",
            "-c",
            RUNNER,
            # scipy only for the code the static check let import its four tests.
            json.dumps(sorted(ALLOWED_IMPORTS | ({"scipy"} if uses_stats(code) else set()))),
            json.dumps(sorted(FORBIDDEN_NAMES - {"__import__"})),
            json.dumps(
                {
                    "enabled": with_sql,
                    "stats": uses_stats(code),
                    "connect": duck.CONNECT,
                    "settings": list(duck.SETTINGS),
                    "forbidden": duck.FORBIDDEN_SQL.pattern,
                }
            ),
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            cwd=cwd,
            env={"PATH": "/usr/bin:/bin", "HOME": cwd, "OPENBLAS_NUM_THREADS": "1"},
            preexec_fn=functools.partial(_limits, SQL_ADDRESS_BYTES, SQL_DATA_BYTES, limits.cpu_s)
            if with_sql
            # RLIMIT_DATA too: the writable memory the code maps, whatever it reserves.
            else functools.partial(_limits, limits.memory_bytes, limits.memory_bytes, limits.cpu_s),
        )
        try:
            out, err = await asyncio.wait_for(proc.communicate(payload.encode()), limits.timeout_s)
        except TimeoutError:
            return Execution(False, [], [], False, "", f"quá {limits.timeout_s} giây")
        finally:
            # The child leads its own session (setsid): whatever it left running goes with it,
            # so nothing of one run waits in the pod for the next.
            with contextlib.suppress(ProcessLookupError, PermissionError):
                os.killpg(proc.pid, signal.SIGKILL)
            with contextlib.suppress(ProcessLookupError):
                await proc.wait()
    if proc.returncode != 0:
        tail = err.decode(errors="replace").strip().splitlines()[-1:] or ["lỗi không rõ"]
        return Execution(False, [], [], False, "", tail[0][:300])
    try:
        answer = json.loads(out.decode().strip().splitlines()[-1])
    except (ValueError, IndexError):
        return Execution(False, [], [], False, "", "không đọc được kết quả")
    shape = answer.get("result") or {}
    return Execution(
        ok=answer.get("error") is None and bool(shape),
        columns=shape.get("columns", []),
        rows=shape.get("rows", []),
        truncated=bool(shape.get("truncated")),
        stdout=answer.get("stdout", ""),
        error=answer.get("error") or (None if shape else "code không gán biến result"),
    )
