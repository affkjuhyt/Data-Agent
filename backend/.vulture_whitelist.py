# Vulture whitelist — names that are USED dynamically (so static analysis can't
# see the reference) and must NOT be reported as dead code.
#
# Structural noise (route handlers, validators, REGISTRY classes, Pydantic/ORM
# field modules) is handled by [tool.vulture] in pyproject.toml. This file is
# for the individual names that are left: each entry is a deliberate "this is
# alive" assertion with its reason, reviewed like code. Vulture only needs to
# see the name used, so an entry is a bare attribute access.
#
# Usage: `make deadcode` (vulture reads this via [tool.vulture].paths).
# ruff: noqa
# mypy: ignore-errors

_ = object()

# Pydantic reads `model_config` off the class; nothing references it by name.
_.model_config

# Attribute writes on third-party objects (psycopg2 connection, openpyxl cells
# and sheets): the library reads them, our code only sets them.
_.autocommit
_.fill
_.font
_.freeze_panes

# ORM columns and record fields the rule answer path read until wave 2 (25/11/2026) deleted it:
# still written, and read by the api, the receipt and the tests (certified metric versions, the
# monitor's due dates, a masked figure's note, how the narrator's check went).
_.certified_by
_.expected_as_of
_.next_due_at
_.stale_note
_.numbers_total
_.untraceable_draft
_.regenerated
_.sentences_dropped
_.output_sha256
_.runtime
