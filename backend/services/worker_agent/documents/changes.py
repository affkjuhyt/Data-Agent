"""What changed between two versions of a document, section by section.

Versions are documents on the supersedes chain. A section is the chunk's `section_path`
(the heading the chunker already cut). The comparison is the text, not an embedding: a
heading whose words moved is a change a person can read.
"""

from __future__ import annotations

# How much of a section's text a timeline row keeps. The rest is the same section, longer.
EXCERPT = 400


def section_diff(
    before: list[tuple[str, str]], after: list[tuple[str, str]]
) -> list[dict[str, str]]:
    """Added, removed and changed sections. `before` and `after` are (section path, text).

    Several chunks of one heading are one section. An empty path is the document's untitled
    body. Equal text is not a change."""
    old, new = _group(before), _group(after)
    changes: list[dict[str, str]] = []
    for key in sorted(set(old) | set(new)):
        earlier, later = old.get(key), new.get(key)
        if earlier == later:
            continue
        if earlier is None:
            kind = "added"
        elif later is None:
            kind = "removed"
        else:
            kind = "changed"
        changes.append(
            {
                "section": key or "(không mục)",
                "kind": kind,
                "before": (earlier or "")[:EXCERPT],
                "after": (later or "")[:EXCERPT],
            }
        )
    return changes


def _group(rows: list[tuple[str, str]]) -> dict[str, str]:
    grouped: dict[str, str] = {}
    for path, text in rows:
        key = (path or "").strip()
        piece = " ".join(text.split())
        if not piece:
            continue
        grouped[key] = f"{grouped[key]}\n{piece}".strip() if key in grouped else piece
    return grouped
