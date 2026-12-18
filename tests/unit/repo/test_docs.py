"""docs/ follows its own conventions (docs/README.md §2): links resolve, citations in code resolve, every
design file is in the index, names are plain, design files hold no history."""

from __future__ import annotations

import pathlib
import re

import pytest

pytestmark = [pytest.mark.unit]

ROOT = pathlib.Path(__file__).parents[3]
DOCS = ROOT / "docs"

# Released migrations and generated schema files keep the doc paths they were written with; the
# redirect table in docs/README.md resolves those.
FROZEN = (
    "backend/alembic/versions/",
    "backend/alembic/sql/",
    "backend/schema/csdl/definitions.json",
    "backend/schema/csdl/source/",
    "backend/libs/dataagent_db/models/",
)
SKIPPED_DIRS = {
    ".git",
    "node_modules",
    ".venv",
    "graphify-out",
    "dist",
    ".claude",
    ".superpowers",
    "__pycache__",
}
CODE_SUFFIXES = {
    ".py",
    ".ts",
    ".tsx",
    ".css",
    ".yaml",
    ".yml",
    ".sql",
    ".md",
    ".toml",
    ".json",
    ".sh",
    ".j2",
}
CODE_NAMES = {"Makefile", "Tiltfile", ".importlinter", ".env.example", "Dockerfile"}
# In-progress work on another branch reads these paths; they move when it merges.
PENDING = ("docs/superpowers/",)

LINK = re.compile(r"\[[^\]]*\]\(([^)\s]+)\)")
CITATION = re.compile(
    r"(?<![\w/])docs/[A-Za-z0-9_./-]+\.(?:md|tsv|json|jsonl)(?:\s*§\s*(\d+(?:\.\d+)*))?"
)
HISTORY_MARKERS = ("Lỗi thời", "Đã làm (", "HEAD `")


def _tracked_text_files() -> list[pathlib.Path]:
    found = []
    for path in ROOT.rglob("*"):
        rel = path.relative_to(ROOT)
        if (
            any(part in SKIPPED_DIRS for part in rel.parts)
            or not path.is_file()
            or path.is_symlink()
        ):
            continue
        if path.suffix in CODE_SUFFIXES or path.name in CODE_NAMES:
            found.append(path)
    return found


def _slug(heading: str) -> str:
    return re.sub(r"[^\w\- ]", "", heading.strip().lower()).replace(" ", "-")


def _headings(path: pathlib.Path) -> list[str]:
    return [
        m.group(1) for m in re.finditer(r"^#{1,6} (.+)$", path.read_text(encoding="utf-8"), re.M)
    ]


def _has_section(path: pathlib.Path, number: str) -> bool:
    return any(re.match(rf"{re.escape(number)}[.\s]", h) for h in _headings(path))


def _markdown_sources() -> list[pathlib.Path]:
    return [*DOCS.rglob("*.md"), ROOT / "CLAUDE.md", ROOT / "README.md"]


def test_relative_links_resolve() -> None:
    broken = []
    for source in _markdown_sources():
        prose = re.sub(r"```.*?```|`[^`\n]*`", "", source.read_text(encoding="utf-8"), flags=re.S)
        for target in LINK.findall(prose):
            if re.match(r"[a-z]+:", target) or target.startswith("#"):
                continue
            file_part, _, anchor = target.partition("#")
            resolved = (source.parent / file_part).resolve()
            if not resolved.exists():
                broken.append(f"{source.relative_to(ROOT)} → {target}")
            elif (
                anchor
                and resolved.suffix == ".md"
                and anchor not in {_slug(h) for h in _headings(resolved)}
            ):
                broken.append(f"{source.relative_to(ROOT)} → {target} (no such heading)")
    assert not broken, "\n".join(broken)


def test_doc_citations_in_code_resolve() -> None:
    broken = []
    for source in _tracked_text_files():
        rel = source.relative_to(ROOT).as_posix()
        if rel.startswith(("docs/", *FROZEN)):
            continue
        for match in CITATION.finditer(source.read_text(encoding="utf-8", errors="ignore")):
            cited = match.group(0).split("§")[0].strip()
            target = ROOT / cited
            if cited.startswith(PENDING) and target.exists():
                continue
            if not target.exists():
                broken.append(f"{rel} → {cited}")
            elif (
                match.group(1)
                and target.suffix == ".md"
                and not _has_section(target, match.group(1))
            ):
                broken.append(f"{rel} → {cited} §{match.group(1)} (no such section)")
    assert not broken, "\n".join(broken)


def test_every_design_file_is_in_the_index() -> None:
    index = DOCS / "README.md"
    listed = {
        (DOCS / t.partition("#")[0]).resolve()
        for t in LINK.findall(index.read_text(encoding="utf-8"))
    }
    unindexed_folders = ("research/", "eval/", "specs/", "design/checklist/", "superpowers/")
    missing = [
        p.relative_to(DOCS).as_posix()
        for p in DOCS.rglob("*.md")
        if p != index
        and not p.relative_to(DOCS).as_posix().startswith(unindexed_folders)
        and p.resolve() not in listed
    ]
    assert not missing, f"not linked from docs/README.md: {missing}"


def test_names_are_plain() -> None:
    bad = []
    for path in DOCS.rglob("*"):
        rel = path.relative_to(DOCS).as_posix()
        if rel.startswith("superpowers/"):
            continue
        if not rel.isascii() or " " in rel:
            bad.append(rel)
        elif path.is_file() and path.parent == DOCS:
            if not re.fullmatch(r"[A-Z][A-Z0-9-]*\.md", path.name):
                bad.append(rel)
        elif path.is_file() and not re.fullmatch(
            r"(README|[a-z0-9][a-z0-9.-]*)\.(md|tsv|json)", path.name
        ):
            bad.append(rel)
    assert not bad, f"names break docs/README.md §2: {bad}"


def test_design_files_describe_the_present() -> None:
    found = [
        f"{p.relative_to(DOCS)}: {marker!r}"
        for p in [
            *(DOCS / "design").glob("*.md"),
            *(DOCS / n for n in ("PRODUCT.md", "ARCHITECTURE.md")),
        ]
        for marker in HISTORY_MARKERS
        if marker in p.read_text(encoding="utf-8")
    ]
    assert not found, "\n".join(found)


def test_every_spec_states_its_status() -> None:
    missing = [
        p.name
        for p in (DOCS / "specs").glob("*.md")
        if "Trạng thái:" not in p.read_text(encoding="utf-8")
    ]
    assert not missing, missing
