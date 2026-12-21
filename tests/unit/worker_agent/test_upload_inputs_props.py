"""upload_inputs: the same choices give the same fingerprint, any changed choice another one."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st

from libs.tabular.inputs import FIELDS, upload_inputs

pytestmark = [pytest.mark.unit]

json_value = st.recursive(
    st.none() | st.booleans() | st.integers() | st.text(max_size=8),
    lambda inner: st.lists(inner, max_size=3)
    | st.dictionaries(st.text(max_size=4), inner, max_size=3),
    max_leaves=8,
)
choices = st.fixed_dictionaries({name: json_value for name in FIELDS} | {"layout": json_value})


def _upload(chosen: dict[str, Any], **validation: Any) -> SimpleNamespace:
    fields = {name: chosen[name] for name in FIELDS}
    return SimpleNamespace(**fields, validation={"layout": chosen["layout"], **validation})


@given(choices)
def test_the_check_and_its_own_output_do_not_change_the_fingerprint(chosen: dict[str, Any]) -> None:
    reordered = {k: chosen[k] for k in reversed(list(chosen))}
    assert upload_inputs(_upload(chosen)) == upload_inputs(
        _upload(reordered, row_count=3, inputs="older")
    )


@given(choices, st.sampled_from([*FIELDS, "layout"]), json_value)
def test_any_changed_choice_changes_it(chosen: dict[str, Any], name: str, value: Any) -> None:
    changed = {**chosen, name: value}
    if changed[name] == chosen[name]:
        return
    assert upload_inputs(_upload(chosen)) != upload_inputs(_upload(changed))
