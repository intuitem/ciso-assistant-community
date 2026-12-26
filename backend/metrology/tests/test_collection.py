"""A definition's collection: who recorded what, period by period; what is
in time, late or not expected; jumps; and what a reader may see of it."""

import pytest
from django.core.cache import cache
from django.db import connection
from django.db.models.functions import Coalesce
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from core.models import Actor, Team
from metrology.collection import (
    NOT_OWED,
    RANKS,
    collecting_now,
    collection,
    standing_rank,
    summaries,
)
from metrology.models import CustomMetricSample, MetricInstance
from metrology.series import (
    DEFAULT_GRACE_DAYS,
    due_date,
    last_due_period,
    period_start,
    shift_period,
)
from metrology.usual import newest_per_period
from metrology.views import MetricDefinitionViewSet, MetricInstanceViewSet

from .test_compose import admin, member
from .test_metric_formulas import at, make_definition, make_domain, make_instance
from .test_one_step_creation import call, unit

pytestmark = pytest.mark.django_db

NOW = at(2026, 11, 12, 14)


@pytest.fixture
def frozen_now(monkeypatch):
    """The lists read the clock themselves."""
    monkeypatch.setattr(timezone, "now", lambda: NOW)
    cache.clear()
    return NOW


# The baseline reader's: metrics, not the values recorded for them.
VIEW_METRICS = ["view_metricinstance", "view_metricdefinition", "view_folder"]
VIEW = [*VIEW_METRICS, "view_custommetricsample"]


def group():
    """A group, and a definition in it, as a deployment leaves them."""
    parent = make_domain("Group")
    definition = make_definition("Coverage")
    definition.folder = parent
    definition.save()
    return parent, definition


def deployed(parent, definition, name, since=at(2026, 4, 8), **extra):
    instance = make_instance(make_domain(name, parent), definition, **extra)
    MetricInstance.objects.filter(pk=instance.pk).update(created_at=since)
    instance.refresh_from_db()
    return instance


def typed(instance, month, value, when, **fields):
    """A value entered at ``when``."""
    sample = CustomMetricSample.record(
        instance,
        when,
        value={"result": value},
        period_start=at(2026, month, 1),
        **fields,
    )[0]
    CustomMetricSample.objects.filter(pk=sample.pk).update(created_at=when)
    return sample


def entered(instance, dated, when, **fields):
    """A value without a period, dated ``dated`` and entered at ``when``."""
    sample = CustomMetricSample.record(instance, dated, value={"result": 1}, **fields)[
        0
    ]
    CustomMetricSample.objects.filter(pk=sample.pk).update(created_at=when)
    return sample


def row_of(result, instance):
    return next(
        row
        for row in result["rows"]
        if row["instance"] and row["instance"]["id"] == str(instance.id)
    )


def states(result, instance):
    return [cell["state"] for cell in row_of(result, instance)["cells"]]


class TestCollectionMatrix:
    def test_in_time_late_and_missing_for_the_period_being_collected(self):
        parent, definition = group()
        on_time = deployed(parent, definition, "Spain")
        after_due = deployed(parent, definition, "France")
        nothing = deployed(parent, definition, "Germany")
        empty = make_domain("Italy", parent)
        typed(on_time, 10, 89, at(2026, 11, 3))
        typed(after_due, 10, 82, at(2026, 11, 9))

        result = collection(definition, admin(), now=NOW)

        assert result["frequency"] == "monthly"
        assert [p["phase"] for p in result["periods"]][-2:] == ["collecting", "open"]
        assert states(result, on_time)[-2:] == ["recorded", "open"]
        assert states(result, after_due)[-2] == "recorded_late"
        assert states(result, nothing)[-2] == "late"
        october = result["periods"][-2]
        assert (october["expected"], october["recorded"], october["late"]) == (3, 2, 1)
        assert october["recorded_late"] == 1
        assert row_of(result, nothing)["cells"][-2]["due"] == "2026-11-05"
        not_deployed = [r for r in result["rows"] if r["instance"] is None]
        assert [r["folder"]["id"] for r in not_deployed] == [str(empty.id)]

    def test_a_value_is_in_time_through_the_last_day_of_grace(self):
        parent, definition = group()
        last_day = deployed(parent, definition, "Spain")
        day_after = deployed(parent, definition, "France")
        typed(last_day, 10, 1, at(2026, 11, 5, 23, 59))
        typed(day_after, 10, 1, at(2026, 11, 6, 0, 0))

        result = collection(definition, admin(), now=NOW)

        assert states(result, last_day)[-2] == "recorded"
        assert states(result, day_after)[-2] == "recorded_late"

    def test_in_time_is_when_it_was_entered_not_the_day_it_is_dated(self, monkeypatch):
        parent, definition = group()
        dated_back = deployed(parent, definition, "Spain")
        corrected = deployed(parent, definition, "France")

        def entered(instance, when, value, dated):
            monkeypatch.setattr(timezone, "now", lambda: when)
            CustomMetricSample.record(
                instance,
                dated,
                value={"result": value},
                period_start=at(2026, 10, 1),
            )

        # The record strip dates a past period's value inside that period.
        entered(dated_back, at(2026, 11, 9), 88, at(2026, 10, 1, 12))
        entered(corrected, at(2026, 11, 3), 80, at(2026, 10, 1, 12))
        entered(corrected, at(2026, 11, 9), 82, at(2026, 10, 1, 12))

        result = collection(definition, admin(), now=NOW)

        assert states(result, dated_back)[-2] == "recorded_late"
        cell = row_of(result, corrected)["cells"][-2]
        assert (cell["state"], cell["raw"]) == ("recorded", 82)
        assert cell["recorded_at"].startswith("2026-11-03")
        ranked = MetricInstance.objects.annotate(rank=standing_rank(NOW))
        assert ranked.get(pk=dated_back.pk).rank == RANKS["recorded_late"]
        assert ranked.get(pk=corrected.pk).rank == RANKS["recorded"]

    def test_within_the_grace_a_missing_value_is_due_not_late(self):
        parent, definition = group()
        default = deployed(parent, definition, "Spain")
        strict = deployed(parent, definition, "France", collection_grace_days=1)

        result = collection(definition, admin(), now=at(2026, 11, 3, 9))

        assert states(result, default)[-2] == "due"
        assert states(result, strict)[-2] == "late"

    def test_nothing_is_owed_before_the_metric_existed(self):
        parent, definition = group()
        recent = deployed(parent, definition, "Spain", since=at(2026, 9, 15))

        result = collection(definition, admin(), now=NOW)

        # May to August: not expected. September, in progress at creation, is.
        assert states(result, recent) == [
            "none",
            "none",
            "none",
            "none",
            "late",
            "late",
            "open",
        ]
        assert result["periods"][0]["expected"] == 0

    def test_a_draft_metric_owes_nothing_and_keeps_its_values(self):
        parent, definition = group()
        draft = deployed(
            parent, definition, "Spain", status=MetricInstance.Status.DRAFT
        )
        typed(draft, 10, 5, at(2026, 11, 20))

        result = collection(definition, admin(), now=NOW)

        assert row_of(result, draft)["instance"]["tracked"] is False
        assert states(result, draft)[-2] == "recorded"
        assert result["periods"][-2]["expected"] == 0

    def test_values_nobody_owed_are_not_counted_as_on_time(self):
        parent, definition = group()
        late = deployed(parent, definition, "Spain")
        draft = deployed(
            parent, definition, "France", status=MetricInstance.Status.DRAFT
        )
        quarterly = deployed(parent, definition, "Italy", frequency="quarterly")
        new = deployed(parent, definition, "Nordics", since=at(2026, 11, 9))
        for instance in (draft, quarterly, new):
            typed(instance, 10, 5, at(2026, 11, 2))

        result = collection(definition, admin(), periods=1, now=NOW)

        assert states(result, late)[0] == "late"
        for instance in (draft, quarterly, new):
            assert states(result, instance)[0] == "recorded"
        october = result["periods"][0]
        assert (october["expected"], october["recorded"], october["late"]) == (1, 0, 1)
        assert result["summary"]["on_time_rate"] == 0

    def test_a_value_outside_the_metric_s_usual_range_is_a_jump(self):
        parent, definition = group()
        definition.unit = unit("percentage")
        definition.save()
        steady = deployed(parent, definition, "Spain")
        moved = deployed(parent, definition, "France")
        for instance, october in ((steady, 92), (moved, 58)):
            for month, value in zip(range(4, 10), (90, 91, 90, 92, 91, 91)):
                typed(instance, month, value, at(2026, month + 1, 2))
            typed(instance, 10, october, at(2026, 11, 2))

        result = collection(definition, admin(), now=NOW)

        assert row_of(result, steady)["cells"][-2]["jump"] is None
        # It moves by a point: four of them either side of 91.
        assert row_of(result, moved)["cells"][-2]["jump"] == {
            "low": 87,
            "high": 95,
            "direction": "down",
        }
        assert result["periods"][-2]["jumps"] == 1

    def test_the_first_columns_know_the_periods_before_them(self):
        parent, definition = group()
        moved = deployed(parent, definition, "Spain")
        for month, value in zip(range(4, 10), (90, 91, 90, 92, 91, 91)):
            typed(moved, month, value, at(2026, month + 1, 2))
        typed(moved, 10, 20, at(2026, 11, 2))

        result = collection(definition, admin(), periods=1, now=NOW)

        assert row_of(result, moved)["cells"][0]["jump"]["direction"] == "down"

    def test_an_automated_metric_is_read_for_the_columns_only(self):
        parent, definition = group()
        hourly = deployed(parent, definition, "Spain", frequency="hourly")
        for month, value in zip(range(4, 10), (90, 91, 90, 92, 91, 91)):
            CustomMetricSample.record(
                hourly, at(2026, month, 20), value={"result": value}
            )
        CustomMetricSample.record(hourly, at(2026, 10, 20), value={"result": 5})

        result = collection(definition, admin(), periods=1, now=NOW)

        cell = row_of(result, hourly)["cells"][0]
        assert (cell["raw"], cell["jump"]) == (5, None)

    def test_a_legacy_value_is_read_by_the_period_its_timestamp_falls_in(
        self, monkeypatch
    ):
        parent, definition = group()
        legacy = deployed(parent, definition, "Spain")
        monkeypatch.setattr(timezone, "now", lambda: at(2026, 10, 20))
        CustomMetricSample.record(legacy, at(2026, 10, 20), value={"result": 7})

        result = collection(definition, admin(), now=NOW)

        assert states(result, legacy)[-2] == "recorded"

    def test_a_reader_sees_only_the_domains_they_can_read(self):
        parent, definition = group()
        mine = deployed(parent, definition, "Spain")
        deployed(parent, definition, "France")
        make_domain("Italy", parent)
        reader = member(mine.folder, VIEW)

        result = collection(definition, reader, now=NOW)

        assert [row["folder"]["id"] for row in result["rows"]] == [str(mine.folder_id)]

    def test_a_domain_the_reader_cannot_see_is_not_named(self):
        parent, definition = group()
        instance = deployed(parent, definition, "Spain")
        reader = member(parent, ["view_metricinstance", "view_metricdefinition"])

        result = collection(definition, reader, now=NOW)

        assert row_of(result, instance)["folder"] == {}
        assert row_of(result, instance)["instance"]["name"] == instance.name
        named = collection(definition, member(parent, VIEW), now=NOW)
        assert row_of(named, instance)["folder"]["name"] == instance.folder.name

    def test_metrics_sharing_a_domain_the_reader_cannot_see_count_as_one(self):
        parent, definition = group()
        first = deployed(parent, definition, "Spain")
        make_instance(first.folder, definition, name="Second")
        reader = member(first.folder, VIEW_METRICS[:2])

        result = collection(definition, reader, now=NOW)

        assert [row["folder"] for row in result["rows"]] == [{}, {}]
        assert result["summary"]["deployed"] == 1
        assert result["summary"]["not_deployed"] == 0

    def test_the_database_picks_the_newest_value_of_each_period(self):
        parent, definition = group()
        instances = [deployed(parent, definition, name) for name in ("A", "B")]
        for instance in instances:
            for day in range(1, 29):
                entered(instance, at(2026, 9, day), at(2026, 9, day))
                entered(instance, at(2026, 10, day), at(2026, 10, day))
        samples = CustomMetricSample.objects.annotate(
            moment=Coalesce("period_start", "timestamp")
        )

        kept = newest_per_period(samples, [at(2026, 9, 1), at(2026, 10, 1)])

        assert sorted((s.metric_instance_id, s.moment) for s in kept) == sorted(
            (instance.id, at(2026, month, 28))
            for instance in instances
            for month in (9, 10)
        )

    def test_a_value_kept_in_another_domain_is_read_by_that_domains_rule(self):
        parent, definition = group()
        instance = deployed(parent, definition, "Spain")
        for month, value in zip(range(4, 10), (90, 91, 90, 92, 91, 91)):
            typed(instance, month, value, at(2026, month + 1, 2))
        elsewhere = make_domain("France", parent)
        CustomMetricSample.objects.filter(
            metric_instance=instance, period_start__lt=at(2026, 9, 1)
        ).update(folder=elsewhere)
        typed(instance, 10, 10, at(2026, 11, 2))

        result = collection(definition, member(instance.folder, VIEW), now=NOW)

        cells = row_of(result, instance)["cells"]
        assert [cell.get("hidden", False) for cell in cells[:-1]] == [
            True,
            True,
            True,
            True,
            False,
            False,
        ]
        assert [cell.get("raw") for cell in cells[4:6]] == [91, 10]
        # Nor is it told through what is usual.
        assert cells[5]["jump"] is None
        full = collection(definition, member(parent, VIEW), now=NOW)
        assert row_of(full, instance)["cells"][5]["jump"] is not None

    def test_a_value_of_the_next_period_does_not_take_the_place_of_this_one(self):
        parent, definition = group()
        instance = deployed(parent, definition, "Spain")
        typed(instance, 11, 80, at(2026, 11, 5))
        # Recorded by someone else while the table is being read.
        typed(instance, 12, 10, at(2026, 12, 1))

        result = collection(definition, admin(), now=NOW)

        assert row_of(result, instance)["cells"][-1]["raw"] == 80

    @pytest.mark.parametrize("frequency", ["weekly", "hourly", None])
    def test_a_jump_is_told_only_at_the_metrics_own_frequency(self, frequency):
        parent, definition = group()
        instance = deployed(parent, definition, "Spain")
        for month, value in zip(range(4, 11), (90, 91, 90, 92, 91, 91, 10)):
            typed(instance, month, value, at(2026, month + 1, 2))
        own = collection(definition, admin(), frequency="monthly", now=NOW)
        assert row_of(own, instance)["cells"][-2]["jump"] is not None

        MetricInstance.objects.filter(pk=instance.pk).update(
            collection_frequency=frequency
        )
        other = collection(definition, admin(), frequency="monthly", now=NOW)

        assert row_of(other, instance)["cells"][-2]["raw"] == 10
        assert row_of(other, instance)["cells"][-2]["jump"] is None
        assert other["periods"][-2]["jumps"] == 0

    def test_an_owner_the_reader_cannot_see_is_not_no_owner(self):
        parent, definition = group()
        owned = deployed(parent, definition, "Spain")
        owned.owner.add(admin().actor)
        nobody = deployed(parent, definition, "France")

        result = collection(definition, member(parent, VIEW), now=NOW)

        assert row_of(result, owned)["instance"]["owners"] == []
        assert row_of(result, owned)["instance"]["unassigned"] is False
        assert row_of(result, nobody)["instance"]["unassigned"] is True

    def test_a_reader_without_the_values_sees_only_whether_they_came(self):
        parent, definition = group()
        instance = deployed(parent, definition, "Spain")
        for month, value in zip(range(4, 10), (90, 91, 90, 92, 91, 91)):
            typed(instance, month, value, at(2026, month + 1, 2))
        typed(instance, 10, 10, at(2026, 11, 9), observation="Lost a site")

        result = collection(definition, member(parent, VIEW_METRICS), now=NOW)

        cell = row_of(result, instance)["cells"][-2]
        assert cell == {"state": "recorded_late", "due": "2026-11-05", "hidden": True}
        assert result["periods"][-2]["jumps"] == 0
        assert result["periods"][-2]["recorded_late"] == 1

        full = collection(definition, member(parent, VIEW), now=NOW)
        cell = row_of(full, instance)["cells"][-2]
        assert (cell["raw"], cell["observation"]) == (10, "Lost a site")
        assert full["periods"][-2]["jumps"] == 1

    def test_not_deployed_is_said_only_where_metrics_can_be_read(self):
        parent, definition = group()
        mine = deployed(parent, definition, "Spain")
        hidden = deployed(parent, definition, "France")
        empty = make_domain("Italy", parent)
        reader = member(mine.folder, VIEW)
        # Sees every domain, and metrics in Spain only.
        member(parent, ["view_folder"]).user_groups.first().user_set.add(reader)

        result = collection(definition, reader, now=NOW)

        assert [row["folder"].get("id") for row in result["rows"]] == [
            str(mine.folder_id)
        ]
        everything = collection(definition, member(parent, VIEW), now=NOW)
        assert {
            row["folder"]["id"]: row["instance"] is not None
            for row in everything["rows"]
        } == {
            str(mine.folder_id): True,
            str(hidden.folder_id): True,
            str(empty.id): False,
        }

    def test_a_default_frequency_nobody_uses_gives_way_to_one_in_use(self):
        parent, definition = group()
        definition.default_collection_frequency = "monthly"
        definition.save()
        quarterly = deployed(
            parent, definition, "Spain", frequency="quarterly", since=at(2025, 3, 1)
        )

        result = collection(definition, admin(), now=NOW)
        assert result["frequency"] == "quarterly"
        assert states(result, quarterly)[-2] == "late"

        # The default leads again as soon as one metric uses it, and when
        # nothing is collected yet.
        deployed(parent, definition, "France", frequency="quarterly")
        deployed(parent, definition, "Italy")
        assert collection(definition, admin(), now=NOW)["frequency"] == "monthly"
        MetricInstance.objects.filter(metric_definition=definition).delete()
        assert collection(definition, admin(), now=NOW)["frequency"] == "monthly"

    def test_the_frequency_asked_for_picks_the_periods(self):
        parent, definition = group()
        quarterly = deployed(
            parent, definition, "Spain", frequency="quarterly", since=at(2025, 3, 1)
        )

        result = collection(definition, admin(), frequency="quarterly", now=NOW)

        assert result["periods"][-2]["start"].startswith("2026-07-01")
        # Q3 ended on 30 September: due through 15 October.
        assert row_of(result, quarterly)["cells"][-2]["due"] == "2026-10-15"
        assert states(result, quarterly)[-2] == "late"


class TestQueries:
    def test_owners_are_not_read_one_by_one(self):
        parent, definition = group()
        user = admin()

        def deploy(name):
            instance = deployed(parent, definition, name)
            owner = member(instance.folder, VIEW)
            team = Team.objects.create(name=name, folder=instance.folder, leader=owner)
            instance.owner.set(
                [
                    Actor.objects.get_or_create(user=owner)[0],
                    Actor.objects.get_or_create(team=team)[0],
                ]
            )

        def count():
            with CaptureQueriesContext(connection) as queries:
                result = collection(definition, user, now=NOW)
            assert all(len(r["instance"]["owners"]) == 2 for r in result["rows"])
            return len(queries)

        deploy("Spain")
        count()
        before = count()
        for name in ("France", "Germany", "Italy"):
            deploy(name)

        assert count() == before


class TestStanding:
    def test_a_metric_s_standing_for_the_period_being_collected(self):
        parent, definition = group()
        late = deployed(parent, definition, "Spain")
        done = deployed(parent, definition, "France")
        typed(done, 10, 3, at(2026, 11, 2))

        assert collecting_now(late, late.samples.all(), NOW)["state"] == "late"
        standing = collecting_now(done, done.samples.all(), NOW)
        assert standing == {
            "state": "recorded",
            "period": "2026-10-01T00:00:00+00:00",
            "frequency": "monthly",
            "due": "2026-11-05",
        }

    def test_a_daily_metric_never_filled_in_is_late_with_the_default_grace(
        self, frozen_now
    ):
        """Yesterday's value is not late before tomorrow: what is late is the
        day before."""
        parent, definition = group()
        daily = deployed(parent, definition, "Spain", frequency="daily")

        standing = collecting_now(daily, [], NOW)

        assert (standing["state"], standing["period"], standing["due"]) == (
            "late",
            "2026-11-10T00:00:00+00:00",
            "2026-11-11",
        )
        assert summaries([definition], admin(), NOW)[definition.id]["late"] == 1
        for viewset, row in (
            (MetricInstanceViewSet, daily),
            (MetricDefinitionViewSet, definition),
        ):
            response = call(viewset, "get", "list", {"collection": "late"}, admin())
            assert str(row.id) in {r["id"] for r in response.data["results"]}

    @pytest.mark.parametrize(
        "since,days,expected",
        [
            # The last day due came, yesterday's may still come.
            (at(2026, 4, 8), [10], "due"),
            # Yesterday's came: a gap before it is behind the metric.
            (at(2026, 4, 8), [11], "recorded"),
            (at(2026, 4, 8), [9], "late"),
            # Created yesterday, it owed nothing the day before.
            (at(2026, 11, 11, 8), [], "due"),
            (at(2026, 11, 10, 8), [], "late"),
        ],
    )
    def test_a_daily_metric_s_standing_with_the_default_grace(
        self, since, days, expected
    ):
        parent, definition = group()
        daily = deployed(parent, definition, "Spain", since=since, frequency="daily")
        for day in days:
            entered(daily, at(2026, 11, day), at(2026, 11, day))

        ranked = MetricInstance.objects.annotate(rank=standing_rank(NOW))

        assert collecting_now(daily, daily.samples.all(), NOW)["state"] == expected
        assert ranked.get(pk=daily.pk).rank == RANKS[expected]
        assert summaries([definition], admin(), NOW)[definition.id][expected] == 1

    @pytest.mark.parametrize("frequency", DEFAULT_GRACE_DAYS)
    @pytest.mark.parametrize(
        "now",
        [
            NOW,
            at(2026, 1, 1),
            at(2026, 3, 1, 9),
            at(2026, 3, 31, 23, 59),
            at(2028, 2, 29, 12),
        ],
    )
    def test_a_grace_longer_than_the_period_reads_the_same_everywhere(
        self, frequency, now
    ):
        """Each metric has a value for every period but the one being
        collected and the last one due, or for all but the former."""
        parent, definition = group()
        current = period_start(now, frequency)
        collecting = shift_period(current, frequency, -1)
        expected = {}
        for grace in (None, 0, 1, 6, 7, 8, 28, 29, 30, 31, 32, 90, 92, 365, 366, 400):
            for missed in (False, True):
                metric = deployed(
                    parent,
                    definition,
                    f"D{grace}{missed}",
                    since=at(2015, 1, 1),
                    frequency=frequency,
                    collection_grace_days=grace,
                )
                last_due = last_due_period(now, frequency, metric.grace_days())
                for start in {
                    last_due,
                    shift_period(last_due, frequency, -1),
                    shift_period(last_due, frequency),
                } - {collecting, current, last_due if missed else None}:
                    entered(metric, start, start)
                due = due_date(collecting, frequency, metric.grace_days())
                covered = due >= shift_period(current, frequency)
                expected[metric.pk] = (
                    "late" if now >= due or (covered and missed) else "due"
                )

        ranks = dict(
            MetricInstance.objects.annotate(rank=standing_rank(now)).values_list(
                "pk", "rank"
            )
        )
        for metric in MetricInstance.objects.filter(pk__in=expected):
            standing = collecting_now(metric, metric.samples.all(), now)
            assert standing["state"] == expected[metric.pk], metric.grace_days()
            assert ranks[metric.pk] == RANKS[expected[metric.pk]], metric.grace_days()
        counted = summaries([definition], admin(), now)[definition.id]
        for state in ("late", "due"):
            assert counted[state] == list(expected.values()).count(state)

    def test_no_standing_for_a_metric_nobody_types(self):
        parent, definition = group()
        hourly = deployed(parent, definition, "Spain", frequency="hourly")
        new = deployed(parent, definition, "France", since=at(2026, 11, 10))

        assert collecting_now(hourly, [], NOW) is None
        assert collecting_now(new, [], NOW) is None

    @pytest.mark.parametrize("frequency", DEFAULT_GRACE_DAYS)
    def test_the_list_its_order_and_the_tab_read_the_same_value(self, frequency):
        """Several values can fall in one period: a period's own, and plain
        ones dated inside it. All three judge the one that is shown."""
        parent, definition = group()
        start = shift_period(period_start(NOW, frequency), frequency, -1)
        due = due_date(start, frequency, 0)
        inside = [start + (due - start) * part for part in (0.25, 0.5)]
        early, after = due - (due - start) / 10, due + (due - start) / 100

        def metric(name):
            return deployed(
                parent,
                definition,
                name,
                since=at(2020, 1, 1),
                frequency=frequency,
                collection_grace_days=0,
            )

        # An older value entered late, behind a newer one entered in time.
        superseded = metric("Spain")
        entered(superseded, inside[0], after)
        entered(superseded, inside[1], early)
        # The other way round.
        corrected = metric("France")
        entered(corrected, inside[0], early)
        entered(corrected, inside[1], after)
        # The period's own value typed after it ended, and a plain one in it.
        mixed = metric("Italy")
        own = CustomMetricSample.record(
            mixed, after, value={"result": 2}, period_start=start
        )[0]
        CustomMetricSample.objects.filter(pk=own.pk).update(created_at=after)
        entered(mixed, inside[1], early)
        # A formula's value is never late, one typed over it can be.
        computed = metric("Nordics")
        entered(computed, inside[1], after, source=CustomMetricSample.Source.DERIVED)
        empty = metric("Germany")

        tab = collection(definition, admin(), frequency=frequency, now=NOW)
        ranks = dict(
            MetricInstance.objects.annotate(rank=standing_rank(NOW)).values_list(
                "pk", "rank"
            )
        )
        for instance, expected in (
            (superseded, "recorded"),
            (corrected, "recorded_late"),
            (mixed, "recorded"),
            (computed, "recorded"),
            (empty, "late"),
        ):
            newest_last = instance.samples.order_by("timestamp")
            for samples in (instance.samples.all(), newest_last):
                assert collecting_now(instance, samples, NOW)["state"] == expected
            assert states(tab, instance)[-2] == expected
            assert ranks[instance.pk] == RANKS[expected]

    @pytest.mark.parametrize("expression", ["", "  ", "\t\n"])
    def test_a_blank_formula_is_none_for_the_order_too(self, expression):
        parent, definition = group()
        definition.expression = expression
        definition.save()
        late = deployed(parent, definition, "Spain")

        ranked = MetricInstance.objects.annotate(rank=standing_rank(NOW))

        assert collecting_now(late, [], NOW)["state"] == "late"
        assert ranked.get(pk=late.pk).rank == RANKS["late"]

    def test_the_order_does_not_grow_with_the_graces_in_use(self):
        parent, definition = group()

        def size():
            ranked = MetricInstance.objects.annotate(rank=standing_rank(NOW))
            return len(str(ranked.filter(rank=RANKS["late"]).query))

        deployed(parent, definition, "Spain")
        before = size()
        for grace in range(1, 20):
            deployed(parent, definition, f"D{grace}", collection_grace_days=grace)

        assert size() == before

    @pytest.mark.parametrize("grace", [None, 0, 1, 8, 9, 10, 40])
    @pytest.mark.parametrize("entered_on", [None, 1, 2, 9, 10])
    def test_the_order_follows_each_metrics_own_grace(self, grace, entered_on):
        parent, definition = group()
        metric = deployed(parent, definition, "Spain", collection_grace_days=grace)
        if entered_on:
            typed(metric, 10, 80, at(2026, 11, entered_on))

        rank = (
            MetricInstance.objects.annotate(rank=standing_rank(NOW))
            .get(pk=metric.pk)
            .rank
        )

        standing = collecting_now(metric, metric.samples.all(), NOW)
        assert rank == RANKS[standing["state"]]

    def test_a_metric_that_owes_nothing_ranks_last(self):
        parent, definition = group()
        new = deployed(parent, definition, "Spain", since=at(2026, 11, 10))

        ranked = MetricInstance.objects.annotate(rank=standing_rank(NOW))

        assert ranked.get(pk=new.pk).rank == NOT_OWED

    def test_summaries_load_only_the_periods_each_metric_owes(self, monkeypatch):
        parent, definition = group()
        read = {}

        def spy(instance, samples, now=None):
            read[instance.pk] = len(samples)
            return collecting_now(instance, samples, now)

        monkeypatch.setattr("metrology.collection.collecting_now", spy)
        # A yearly metric reaches back to January 2025.
        deployed(parent, definition, "Spain", frequency="yearly")
        daily = deployed(parent, definition, "France", frequency="daily")
        hourly = deployed(parent, definition, "Italy", frequency="hourly")
        for instance in (daily, hourly):
            for day in range(1, 12):
                entered(instance, at(2026, 11, day), at(2026, 11, day))

        result = summaries([definition], admin(), NOW)

        assert result[definition.id]["metrics"] == 3
        assert result[definition.id]["recorded"] == 1
        # Yesterday's, and the day before's, the last one due.
        assert (read[daily.pk], read[hourly.pk]) == (2, 0)

    def test_summaries_count_each_definition_s_metrics(self):
        parent, definition = group()
        other = make_definition("Other")
        deployed(parent, definition, "Spain")
        done = deployed(parent, definition, "France")
        typed(done, 10, 3, at(2026, 11, 2))

        result = summaries([definition, other], admin(), NOW)

        assert result[definition.id] == {
            "metrics": 2,
            "owed": 2,
            "recorded": 1,
            "recorded_late": 0,
            "late": 1,
            "due": 0,
        }
        assert result[other.id]["metrics"] == 0


class TestEndpoints:
    def test_the_collection_of_a_definition(self):
        parent, definition = group()
        deployed(parent, definition, "Spain")

        response = call(
            MetricDefinitionViewSet,
            "get",
            "collection",
            {"periods": "12"},
            admin(),
            pk=str(definition.id),
        )

        assert response.status_code == 200, response.data
        assert len(response.data["periods"]) == 13
        assert len(response.data["rows"]) == 1

    def test_lists_carry_the_standing(self):
        parent, definition = group()
        instance = deployed(parent, definition, "Spain")
        user = admin()

        metrics = call(MetricInstanceViewSet, "get", "list", {}, user)
        definitions = call(MetricDefinitionViewSet, "get", "list", {}, user)

        row = next(r for r in metrics.data["results"] if r["id"] == str(instance.id))
        assert row["collection"]["frequency"] == "monthly"
        row = next(
            r for r in definitions.data["results"] if r["id"] == str(definition.id)
        )
        assert row["collection"]["metrics"] == 1


class TestOrdering:
    def test_metrics_sort_by_standing_late_first(self, frozen_now):
        parent, definition = group()
        recorded = deployed(parent, definition, "Spain")
        after_due = deployed(parent, definition, "France")
        late = deployed(parent, definition, "Germany")
        lenient = deployed(parent, definition, "Nordics", collection_grace_days=20)
        draft = deployed(
            parent, definition, "Italy", status=MetricInstance.Status.DRAFT
        )
        typed(recorded, 10, 1, at(2026, 11, 3))
        typed(after_due, 10, 1, at(2026, 11, 9))
        user = admin()

        def order(direction):
            response = call(
                MetricInstanceViewSet,
                "get",
                "list",
                {
                    "ordering": f"{direction}collection",
                    "metric_definition": str(definition.id),
                },
                user,
            )
            assert response.status_code == 200, response.data
            return [row["id"] for row in response.data["results"]]

        expected = [str(i.id) for i in (late, lenient, after_due, recorded, draft)]
        assert order("") == expected
        assert order("-") == expected[::-1]
        # The order is the one the column shows.
        states = [
            (collecting_now(i, i.samples.all(), NOW) or {}).get("state")
            for i in (late, lenient, after_due, recorded, draft)
        ]
        assert states == ["late", "due", "recorded_late", "recorded", None]

    def test_definitions_sort_by_how_many_metrics_are_late(self, frozen_now):
        parent, two_late = group()
        _, one_late = group()
        _, none_late = group()
        deployed(parent, two_late, "Spain")
        deployed(parent, two_late, "France")
        deployed(parent, one_late, "Spain")
        done = deployed(parent, none_late, "Spain")
        typed(done, 10, 1, at(2026, 11, 3))
        ids = [str(d.id) for d in (two_late, one_late, none_late)]

        response = call(
            MetricDefinitionViewSet, "get", "list", {"ordering": "collection"}, admin()
        )

        assert response.status_code == 200, response.data
        listed = [r["id"] for r in response.data["results"] if r["id"] in ids]
        assert listed == ids

    def test_a_reader_s_order_counts_only_what_they_can_read(self, frozen_now):
        parent, mine_late = group()
        _, theirs_late = group()
        mine = deployed(parent, mine_late, "Spain")
        deployed(parent, theirs_late, "France")
        deployed(parent, theirs_late, "Germany")
        reader = member(mine.folder, VIEW)
        for definition in (mine_late, theirs_late):
            definition.folder = mine.folder
            definition.save()

        response = call(
            MetricDefinitionViewSet, "get", "list", {"ordering": "collection"}, reader
        )

        assert response.status_code == 200, response.data
        ids = [str(mine_late.id), str(theirs_late.id)]
        listed = [r["id"] for r in response.data["results"] if r["id"] in ids]
        # Two late metrics the reader cannot see do not outrank their one.
        assert listed == ids


class TestFiltering:
    def listed(self, viewset, params, user, among):
        response = call(viewset, "get", "list", params, user)
        assert response.status_code == 200, response.data
        ids = {str(obj.id) for obj in among}
        return {row["id"] for row in response.data["results"]} & ids

    def test_metrics_filter_by_standing(self, frozen_now):
        parent, definition = group()
        recorded = deployed(parent, definition, "Spain")
        after_due = deployed(parent, definition, "France")
        late = deployed(parent, definition, "Germany")
        draft = deployed(
            parent, definition, "Italy", status=MetricInstance.Status.DRAFT
        )
        typed(recorded, 10, 1, at(2026, 11, 3))
        typed(after_due, 10, 1, at(2026, 11, 9))
        everything = (recorded, after_due, late, draft)
        user = admin()

        def having(*standings):
            return self.listed(
                MetricInstanceViewSet, {"collection": list(standings)}, user, everything
            )

        assert having("late") == {str(late.id)}
        assert having("recorded") == {str(recorded.id)}
        # Several standings are any of them.
        assert having("late", "recorded_late") == {str(late.id), str(after_due.id)}
        assert having() == {str(i.id) for i in everything}

    def test_an_unknown_standing_is_refused(self, frozen_now):
        response = call(
            MetricInstanceViewSet, "get", "list", {"collection": "overdue"}, admin()
        )

        assert response.status_code == 400

    def test_definitions_filter_by_their_metrics_standing(self, frozen_now):
        parent, with_late = group()
        _, all_recorded = group()
        _, unmeasured = group()
        deployed(parent, with_late, "Spain")
        done = deployed(parent, all_recorded, "Spain")
        typed(done, 10, 1, at(2026, 11, 3))
        everything = (with_late, all_recorded, unmeasured)
        user = admin()

        late = self.listed(
            MetricDefinitionViewSet, {"collection": "late"}, user, everything
        )
        recorded = self.listed(
            MetricDefinitionViewSet, {"collection": "recorded"}, user, everything
        )

        assert late == {str(with_late.id)}
        assert recorded == {str(all_recorded.id)}

    def test_a_reader_s_filter_reads_only_their_metrics(self, frozen_now):
        parent, definition = group()
        mine = deployed(parent, definition, "Spain")
        deployed(parent, definition, "France")
        typed(mine, 10, 1, at(2026, 11, 3))
        reader = member(mine.folder, VIEW)
        definition.folder = mine.folder
        definition.save()

        # The late metric is in a domain the reader cannot read.
        late = self.listed(
            MetricDefinitionViewSet, {"collection": "late"}, reader, (definition,)
        )
        recorded = self.listed(
            MetricDefinitionViewSet, {"collection": "recorded"}, reader, (definition,)
        )

        assert late == set()
        assert recorded == {str(definition.id)}

    def test_relation_filters_on_definitions_still_take_several_values(self):
        from metrology.views import MetricDefinitionFilter

        assert (
            type(MetricDefinitionFilter.base_filters["folder"]).__name__
            == "ModelMultipleChoiceFilter"
        )

    def test_the_standing_choices(self):
        response = call(MetricInstanceViewSet, "get", "collection", {}, admin())

        assert list(response.data) == ["late", "due", "recorded_late", "recorded"]
