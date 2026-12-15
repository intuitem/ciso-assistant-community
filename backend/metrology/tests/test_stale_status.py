"""Recording a value settles the stale status at once, not at the next
periodic check."""

import datetime

import pytest
from django.utils import timezone

from metrology.models import CustomMetricSample, MetricInstance
from metrology.tasks import _update_stale_status
from metrology.tests.test_entered_samples import make_domain, make_instance


def monthly(status):
    instance = make_instance(make_domain())
    instance.collection_frequency = MetricInstance.Frequency.MONTHLY
    instance.status = status
    instance.save()
    return instance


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
        old = timezone.now() - datetime.timedelta(days=60)
        CustomMetricSample.record(instance, old, value={"result": 1})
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
        sample.timestamp = timezone.now() - datetime.timedelta(days=60)
        sample.save()
        assert status_of(instance) == MetricInstance.Status.STALE

    def test_deleting_the_only_value_makes_it_stale(self):
        instance = monthly(MetricInstance.Status.STALE)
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
    instance = monthly(MetricInstance.Status.ACTIVE)
    for _ in range(2):
        _update_stale_status([MetricInstance.Frequency.MONTHLY])
        assert status_of(instance) == MetricInstance.Status.STALE
