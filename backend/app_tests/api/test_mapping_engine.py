"""
Unit tests for the MappingEngine class.

These tests exercise map_audit_results, best_mapping_inferences, and
_most_restrictive_result using plain dicts — no database required.
"""

import pytest
from collections import defaultdict
from itertools import product
from unittest.mock import patch, MagicMock

# Patch DB access before importing the module (module-level `engine = MappingEngine()`)
with (
    patch("core.models.Framework.objects") as _fw_mock,
    patch("core.models.StoredLibrary.objects") as _sl_mock,
):
    _fw_mock.all.return_value = []
    _sl_mock.filter.return_value = []
    from core.mappings.engine import MappingEngine


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _make_engine(**overrides) -> MappingEngine:
    """Build a MappingEngine without hitting the DB."""
    engine = object.__new__(MappingEngine)
    engine.all_rms = {}
    engine.framework_mappings = defaultdict(list)
    engine.frameworks = {}
    engine.direct_mappings = set()
    engine.own_scales = {}
    engine.fields_to_map = [
        "result",
        "status",
        "score",
        "is_scored",
        "observation",
        "documentation_score",
    ]
    engine.m2m_fields = [
        "applied_controls",
        "security_exceptions",
        "evidences",
    ]
    for k, v in overrides.items():
        setattr(engine, k, v)
    return engine


def _source_audit(
    requirement_assessments: dict,
    min_score: int = 0,
    max_score: int = 100,
) -> dict:
    ra = defaultdict(dict)
    ra.update(requirement_assessments)
    return {
        "min_score": min_score,
        "max_score": max_score,
        "requirement_assessments": ra,
    }


def _rms(
    source_framework_urn: str = "urn:fw:A",
    target_framework_urn: str = "urn:fw:B",
    requirement_mappings: list[dict] | None = None,
    **extra,
) -> dict:
    return {
        "source_framework_urn": source_framework_urn,
        "target_framework_urn": target_framework_urn,
        "requirement_mappings": requirement_mappings or [],
        "urn": extra.get("urn", "urn:rms:A-to-B"),
        "name": extra.get("name", "A to B mapping"),
        "ref_id": extra.get("ref_id", "RMS-001"),
        "id": extra.get("id", "lib-uuid-1"),
        "library_urn": extra.get("library_urn", "urn:lib:test"),
    }


# ---------------------------------------------------------------------------
# T10 / T11 / T12 — _most_restrictive_result
# ---------------------------------------------------------------------------


class TestMostRestrictiveResult:
    def setup_method(self):
        self.engine = _make_engine()

    def test_non_compliant_beats_compliant(self):
        assert (
            self.engine._most_restrictive_result("non_compliant", "compliant")
            == "non_compliant"
        )

    def test_none_vs_anything(self):
        assert self.engine._most_restrictive_result(None, "compliant") == "compliant"
        assert (
            self.engine._most_restrictive_result("non_compliant", None)
            == "non_compliant"
        )

    def test_partially_compliant_beats_compliant(self):
        assert (
            self.engine._most_restrictive_result("partially_compliant", "compliant")
            == "partially_compliant"
        )

    def test_both_none(self):
        assert self.engine._most_restrictive_result(None, None) is None


# ---------------------------------------------------------------------------
# T1–T7 — map_audit_results
# ---------------------------------------------------------------------------


class TestMapAuditResults:
    def setup_method(self):
        self.engine = _make_engine(
            frameworks={
                "urn:fw:A": {"min_score": 0, "max_score": 100},
                "urn:fw:B": {"min_score": 0, "max_score": 100},
            }
        )

    # T1: equal, scores_compatible, first encounter → full copy
    def test_equal_scores_compatible_first_encounter(self):
        src_ra = {
            "result": "compliant",
            "status": "done",
            "score": 80,
            "is_scored": True,
            "observation": "All good",
            "documentation_score": 90,
            "applied_controls": ["ctrl-1"],
            "security_exceptions": [],
            "evidences": ["ev-1"],
            "name": "RA-src",
            "id": "ra-src-id",
            "source_framework": {"id": "fw-a-id", "name": "Framework A"},
        }

        source = _source_audit({"urn:req:A1": src_ra})
        rms = _rms(
            requirement_mappings=[
                {
                    "source_requirement_urn": "urn:req:A1",
                    "target_requirement_urn": "urn:req:B1",
                    "relationship": "equal",
                }
            ]
        )

        result = self.engine.map_audit_results(
            source, rms, hop_index=1, path=["urn:fw:A", "urn:fw:B"]
        )

        target_ra = result["requirement_assessments"]["urn:req:B1"]
        assert target_ra["result"] == "compliant"
        assert target_ra["status"] == "done"
        assert target_ra["score"] == 80
        assert target_ra["is_scored"] is True
        assert target_ra["observation"] == "All good"
        assert target_ra["applied_controls"] == ["ctrl-1"]
        assert target_ra["evidences"] == ["ev-1"]

    # T2: equal, scores NOT compatible → score fields excluded
    def test_equal_scores_not_compatible(self):
        engine = _make_engine(
            frameworks={
                "urn:fw:A": {"min_score": 0, "max_score": 100},
                "urn:fw:B": {"min_score": 0, "max_score": 10},  # different range
            }
        )

        src_ra = {
            "result": "compliant",
            "status": "done",
            "score": 80,
            "is_scored": True,
            "observation": "Obs",
            "documentation_score": 90,
            "applied_controls": ["ctrl-1"],
            "security_exceptions": [],
            "evidences": [],
            "name": "RA-src",
            "id": "ra-src-id",
            "source_framework": {"id": "fw-a-id", "name": "Framework A"},
        }

        source = _source_audit({"urn:req:A1": src_ra})
        rms = _rms(
            target_framework_urn="urn:fw:B",
            requirement_mappings=[
                {
                    "source_requirement_urn": "urn:req:A1",
                    "target_requirement_urn": "urn:req:B1",
                    "relationship": "equal",
                }
            ],
        )

        result = engine.map_audit_results(
            source, rms, hop_index=1, path=["urn:fw:A", "urn:fw:B"]
        )

        target_ra = result["requirement_assessments"]["urn:req:B1"]
        assert target_ra["result"] == "compliant"
        assert target_ra["status"] == "done"
        assert target_ra["observation"] == "Obs"
        # Score fields must not be copied
        assert "score" not in target_ra or target_ra.get("score") is None
        assert "is_scored" not in target_ra or target_ra.get("is_scored") is None

    # T3: subset relationship → partially_compliant
    def test_subset_relationship(self):
        src_ra = {
            "result": "compliant",
            "status": "done",
            "score": 80,
            "is_scored": True,
            "observation": "OK",
            "documentation_score": 0,
            "applied_controls": ["ctrl-1", "ctrl-2"],
            "security_exceptions": [],
            "evidences": [],
            "name": "RA-src",
            "id": "ra-src-id",
            "source_framework": {"id": "fw-a-id", "name": "Framework A"},
        }

        source = _source_audit({"urn:req:A1": src_ra})
        rms = _rms(
            requirement_mappings=[
                {
                    "source_requirement_urn": "urn:req:A1",
                    "target_requirement_urn": "urn:req:B1",
                    "relationship": "subset",
                }
            ]
        )

        result = self.engine.map_audit_results(
            source, rms, hop_index=1, path=["urn:fw:A", "urn:fw:B"]
        )

        target_ra = result["requirement_assessments"]["urn:req:B1"]
        assert target_ra["result"] == "partially_compliant"
        assert set(target_ra["applied_controls"]) == {"ctrl-1", "ctrl-2"}

    # T4: collision — two sources to same target (equal)
    def test_collision_two_sources_equal(self):
        src_ra1 = {
            "result": "compliant",
            "status": "done",
            "score": 80,
            "is_scored": True,
            "observation": "First",
            "documentation_score": 80,
            "applied_controls": ["ctrl-1"],
            "security_exceptions": [],
            "evidences": ["ev-1"],
            "name": "RA-src-1",
            "id": "ra-1-id",
            "source_framework": {"id": "fw-a-id", "name": "Framework A"},
        }
        src_ra2 = {
            "result": "non_compliant",
            "status": "in_progress",
            "score": 20,
            "is_scored": True,
            "observation": "Second",
            "documentation_score": 20,
            "applied_controls": ["ctrl-2"],
            "security_exceptions": ["se-1"],
            "evidences": ["ev-2"],
            "name": "RA-src-2",
            "id": "ra-2-id",
            "source_framework": {"id": "fw-a-id", "name": "Framework A"},
        }

        source = _source_audit({"urn:req:A1": src_ra1, "urn:req:A2": src_ra2})
        rms = _rms(
            requirement_mappings=[
                {
                    "source_requirement_urn": "urn:req:A1",
                    "target_requirement_urn": "urn:req:B1",
                    "relationship": "equal",
                },
                {
                    "source_requirement_urn": "urn:req:A2",
                    "target_requirement_urn": "urn:req:B1",
                    "relationship": "equal",
                },
            ]
        )

        result = self.engine.map_audit_results(
            source, rms, hop_index=1, path=["urn:fw:A", "urn:fw:B"]
        )

        target_ra = result["requirement_assessments"]["urn:req:B1"]
        # Most restrictive result wins
        assert target_ra["result"] == "non_compliant"
        # M2M fields are merged (union)
        assert set(target_ra["applied_controls"]) == {"ctrl-1", "ctrl-2"}
        assert set(target_ra["evidences"]) == {"ev-1", "ev-2"}
        assert set(target_ra["security_exceptions"]) == {"se-1"}

    # T5: source requirement NOT in source audit → skipped entirely
    def test_missing_source_requirement_skipped(self):
        source = _source_audit(
            {
                "urn:req:A1": {
                    "result": "compliant",
                    "status": "done",
                    "score": 0,
                    "is_scored": False,
                    "observation": "",
                    "documentation_score": 0,
                    "applied_controls": [],
                    "security_exceptions": [],
                    "evidences": [],
                    "name": "RA-src",
                    "id": "ra-src-id",
                    "source_framework": {"id": "fw-a-id", "name": "Framework A"},
                }
            }
        )
        rms = _rms(
            requirement_mappings=[
                {
                    "source_requirement_urn": "urn:req:NONEXISTENT",
                    "target_requirement_urn": "urn:req:B1",
                    "relationship": "equal",
                }
            ]
        )

        result = self.engine.map_audit_results(
            source, rms, hop_index=1, path=["urn:fw:A", "urn:fw:B"]
        )

        # urn:req:B1 should NOT be in the target (no data to copy)
        ra_dict = result.get("requirement_assessments", {})
        assert "urn:req:B1" not in ra_dict or ra_dict["urn:req:B1"] == {}
        # Also, urn:req:NONEXISTENT must not have been auto-created in source
        assert "urn:req:NONEXISTENT" not in source["requirement_assessments"]

    # T6: mapping_inference populated correctly (hop_index=1)
    def test_mapping_inference_populated(self):
        src_ra = {
            "result": "compliant",
            "status": "done",
            "score": 85,
            "is_scored": True,
            "observation": "",
            "documentation_score": 0,
            "applied_controls": [],
            "security_exceptions": [],
            "evidences": [],
            "name": "RA-src",
            "id": "ra-src-id",
            "source_framework": {"id": "fw-a-id", "name": "Framework A"},
        }
        source = _source_audit({"urn:req:A1": src_ra})
        rms = _rms(
            requirement_mappings=[
                {
                    "source_requirement_urn": "urn:req:A1",
                    "target_requirement_urn": "urn:req:B1",
                    "relationship": "equal",
                }
            ]
        )

        result = self.engine.map_audit_results(
            source, rms, hop_index=1, path=["urn:fw:A", "urn:fw:B"]
        )

        target_ra = result["requirement_assessments"]["urn:req:B1"]
        mi = target_ra["mapping_inference"]
        assert "source_requirement_assessments" in mi
        src_ras = mi["source_requirement_assessments"]
        assert "urn:req:A1" in src_ras
        assert src_ras["urn:req:A1"]["coverage"] == "full"
        assert src_ras["urn:req:A1"]["id"] == "ra-src-id"
        assert mi["result"] == "compliant"

    def test_annotation_of_a_link_is_kept_with_its_source(self):
        source = _source_audit(
            {
                f"urn:req:A{i}": {
                    "result": "compliant",
                    "name": f"A{i}",
                    "id": f"ra-a{i}-id",
                }
                for i in (1, 2, 3)
            }
        )
        links = [
            ("urn:req:A1", "superset", "Half of A1 was dropped in B."),
            ("urn:req:A2", "intersect", "A2 covers the logs only."),
            ("urn:req:A3", "equal", None),
        ]
        rms = _rms(
            requirement_mappings=[
                {
                    "source_requirement_urn": src,
                    "target_requirement_urn": "urn:req:B1",
                    "relationship": rel,
                    **({"annotation": annotation} if annotation else {}),
                }
                for src, rel, annotation in links
            ]
        )

        result = self.engine.map_audit_results(
            source, rms, hop_index=1, path=["urn:fw:A", "urn:fw:B"]
        )

        mi = result["requirement_assessments"]["urn:req:B1"]["mapping_inference"]
        src_ras = mi["source_requirement_assessments"]
        assert {src: src_ras[src].get("annotation") for src, _, _ in links} == {
            src: annotation for src, _, annotation in links
        }

    # T7: not_related relationship → skipped
    def test_not_related_skipped(self):
        src_ra = {
            "result": "compliant",
            "status": "done",
            "score": 0,
            "is_scored": False,
            "observation": "",
            "documentation_score": 0,
            "applied_controls": [],
            "security_exceptions": [],
            "evidences": [],
            "name": "RA-src",
            "id": "ra-src-id",
            "source_framework": {"id": "fw-a-id", "name": "Framework A"},
        }
        source = _source_audit({"urn:req:A1": src_ra})
        rms = _rms(
            requirement_mappings=[
                {
                    "source_requirement_urn": "urn:req:A1",
                    "target_requirement_urn": "urn:req:B1",
                    "relationship": "not_related",
                }
            ]
        )

        result = self.engine.map_audit_results(
            source, rms, hop_index=1, path=["urn:fw:A", "urn:fw:B"]
        )

        ra_dict = result.get("requirement_assessments", {})
        # Should be empty or have no meaningful data
        assert "urn:req:B1" not in ra_dict or ra_dict.get("urn:req:B1") == {}


# ---------------------------------------------------------------------------
# One target reached by several links: the result must not depend on the
# order of the links in the mapping set
# ---------------------------------------------------------------------------


RESULTS = [
    "non_compliant",
    "partially_compliant",
    "not_assessed",
    "compliant",
    "not_applicable",
]


MAPPED_FIELDS = (
    "result",
    "status",
    "observation",
    "score",
    "is_scored",
    "documentation_score",
)


class TestLinkOrderIndependence:
    def _target(self, links, scores_compatible=True, *, reverse=False, own_scales=None):
        """Map one source requirement per (relationship, result, fields) link
        onto B1, fields overriding the source's defaults. reverse sends the
        same links, with the same source requirements, in reverse order.
        own_scales puts source requirements on scales of their own."""
        engine = _make_engine(
            frameworks={
                "urn:fw:A": {"min_score": 0, "max_score": 100},
                "urn:fw:B": {
                    "min_score": 0,
                    "max_score": 100 if scores_compatible else 10,
                },
            }
        )
        engine.own_scales = own_scales or {}
        source = _source_audit(
            {
                f"urn:req:A{i}": {
                    "result": result,
                    "status": "done",
                    "score": 80,
                    "is_scored": True,
                    "observation": "",
                    "documentation_score": 0,
                    "applied_controls": [],
                    "security_exceptions": [],
                    "evidences": [],
                    "name": f"RA-src-{i}",
                    "id": f"ra-{i}-id",
                    "source_framework": {"id": "fw-a-id", "name": "Framework A"},
                    **fields,
                }
                for i, (_, result, fields) in enumerate(links)
            }
        )
        requirement_mappings = [
            {
                "source_requirement_urn": f"urn:req:A{i}",
                "target_requirement_urn": "urn:req:B1",
                "relationship": rel,
            }
            for i, (rel, _, _) in enumerate(links)
        ]
        if reverse:
            requirement_mappings.reverse()
        result = engine.map_audit_results(
            source,
            _rms(requirement_mappings=requirement_mappings),
            hop_index=1,
            path=["urn:fw:A", "urn:fw:B"],
        )
        target = result["requirement_assessments"]["urn:req:B1"]
        # The inference shown to the user always matches the result
        assert target["mapping_inference"]["result"] == target.get("result")
        return target

    def _target_result(self, links, scores_compatible=True):
        """Map one source requirement per (relationship, result) link onto B1."""
        return self._target(
            [(rel, result, {}) for rel, result in links], scores_compatible
        ).get("result")

    # What one link proves about its target, per the ADR's table
    # (documentation/architecture/decisions/mapping-inference-proven-facts.md).
    @pytest.mark.parametrize("scores_compatible", [True, False])
    @pytest.mark.parametrize(
        "rel, result, expected",
        [
            ("equal", "compliant", "compliant"),
            ("equal", "partially_compliant", "partially_compliant"),
            ("equal", "non_compliant", "non_compliant"),
            ("superset", "compliant", "compliant"),
            # The part shared with the target is taken as representative.
            ("superset", "partially_compliant", "partially_compliant"),
            ("superset", "non_compliant", "non_compliant"),
            ("subset", "compliant", "partially_compliant"),
            ("subset", "partially_compliant", "partially_compliant"),
            ("subset", "non_compliant", "non_compliant"),
            ("intersect", "compliant", "partially_compliant"),
            ("intersect", "partially_compliant", "partially_compliant"),
            ("intersect", "non_compliant", "non_compliant"),
            ("equal", "not_assessed", "not_assessed"),
            ("intersect", "not_assessed", "not_assessed"),
            ("equal", "not_applicable", "not_applicable"),
            ("superset", "not_applicable", "not_applicable"),
            ("subset", "not_applicable", "not_assessed"),
            ("intersect", "not_applicable", "not_assessed"),
        ],
    )
    def test_one_link(self, rel, result, expected, scores_compatible):
        assert self._target_result([(rel, result)], scores_compatible) == expected

    @pytest.mark.parametrize("scores_compatible", [True, False])
    @pytest.mark.parametrize(
        "links, expected",
        [
            # The ADR's table of results that changed from the most
            # restrictive one. A met part and an unmet part make the target
            # partially compliant.
            (
                [("subset", "compliant"), ("subset", "non_compliant")],
                "partially_compliant",
            ),
            (
                [("intersect", "compliant"), ("intersect", "non_compliant")],
                "partially_compliant",
            ),
            (
                [("equal", "partially_compliant"), ("subset", "non_compliant")],
                "partially_compliant",
            ),
            # A partial link that wasn't assessed proves nothing.
            ([("equal", "compliant"), ("subset", "not_assessed")], "compliant"),
            ([("equal", "compliant"), ("intersect", "not_assessed")], "compliant"),
            # A.8.32 in the ISO 27001 2013 → 2022 mapping (equal from
            # A.12.1.2 compliant, subset from A.14.2.2 partially compliant)
            # contradicts itself: all of A.8.32 met, and a part of it unmet.
            # The most restrictive of the links' own results: a gap any link
            # reports is never hidden.
            (
                [("equal", "compliant"), ("subset", "partially_compliant")],
                "partially_compliant",
            ),
            ([("equal", "compliant"), ("subset", "non_compliant")], "non_compliant"),
            # From review.
            (
                [("superset", "compliant"), ("intersect", "non_compliant")],
                "non_compliant",
            ),
            # A.5.3 in the CCM v4.1 → ISO 27001 mapping contradicts itself
            # too, and its full-coverage link is non-compliant.
            (
                [("equal", "non_compliant"), ("intersect", "compliant")],
                "non_compliant",
            ),
            # Full-coverage links that clash: the most restrictive.
            (
                [("equal", "compliant"), ("superset", "non_compliant")],
                "non_compliant",
            ),
            # A.8.14 (superset from BCR-11, intersect from DCS-18).
            ([("superset", "compliant"), ("intersect", "compliant")], "compliant"),
            (
                [("subset", "compliant"), ("intersect", "compliant")],
                "partially_compliant",
            ),
            # A partially compliant superset: a met part and an unmet part.
            (
                [("superset", "partially_compliant"), ("subset", "compliant")],
                "partially_compliant",
            ),
            # not_applicable counts only when no link proves anything. From
            # review: the most restrictive result gave compliant when the
            # equal link came first, the subset link escaping its cap.
            (
                [("equal", "not_applicable"), ("subset", "compliant")],
                "partially_compliant",
            ),
            (
                [("equal", "not_applicable"), ("intersect", "not_assessed")],
                "not_applicable",
            ),
            (
                [("subset", "not_applicable"), ("intersect", "not_applicable")],
                "not_assessed",
            ),
        ],
    )
    def test_merged_result_in_both_link_orders(
        self, links, expected, scores_compatible
    ):
        assert self._target_result(links, scores_compatible) == expected
        assert self._target_result(links[::-1], scores_compatible) == expected

    # From review: equal (score 90, done) + intersect (score 20, in progress)
    # gave score 20 in both orders, and no status when the intersect link came
    # first.
    @pytest.mark.parametrize("reverse", [False, True])
    @pytest.mark.parametrize("scores_compatible", [True, False])
    def test_full_coverage_link_supplies_scores_and_status(
        self, scores_compatible, reverse
    ):
        target = self._target(
            [
                ("equal", "compliant", {"score": 90, "observation": "full"}),
                (
                    "intersect",
                    "compliant",
                    {"score": 20, "status": "in_progress", "observation": "part"},
                ),
            ],
            scores_compatible,
            reverse=reverse,
        )
        assert (target["status"], target["observation"]) == ("done", "full")
        assert target.get("score") == (90 if scores_compatible else None)

    # Among several links, the one with the most restrictive result supplies
    # the fields, whatever the order.
    @pytest.mark.parametrize("reverse", [False, True])
    def test_most_restrictive_full_link_supplies_the_fields(self, reverse):
        target = self._target(
            [
                ("equal", "compliant", {"score": 80, "observation": "first"}),
                (
                    "equal",
                    "non_compliant",
                    {"score": 20, "status": "in_progress", "observation": "second"},
                ),
            ],
            reverse=reverse,
        )
        fields = dict(zip(MAPPED_FIELDS, [target[f] for f in MAPPED_FIELDS]))
        observation = fields.pop("observation")
        assert list(fields.values()) == ["non_compliant", "in_progress", 20, True, 0]
        assert observation == "first\n\n---\nsecond"

    def test_full_links_observations_are_concatenated(self):
        target = self._target(
            [
                ("equal", "compliant", {"observation": "Comment A"}),
                ("superset", "compliant", {"observation": "  "}),
                ("equal", "compliant", {"observation": "Comment B"}),
                ("equal", "compliant", {"observation": "Comment A"}),
            ]
        )
        assert target["observation"] == "Comment A\n\n---\nComment B"

    # No observation to gather leaves the target's observation alone: an
    # audit created from a baseline keeps it null rather than "".
    @pytest.mark.parametrize("blank", [None, "", "  "])
    def test_blank_observations_set_nothing(self, blank):
        target = self._target(
            [
                ("equal", "compliant", {"observation": blank}),
                ("superset", "compliant", {"observation": blank}),
            ]
        )
        assert "observation" not in target

    def test_part_after_a_trailing_rule_is_found_again(self):
        from core.mappings.engine import observation_parts

        target = self._target(
            [
                ("equal", "compliant", {"observation": "A\n\n---"}),
                ("equal", "compliant", {"observation": "B"}),
            ]
        )
        assert observation_parts(target["observation"]) == ["A", "B"]

    @pytest.mark.parametrize("reverse", [False, True])
    def test_observations_follow_natural_source_order(self, reverse):
        engine = _make_engine(
            frameworks={
                "urn:fw:A": {"min_score": 0, "max_score": 100},
                "urn:fw:B": {"min_score": 0, "max_score": 100},
            }
        )
        engine.own_scales = {}
        urns = ["urn:req:A:1.10", "urn:req:A:1.2", "urn:req:A:1.02"]
        source = _source_audit(
            {
                urn: {
                    "result": "compliant",
                    "status": "done",
                    "observation": f"obs {urn.rsplit(':', 1)[1]}",
                    "name": urn,
                    "id": urn,
                }
                for urn in urns
            }
        )
        rms = _rms(
            requirement_mappings=[
                {
                    "source_requirement_urn": urn,
                    "target_requirement_urn": "urn:req:B1",
                    "relationship": "equal",
                }
                for urn in (urns[::-1] if reverse else urns)
            ]
        )
        result = engine.map_audit_results(
            source, rms, hop_index=1, path=["urn:fw:A", "urn:fw:B"]
        )
        assert (
            result["requirement_assessments"]["urn:req:B1"]["observation"]
            == "obs 1.02\n\n---\nobs 1.2\n\n---\nobs 1.10"
        )

    # Partial links supply scores only when no full-coverage link does, and
    # never status or observation.
    @pytest.mark.parametrize("reverse", [False, True])
    def test_partial_links_supply_scores_only(self, reverse):
        target = self._target(
            [
                ("subset", "compliant", {"score": 70}),
                ("intersect", "compliant", {"score": 30}),
            ],
            reverse=reverse,
        )
        assert target["score"] == 30
        assert "status" not in target and "observation" not in target

    # From review: on a contradiction, the score comes from a link that gives
    # the target's result, so the two agree. Equal compliant with a score that
    # isn't comparable + intersect non-compliant scored 0 gave compliant with
    # score 0.
    @pytest.mark.parametrize("reverse", [False, True])
    @pytest.mark.parametrize(
        "own_scale, expected_score", [("urn:req:A0", 0), ("urn:req:A1", None)]
    )
    def test_contradiction_takes_the_score_of_its_result(
        self, own_scale, expected_score, reverse
    ):
        target = self._target(
            [
                ("equal", "compliant", {"score": 90}),
                ("intersect", "non_compliant", {"score": 0}),
            ],
            reverse=reverse,
            own_scales={own_scale: (0, 4)},
        )
        assert (target["result"], target.get("score")) == (
            "non_compliant",
            expected_score,
        )

    @pytest.mark.parametrize("second_score", [20, 80])
    @pytest.mark.parametrize("scores_compatible", [True, False])
    def test_any_pair_of_links_gives_the_same_fields_in_both_orders(
        self, scores_compatible, second_score
    ):
        mismatches = []
        for rel1, rel2 in product(
            ("equal", "superset", "subset", "intersect"), repeat=2
        ):
            for res1, res2 in product(RESULTS, repeat=2):
                links = [
                    (
                        rel1,
                        res1,
                        {
                            "score": 80,
                            "observation": "first",
                            "documentation_score": 70,
                        },
                    ),
                    (
                        rel2,
                        res2,
                        {
                            "score": second_score,
                            "status": "in_progress",
                            "observation": "second",
                            "documentation_score": 10,
                        },
                    ),
                ]
                forward = self._target(links, scores_compatible)
                backward = self._target(links, scores_compatible, reverse=True)
                forward = {f: forward.get(f) for f in MAPPED_FIELDS}
                backward = {f: backward.get(f) for f in MAPPED_FIELDS}
                if forward != backward:
                    mismatches.append((links, forward, backward))
        assert mismatches == []


# ---------------------------------------------------------------------------
# T8 / T9 — best_mapping_inferences
# ---------------------------------------------------------------------------


class TestBestMappingInferences:
    def _build_engine_with_rms(self, rms_list):
        """Build engine with pre-loaded RMS entries."""
        engine = _make_engine()
        for r in rms_list:
            src_fw = r["source_framework_urn"]
            tgt_fw = r["target_framework_urn"]
            engine.all_rms[(src_fw, tgt_fw)] = engine._compress_rms(r)
            engine.framework_mappings[src_fw].append(tgt_fw)
            engine.direct_mappings.add((src_fw, tgt_fw))
        return engine

    # T8: multi-hop A→B→C
    def test_multi_hop_mapping(self):
        rms_ab = _rms(
            source_framework_urn="urn:fw:A",
            target_framework_urn="urn:fw:B",
            requirement_mappings=[
                {
                    "source_requirement_urn": "urn:req:A1",
                    "target_requirement_urn": "urn:req:B1",
                    "relationship": "equal",
                }
            ],
            urn="urn:rms:AB",
            name="A to B",
        )
        rms_bc = _rms(
            source_framework_urn="urn:fw:B",
            target_framework_urn="urn:fw:C",
            requirement_mappings=[
                {
                    "source_requirement_urn": "urn:req:B1",
                    "target_requirement_urn": "urn:req:C1",
                    "relationship": "equal",
                }
            ],
            urn="urn:rms:BC",
            name="B to C",
        )

        engine = self._build_engine_with_rms([rms_ab, rms_bc])
        engine.frameworks = {
            "urn:fw:A": {"min_score": 0, "max_score": 100},
            "urn:fw:B": {"min_score": 0, "max_score": 100},
            "urn:fw:C": {"min_score": 0, "max_score": 100},
        }

        source = _source_audit(
            {
                "urn:req:A1": {
                    "result": "compliant",
                    "status": "done",
                    "score": 90,
                    "is_scored": True,
                    "observation": "OK",
                    "documentation_score": 0,
                    "applied_controls": ["ctrl-1"],
                    "security_exceptions": [],
                    "evidences": [],
                    "name": "RA from A",
                    "id": "ra-a1-id",
                    "source_framework": {"id": "fw-a-id", "name": "Framework A"},
                }
            }
        )

        inferences, best_path = engine.best_mapping_inferences(
            source, "urn:fw:A", "urn:fw:C"
        )

        assert best_path == ["urn:fw:A", "urn:fw:B", "urn:fw:C"]
        target_ra = inferences["requirement_assessments"]["urn:req:C1"]
        assert target_ra["result"] == "compliant"
        # The inference at C1 should have A1's info propagated through
        mi = target_ra["mapping_inference"]
        src_ras = mi["source_requirement_assessments"]
        assert "urn:req:A1" in src_ras
        # The intermediate B1 requirement should also appear with its
        # own mapping set (the B→C hop).
        assert "urn:req:B1" in src_ras
        assert src_ras["urn:req:B1"]["used_mapping_set"]["urn"] == "urn:rms:BC"

    def test_multi_hop_keeps_the_annotation_of_each_hop(self):
        def link(src, dst, annotation):
            return {
                "source_requirement_urn": f"urn:req:{src}",
                "target_requirement_urn": f"urn:req:{dst}",
                "relationship": "equal",
                "annotation": annotation,
            }

        engine = self._build_engine_with_rms(
            [
                _rms("urn:fw:A", "urn:fw:B", [link("A1", "B1", "First hop.")]),
                _rms("urn:fw:B", "urn:fw:C", [link("B1", "C1", "Second hop.")]),
            ]
        )
        source = _source_audit(
            {"urn:req:A1": {"result": "compliant", "name": "A1", "id": "ra-a1-id"}}
        )

        inferences, _ = engine.best_mapping_inferences(source, "urn:fw:A", "urn:fw:C")

        mi = inferences["requirement_assessments"]["urn:req:C1"]["mapping_inference"]
        assert {
            src: ra["annotation"]
            for src, ra in mi["source_requirement_assessments"].items()
        } == {"urn:req:A1": "First hop.", "urn:req:B1": "Second hop."}

    @pytest.mark.parametrize("pivots", [("P1", "P2"), ("P2", "P1")])
    def test_the_route_that_maps_the_most_requirements_wins(self, pivots):
        targets = {"P1": ["C1"], "P2": ["C1", "C2"]}

        def link(src, dst):
            return {
                "source_requirement_urn": f"urn:req:{src}",
                "target_requirement_urn": f"urn:req:{dst}",
                "relationship": "equal",
            }

        rms_list = []
        for pivot in pivots:
            rms_list += [
                _rms("urn:fw:A", f"urn:fw:{pivot}", [link("A1", pivot)]),
                _rms(
                    f"urn:fw:{pivot}",
                    "urn:fw:C",
                    [link(pivot, target) for target in targets[pivot]],
                ),
            ]
        source = _source_audit(
            {"urn:req:A1": {"result": "compliant", "name": "A1", "id": "ra-a1-id"}}
        )

        engine = self._build_engine_with_rms(rms_list)

        inferences, best_path = engine.best_mapping_inferences(
            source, "urn:fw:A", "urn:fw:C"
        )

        assert best_path == ["urn:fw:A", "urn:fw:P2", "urn:fw:C"]
        assert set(inferences["requirement_assessments"]) == {
            "urn:req:C1",
            "urn:req:C2",
        }

        # Both routes reach C1. When only C1 counts, the first one wins.
        _, best_path = engine.best_mapping_inferences(
            source, "urn:fw:A", "urn:fw:C", target_urns={"urn:req:C1"}
        )
        assert best_path == ["urn:fw:A", f"urn:fw:{pivots[0]}", "urn:fw:C"]

    def test_multi_hop_coverage_is_weakest_link(self):
        """Coverage along a path is weakest-link: an origin requirement is only
        'full' to the final target if EVERY hop is full (equal/superset).

        A1 --equal--> B1 --intersect--> C1  =>  A1 partial to C1
        The intermediate B1 keeps its own (partial) coverage for the B→C hop.
        """
        rms_ab = _rms(
            source_framework_urn="urn:fw:A",
            target_framework_urn="urn:fw:B",
            requirement_mappings=[
                {
                    "source_requirement_urn": "urn:req:A1",
                    "target_requirement_urn": "urn:req:B1",
                    "relationship": "equal",
                }
            ],
            urn="urn:rms:AB",
            name="A to B",
        )
        rms_bc = _rms(
            source_framework_urn="urn:fw:B",
            target_framework_urn="urn:fw:C",
            requirement_mappings=[
                {
                    "source_requirement_urn": "urn:req:B1",
                    "target_requirement_urn": "urn:req:C1",
                    "relationship": "intersect",
                }
            ],
            urn="urn:rms:BC",
            name="B to C",
        )

        engine = self._build_engine_with_rms([rms_ab, rms_bc])
        engine.frameworks = {
            "urn:fw:A": {"min_score": 0, "max_score": 100},
            "urn:fw:B": {"min_score": 0, "max_score": 100},
            "urn:fw:C": {"min_score": 0, "max_score": 100},
        }

        source = _source_audit(
            {
                "urn:req:A1": {
                    "result": "compliant",
                    "status": "done",
                    "score": 90,
                    "is_scored": True,
                    "observation": "OK",
                    "documentation_score": 0,
                    "applied_controls": [],
                    "security_exceptions": [],
                    "evidences": [],
                    "name": "RA from A",
                    "id": "ra-a1-id",
                    "source_framework": {"id": "fw-a-id", "name": "Framework A"},
                }
            }
        )

        inferences, best_path = engine.best_mapping_inferences(
            source, "urn:fw:A", "urn:fw:C"
        )

        assert best_path == ["urn:fw:A", "urn:fw:B", "urn:fw:C"]
        src_ras = inferences["requirement_assessments"]["urn:req:C1"][
            "mapping_inference"
        ]["source_requirement_assessments"]
        # Origin A1: full first hop degraded to partial by the intersect second hop.
        assert src_ras["urn:req:A1"]["coverage"] == "partial"
        # Intermediate B1: its own B→C hop is intersect → partial.
        assert src_ras["urn:req:B1"]["coverage"] == "partial"

    def test_multi_hop_targets_of_one_source_keep_their_own_inference(self):
        """At hop 2, B1 fully covers both C1 and C2, and C2 also gets a gap
        from B2. B1 is not assessed, which proves nothing about C2, so C2
        takes B2's gap. Each target keeps its own result and sources.

        A1 --equal--> B1 --equal-----> C1
                         --superset--> C2
        A2 --equal--> B2 --subset----> C2
        """
        rms_ab = _rms(
            source_framework_urn="urn:fw:A",
            target_framework_urn="urn:fw:B",
            requirement_mappings=[
                {
                    "source_requirement_urn": f"urn:req:A{i}",
                    "target_requirement_urn": f"urn:req:B{i}",
                    "relationship": "equal",
                }
                for i in (1, 2)
            ],
            urn="urn:rms:AB",
            name="A to B",
        )
        rms_bc = _rms(
            source_framework_urn="urn:fw:B",
            target_framework_urn="urn:fw:C",
            requirement_mappings=[
                {
                    "source_requirement_urn": src,
                    "target_requirement_urn": dst,
                    "relationship": rel,
                }
                for src, dst, rel in (
                    ("urn:req:B1", "urn:req:C1", "equal"),
                    ("urn:req:B1", "urn:req:C2", "superset"),
                    ("urn:req:B2", "urn:req:C2", "subset"),
                )
            ],
            urn="urn:rms:BC",
            name="B to C",
        )

        engine = self._build_engine_with_rms([rms_ab, rms_bc])
        engine.frameworks = {
            "urn:fw:A": {"min_score": 0, "max_score": 100},
            "urn:fw:B": {"min_score": 0, "max_score": 100},
            "urn:fw:C": {"min_score": 0, "max_score": 100},
        }
        # A shared requirement scale makes hop 2 copy B1's whole record
        # into C1 and C2.
        engine.own_scales = {
            urn: (0, 4) for urn in ("urn:req:B1", "urn:req:C1", "urn:req:C2")
        }

        source = _source_audit(
            {
                f"urn:req:A{i}": {
                    "result": result,
                    "status": "done",
                    "score": 90,
                    "is_scored": True,
                    "observation": "",
                    "documentation_score": 0,
                    "applied_controls": [],
                    "security_exceptions": [],
                    "evidences": [],
                    "name": f"RA from A{i}",
                    "id": f"ra-a{i}-id",
                    "source_framework": {"id": "fw-a-id", "name": "Framework A"},
                }
                for i, result in ((1, "not_assessed"), (2, "non_compliant"))
            }
        )

        inferences, best_path = engine.best_mapping_inferences(
            source, "urn:fw:A", "urn:fw:C"
        )

        assert best_path == ["urn:fw:A", "urn:fw:B", "urn:fw:C"]
        c1 = inferences["requirement_assessments"]["urn:req:C1"]
        c2 = inferences["requirement_assessments"]["urn:req:C2"]
        assert c1["mapping_inference"] is not c2["mapping_inference"]
        assert c1["result"] == c1["mapping_inference"]["result"] == "not_assessed"
        assert c2["result"] == c2["mapping_inference"]["result"] == "non_compliant"
        assert set(c1["mapping_inference"]["source_requirement_assessments"]) == {
            "urn:req:A1",
            "urn:req:B1",
        }
        assert set(c2["mapping_inference"]["source_requirement_assessments"]) == {
            "urn:req:A1",
            "urn:req:B1",
            "urn:req:A2",
            "urn:req:B2",
        }

    # T9: indirect path found when no direct path exists
    def test_indirect_path_when_no_direct(self):
        # No direct A→D, only A→C→D
        rms_ac = _rms(
            source_framework_urn="urn:fw:A",
            target_framework_urn="urn:fw:C",
            requirement_mappings=[
                {
                    "source_requirement_urn": "urn:req:A1",
                    "target_requirement_urn": "urn:req:C1",
                    "relationship": "equal",
                }
            ],
            urn="urn:rms:AC",
            name="A to C",
        )
        rms_cd = _rms(
            source_framework_urn="urn:fw:C",
            target_framework_urn="urn:fw:D",
            requirement_mappings=[
                {
                    "source_requirement_urn": "urn:req:C1",
                    "target_requirement_urn": "urn:req:D1",
                    "relationship": "equal",
                },
                {
                    "source_requirement_urn": "urn:req:C1",
                    "target_requirement_urn": "urn:req:D2",
                    "relationship": "equal",
                },
            ],
            urn="urn:rms:CD",
            name="C to D",
        )

        engine = self._build_engine_with_rms([rms_ac, rms_cd])
        engine.frameworks = {
            "urn:fw:A": {"min_score": 0, "max_score": 100},
            "urn:fw:C": {"min_score": 0, "max_score": 100},
            "urn:fw:D": {"min_score": 0, "max_score": 100},
        }

        source = _source_audit(
            {
                "urn:req:A1": {
                    "result": "compliant",
                    "status": "done",
                    "score": 80,
                    "is_scored": True,
                    "observation": "",
                    "documentation_score": 0,
                    "applied_controls": [],
                    "security_exceptions": [],
                    "evidences": [],
                    "name": "RA from A",
                    "id": "ra-a1-id",
                    "source_framework": {"id": "fw-a-id", "name": "Framework A"},
                }
            }
        )

        inferences, best_path = engine.best_mapping_inferences(
            source, "urn:fw:A", "urn:fw:D", max_depth=3
        )

        assert best_path == ["urn:fw:A", "urn:fw:C", "urn:fw:D"]
        assert "urn:req:D1" in inferences["requirement_assessments"]
        assert "urn:req:D2" in inferences["requirement_assessments"]


# ---------------------------------------------------------------------------
# Target audit range — an audit can have its own scale, unlike its framework
# ---------------------------------------------------------------------------


class TestTargetAuditRange:
    def _mapped(self, engine, target_range=None, score=80):
        src_ra = {
            "result": "compliant",
            "status": "done",
            "score": score,
            "is_scored": True,
            "documentation_score": 60,
            "applied_controls": [],
            "security_exceptions": [],
            "evidences": [],
            "name": "RA-src",
            "id": "ra-src-id",
            "source_framework": {"id": "fw-a-id", "name": "Framework A"},
        }
        rms = _rms(
            requirement_mappings=[
                {
                    "source_requirement_urn": "urn:req:A1",
                    "target_requirement_urn": "urn:req:B1",
                    "relationship": "equal",
                }
            ]
        )
        result = engine.map_audit_results(
            _source_audit({"urn:req:A1": src_ra}),
            rms,
            hop_index=1,
            path=["urn:fw:A", "urn:fw:B"],
            target_range=target_range,
        )
        return result["requirement_assessments"]["urn:req:B1"]

    def test_target_audit_range_rescales_scores_despite_matching_framework(self):
        engine = _make_engine(
            frameworks={
                "urn:fw:A": {"min_score": 0, "max_score": 100},
                "urn:fw:B": {"min_score": 0, "max_score": 100},
            }
        )
        target_ra = self._mapped(engine, target_range=(1, 5))
        assert target_ra["result"] == "compliant"
        assert target_ra["score"] == 4
        assert target_ra["documentation_score"] == 3

    def test_target_audit_range_allows_scores_despite_framework(self):
        engine = _make_engine(
            frameworks={
                "urn:fw:A": {"min_score": 0, "max_score": 100},
                "urn:fw:B": {"min_score": 1, "max_score": 5},
            }
        )
        assert self._mapped(engine, target_range=(0, 100))["score"] == 80

    def test_best_inferences_applies_range_on_final_hop(self):
        engine = _make_engine(
            frameworks={
                "urn:fw:A": {"min_score": 0, "max_score": 100},
                "urn:fw:B": {"min_score": 0, "max_score": 100},
            }
        )
        rms = _rms(
            requirement_mappings=[
                {
                    "source_requirement_urn": "urn:req:A1",
                    "target_requirement_urn": "urn:req:B1",
                    "relationship": "equal",
                }
            ]
        )
        engine.all_paths_between = lambda *_args, **_kw: [["urn:fw:A", "urn:fw:B"]]
        engine.get_rms = lambda _pair: rms
        source = _source_audit(
            {
                "urn:req:A1": {
                    "result": "compliant",
                    "score": 80,
                    "is_scored": True,
                    "applied_controls": [],
                    "security_exceptions": [],
                    "evidences": [],
                    "name": "RA",
                    "id": "ra",
                    "source_framework": {"id": "fw-a-id", "name": "A"},
                }
            }
        )
        rescaled, _ = engine.best_mapping_inferences(
            source, "urn:fw:A", "urn:fw:B", target_range=(1, 5)
        )
        assert rescaled["requirement_assessments"]["urn:req:B1"]["score"] == 4
        allowed, _ = engine.best_mapping_inferences(source, "urn:fw:A", "urn:fw:B")
        assert allowed["requirement_assessments"]["urn:req:B1"]["score"] == 80


class TestMergeObservation:
    @staticmethod
    def _merged_observation(current_obs, engine_obs):
        from core.mappings.merge import merge_requirement

        merged_fields, _, _ = merge_requirement(
            {"observation": current_obs},
            {"observation": engine_obs},
            is_full_coverage=True,
            same_framework=False,
        )
        return merged_fields.get("observation")

    def test_only_missing_parts_are_appended(self):
        assert self._merged_observation("A", "A\n\n---\nB") == "A\n\n---\nB"

    def test_replaying_the_same_source_changes_nothing(self):
        assert self._merged_observation("A\n\n---\nB", "A\n\n---\nB") is None

    # A target ending in a horizontal rule, as it is stored once its trailing
    # newline is trimmed.
    def test_replay_after_a_trailing_rule_changes_nothing(self):
        merged = self._merged_observation("A\n\n---", "B")
        assert merged == "A\n\n---\n\n\n---\nB"
        assert self._merged_observation(merged, "B") is None

    def test_empty_target_takes_the_source_text(self):
        assert self._merged_observation(None, "A\n\n---\nB") == "A\n\n---\nB"

    def test_whole_parts_are_compared_not_substrings(self):
        assert self._merged_observation("Not OK", "OK") == "Not OK\n\n---\nOK"

    def test_parts_are_stored_as_written(self):
        assert (
            self._merged_observation(None, "Intro\n\n---\n    code")
            == "Intro\n\n---\n    code"
        )


def test_observations_are_deduplicated_across_hops():
    engine = _make_engine(
        frameworks={
            "urn:fw:B": {"min_score": 0, "max_score": 100},
            "urn:fw:C": {"min_score": 0, "max_score": 100},
        }
    )
    engine.own_scales = {}
    source = _source_audit(
        {
            urn: {"result": "compliant", "status": "done", "observation": obs}
            for urn, obs in (
                ("urn:req:B1", "X"),
                ("urn:req:B2", "X\n\n---\nY"),
            )
        }
    )
    rms = _rms(
        source_framework_urn="urn:fw:B",
        target_framework_urn="urn:fw:C",
        requirement_mappings=[
            {
                "source_requirement_urn": urn,
                "target_requirement_urn": "urn:req:C1",
                "relationship": "equal",
            }
            for urn in ("urn:req:B1", "urn:req:B2")
        ],
    )
    result = engine.map_audit_results(
        source, rms, hop_index=2, path=["urn:fw:A", "urn:fw:B", "urn:fw:C"]
    )
    assert result["requirement_assessments"]["urn:req:C1"]["observation"] == (
        "X\n\n---\nY"
    )
