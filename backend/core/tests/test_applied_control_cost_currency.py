"""A legacy AppliedControl row can hold a non-dict cost; reading it must not 500.

Some rows imported or migrated before the cost field became a validated JSON
object still carry the cost as a string. The serializer and the budget maths
used to call `.get()` on it and raise AttributeError.
"""

import pytest

from core.models import AppliedControl
from core.serializers import AppliedControlReadSerializer
from core.views import ActionPlanBudgetOverview, AppliedControlViewSet

LEGACY_STRING_COST = '{"currency": "USD"}'


class Control:
    """Only the `cost` attribute and the cost formatter are read by the code under test."""

    _stringify_cost = staticmethod(AppliedControl._stringify_cost)

    def __init__(self, cost):
        self.cost = cost


@pytest.fixture
def global_currency(monkeypatch):
    monkeypatch.setattr("core.serializers.risk_assets.get_global_currency", lambda: "€")


def currency_of(cost):
    # get_currency only reads the instance's cost, so no model row is needed.
    return AppliedControlReadSerializer.get_currency(None, Control(cost))


def test_string_cost_falls_back_to_the_global_currency(global_currency):
    assert currency_of(LEGACY_STRING_COST) == "€"


def test_dict_cost_keeps_its_own_currency(global_currency):
    assert currency_of({"currency": "USD"}) == "USD"


def test_missing_cost_falls_back_to_the_global_currency(global_currency):
    assert currency_of(None) == "€"


def test_annual_cost_ignores_a_string_cost():
    assert (
        ActionPlanBudgetOverview._compute_annual_cost(Control(LEGACY_STRING_COST), 0)
        == 0
    )


def test_compute_annual_cost_ignores_a_string_cost():
    assert AppliedControl.compute_annual_cost(Control(LEGACY_STRING_COST), 0) == 0


def test_display_cost_ignores_a_string_cost():
    assert AppliedControl.display_cost.fget(Control(LEGACY_STRING_COST)) == ""


def test_display_cost_reads_a_dict_cost():
    cost = {"currency": "USD", "build": {"fixed_cost": 1000, "people_days": 2}}
    assert (
        AppliedControl.display_cost.fget(Control(cost))
        == "Build: USD 1K, 2 people days"
    )


def test_display_cost_skips_a_non_dict_cost_type():
    cost = {"currency": "USD", "build": "unknown"}
    assert AppliedControl.display_cost.fget(Control(cost)) == ""


def cost_columns():
    return {
        name: spec["format"]
        for name, spec in AppliedControlViewSet.export_config["fields"].items()
        if name.startswith("cost_")
    }


def test_cost_export_columns_ignore_a_string_cost():
    for name, formatter in cost_columns().items():
        assert formatter(LEGACY_STRING_COST) == "", name


def test_cost_export_columns_read_a_dict_cost():
    cost = {
        "currency": "USD",
        "build": {"fixed_cost": 1000, "people_days": 2},
        "run": {"fixed_cost": 10},
        "amortization_period": "5",
    }
    columns = cost_columns()
    assert columns["cost_currency"](cost) == "USD"
    assert columns["cost_build_fixed"](cost) == 1000
    assert columns["cost_build_people_days"](cost) == 2
    assert columns["cost_run_fixed"](cost) == 10
    assert columns["cost_run_people_days"](cost) == ""
    assert columns["cost_amortization_period"](cost) == "5"
