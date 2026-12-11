"""A legacy AppliedControl row can hold a non-dict cost; reading it must not 500.

Some rows imported or migrated before the cost field became a validated JSON
object still carry the cost as a string. The serializer and the budget maths
used to call `.get()` on it and raise AttributeError.
"""

import pytest

from core.models import AppliedControl
from core.serializers import AppliedControlReadSerializer
from core.views import ActionPlanBudgetOverview

LEGACY_STRING_COST = '{"currency": "USD"}'


class Control:
    """Only the `cost` attribute is read by the code under test."""

    def __init__(self, cost):
        self.cost = cost


@pytest.fixture
def global_currency(monkeypatch):
    monkeypatch.setattr("core.serializers.get_global_currency", lambda: "€")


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
