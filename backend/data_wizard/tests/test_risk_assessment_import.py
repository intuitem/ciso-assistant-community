"""
Risk assessment import: probability/impact labels resolve against the risk
matrix by level position, whether or not the levels carry an "id".
"""

from unittest.mock import MagicMock

import pytest
from django.conf import settings
from django.utils.translation import override

from core.models import (
    Perimeter,
    RiskAssessment,
    RiskMatrix,
    RiskScenario,
    Terminology,
)
from core.utils import escape_excel_formula
from data_wizard.views import (
    BaseContext,
    ConflictMode,
    RiskAssessmentRecordConsumer,
    _qualification_index,
    build_matrix_mappings,
)
from iam.models import Role, RoleAssignment, User, UserGroup


def _levels(*names, with_ids=False):
    return [
        {
            "abbreviation": f"L{index}",
            "name": name,
            **({"id": index} if with_ids else {}),
        }
        for index, name in enumerate(names)
    ]


# Same shape as a matrix published from the library builder: no level ids.
ID_LESS_DEFINITION = {
    "probability": _levels(
        "Très Improbable", "Improbable", "Probable", "Très probable"
    ),
    "impact": _levels("Mineur", "Important", "Majeur", "Critique"),
    "risk": _levels("Low", "Medium", "High", "Critical"),
    "grid": [[0, 0, 1, 1], [0, 1, 1, 2], [1, 1, 2, 3], [1, 2, 3, 3]],
}


@pytest.fixture
def id_less_matrix(root_folder):
    return RiskMatrix.objects.create(
        name="Builder matrix",
        folder=root_folder,
        json_definition=ID_LESS_DEFINITION,
    )


@pytest.fixture
def risk_assessment(domain_folder, id_less_matrix):
    perimeter = Perimeter.objects.create(name="Messagerie", folder=domain_folder)
    return RiskAssessment.objects.create(
        name="Messagerie",
        perimeter=perimeter,
        risk_matrix=id_less_matrix,
        folder=domain_folder,
    )


def _consumer(admin_user, risk_assessment, on_conflict=ConflictMode.UPDATE):
    request = MagicMock()
    request.user = admin_user
    return RiskAssessmentRecordConsumer(
        BaseContext(
            request=request,
            folder_id=str(risk_assessment.folder.id),
            on_conflict=on_conflict,
            target_id=str(risk_assessment.id),
        )
    )


class TestBuildMatrixMappings:
    def test_id_less_levels_map_to_their_position(self, id_less_matrix):
        mappings = build_matrix_mappings(id_less_matrix)
        assert mappings["impact"] == {
            "mineur": 0,
            "important": 1,
            "majeur": 2,
            "critique": 3,
        }
        assert mappings["probability"]["très improbable"] == 0
        assert mappings["probability"]["très probable"] == 3

    def test_translations_map_to_the_same_position(self, root_folder):
        definition = {
            **ID_LESS_DEFINITION,
            "impact": [
                {"name": "Low", "translations": {"fr": {"name": "Faible"}}},
                {"name": "High", "translations": {"fr": {"name": "Élevé"}}},
            ],
        }
        matrix = RiskMatrix.objects.create(
            name="Translated", folder=root_folder, json_definition=definition
        )
        assert build_matrix_mappings(matrix)["impact"] == {
            "low": 0,
            "faible": 0,
            "high": 1,
            "élevé": 1,
        }


class TestRiskScenarioLevels:
    def test_labels_resolve_on_an_id_less_matrix(self, admin_user, risk_assessment):
        result = _consumer(admin_user, risk_assessment).process_records(
            [
                {
                    "ref_id": "R01a",
                    "name": "Phishing",
                    "current_impact": "Critique",
                    "current_proba": " Probable",
                    "residual_impact": "important",
                    "residual_probability": "Très improbable",
                }
            ]
        )

        assert result.created == 1
        assert result.warnings == []
        scenario = RiskScenario.objects.get(ref_id="R01a")
        assert (scenario.current_impact, scenario.current_proba) == (3, 2)
        assert (scenario.residual_impact, scenario.residual_proba) == (1, 0)

    def test_unknown_label_warns_and_keeps_the_existing_rating(
        self, admin_user, risk_assessment
    ):
        RiskScenario.objects.create(
            ref_id="R01a",
            name="Phishing",
            risk_assessment=risk_assessment,
            current_impact=3,
            current_proba=2,
        )

        result = _consumer(admin_user, risk_assessment).process_records(
            [
                {
                    "ref_id": "R01a",
                    "name": "Phishing",
                    "current_impact": "Significative",
                    "current_proba": "Improbable",
                }
            ]
        )

        assert result.updated == 1
        assert len(result.warnings) == 1
        assert "current_impact 'Significative'" in result.warnings[0].error
        scenario = RiskScenario.objects.get(ref_id="R01a")
        assert scenario.current_impact == 3
        assert scenario.current_proba == 1

    @pytest.mark.parametrize(
        "cell, warns",
        [("   ", False), ("", False), (None, False), (0, True), ("0", True)],
    )
    def test_blank_or_numeric_cell_keeps_the_existing_rating(
        self, admin_user, risk_assessment, cell, warns
    ):
        RiskScenario.objects.create(
            ref_id="R01a",
            name="Phishing",
            risk_assessment=risk_assessment,
            current_impact=3,
        )

        result = _consumer(admin_user, risk_assessment).process_records(
            [{"ref_id": "R01a", "name": "Phishing", "current_impact": cell}]
        )

        assert result.updated == 1
        assert bool(result.warnings) is warns
        assert RiskScenario.objects.get(ref_id="R01a").current_impact == 3

    def test_not_rated_marker_clears_the_rating_without_warning(
        self, admin_user, risk_assessment
    ):
        RiskScenario.objects.create(
            ref_id="R01a",
            name="Phishing",
            risk_assessment=risk_assessment,
            current_impact=3,
        )

        result = _consumer(admin_user, risk_assessment).process_records(
            [{"ref_id": "R01a", "name": "Phishing", "current_impact": "--"}]
        )

        assert result.updated == 1
        assert result.warnings == []
        assert RiskScenario.objects.get(ref_id="R01a").current_impact == -1

    def test_blank_primary_column_falls_back_to_its_alias(
        self, admin_user, risk_assessment
    ):
        result = _consumer(admin_user, risk_assessment).process_records(
            [
                {
                    "ref_id": "R01a",
                    "name": "Phishing",
                    "current_proba": "  ",
                    "current_probability": "Probable",
                }
            ]
        )

        assert result.warnings == []
        assert RiskScenario.objects.get(ref_id="R01a").current_proba == 2


class TestRiskScenarioQualifications:
    @pytest.fixture(autouse=True)
    def qualifications(self, db):
        Terminology.create_default_qualifications()
        Terminology.objects.create(
            name="supply_chain",
            field_path=Terminology.FieldPath.QUALIFICATIONS,
            is_visible=True,
            translations={"fr": {"name": "Approvisionnement"}},
        )
        Terminology.objects.filter(
            name="trust", field_path=Terminology.FieldPath.QUALIFICATIONS
        ).update(is_visible=False)

    def _import(self, admin_user, risk_assessment, **cells):
        result = _consumer(admin_user, risk_assessment).process_records(
            [{"ref_id": "R01", "name": "Phishing", **cells}]
        )
        scenario = RiskScenario.objects.get(ref_id="R01")
        return result, set(scenario.qualifications.values_list("name", flat=True))

    @pytest.mark.parametrize("column", ["qualifications", "risk_categories"])
    def test_names_and_translations_resolve(self, admin_user, risk_assessment, column):
        result, names = self._import(
            admin_user,
            risk_assessment,
            **{
                column: "Confidentiality|approvisionnement, "
                "Missions and organizational services"
            },
        )
        assert result.warnings == []
        assert names == {
            "confidentiality",
            "supply_chain",
            "missions_and_organizational_services",
        }

    def test_builtin_labels_resolve_in_any_language(self, admin_user, risk_assessment):
        result, names = self._import(
            admin_user,
            risk_assessment,
            qualifications="Confidentialité\nVerfügbarkeit\n"
            "Missions et service de l'organisation",
        )
        assert result.warnings == []
        assert names == {
            "confidentiality",
            "availability",
            "missions_and_organizational_services",
        }

    def test_every_builtin_label_resolves_to_its_own_term(self):
        index = _qualification_index(
            Terminology.objects.filter(field_path=Terminology.FieldPath.QUALIFICATIONS)
        )
        for term in Terminology.objects.filter(
            field_path=Terminology.FieldPath.QUALIFICATIONS, builtin=True
        ):
            for language, _ in settings.LANGUAGES:
                with override(language):
                    assert index[str(term).lower()] == {term.id}

    def test_update_replaces_but_unknown_or_blank_keeps(
        self, admin_user, risk_assessment
    ):
        self._import(admin_user, risk_assessment, qualifications="integrity")

        _, names = self._import(admin_user, risk_assessment, qualifications="")
        assert names == {"integrity"}

        result, names = self._import(
            admin_user, risk_assessment, qualifications="nope, trust"
        )
        assert "nope, trust" in result.warnings[0].error
        assert names == {"integrity"}

        result, names = self._import(
            admin_user, risk_assessment, risk_categories="legal, nope"
        )
        assert "nope" in result.warnings[0].error
        assert names == {"integrity"}

        _, names = self._import(admin_user, risk_assessment, risk_categories="legal")
        assert names == {"legal"}

    def test_update_keeps_a_linked_qualification_hidden_since(
        self, admin_user, risk_assessment
    ):
        self._import(
            admin_user, risk_assessment, qualifications="confidentiality, legal"
        )
        Terminology.objects.filter(
            name="confidentiality", field_path=Terminology.FieldPath.QUALIFICATIONS
        ).update(is_visible=False)

        result, names = self._import(
            admin_user, risk_assessment, qualifications="Confidentiality, Legal"
        )
        assert "keeps its current qualifications" in result.warnings[0].error
        assert names == {"confidentiality", "legal"}

    def test_label_shared_by_two_terms_is_ambiguous(self, admin_user, risk_assessment):
        Terminology.objects.create(
            name="Confidentialité", field_path=Terminology.FieldPath.QUALIFICATIONS
        )
        result, names = self._import(
            admin_user, risk_assessment, qualifications="Confidentialité, legal"
        )
        assert "Ambiguous qualifications" in result.warnings[0].error
        assert names == {"legal"}

    @pytest.mark.parametrize("label", ["Gizlilik", "Confidențialitate", "Reputácia"])
    def test_interface_label_shared_by_two_builtins_is_not_guessed(
        self, admin_user, risk_assessment, label
    ):
        result, names = self._import(admin_user, risk_assessment, qualifications=label)
        assert label in result.warnings[0].error
        assert names == set()

    def test_formula_escaped_name_resolves(self, admin_user, risk_assessment):
        Terminology.objects.create(
            name="=1+1", field_path=Terminology.FieldPath.QUALIFICATIONS
        )
        result, names = self._import(
            admin_user, risk_assessment, qualifications=escape_excel_formula("=1+1")
        )
        assert result.warnings == []
        assert names == {"=1+1"}

    def test_unviewable_term_warns_like_an_unknown_one(
        self, app_ready, risk_assessment
    ):
        folder = risk_assessment.folder
        role = Role.objects.create(name="analyst without terminologies")
        role.permissions.set(
            Role.objects.get(name="BI-RL-ANA").permissions.exclude(
                codename="view_terminology"
            )
        )
        user = User.objects.create_user("analyst@datawizard.test")
        group = UserGroup.objects.create(name="analysts", folder=folder)
        group.user_set.add(user)
        assignment = RoleAssignment.objects.create(
            user_group=group, role=role, folder=app_ready, is_recursive=True
        )
        assignment.perimeter_folders.add(folder)

        result, names = self._import(user, risk_assessment, qualifications="legal")
        assert result.errors == []
        assert "Unknown qualifications: legal" in result.warnings[0].error
        assert names == set()
