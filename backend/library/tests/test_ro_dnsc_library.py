"""Romanian NIS2 measures (DNSC Order No 1/2026): structure, scores and rules.

The articles are those of DNSC's self-assessment methodology: annex 2 to the order,
completed by Order No 2/2026. Library built by tools/build_ro_dnsc_ordin_1_2026.py.
"""

import itertools
import random
from collections import Counter, defaultdict
from fractions import Fraction
from pathlib import Path

from django.test import TestCase

from core.cel_service import checks_missing_scores, evaluate_outcomes
from core.models import (
    ComplianceAssessment,
    Framework,
    RequirementAssessment,
    RequirementNode,
    StoredLibrary,
)
from iam.models import Folder

SLUG = "ro-dnsc-ordin-1-2026"
LIBRARY = Path(__file__).resolve().parents[1] / "libraries" / f"{SLUG}.yaml"
LEVELS = {"B": "basic", "I": "important", "E": "essential"}
EXCLUSION_LIMITS = {"B": 1, "I": 3, "E": 5}  # art. 4(1)
NUMBERS = itertools.count(1)


def controls(ca, group, *without):
    """The audit's controls of a group, in the order of the annex."""
    ras = (
        RequirementAssessment.objects.filter(
            compliance_assessment=ca, requirement__assessable=True
        )
        .select_related("requirement")
        .order_by("requirement__order_id")
    )
    return [
        ra
        for ra in ras
        if group in ra.requirement.implementation_groups
        and not set(without) & set(ra.requirement.implementation_groups)
    ]


def update(ras, **values):
    ids = [ra.id for ra in ras]
    RequirementAssessment.objects.filter(id__in=ids).update(**values)


def assess(ras, documentation, implementation):
    update(
        ras,
        documentation_score=documentation,
        score=implementation,
        is_scored=True,
        status="done",
    )


def exclude(ras):
    update(ras, result="not_applicable")


def total(ca) -> float:
    ca = ComplianceAssessment.objects.get(pk=ca.pk)
    return ca.get_global_score()["maturity_score"]


def met(ca) -> set[str]:
    """The rules the audit meets. They are all of its own level."""
    ca = ComplianceAssessment.objects.get(pk=ca.pk)
    evaluate_outcomes(ca)
    assert not ca.outcome_errors, ca.outcome_errors
    prefix = LEVELS[ca.selected_implementation_groups[0]] + "_"
    rules = ca.computed_outcome or {}
    assert all(rule.startswith(prefix) for rule in rules), rules
    return {rule.removeprefix(prefix) for rule in rules}


class TestRomanianMeasures(TestCase):
    @classmethod
    def setUpTestData(cls):
        # The test database may already hold the bundled libraries.
        stored = StoredLibrary.objects.filter(
            urn=f"urn:nicuilie:risk:library:{SLUG}"
        ).first()
        if stored is None:
            stored, error = StoredLibrary.store_library_content(
                LIBRARY.read_bytes(), builtin=True
            )
            assert error is None, error
        assert stored.load() is None
        cls.framework = Framework.objects.get(urn=f"urn:nicuilie:risk:framework:{SLUG}")

    def audit(
        self, level, documentation, implementation, hide_documentation=False, **settings
    ):
        """A finished audit of one level, with the settings the framework proposes."""
        ca = ComplianceAssessment.objects.create(
            name=f"Audit {next(NUMBERS)}",  # unique in its folder
            framework=self.framework,
            folder=Folder.get_root_folder(),
            min_score=1,
            max_score=5,
            selected_implementation_groups=[level],
            **{**self.framework.default_scoring_for([level]), **settings},
        )
        ca.show_documentation_score = not hide_documentation
        ca.save()
        ca.create_requirement_assessments()
        assess(controls(ca, level), documentation, implementation)
        return ca

    def test_structure(self):
        nodes = RequirementNode.objects.filter(framework=self.framework)
        assessable = nodes.filter(assessable=True)
        assert (nodes.count(), assessable.count()) == (6 + 22 + 90 + 218, 218)
        assert Counter(g for n in assessable for g in n.implementation_groups) == {
            **{"B": 34, "I": 133, "E": 218},
            **{"BK": 13, "IK": 22, "EK": 29},  # key measures
            **{"IG": 9, "EG": 15},  # management aspects
        }
        scale = self.framework.scores_definition["scale"]
        assert [s["score"] for s in scale] == [1, 2, 3, 4, 5]

    def test_totals_are_those_of_the_official_workbooks(self):
        """Expected: what DNSC's own formulas give for the same answers in its
        workbooks (EVAL_MMS_B v2, EVAL_MMS_I v4 and EVAL_MMS_E v4)."""
        for level, expected in [
            ("B", 2.5735294118),
            ("I", 2.7089484127),
            ("E", 2.7966029341),
        ]:
            with self.subTest(level=level):
                ca = self.audit(level, 1, 1)
                ras = controls(ca, level)
                for n, ra in enumerate(ras):
                    ra.documentation_score, ra.score = 1 + n % 5, 1 + 3 * n % 4
                RequirementAssessment.objects.bulk_update(
                    ras, ["documentation_score", "score"]
                )
                exclude([ra for ra in ras if ra.requirement.ref_id == "ID.AM-01.1"])
                self.assertAlmostEqual(total(ca), expected, places=8)

    def test_scores_follow_the_methodology(self):
        """Art. 2(6)-(9): controls are averaged by subcategory, then by category; the
        total is the average of the categories. Exclusions count as in art. 4(3)."""

        def mean(values):
            return sum(values) / len(values)

        rng = random.Random(1)
        for level, exclusions in EXCLUSION_LIMITS.items():
            with self.subTest(level=level):
                ca = self.audit(level, 1, 1)
                exclude(controls(ca, level, f"{level}K", f"{level}G")[:exclusions])
                ras = controls(ca, level)
                tree = defaultdict(lambda: defaultdict(list))
                for ra in ras:
                    ra.documentation_score = rng.randint(1, 5)
                    ra.score = rng.randint(1, 5)
                    value = Fraction(ra.documentation_score + ra.score, 2)
                    if ra.result == "not_applicable":
                        value = Fraction(5, 2) if level == "B" else Fraction(3)
                    category, number = ra.requirement.ref_id.split("-")
                    tree[category][number.split(".")[0]].append(value)
                RequirementAssessment.objects.bulk_update(
                    ras, ["documentation_score", "score"]
                )
                expected = mean(
                    [
                        mean([*map(mean, category.values())])
                        for category in tree.values()
                    ]
                )
                self.assertAlmostEqual(total(ca), float(expected), places=8)

    def test_total_at_and_just_below_the_target(self):
        """Art. 2(11): at least 2.5 (Basic), 3 (Important) and 3.5 (Essential)."""
        for level, documentation, implementation, target in [
            ("B", 2, 3, 2.5),
            ("I", 1, 5, 3),
            ("E", 3, 4, 3.5),
        ]:
            with self.subTest(level=level):
                ca = self.audit(level, documentation, implementation)
                assert {"maturity", "criteria_met"} <= met(ca)
                # The control that weighs least: 2.496, 2.999 and 3.4997, shown as 3.50.
                subcategories = Counter(
                    ra.requirement.parent_urn for ra in controls(ca, level)
                )
                categories = Counter(urn.rsplit("-", 1)[0] for urn in subcategories)

                def share(ra):
                    subcategory = ra.requirement.parent_urn
                    category = subcategory.rsplit("-", 1)[0]
                    return subcategories[subcategory] * categories[category]

                lightest = max(controls(ca, level, f"{level}K"), key=share)
                assess([lightest], documentation, implementation - 1)
                assert target - 0.004 < total(ca) < target
                assert not {"maturity", "criteria_met"} & met(ca)

    def test_key_measure_at_and_just_below_the_target(self):
        """Art. 2(11): at least 2.5 (Basic) and 3 (Important, Essential), on the average
        of the documentation and implementation scores."""
        for level, at, below in [
            ("B", (1, 4), (1, 3)),
            ("I", (5, 1), (4, 1)),
            ("E", (1, 5), (1, 4)),
        ]:
            with self.subTest(level=level):
                ca = self.audit(level, 5, 5)
                key_measure = controls(ca, f"{level}K")[-1:]
                assess(key_measure, *at)
                assert {"key_measures", "criteria_met"} <= met(ca)
                assess(key_measure, *below)
                rules = met(ca)
                assert "maturity" in rules
                assert not {"key_measures", "criteria_met"} & rules

    def test_category_at_and_just_below_the_target(self):
        """Art. 2(11)(c): every category at 3 or more, at Essential."""
        ca = self.audit("E", 5, 5)
        category = [
            ra for ra in controls(ca, "E") if ra.requirement.ref_id.startswith("GV.OC-")
        ]
        assess(category, 1, 5)
        assert {"categories", "criteria_met"} <= met(ca)
        assess(category[:1], 1, 4)
        rules = met(ca)
        assert {"maturity", "key_measures"} <= rules
        assert not {"categories", "criteria_met"} & rules

    def test_exclusion_limits(self):
        """Art. 4(1)."""
        for level, limit in EXCLUSION_LIMITS.items():
            with self.subTest(level=level):
                ca = self.audit(level, 4, 4)
                allowed = controls(ca, level, f"{level}K", f"{level}G")
                exclude(allowed[:limit])
                assert {"exclusions", "criteria_met"} <= met(ca)
                exclude(allowed[: limit + 1])
                assert not {"exclusions", "criteria_met"} & met(ca)

    def test_controls_that_cannot_be_excluded(self):
        """Art. 4(2): key measures at every level, management aspects at Essential.
        GV.RR-02.1 is both, so it can't tell which of the two conditions works."""
        for level, group, without, allowed in [
            ("B", "BK", (), False),
            ("I", "IK", (), False),
            ("E", "EK", ("EG",), False),
            ("I", "IG", ("IK",), True),
            ("E", "EG", ("EK",), False),
        ]:
            with self.subTest(group=group):
                ca = self.audit(level, 4, 4)
                exclude(controls(ca, group, *without)[:1])
                rules = met(ca)
                assert ("exclusions" in rules) is allowed
                assert ("criteria_met" in rules) is allowed

    def test_a_missing_documentation_score_counts_as_1(self):
        """In the averages, as in DNSC's workbooks, where every score starts at 1."""
        assert total(self.audit("B", None, 4)) == 2.5

    def test_every_applicable_control_needs_both_scores(self):
        """Art. 2(2). The averages count a documentation score left empty as 1, so the
        totals can't tell it from a 1 that was entered."""
        assert checks_missing_scores(self.framework)  # editing an audit fills none in
        for level in LEVELS:
            with self.subTest(level=level, documentation="empty on every control"):
                for implementation in (4, 5):
                    rules = met(self.audit(level, None, implementation))
                    assert not {"complete", "criteria_met"} & rules
            ca = self.audit(level, 4, 4)
            control = controls(ca, level, f"{level}K", f"{level}G")[:1]
            for field in ("documentation_score", "score"):
                with self.subTest(level=level, field=field):
                    update(control, **{field: None})
                    rules = met(ca)
                    assert {"maturity", "key_measures", "exclusions"} <= rules
                    assert not {"complete", "criteria_met"} & rules
                    update(control, **{field: 1})
                    assert {"complete", "criteria_met"} <= met(ca)

    def test_an_excluded_control_needs_no_scores(self):
        for level, limit in EXCLUSION_LIMITS.items():
            with self.subTest(level=level):
                ca = self.audit(level, 4, 4)
                excluded = controls(ca, level, f"{level}K", f"{level}G")[:limit]
                update(excluded, score=None, documentation_score=None)
                exclude(excluded)
                assert {"complete", "exclusions", "criteria_met"} <= met(ca)

    def test_an_unfinished_audit_fails(self):
        """A control that isn't Done, N/A or not, or that the app leaves out of the
        averages because it has no implementation score."""
        for level in LEVELS:
            for values in (
                {"status": "in_review"},
                {"status": "to_do", "result": "not_applicable"},
                {"is_scored": False},
                {"score": None},
            ):
                with self.subTest(level=level, **values):
                    ca = self.audit(level, 4, 4)
                    update(controls(ca, level, f"{level}K", f"{level}G")[:1], **values)
                    rules = met(ca)
                    assert {"maturity", "key_measures", "exclusions"} <= rules
                    assert not {"complete", "criteria_met"} & rules

    def test_anchoring_is_optional_without_exclusions(self):
        for level in LEVELS:
            with self.subTest(level=level):
                ca = self.audit(level, 4, 4, anchor_na_to_target=False)
                assert {"exclusions", "criteria_met"} <= met(ca)

    def test_settings_that_change_the_scores_fail(self):
        """Users can edit an audit's settings. N/A, for instance, counts as its target."""
        for level in LEVELS:
            scores = {"maturity", "categories"} if level == "E" else {"maturity"}
            target_of_other_levels = 3 if level == "B" else 2.5
            for rules, settings in [
                ({"complete"}, {"hide_documentation": True}),
                ({"complete", "exclusions"}, {"anchor_na_to_target": False}),
                (scores, {"score_calculation_method": "average"}),
                (scores, {"score_calculation_method": "sum"}),
                ({"exclusions"}, {"target_score": 5}),
                ({"exclusions"}, {"target_score": target_of_other_levels}),
            ]:
                with self.subTest(level=level, **settings):
                    ca = self.audit(level, 4, 4, **settings)
                    exclude(controls(ca, level, f"{level}K", f"{level}G")[:1])
                    assert not {*rules, "criteria_met"} & met(ca)
