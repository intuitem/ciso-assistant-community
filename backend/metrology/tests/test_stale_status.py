"""A metric is stale when the value it shows is from an earlier period than
the last one due, from the end of that period's grace. Recording a value
settles it at once, not at the next periodic check."""

import datetime

import pytest
from django.utils import timezone

from metrology.models import CustomMetricSample, MetricInstance
from metrology.collection import collecting_now, collection
from metrology.series import due_date, last_due_period, period_start, shift_period
from metrology.tasks import _update_stale_status
from metrology.tests.test_compose import admin
from metrology.tests.test_entered_samples import make_domain, make_instance
from metrology.tests.test_metric_formulas import at


def monthly(status):
    instance = make_instance(make_domain())
    instance.collection_frequency = MetricInstance.Frequency.MONTHLY
    instance.status = status
    instance.save()
    return instance


def created(instance, moment):
    MetricInstance.objects.filter(pk=instance.pk).update(created_at=moment)
    instance.refresh_from_db()
    return instance


def long_ago():
    """Far enough for its period to be due whatever today's date is."""
    return timezone.now() - datetime.timedelta(days=100)


def status_of(instance):
    return MetricInstance.objects.get(pk=instance.pk).status


@pytest.mark.django_db
class TestRecordSettlesStaleStatus:
    def test_a_fresh_value_reactivates_a_stale_metric(self):
        instance = monthly(MetricInstance.Status.STALE)
        CustomMetricSample.record(instance, timezone.now(), value={"result": 1})
        assert status_of(instance) == MetricInstance.Status.ACTIVE

    def test_a_fresh_period_value_reactivates_a_stale_metric(self):
        instance = monthly(MetricInstance.Status.STALE)
        now = timezone.now()
        CustomMetricSample.record(
            instance,
            now,
            value={"result": 1},
            period_start=now.replace(day=1, hour=0, minute=0, second=0, microsecond=0),
        )
        assert status_of(instance) == MetricInstance.Status.ACTIVE

    def test_an_old_value_leaves_a_metric_stale(self):
        instance = monthly(MetricInstance.Status.ACTIVE)
        CustomMetricSample.record(instance, long_ago(), value={"result": 1})
        assert status_of(instance) == MetricInstance.Status.STALE

    @pytest.mark.parametrize(
        "status", [MetricInstance.Status.DRAFT, MetricInstance.Status.DEPRECATED]
    )
    def test_draft_and_deprecated_are_left_alone(self, status):
        instance = monthly(status)
        CustomMetricSample.record(instance, timezone.now(), value={"result": 1})
        assert status_of(instance) == status


@pytest.mark.django_db
class TestPeriodValueFreshness:
    """A period's value counts from the period's end, not from the day picked
    inside it."""

    def last_month_value(self, instance, day):
        now = timezone.now()
        this_month = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
        last_month = (this_month - datetime.timedelta(days=1)).replace(day=1)
        CustomMetricSample.record(
            instance,
            last_month.replace(day=day, hour=12),
            value={"result": 1},
            period_start=last_month,
        )

    @pytest.mark.parametrize("day", [1, 28])
    def test_last_months_value_is_fresh_whatever_day_it_names(self, day):
        instance = monthly(MetricInstance.Status.STALE)
        self.last_month_value(instance, day)
        assert status_of(instance) == MetricInstance.Status.ACTIVE

    def test_a_period_value_still_goes_stale(self):
        instance = monthly(MetricInstance.Status.ACTIVE)
        start = (timezone.now() - datetime.timedelta(days=100)).replace(
            day=1, hour=0, minute=0, second=0, microsecond=0
        )
        CustomMetricSample.record(
            instance, start.replace(day=5), value={"result": 1}, period_start=start
        )
        assert status_of(instance) == MetricInstance.Status.STALE


@pytest.mark.django_db
class TestOtherChangesSettleStatus:
    def test_backdating_the_only_value_makes_it_stale(self):
        instance = monthly(MetricInstance.Status.STALE)
        sample, _ = CustomMetricSample.record(
            instance, timezone.now(), value={"result": 1}
        )
        assert status_of(instance) == MetricInstance.Status.ACTIVE
        sample.timestamp = long_ago()
        sample.save()
        assert status_of(instance) == MetricInstance.Status.STALE

    def test_deleting_the_only_value_makes_it_stale(self):
        instance = created(monthly(MetricInstance.Status.STALE), long_ago())
        sample, _ = CustomMetricSample.record(
            instance, timezone.now(), value={"result": 1}
        )
        sample.delete()
        assert status_of(instance) == MetricInstance.Status.STALE

    def test_a_deprecation_made_meanwhile_is_kept(self):
        loaded = monthly(MetricInstance.Status.STALE)
        MetricInstance.objects.filter(pk=loaded.pk).update(
            status=MetricInstance.Status.DEPRECATED
        )
        CustomMetricSample.record(loaded, timezone.now(), value={"result": 1})
        assert status_of(loaded) == MetricInstance.Status.DEPRECATED


@pytest.mark.django_db
def test_a_metric_without_values_stays_stale_across_checks():
    instance = created(monthly(MetricInstance.Status.ACTIVE), long_ago())
    for _ in range(2):
        _update_stale_status([MetricInstance.Frequency.MONTHLY])
        assert status_of(instance) == MetricInstance.Status.STALE


@pytest.fixture
def clock(monkeypatch):
    def set_to(moment):
        monkeypatch.setattr(timezone, "now", lambda: moment)

    return set_to


def recorded(instance, start, when, value=1):
    CustomMetricSample.record(
        instance, when, value={"result": value}, period_start=start
    )
    return MetricInstance.objects.get(pk=instance.pk)


@pytest.mark.parametrize("grace", [0, 1, 5, 28])
@pytest.mark.parametrize(
    "frequency", ["daily", "weekly", "monthly", "quarterly", "yearly"]
)
def test_the_last_due_period_is_the_newest_one_past_its_due_date(frequency, grace):
    now = at(2024, 2, 27)
    for _ in range(80):
        now += datetime.timedelta(hours=37)
        due = last_due_period(now, frequency, grace)
        assert due == period_start(due, frequency)
        assert due_date(due, frequency, grace) <= now
        assert due_date(shift_period(due, frequency), frequency, grace) > now


@pytest.mark.django_db
class TestStaleFromTheEndOfTheGrace:
    def metric(self, clock, frequency="monthly", **extra):
        clock(at(2025, 1, 10))
        instance = make_instance(make_domain())
        instance.collection_frequency = frequency
        instance.status = MetricInstance.Status.ACTIVE
        for name, value in extra.items():
            setattr(instance, name, value)
        instance.save()
        return instance

    @pytest.mark.parametrize(
        "frequency,held,turns",
        [
            # The value held, then when the next period's grace ends.
            ("daily", at(2026, 11, 2), at(2026, 11, 5)),
            ("weekly", at(2026, 11, 2), at(2026, 11, 18)),
            ("monthly", at(2026, 9, 1), at(2026, 11, 6)),
            ("quarterly", at(2026, 4, 1), at(2026, 10, 16)),
            ("yearly", at(2024, 1, 1), at(2026, 2, 1)),
        ],
    )
    def test_each_frequency_turns_stale_when_its_grace_ends(
        self, clock, frequency, held, turns
    ):
        instance = recorded(
            self.metric(clock, frequency), held, shift_period(held, frequency)
        )

        clock(turns - datetime.timedelta(minutes=1))
        assert not instance.is_stale()
        clock(turns)
        assert instance.is_stale()

    def test_the_metric_s_own_grace_moves_the_day(self, clock):
        instance = recorded(
            self.metric(clock, collection_grace_days=20),
            at(2026, 9, 1),
            at(2026, 10, 2),
        )

        clock(at(2026, 11, 20, 23))
        assert not instance.is_stale()
        clock(at(2026, 11, 21))
        assert instance.is_stale()

    def test_stale_and_late_start_together_then_part(self, clock):
        instance = recorded(self.metric(clock), at(2026, 9, 1), at(2026, 10, 2))
        clock(at(2026, 11, 6))
        assert instance.is_stale()
        assert collecting_now(instance, instance.samples.all())["state"] == "late"

        clock(at(2026, 11, 9))
        instance = recorded(instance, at(2026, 10, 1), at(2026, 11, 9))

        # The metric shows October again; October did not come in time.
        assert instance.status == MetricInstance.Status.ACTIVE
        standing = collecting_now(instance, instance.samples.all())
        assert standing["state"] == "recorded_late"

    def test_a_gap_left_behind_is_late_not_stale(self, clock):
        instance = recorded(self.metric(clock), at(2026, 8, 1), at(2026, 9, 2))
        clock(at(2026, 11, 3))
        instance = recorded(instance, at(2026, 10, 1), at(2026, 11, 3))

        clock(at(2026, 11, 9))
        assert not instance.is_stale()
        result = collection(instance.metric_definition, admin())
        states = [cell["state"] for cell in result["rows"][0]["cells"]]
        assert states[-4:] == ["recorded", "late", "recorded", "open"]

    def test_an_old_period_typed_today_leaves_it_stale(self, clock):
        instance = self.metric(clock)
        clock(at(2026, 11, 9))

        instance = recorded(instance, at(2026, 9, 1), at(2026, 11, 9))

        assert instance.status == MetricInstance.Status.STALE

    def test_a_metric_without_a_value_waits_for_its_first_due_date(self, clock):
        instance = created(self.metric(clock), at(2026, 10, 10))

        clock(at(2026, 11, 5, 23))
        _update_stale_status(["monthly"])
        assert status_of(instance) == MetricInstance.Status.ACTIVE
        clock(at(2026, 11, 6))
        _update_stale_status(["monthly"])
        assert status_of(instance) == MetricInstance.Status.STALE

    def test_another_grace_or_frequency_settles_the_status(self, clock):
        instance = recorded(self.metric(clock), at(2026, 9, 1), at(2026, 10, 2))
        clock(at(2026, 11, 9))
        _update_stale_status(["monthly"])
        assert status_of(instance) == MetricInstance.Status.STALE

        instance = MetricInstance.objects.get(pk=instance.pk)
        instance.collection_grace_days = 15
        instance.save()
        assert status_of(instance) == MetricInstance.Status.ACTIVE
        # The saved object says so too: it is what the API answers with.
        assert instance.status == MetricInstance.Status.ACTIVE

        instance = MetricInstance.objects.get(pk=instance.pk)
        instance.collection_frequency = "weekly"
        instance.save()
        assert status_of(instance) == MetricInstance.Status.STALE

    def test_a_draft_stays_one_when_its_grace_changes(self, clock):
        instance = self.metric(clock, status=MetricInstance.Status.DRAFT)
        clock(at(2026, 11, 9))

        instance.collection_grace_days = 15
        instance.save()

        assert instance.status == status_of(instance) == MetricInstance.Status.DRAFT

    def test_a_metric_without_a_frequency_is_never_stale(self, clock):
        instance = recorded(self.metric(clock, None), at(2025, 1, 1), at(2025, 1, 2))
        clock(at(2026, 11, 9))
        assert not instance.is_stale()
