"""A definition's collection: who recorded what, period by period.

Read only. The definition's instances, one row each, with the domains under
the definition that have none; the periods of one frequency as columns; and
in each cell the value recorded, whether it came in time, and whether it
falls outside the metric's usual range.

Late says a period's value was not recorded in time: it is read from the
samples, the frequency and the grace, a value being due a number of days
after its period ends, and becomes the collection occurrence's once a metric
owns its task, with the same dates. Stale is another thing, said of the
metric: the value it shows is from an earlier period than the last one due
(MetricInstance.is_stale). A gap left behind stays late without making the
metric stale.

In time is judged by when the value was first entered (created_at), never by
its timestamp: a value recorded for a past period is dated inside it. A
correction replaces the value and keeps the day it was first entered.
"""

import datetime
from collections import Counter

from django.db.models import Case, Count, DateTimeField, DurationField, Exists
from django.db.models import ExpressionWrapper, F, IntegerField, OuterRef, Q
from django.db.models import Subquery, Value, When
from django.db.models.functions import Coalesce, Trunc
from django.utils import timezone

from iam.models import Folder, RoleAssignment
from metrology.models import CustomMetricSample, MetricDefinition, MetricInstance
from metrology.series import (
    DEFAULT_GRACE_DAYS,
    SUB_DAILY,
    due_date,
    last_due_period,
    period_start,
    shift_period,
)
from metrology.usual import HISTORY, jump, newest_per_period, unit_name, usual_range

PERIODS = 6
MAX_PERIODS = 24
FALLBACK_FREQUENCY = "monthly"

TRACKED_STATUSES = (MetricInstance.Status.ACTIVE, MetricInstance.Status.STALE)

# Cell states.
RECORDED = "recorded"
RECORDED_LATE = "recorded_late"
LATE = "late"
DUE = "due"
OPEN = "open"
NONE = "none"


def _last_day(due):
    return (due - datetime.timedelta(days=1)).date().isoformat()


def collected(frequency):
    """Whether values at ``frequency`` are typed by someone: sub-daily ones
    are automated collection and are never due."""
    return bool(frequency) and frequency not in SUB_DAILY


def tracked(instance, frequency):
    """Whether ``instance`` owes a value each period of ``frequency``."""
    return (
        instance.status in TRACKED_STATUSES
        and not instance.is_derived
        and instance.collection_frequency == frequency
    )


def owed_state(sample, start, current, due, now):
    """What an owed period looks like: its value in time or not, or nothing
    yet and whether that is already late."""
    if sample is not None:
        late = (
            sample.source != CustomMetricSample.Source.DERIVED
            and sample.created_at >= due
        )
        return RECORDED_LATE if late else RECORDED
    if start == current:
        return OPEN
    return LATE if now >= due else DUE


def _recency(sample):
    """What the samples of one period are compared by, the newest being the
    one shown: the model's own ordering, whatever order they came in."""
    return (
        sample.period_start or sample.timestamp,
        sample.timestamp,
        sample.created_at,
    )


def _newest_in(samples, start, end):
    """The value shown for the period from ``start`` to ``end``, or None."""
    return max(
        (s for s in samples if start <= (s.period_start or s.timestamp) < end),
        key=_recency,
        default=None,
    )


def _due_before(frequency, grace, now):
    """The last period due, for a grace that covers the whole period being
    collected: the value of that one is never late while it is collected (a
    daily metric with a day of grace), so a miss only shows on an earlier
    one. None for a shorter grace."""
    current = period_start(now, frequency)
    collecting = shift_period(current, frequency, -1)
    if due_date(collecting, frequency, grace) < shift_period(current, frequency):
        return None
    return last_due_period(now, frequency, grace)


def collecting_now(instance, samples, now=None):
    """Where ``instance`` stands for the period being collected, the last
    one that ended: recorded, recorded late, due or late. When its grace is
    too long for that value to be late yet, it is late if the last period
    due has none, and that is the period named. None for a metric nobody
    types (computed, inactive, sub-daily or without a frequency) and for one
    created after that period. ``samples`` are the instance's own, in any
    order: a prefetched list costs nothing."""
    frequency = instance.collection_frequency
    if not collected(frequency) or not tracked(instance, frequency):
        return None
    now = now or timezone.now()
    current = period_start(now, frequency)
    start = shift_period(current, frequency, -1)
    if current <= instance.created_at:
        return None
    grace = instance.grace_days()
    due = due_date(start, frequency, grace)
    state = owed_state(_newest_in(samples, start, current), start, current, due, now)
    earlier = _due_before(frequency, grace, now) if state == DUE else None
    if earlier is not None:
        end = shift_period(earlier, frequency)
        if end > instance.created_at and _newest_in(samples, earlier, end) is None:
            state, start, due = LATE, earlier, due_date(earlier, frequency, grace)
    return {
        "state": state,
        "period": start.isoformat(),
        "frequency": frequency,
        "due": _last_day(due),
    }


def summaries(definitions, user, now=None):
    """Per definition, where its metrics stand for the period being
    collected, each at its own frequency: how many owe a value, and how many
    of those are in time, recorded late, late or still due. Two queries for
    any number of definitions; only metrics the user can read count."""
    now = now or timezone.now()
    ids = [definition.id for definition in definitions]
    instances = list(
        MetricInstance.objects.filter(
            metric_definition__in=ids,
            id__in=RoleAssignment.get_viewable_object_ids(user, MetricInstance),
        ).select_related("metric_definition")
    )
    # Each metric's own periods only: beside a yearly metric, a daily one is
    # not read for a year, and an automated one is not read at all.
    read = set()
    for instance in instances:
        frequency = instance.collection_frequency
        if collected(frequency):
            current = period_start(now, frequency)
            read.add((frequency, shift_period(current, frequency, -1)))
            earlier = _due_before(frequency, instance.grace_days(), now)
            if earlier is not None:
                read.add((frequency, earlier))
    owed = Q()
    for frequency, start in read:
        owed |= Q(
            metric_instance__collection_frequency=frequency,
            moment__gte=start,
            moment__lt=shift_period(start, frequency),
        )
    held = {}
    if owed:
        samples = (
            CustomMetricSample.objects.filter(metric_instance__in=instances)
            .annotate(moment=Coalesce("period_start", "timestamp"))
            .filter(owed)
        )
        for sample in samples:
            held.setdefault(sample.metric_instance_id, []).append(sample)
    result = {
        definition_id: {
            "metrics": 0,
            "owed": 0,
            RECORDED: 0,
            RECORDED_LATE: 0,
            LATE: 0,
            DUE: 0,
        }
        for definition_id in ids
    }
    for instance in instances:
        summary = result[instance.metric_definition_id]
        summary["metrics"] += 1
        standing = collecting_now(instance, held.get(instance.id, ()), now)
        if standing is not None:
            summary["owed"] += 1
            summary[standing["state"]] += 1
    return result


# ---------- ordering ----------

# How the lists sort by standing: what needs attention first.
RANKS = {LATE: 0, DUE: 1, RECORDED_LATE: 2, RECORDED: 3}
NOT_OWED = 4


# What the lists filter on, in the order they sort.
STANDINGS = [
    (LATE, "Late"),
    (DUE, "Due"),
    (RECORDED_LATE, "Recorded late"),
    (RECORDED, "Recorded"),
]


def with_standing(queryset, standings, now=None):
    """The metric instances of ``queryset`` whose standing for the period
    being collected is one of ``standings``."""
    ranks = [RANKS[standing] for standing in standings if standing in RANKS]
    return queryset.annotate(collection_standing=standing_rank(now)).filter(
        collection_standing__in=ranks
    )


def measured_with_standing(queryset, standings, user, now=None):
    """The metric definitions of ``queryset`` with at least one metric the
    user can read in one of ``standings``."""
    readable = MetricInstance.objects.filter(
        metric_definition=OuterRef("pk"),
        id__in=RoleAssignment.get_viewable_object_ids(user, MetricInstance),
    )
    return queryset.filter(Exists(with_standing(readable, standings, now)))


def ordered_by(request, field="collection"):
    """Whether the request sorts by ``field``: the annotations below are
    left out of every other query."""
    ordering = request.query_params.get("ordering", "") if request else ""
    return field in {term.strip().lstrip("-") for term in ordering.split(",")}


# What cuts time at the start of each frequency's periods, in the database.
_TRUNCATIONS = {
    "daily": "day",
    "weekly": "week",
    "monthly": "month",
    "quarterly": "quarter",
    "yearly": "year",
}


def _shifted(moment, sign, days):
    """``moment`` moved by ``days``, an expression or a number of them."""
    days = ExpressionWrapper(
        days * Value(datetime.timedelta(days=1), output_field=DurationField()),
        output_field=DurationField(),
    )
    return ExpressionWrapper(
        moment + days if sign > 0 else moment - days, output_field=DateTimeField()
    )


def _last_due_bounds(now, frequency, default, ref):
    """last_due_period() and its end as database expressions, from each
    metric's own grace, read through ``ref`` (F, or OuterRef in a subquery)."""
    truncation = _TRUNCATIONS[frequency]
    grace = Coalesce(
        ref("collection_grace_days"), Value(default), output_field=IntegerField()
    )

    def starting(moment):
        return Trunc(
            moment,
            truncation,
            output_field=DateTimeField(),
            tzinfo=datetime.timezone.utc,
        )

    end = starting(_shifted(Value(now, output_field=DateTimeField()), -1, grace))
    # Any moment of the period before: its last day is.
    return starting(_shifted(end, -1, Value(1, output_field=IntegerField()))), end


def standing_rank(now=None):
    """collecting_now() as a database expression over metric instances: the
    rank of a metric's standing for the period being collected, late first
    and metrics that owe nothing last. One branch per frequency, with the
    period's bounds worked out here and the due date from the metric's own
    grace: its size does not depend on what other domains configure."""
    now = now or timezone.now()
    owed = Q(status__in=TRACKED_STATUSES) & Q(
        # No formula, a blank one being none as is_derived reads it.
        Exists(
            MetricDefinition.objects.filter(
                pk=OuterRef("metric_definition_id")
            ).exclude(expression__regex=r"\S")
        )
    )
    branches = []
    for frequency, default in DEFAULT_GRACE_DAYS.items():
        current = period_start(now, frequency)
        start = shift_period(current, frequency, -1)
        due = _shifted(
            Value(current, output_field=DateTimeField()),
            1,
            Coalesce(
                OuterRef("collection_grace_days"),
                Value(default),
                output_field=IntegerField(),
            ),
        )
        entered_late = Q(created_at__gte=due) & ~Q(
            source=CustomMetricSample.Source.DERIVED
        )
        # Judged on the value shown, the newest, not on any it replaced.
        shown = (
            CustomMetricSample.objects.filter(metric_instance=OuterRef("pk"))
            .annotate(moment=Coalesce("period_start", "timestamp"))
            .filter(moment__gte=start, moment__lt=current)
            .annotate(
                rank=Case(
                    When(entered_late, then=Value(RANKS[RECORDED_LATE])),
                    default=Value(RANKS[RECORDED]),
                    output_field=IntegerField(),
                )
            )
            .order_by("-moment", "-timestamp", "-created_at")
        )
        # Past due once as many whole days have gone by as the grace gives.
        elapsed = (now - current).days
        past_due = Q(collection_grace_days__lte=elapsed)
        if default <= elapsed:
            past_due |= Q(collection_grace_days__isnull=True)
        # A grace that covers the whole period: is the last one due empty?
        length = (shift_period(current, frequency) - current).days
        covered = Q(collection_grace_days__gte=length)
        if default >= length:
            covered |= Q(collection_grace_days__isnull=True)
        due_start, due_end = _last_due_bounds(now, frequency, default, OuterRef)
        came = Exists(
            CustomMetricSample.objects.filter(metric_instance=OuterRef("pk"))
            .annotate(moment=Coalesce("period_start", "timestamp"))
            .filter(moment__gte=due_start, moment__lt=due_end)
        )
        owed_then = Q(created_at__lt=_last_due_bounds(now, frequency, default, F)[1])
        missing = Case(
            When(past_due, then=Value(RANKS[LATE])),
            When(covered & owed_then & ~came, then=Value(RANKS[LATE])),
            default=Value(RANKS[DUE]),
            output_field=IntegerField(),
        )
        branches.append(
            When(
                owed & Q(collection_frequency=frequency, created_at__lt=current),
                then=Coalesce(Subquery(shown.values("rank")[:1]), missing),
            )
        )
    return Case(*branches, default=Value(NOT_OWED), output_field=IntegerField())


def late_first(user, now=None):
    """Over metric definitions: minus the number of the user's readable
    metrics that are late, so ascending puts the most late first."""
    late = (
        MetricInstance.objects.filter(
            metric_definition=OuterRef("pk"),
            id__in=RoleAssignment.get_viewable_object_ids(user, MetricInstance),
        )
        .annotate(standing=standing_rank(now))
        .filter(standing=RANKS[LATE])
        .order_by()
        .values("metric_definition")
        .annotate(late=Count("pk"))
        .values("late")
    )
    return Coalesce(Subquery(late, output_field=IntegerField()), Value(0)) * Value(-1)


def _frequency(definition, instances, asked):
    in_use = Counter(
        i.collection_frequency for i in instances if collected(i.collection_frequency)
    )
    if asked in DEFAULT_GRACE_DAYS:
        return asked, in_use
    default = definition.default_collection_frequency
    if collected(default) and (default in in_use or not in_use):
        return default, in_use
    # At a frequency none of its metrics has, nothing would look owed.
    if in_use:
        return in_use.most_common(1)[0][0], in_use
    return FALLBACK_FREQUENCY, in_use


def _columns(frequency, count, now):
    """``count`` closed periods and the one in progress, oldest first, led
    by those that only tell what is usual for the first column."""
    current = period_start(now, frequency)
    return [
        shift_period(current, frequency, -back)
        for back in range(count + HISTORY, -1, -1)
    ]


def collection(definition, user, *, frequency=None, periods=PERIODS, now=None):
    now = now or timezone.now()
    periods = max(1, min(int(periods or PERIODS), MAX_PERIODS))

    readable = RoleAssignment.get_viewable_object_ids(user, MetricInstance)
    instances = list(
        MetricInstance.objects.filter(metric_definition=definition, id__in=readable)
        .select_related("folder", "metric_definition__unit")
        .prefetch_related("owner__user", "owner__team", "owner__entity")
        .order_by("folder__name", "name")
    )
    frequency, in_use = _frequency(definition, instances, frequency)
    starts = _columns(frequency, periods, now)
    shown = starts[HISTORY:]
    current = shown[-1]
    collecting = shown[-2]

    # The newest sample of each period of these instances, placed by the
    # moment it answers for, in one query. The leading periods are read only
    # for the metrics whose values are compared: those at this frequency.
    by_instance = {i.id: i for i in instances}
    placed = {}
    samples = (
        CustomMetricSample.objects.filter(metric_instance__in=by_instance)
        .annotate(moment=Coalesce("period_start", "timestamp"))
        .filter(moment__gte=starts[0], moment__lt=shift_period(current, frequency))
        .filter(
            Q(moment__gte=shown[0]) | Q(metric_instance__collection_frequency=frequency)
        )
    )
    for sample in newest_per_period(samples, starts):
        # display_value() walks to the definition: hand it the loaded one.
        sample.metric_instance = by_instance[sample.metric_instance_id]
        placed[(sample.metric_instance_id, period_start(sample.moment, frequency))] = (
            sample
        )

    unit, decimals = unit_name(definition), definition.display_decimals()
    quantitative = definition.category == MetricDefinition.Category.QUANTITATIVE
    # Reading a metric does not give its domain's name away.
    readable_folders = set(RoleAssignment.get_viewable_object_ids(user, Folder))
    # Nor does it give the values recorded for it, each read by its own
    # domain's rule: without it, a cell only says whether one came.
    readable_values = set(
        RoleAssignment.get_allowed_folder_ids(user, ("view", CustomMetricSample))
    )
    readable_actors = set(
        RoleAssignment.get_viewable_object_ids(user, instances[0].owner.model)
        if instances
        else ()
    )

    totals = {start: Counter() for start in shown}
    rows = []
    for instance in instances:
        owes = tracked(instance, frequency)
        grace = instance.grace_days()
        # What is usual is said of a metric at its own frequency, as when a
        # value is typed (usual_range_at).
        compared = quantitative and instance.collection_frequency == frequency
        cells = []
        values = [
            held.raw_value()
            if held is not None and held.folder_id in readable_values
            else None
            for held in (placed.get((instance.id, start)) for start in starts)
        ]
        for position, start in enumerate(shown):
            end = shift_period(start, frequency)
            due = due_date(start, frequency, grace)
            sample = placed.get((instance.id, start))
            # The first period owed is the one in progress at creation.
            expected = owes and end > instance.created_at
            # The last day the value is in time; late from the day after.
            cell = {"state": NONE, "due": _last_day(due) if expected else None}
            if sample is not None:
                cell["state"] = (
                    owed_state(sample, start, current, due, now)
                    if expected
                    else RECORDED
                )
            if sample is not None and sample.folder_id not in readable_values:
                cell["hidden"] = True
            elif sample is not None:
                raw = values[HISTORY + position]
                cell.update(
                    sample=str(sample.id),
                    value=sample.display_value(),
                    raw=raw,
                    recorded_at=sample.created_at.isoformat(),
                    observation=sample.observation or "",
                    source=sample.source,
                    jump=(
                        jump(
                            raw,
                            usual_range(
                                values[position : HISTORY + position], unit, decimals
                            ),
                        )
                        if compared
                        else None
                    ),
                )
            elif expected:
                cell["state"] = owed_state(None, start, current, due, now)
            # A value nobody owed is shown, and says nothing about who was
            # in time.
            if expected:
                totals[start][cell["state"]] += 1
                totals[start]["expected"] += 1
            if cell.get("jump") is not None:
                totals[start]["jumps"] += 1
            cells.append(cell)
        rows.append(
            {
                "folder": (
                    {"id": str(instance.folder_id), "name": instance.folder.name}
                    if instance.folder_id in readable_folders
                    else {}
                ),
                "instance": {
                    "id": str(instance.id),
                    "name": instance.name,
                    "status": instance.status,
                    "frequency": instance.collection_frequency,
                    "tracked": owes,
                    "is_derived": instance.is_derived,
                    "grace_days": grace,
                    "target": instance.target_value,
                    "owners": [
                        str(actor)
                        for actor in instance.owner.all()
                        if actor.id in readable_actors
                    ],
                    # Someone may own it whom the reader cannot see.
                    "unassigned": not instance.owner.all(),
                },
                "cells": cells,
            }
        )

    # Domains under the definition that measure nothing of it yet, said only
    # where the reader would see a metric: elsewhere there may be one.
    deployed = {i.folder_id for i in instances}
    missing = (
        definition.folder.get_sub_folders()
        .filter(
            content_type=Folder.ContentType.DOMAIN,
            id__in=readable_folders,
        )
        .filter(
            id__in=RoleAssignment.get_allowed_folder_ids(user, ("view", MetricInstance))
        )
        .exclude(id__in=deployed)
        .order_by("name")
    )
    for folder in missing:
        rows.append(
            {
                "folder": {"id": str(folder.id), "name": folder.name},
                "instance": None,
                "cells": [],
            }
        )

    columns = []
    decided = Counter()
    for start in shown:
        count = totals[start]
        if start != current:
            decided["on_time"] += count[RECORDED]
            decided["expected"] += count[RECORDED] + count[RECORDED_LATE] + count[LATE]
        columns.append(
            {
                "start": start.isoformat(),
                "end": shift_period(start, frequency).isoformat(),
                "phase": (
                    "open"
                    if start == current
                    else "collecting"
                    if start == collecting
                    else "closed"
                ),
                "expected": count["expected"],
                "recorded": count[RECORDED] + count[RECORDED_LATE],
                "recorded_late": count[RECORDED_LATE],
                "late": count[LATE],
                "due": count[DUE],
                "jumps": count["jumps"],
            }
        )

    return {
        "frequency": frequency,
        "frequencies": sorted(in_use, key=list(DEFAULT_GRACE_DAYS).index),
        "now": now.isoformat(),
        "periods": columns,
        "rows": rows,
        "summary": {
            "tracked": sum(
                1 for row in rows if row["instance"] and row["instance"]["tracked"]
            ),
            # Domains, counted here: a reader may see metrics in one whose
            # identity they are not given.
            "deployed": len(deployed),
            "not_deployed": sum(1 for row in rows if row["instance"] is None),
            "on_time": decided["on_time"],
            "decided": decided["expected"],
            "on_time_rate": (
                round(decided["on_time"] / decided["expected"], 4)
                if decided["expected"]
                else None
            ),
        },
    }
