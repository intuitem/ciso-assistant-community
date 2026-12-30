"""Peruvian libraries: import, implementation groups and mappings.

Run: uv run pytest library/tests/test_peru_libraries.py
"""

from pathlib import Path

import yaml
from django.test import TestCase

from core.mappings.engine import MappingEngine
from core.models import (
    ComplianceAssessment,
    Framework,
    LoadedLibrary,
    Perimeter,
    RequirementAssessment,
    RequirementNode,
    StoredLibrary,
)
from iam.models import Folder

LIBRARIES = Path(__file__).resolve().parents[1] / "libraries"

# framework: nodes, assessable nodes, default group, assessable nodes per group
FRAMEWORKS = {
    "pe-ley-29733": (
        235,
        85,
        "general",
        {"general": 82, "entidades_publicas": 82, "encargado": 4, "voluntario": 3},
    ),
    "pe-sbs-504-2021": (
        40,
        26,
        "general",
        {"general": 24, "simplificado": 21, "reforzado": 25},
    ),
    "pe-ley-31814-ia": (
        100,
        31,
        "general",
        {"general": 9, "publico": 29, "privado": 10, "voluntario": 1},
    ),
    "pe-sector-publico-seguridad-digital": (
        100,
        31,
        "publico",
        {"publico": 28, "proveedores": 11},
    ),
}
MAPPINGS = {
    ("pe-ley-29733", "iso27001-2022"): 34,
    ("pe-ley-29733", "iso27701-2025"): 35,
    ("pe-sbs-504-2021", "iso27001-2022"): 33,
    ("pe-sbs-504-2021", "nist-csf-2.0"): 15,
    ("pe-sector-publico-seguridad-digital", "iso27001-2022"): 21,
    ("pe-sector-publico-seguridad-digital", "nist-csf-2.0"): 13,
    ("pe-ley-31814-ia", "iso42001-2023"): 23,
    ("pe-ley-31814-ia", "nist-ai-rmf-1.0"): 18,
}
# Page furniture and markup left by PDF extraction.
EXTRACTION_NOISE = ("**", "##", "NORMAS LEGALES", "Fuente: Elaborado", "©", "| ---")


def _framework_urn(name):
    owner = "athanor" if name.startswith("pe-") else "intuitem"
    return f"urn:{owner}:risk:framework:{name}"


def _load(name):
    """Load a built-in library (stored at startup, or stored here if not yet)."""
    content = (LIBRARIES / f"{name}.yaml").read_bytes()
    urn = yaml.safe_load(content)["urn"]
    stored = StoredLibrary.objects.filter(urn=urn).order_by("-version").first()
    if stored is None:
        stored, error = StoredLibrary.store_library_content(content, builtin=True)
        assert error is None, error
    if not LoadedLibrary.objects.filter(urn=urn).exists():
        assert stored.load() is None


class TestPeruLibraries(TestCase):
    @classmethod
    def setUpTestData(cls):
        for name in sorted({target for _, target in MAPPINGS}) + list(FRAMEWORKS):
            _load(name)
        for source, target in MAPPINGS:
            _load(f"mapping-{source}-to-{target}")

    def _audit(self, name, groups):
        folder = Folder.get_root_folder()
        audit = ComplianceAssessment.objects.create(
            name=f"{name} {groups}",
            framework=Framework.objects.get(urn=_framework_urn(name)),
            folder=folder,
            perimeter=Perimeter.objects.create(name=f"{name} {groups}", folder=folder),
            selected_implementation_groups=groups,
        )
        audit.create_requirement_assessments()
        return audit

    def test_frameworks_and_groups(self):
        for name, (total, assessable, default, groups) in FRAMEWORKS.items():
            framework = Framework.objects.get(urn=_framework_urn(name))
            nodes = RequirementNode.objects.filter(framework=framework)
            assert nodes.count() == total, name
            assert nodes.filter(assessable=True).count() == assessable, name
            definition = framework.implementation_groups_definition
            assert {g["ref_id"] for g in definition} == set(groups), name
            assert [g["ref_id"] for g in definition if g.get("default_selected")] == [
                default
            ], name
            for group, expected in groups.items():
                assessed = self._audit(name, [group]).get_requirement_assessments(
                    include_non_assessable=False
                )
                assert len(assessed) == expected, (name, group, len(assessed))

    def test_texts(self):
        for name in FRAMEWORKS:
            framework = Framework.objects.get(urn=_framework_urn(name))
            for node in RequirementNode.objects.filter(framework=framework):
                description = node.description or ""
                assert description or not node.assessable, (name, node.ref_id)
                assert not any(n in description for n in EXTRACTION_NOISE), (
                    name,
                    node.ref_id,
                )
                assert node.translations["en"]["name"], (name, node.ref_id)

    def test_mappings(self):
        engine = MappingEngine()

        def pairs(source, target):
            key = (_framework_urn(source), _framework_urn(target))
            assert key in engine.direct_mappings, key
            mappings = engine.get_rms(key)["requirement_mappings"]
            # They guide the reuse of evidence: no equivalence is claimed.
            assert {m["relationship"] for m in mappings} == {"intersect"}, key
            return [
                (m["source_requirement_urn"], m["target_requirement_urn"])
                for m in mappings
            ]

        assessable = set(
            RequirementNode.objects.filter(assessable=True).values_list(
                "urn", flat=True
            )
        )
        for (source, target), count in MAPPINGS.items():
            forward, reverse = pairs(source, target), pairs(target, source)
            assert len(forward) == len(set(forward)) == count, (source, target)
            assert set(reverse) == {(t, s) for s, t in forward}, (source, target)
            assert {urn for pair in forward for urn in pair} <= assessable

    def test_results_flow_as_partial(self):
        audit = self._audit("pe-sbs-504-2021", ["general"])
        RequirementAssessment.objects.filter(compliance_assessment=audit).update(
            result="compliant"
        )
        engine = MappingEngine()
        results, _ = engine.best_mapping_inferences(
            engine.load_audit_fields(audit),
            _framework_urn("pe-sbs-504-2021"),
            _framework_urn("iso27001-2022"),
        )
        # Article 23 (cloud services) -> A.5.23: an overlap is never full compliance.
        inferred = results["requirement_assessments"][
            "urn:intuitem:risk:req_node:iso27001-2022:a.5.23"
        ]
        assert inferred["result"] == "partially_compliant", inferred
