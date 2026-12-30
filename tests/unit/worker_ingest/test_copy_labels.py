"""What a loaded copy's column takes from the scanned one."""

from __future__ import annotations

import pytest

from libs.dataagent_db.models import catalog
from libs.dataagent_db.policies import AWAITING_SCAN
from services.worker_ingest.worker import _take_labels

pytestmark = [pytest.mark.unit]


@pytest.mark.parametrize(("confirmed", "label"), [(True, "phone"), (False, None)])
def test_the_first_scan_keeps_only_a_label_a_person_confirmed(
    confirmed: bool, label: str | None
) -> None:
    copy = catalog.ColumnMeta(
        pii_label="phone", pii_confirmed=confirmed, pii_evidence=AWAITING_SCAN
    )
    _take_labels(copy, catalog.ColumnMeta(pii_label=None, pii_confirmed=False))
    assert copy.pii_label == label
    assert copy.pii_evidence != AWAITING_SCAN
