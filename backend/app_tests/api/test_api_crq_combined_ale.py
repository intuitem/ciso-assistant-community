import pytest
from rest_framework.test import APIClient

from crq.models import (
    QuantitativeRiskHypothesis,
    QuantitativeRiskScenario,
    QuantitativeRiskStudy,
)
from iam.models import Folder, User


@pytest.fixture
def study(db):
    return QuantitativeRiskStudy.objects.create(
        name="CRQ study", folder=Folder.get_root_folder()
    )


@pytest.fixture
def client(db):
    client = APIClient()
    client.force_authenticate(User.objects.create_superuser("crq-admin@tests.com"))
    return client


def add_scenario(study, name, current=None, residual=None):
    scenario = QuantitativeRiskScenario.objects.create(
        name=name, quantitative_risk_study=study, folder=study.folder
    )
    for stage, ale in (("current", current), ("residual", residual)):
        if ale is None:
            continue
        hypothesis = QuantitativeRiskHypothesis.objects.create(
            name=f"{name} {stage}",
            quantitative_risk_scenario=scenario,
            risk_stage=stage,
            is_selected=True,
        )
        # update() keeps save() from running a simulation.
        QuantitativeRiskHypothesis.objects.filter(id=hypothesis.id).update(
            simulation_data={"metrics": {"mean_annual_loss": ale}}
        )


def combined_ale(client, study):
    res = client.get(f"/api/crq/quantitative-risk-studies/{study.id}/combined-ale/")
    assert res.status_code == 200, res.content
    return res.json()


class TestCombinedAleRiskReduction:
    def test_untreated_scenario_is_not_counted_as_reduced(self, client, study):
        add_scenario(study, "Treated", current=100_000, residual=20_000)
        add_scenario(study, "Untreated", current=50_000)

        body = combined_ale(client, study)
        metrics = body["combined_metrics"]
        assert metrics["current_ale_combined"] == 150_000
        assert metrics["residual_ale_combined"] == 20_000
        assert metrics["risk_reduction"] == 80_000
        assert body["scenarios_with_both_ale"] == 1
        assert body["total_scenarios"] == 2

    def test_risk_reduced_to_zero_is_a_full_reduction(self, client, study):
        add_scenario(study, "Removed", current=100_000, residual=0)

        metrics = combined_ale(client, study)["combined_metrics"]
        assert metrics["risk_reduction"] == 100_000

    def test_nothing_treated_cannot_be_calculated(self, client, study):
        add_scenario(study, "Untreated", current=50_000)

        body = combined_ale(client, study)
        metrics = body["combined_metrics"]
        assert metrics["risk_reduction"] is None
        assert metrics["risk_reduction_display"] == "Cannot calculate"
        assert body["scenarios_with_both_ale"] == 0

    def test_simulated_probability_zero_is_a_full_reduction(self, client, study):
        add_scenario(study, "Removed", current=100_000)
        add_scenario(study, "Reduced", current=50_000, residual=20_000)
        hypothesis = QuantitativeRiskHypothesis.objects.create(
            name="Removed residual",
            quantitative_risk_scenario=study.risk_scenarios.get(name="Removed"),
            risk_stage="residual",
            is_selected=True,
            parameters={
                "probability": 0,
                "impact": {
                    "distribution": "LOGNORMAL-CI90",
                    "lb": 10_000,
                    "ub": 100_000,
                },
            },
        )
        hypothesis.run_simulation()

        body = combined_ale(client, study)
        assert body["combined_metrics"]["residual_ale_combined"] == 20_000
        assert body["combined_metrics"]["risk_reduction"] == 130_000
        assert body["scenarios_with_both_ale"] == 2

    def test_a_total_of_zero_is_shown_as_an_amount(self, client, study):
        add_scenario(study, "Removed", current=0, residual=0)

        metrics = combined_ale(client, study)["combined_metrics"]
        assert metrics["current_ale_combined_display"] != "No current ALE data"
        assert metrics["residual_ale_combined_display"] != "No residual ALE data"
        assert metrics["risk_reduction"] == 0
