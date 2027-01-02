"""Québec RGMSI: library import, mandatory measures, C/I/A level groups and
English translation."""

from pathlib import Path

import pytest

from core.models import Framework, RequirementNode, StoredLibrary

LIBRARY = Path(__file__).resolve().parents[1] / "libraries" / "qc-rgmsi.yaml"
LEVELS = ["TF", "F", "M", "E", "TE"]


@pytest.mark.django_db
def test_framework():
    # The test database may already hold the bundled libraries.
    stored = StoredLibrary.objects.filter(
        urn="urn:intuitem:risk:library:qc-rgmsi"
    ).first()
    if stored is None:
        stored, error = StoredLibrary.store_library_content(
            LIBRARY.read_bytes(), builtin=True
        )
        assert error is None, error
    assert stored.load() is None

    framework = Framework.objects.get(urn="urn:intuitem:risk:framework:qc-rgmsi")
    nodes = RequirementNode.objects.filter(framework=framework)
    assert nodes.filter(assessable=False).count() == 20
    items = list(nodes.filter(assessable=True))
    assert len(items) == 1059

    groups = {g["ref_id"] for g in framework.implementation_groups_definition}
    assert groups == {"OBL"} | {f"{d}-{level}" for d in "CID" for level in LEVELS}
    mandatory = [n for n in items if "OBL" in (n.implementation_groups or [])]
    assert len(mandatory) == 50
    assert all(n.importance == "mandatory" for n in mandatory)

    for node in items:
        assert set(node.implementation_groups or []) <= groups
        # A level group holds the items of the lower levels too.
        for dimension in "CID":
            held = [
                f"{dimension}-{level}" in (node.implementation_groups or [])
                for level in LEVELS
            ]
            assert held == sorted(held), node.ref_id

    account_management = nodes.get(ref_id="AC-02")
    assert account_management.implementation_groups == [
        "OBL",
        *(f"{d}-{level}" for d in "CI" for level in LEVELS[1:]),
    ]
    assert "Paramètres :" in account_management.description
    assert nodes.get(ref_id="AC-02(01)").parent_urn == account_management.urn

    # English: from ITSP.10.033 where the French is the same, else translated.
    for node in nodes:
        english = node.translations["en"]
        assert english["name"] and english["description"], node.ref_id
        assert bool(english.get("annotation")) == node.assessable, node.ref_id
    english = account_management.translations["en"]
    assert english["name"] == "Account management"
    assert english["description"].startswith("a. Define and document the types")
    assert "\nd.3. to be defined by the public body\n" in english["description"]
    assert "Requirement level: Mandatory" in english["annotation"]
