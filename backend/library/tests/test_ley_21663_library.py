"""Chilean Law 21.663 library: import, implementation groups and translations.

Run: uv run pytest library/tests/test_ley_21663_library.py
"""

from pathlib import Path

import yaml
from django.test import TestCase

from core.models import (
    ComplianceAssessment,
    Framework,
    Perimeter,
    RequirementNode,
    StoredLibrary,
)
from iam.models import Folder

LIBRARY = Path(__file__).resolve().parents[1] / "libraries" / "ley-21663.yaml"

COMMON = {"7.1", "7.2", "9.a", "9.b", "9.c", "9.d"}
COMMON |= {"11.j", "11.k", "11.nn", "26.2", "27.3"}
# Articles 8 and 9: duties of the operators of vital importance only.
OIV_ONLY = {f"8.{letter}" for letter in "abcdefghi"} | {"9.b.2", "9.3"}
# Articles 9, 27 and 47: duties of State bodies only.
STATE_ONLY = {"9.4.1", "9.4.2", "27.2", "47.1", "47.2"}


class TestLey21663Library(TestCase):
    @classmethod
    def setUpTestData(cls):
        content = LIBRARY.read_bytes()
        cls.library = yaml.safe_load(content)
        # The test database may already hold the bundled libraries.
        stored = StoredLibrary.objects.filter(urn=cls.library["urn"]).first()
        if stored is None:
            stored, error = StoredLibrary.store_library_content(content, builtin=True)
            assert error is None, error
        assert stored.load() is None
        cls.framework = Framework.objects.get(
            urn=cls.library["objects"]["frameworks"][0]["urn"]
        )

    def test_every_duty_is_assessable_and_nothing_else(self):
        nodes = RequirementNode.objects.filter(framework=self.framework)
        assert {n.ref_id for n in nodes if n.assessable} == (
            COMMON | OIV_ONLY | STATE_ONLY
        )

    def test_groups_separate_the_duties(self):
        groups = self.framework.implementation_groups_definition
        assert [g["ref_id"] for g in groups if g.get("default_selected")] == ["SE"]
        folder = Folder.get_root_folder()
        perimeter = Perimeter.objects.create(name="Ley 21.663", folder=folder)
        for selected, expected in (
            (["SE"], COMMON),
            (["OIV"], COMMON | OIV_ONLY),
            (["AE"], COMMON | STATE_ONLY),
            (["OIV", "AE"], COMMON | OIV_ONLY | STATE_ONLY),
        ):
            audit = ComplianceAssessment.objects.create(
                name=f"Ley 21.663 {selected}",
                framework=self.framework,
                folder=folder,
                perimeter=perimeter,
                selected_implementation_groups=selected,
            )
            audit.create_requirement_assessments()
            assessed = audit.get_requirement_assessments(include_non_assessable=False)
            assert {ra.requirement.ref_id for ra in assessed} == expected, selected

    def test_every_text_is_translated(self):
        for node in self.library["objects"]["frameworks"][0]["requirement_nodes"]:
            english = node["translations"]["en"]
            for field in ("name", "description", "annotation"):
                assert bool(node.get(field)) == bool(english.get(field)), (
                    node["ref_id"],
                    field,
                )
