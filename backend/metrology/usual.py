"""What a metric's next value usually looks like, from its own history.

A flat percentage flags what is ordinary for a small count and lets through
what is not for a high percentage. Here a value is compared with how much
the metric itself moves from one period to the next: outside its usual range
it is worth a second look, a typo or a real event. Never an error.
"""

import math
import statistics

from django.db.models import Case, F, IntegerField, Value, When, Window
from django.db.models.functions import Coalesce, RowNumber

from metrology.models import CustomMetricSample, MetricDefinition
from metrology.series import SUB_DAILY, period_start, shift_period

# How far back the usual move is read: the periods before the value's own.
HISTORY = 13
# Fewer values than this say nothing about what is usual.
MIN_VALUES = 5
# A value is compared with the last one and with the middle one of the last
# few. The last alone would make an ordinary value look odd after an odd one;
# the middle one alone lags behind a metric that keeps rising or falling, and
# flags a lasting change again at the next period.
RECENT = 3
# How many usual moves away from both a value is still ordinary.
TOLERANCE = 4


def _smallest_move(unit, level):
    """The least a usual move is taken to be, so a metric that hardly moves
    is not flagged for a trifle: a point of percentage, the scatter counts
    have by nature, a few percent of anything else."""
    if unit == "percentage":
        return 1.0
    if unit == "count":
        return max(1.0, 0.67 * math.sqrt(abs(level)))
    return 0.03 * abs(level)


def _is_number(value):
    if not isinstance(value, (int, float)) or isinstance(value, bool):
        return False
    try:
        return math.isfinite(value)
    except OverflowError:
        # An integer no float can hold.
        return False


def _outward(low, high, move, decimals):
    """The bounds as they are shown, widened to the last digit shown: a value
    equal to a bound the person reads is within it."""
    if decimals is None:
        # Shown as entered: three digits of the move itself are plenty.
        decimals = max(0, 2 - math.floor(math.log10(move))) if move else 0
    scale = 10**decimals
    # The inner rounding drops what binary floats add: 95.2 * 10 is not 952.
    return (
        math.floor(round(low * scale, 6)) / scale,
        math.ceil(round(high * scale, 6)) / scale,
    )


def usual_range(values, unit, decimals=None):
    """The range the next value usually falls in, from the ``values`` before
    it, oldest first; None when there are too few to tell. ``decimals`` are
    the ones the metric is shown with."""
    values = [value for value in values if _is_number(value)]
    if len(values) < MIN_VALUES:
        return None
    try:
        return _range(values, unit, decimals)
    except OverflowError, ValueError:
        # Too large to compare: no range, rather than no page.
        return None


def _range(values, unit, decimals):
    moves = [abs(after - before) for before, after in zip(values, values[1:])]
    move = max(
        statistics.median(moves), _smallest_move(unit, statistics.median(values))
    )
    recent = (statistics.median(values[-RECENT:]), values[-1])
    low, high = _outward(
        min(recent) - TOLERANCE * move,
        max(recent) + TOLERANCE * move,
        move,
        decimals,
    )
    # Never announced beyond what the metric can be.
    if min(values) >= 0:
        low = max(low, 0)
    if unit == "percentage" and max(values) <= 100:
        high = min(high, 100)
    return {"low": low, "high": high}


def jump(value, usual):
    """``usual`` with the side ``value`` falls out of it, or None within it."""
    if usual is None or not _is_number(value):
        return None
    if value > usual["high"]:
        return {**usual, "direction": "up"}
    if value < usual["low"]:
        return {**usual, "direction": "down"}
    return None


def unit_name(definition):
    return definition.unit.name if definition.unit else None


def newest_per_period(samples, starts):
    """The newest of ``samples`` (annotated with ``moment``) for each metric
    and each period of ``starts``, consecutive and in order. Picked by the
    database: a metric written every few minutes holds thousands a period."""
    return samples.annotate(
        newest=Window(
            RowNumber(),
            partition_by=[
                F("metric_instance_id"),
                Case(
                    *(
                        When(moment__gte=start, then=Value(position))
                        for position, start in reversed(list(enumerate(starts)))
                    ),
                    default=Value(-1),
                    output_field=IntegerField(),
                ),
            ],
            order_by=[
                F("moment").desc(),
                F("timestamp").desc(),
                F("created_at").desc(),
                F("id").desc(),
            ],
        )
    ).filter(newest=1)


def usual_range_at(instance, moment, folders):
    """The usual range of ``instance``'s value for the period holding
    ``moment``, read from the periods before it whose value is in one of
    ``folders``, those the reader may see values of. None for a level, and for a
    metric whose values answer for no period."""
    definition = instance.metric_definition
    frequency = instance.collection_frequency
    if (
        definition.category != MetricDefinition.Category.QUANTITATIVE
        or not frequency
        or frequency in SUB_DAILY
    ):
        return None
    start = period_start(moment, frequency)
    try:
        since = shift_period(start, frequency, -HISTORY)
    except ValueError, OverflowError:
        # The calendar has no periods before it: nothing to compare with.
        return None
    held = {}
    samples = (
        CustomMetricSample.objects.filter(metric_instance=instance)
        .annotate(moment=Coalesce("period_start", "timestamp"))
        .filter(moment__gte=since, moment__lt=start)
    )
    before = [shift_period(start, frequency, -n) for n in range(HISTORY, 0, -1)]
    for sample in newest_per_period(samples, before):
        if sample.folder_id not in folders:
            continue
        sample.metric_instance = instance
        held[period_start(sample.moment, frequency)] = sample.raw_value()
    return usual_range(
        [held[key] for key in sorted(held)],
        unit_name(definition),
        definition.display_decimals(),
    )
