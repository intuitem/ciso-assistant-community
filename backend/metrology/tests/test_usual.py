"""The range a metric's next value usually falls in, from its own history."""

import math

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext

from metrology.models import CustomMetricSample
from metrology.usual import jump, usual_range
from metrology.views import MetricInstanceViewSet

from .test_collection import VIEW, VIEW_METRICS, deployed, group, typed
from .test_compose import admin, member
from .test_metric_formulas import at, make_domain
from .test_one_step_creation import call, unit


def flagged(values, unit, value):
    found = jump(value, usual_range(values, unit))
    return found and found["direction"]


class TestRule:
    @pytest.mark.parametrize(
        "values,unit,value,expected",
        [
            # Ordinary for a small count, whatever the percentage.
            ([4, 5, 3, 4, 3, 3], "count", 5, None),
            ([4, 5, 3, 4, 3, 3], "count", 40, "up"),
            # A steady high percentage: 20 points is a lot.
            ([88, 89, 90, 89, 90, 90], "percentage", 70, "down"),
            ([88, 89, 90, 89, 90, 90], "percentage", 92, None),
            # From zero, where a relative change says nothing.
            ([0, 0, 0, 0, 0, 0], "count", 2, None),
            ([0, 0, 0, 0, 0, 0], "count", 17, "up"),
            # The same move, for a metric used to it and one that is not.
            ([20, 32, 15, 28, 18, 30], "days", 45, None),
            ([20, 21, 20, 21, 20, 21], "days", 45, "up"),
        ],
    )
    def test_a_value_is_judged_by_how_the_metric_moves(
        self, values, unit, value, expected
    ):
        assert flagged(values, unit, value) == expected

    def test_too_few_values_say_nothing(self):
        assert usual_range([90, 90, 90, 90], "percentage") is None
        assert usual_range([90, None, 90, 90, None, 90], "percentage") is None
        assert usual_range([90, 90, 90, 90, 90], "percentage") is not None

    def test_one_odd_value_does_not_make_the_next_one_odd(self):
        assert flagged([90, 91, 90, 91, 90, 9], "percentage", 91) is None

    def test_a_steady_trend_is_not_odd(self):
        assert flagged([79, 79, 82, 82, 86, 87, 88, 90], "percentage", 93) is None

    def test_a_lasting_change_is_flagged_once(self):
        before = [90, 91, 90, 92, 91, 91]
        assert flagged(before, "percentage", 58) == "down"
        assert flagged([*before, 58], "percentage", 59) is None

    def test_the_range_stays_within_what_the_metric_can_be(self):
        assert usual_range([99, 100, 99, 100, 99], "percentage") == {
            "low": 95,
            "high": 100,
        }
        assert usual_range([1, 0, 1, 1, 0], "count")["low"] == 0
        # One that goes below zero, or over 100, keeps its room.
        assert usual_range([-1, 0, 1, 0, -1], "count")["low"] < 0
        assert usual_range([99, 101, 99, 101, 99], "percentage")["high"] > 100

    def test_a_value_equal_to_the_bound_shown_is_within_it(self):
        values = [14, 12, 13, 11, 10, 9]
        # 0.9 to 19.1, shown without decimals.
        usual = usual_range(values, "count", 0)
        assert usual == {"low": 0, "high": 20}
        assert jump(20, usual) is None
        assert jump(21, usual)["direction"] == "up"
        assert usual_range([88.2, 88.9, 89.5, 90.1, 90.8], "percentage", 1) == {
            "low": 86.1,
            "high": 94.8,
        }

    def test_a_metric_measured_in_thousandths_keeps_its_digits(self):
        usual = usual_range([0.003, 0.004, 0.003, 0.004, 0.003], "seconds")
        assert jump(0.05, usual)["direction"] == "up"
        assert jump(0.0045, usual) is None

    def test_what_is_not_a_number_is_never_flagged(self):
        usual = usual_range([1, 1, 1, 1, 1], "count")
        assert jump(None, usual) is None
        assert jump(float("nan"), usual) is None


@pytest.mark.parametrize("unit", ["percentage", "count", None])
@pytest.mark.parametrize("decimals", [None, 0, 3])
@pytest.mark.parametrize(
    "values",
    [
        [1e308, -1e308, 1e308, -1e308, 1e308],
        [1e308] * 5,
        [10**400] * 5,
        [0, 1e-320, 0, 1e-320, 0],
    ],
)
def test_numbers_too_large_or_small_to_compare_never_raise(values, decimals, unit):
    usual = usual_range(values, unit, decimals)

    assert usual is None or all(math.isfinite(bound) for bound in usual.values())
    assert jump(10**400, usual) is None


@pytest.mark.django_db
class TestEndpoint:
    def metric(self, **extra):
        parent, definition = group()
        definition.unit = unit("percentage")
        definition.save()
        instance = deployed(parent, definition, "Spain", **extra)
        for month, value in zip(range(4, 10), (90, 91, 90, 92, 91, 91)):
            typed(instance, month, value, at(2026, month + 1, 2))
        return instance

    def ask(self, instance, period, user=None):
        return call(
            MetricInstanceViewSet,
            "get",
            "usual_range",
            {"period": period} if period else {},
            user or admin(),
            pk=str(instance.id),
        )

    def test_the_range_reads_the_periods_before_the_one_asked(self):
        instance = self.metric()
        # Its own value, and a later one, have no say.
        typed(instance, 10, 10, at(2026, 11, 2))

        response = self.ask(instance, "2026-10-17")

        assert response.status_code == 200, response.data
        assert response.data == {"range": {"low": 87, "high": 95}}
        assert self.ask(instance, "2026-06-01").data == {"range": None}

    def test_periods_too_old_to_compare_have_no_say(self):
        parent, definition = group()
        instance = deployed(parent, definition, "Spain")
        # One short of the five a range needs, and older ones to spare.
        for month, value in zip(range(6, 10), (90, 91, 90, 92)):
            typed(instance, month, value, at(2026, month + 1, 2))
        for month in range(3, 9):
            CustomMetricSample.objects.create(
                metric_instance=instance,
                folder=instance.folder,
                timestamp=at(2025, month, 28),
                period_start=at(2025, month, 1),
                value={"result": 91},
            )

        assert self.ask(instance, "2026-10-17").data == {"range": None}
        # With a fifth value, there is one.
        typed(instance, 10, 91, at(2026, 11, 2))
        assert self.ask(instance, "2026-11-17").data["range"] is not None

    def test_none_for_a_metric_without_periods(self):
        instance = self.metric()
        instance.collection_frequency = None
        instance.save()

        assert self.ask(instance, "2026-10-17").data == {"range": None}

    def test_a_malformed_day_is_refused(self):
        instance = self.metric()

        assert self.ask(instance, "october").status_code == 400
        assert self.ask(instance, "0001-01-01").data == {"range": None}
        assert self.ask(instance, None).status_code == 200

    def test_only_the_periods_before_are_loaded(self):
        instance = self.metric()

        with CaptureQueriesContext(connection) as queries:
            assert self.ask(instance, "2026-10-17").status_code == 200

        reads = [
            query["sql"]
            for query in queries
            if f'FROM "{CustomMetricSample._meta.db_table}"' in query["sql"]
        ]
        assert len(reads) == 1

    def test_a_period_before_1970_is_not_judged_by_later_ones(self):
        instance = self.metric()
        for month, value in zip(range(1, 7), (10, 11, 10, 12, 11, 11)):
            CustomMetricSample.record(
                instance,
                at(1969, month, 3),
                value={"result": value},
                period_start=at(1969, month, 1),
            )

        assert self.ask(instance, "1965-07-10").data == {"range": None}
        assert self.ask(instance, "1969-07-10").data == {
            "range": {"low": 7, "high": 15}
        }

    def test_none_for_a_reader_without_the_values(self):
        instance = self.metric()

        reader = member(instance.folder, VIEW_METRICS)
        assert self.ask(instance, "2026-10-17", reader).data == {"range": None}
        reader = member(instance.folder, VIEW)
        assert self.ask(instance, "2026-10-17", reader).data["range"] is not None

    def test_values_kept_in_a_domain_the_reader_cannot_read_have_no_say(self):
        instance = self.metric()
        CustomMetricSample.objects.filter(
            metric_instance=instance, period_start__lt=at(2026, 6, 1)
        ).update(folder=make_domain("France", instance.folder.parent_folder))

        reader = member(instance.folder, VIEW)
        assert self.ask(instance, "2026-10-17", reader).data == {"range": None}
        assert self.ask(instance, "2026-10-17").data["range"] is not None

    def test_a_value_the_reader_can_read_stands_in_for_a_newer_hidden_one(self):
        instance = self.metric()
        elsewhere = make_domain("France", instance.folder.parent_folder)
        for month in range(4, 10):
            CustomMetricSample.objects.create(
                metric_instance=instance,
                folder=elsewhere,
                timestamp=at(2026, month, 28),
                value={"result": 10},
            )

        reader = member(instance.folder, VIEW)
        assert self.ask(instance, "2026-10-17", reader).data == {
            "range": {"low": 87, "high": 95}
        }

    def test_a_metric_the_user_cannot_read_is_not_found(self):
        instance = self.metric()
        other = self.metric()

        assert self.ask(instance, "2026-10-17", member(instance.folder, VIEW)).data
        assert (
            self.ask(instance, "2026-10-17", member(other.folder, VIEW)).status_code
            == 404
        )
