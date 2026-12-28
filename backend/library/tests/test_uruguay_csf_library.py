"""Uruguay MCU 5.0: library import, priority groups and maturity scale."""

from collections import Counter
from pathlib import Path

import pytest

from core.models import Framework, RequirementNode, StoredLibrary

LIBRARY = Path(__file__).resolve().parents[1] / "libraries" / "uruguay-csf-v5.yaml"


@pytest.mark.django_db
def test_framework():
    # The test database may already hold the bundled libraries.
    stored = StoredLibrary.objects.filter(
        urn="urn:intuitem:risk:library:uruguay_csf"
    ).first()
    if stored is None:
        stored, error = StoredLibrary.store_library_content(
            LIBRARY.read_bytes(), builtin=True
        )
        assert error is None, error
    assert stored.load() is None

    framework = Framework.objects.get(urn="urn:intuitem:risk:framework:uruguay_csf")
    assert (framework.min_score, framework.max_score) == (0, 4)
    assert [s["score"] for s in framework.scores_definition["scale"]] == [0, 1, 2, 3, 4]

    nodes = RequirementNode.objects.filter(framework=framework, assessable=True)
    assert nodes.count() == 103
    groups = {g["ref_id"] for g in framework.implementation_groups_definition}
    used = Counter(g for n in nodes for g in n.implementation_groups or [])
    assert set(used) == groups
    # One priority per profile; GV.OV is N/A in the source, so not assessable.
    for profile in "BEA":
        assert sum(c for g, c in used.items() if g.startswith(f"{profile}-")) == 103
