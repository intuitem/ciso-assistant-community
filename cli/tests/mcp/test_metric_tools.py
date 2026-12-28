"""Unit tests for record_metric_value; network calls and resolvers are mocked at
their import sites."""

import sys
from pathlib import Path
from unittest.mock import patch

import pytest

sys.path.insert(0, str(Path(__file__).parents[2]))

from pydantic import TypeAdapter  # noqa: E402

from ca_mcp import resolvers, server  # noqa: E402
from ca_mcp.tools import write_tools  # noqa: E402
from tests.mcp.helpers import UUID_A, UUID_B, _response, _router, run  # noqa: E402

QUANTITATIVE = {"category": "quantitative", "choices_definition": None}
QUALITATIVE = {
    "category": "qualitative",
    "choices_definition": [
        {"ref_id": "L", "name": "Low"},
        {"ref_id": "H", "name": "High"},
    ],
}


def instance(definition, **extra):
    return {
        "id": UUID_A,
        "name": "Patch coverage",
        "metric_definition": definition,
        **extra,
    }


class TestRecordMetricValue:
    @pytest.fixture
    def get(self):
        with patch.object(
            write_tools,
            "make_get_request",
            return_value=_response(200, instance(QUANTITATIVE)),
        ) as get:
            yield get

    @pytest.fixture
    def post(self):
        with patch.object(
            write_tools,
            "make_post_request",
            return_value=_response(
                201,
                {"id": UUID_B, "display_value": "93", "timestamp": "2026-12-01"},
            ),
        ) as post:
            yield post

    def test_quantitative_by_name(self, get, post):
        fake = _router(
            {"/metrology/metric-instances/": [{"id": UUID_A, "name": "Patch coverage"}]}
        )
        with patch.object(resolvers, "fetch_all_results", side_effect=fake):
            result = run(
                write_tools.record_metric_value(
                    "Patch coverage", "93", timestamp="2026-12-01T00:00:00Z"
                )
            )
        assert "Recorded 93 for Patch coverage" in result
        get.assert_called_once_with(f"/metrology/metric-instances/{UUID_A}/")
        assert post.call_args.args == (
            "/metrology/custom-metric-samples/",
            {
                "metric_instance": UUID_A,
                "value": {"result": 93},
                "timestamp": "2026-12-01T00:00:00Z",
            },
        )

    def test_decimal_and_period(self, get, post):
        run(write_tools.record_metric_value(UUID_A, "92.5", period="2026-11-15"))
        payload = post.call_args.args[1]
        assert payload["value"] == {"result": 92.5}
        assert payload["period_start"] == "2026-11-15"
        assert payload["timestamp"]  # defaults to now

    @pytest.mark.parametrize("value,index", [("high", 2), ("L", 1), ("2", 2)])
    def test_qualitative_by_name_ref_or_position(self, get, post, value, index):
        get.return_value = _response(200, instance(QUALITATIVE))
        run(write_tools.record_metric_value(UUID_A, value))
        assert post.call_args.args[1]["value"] == {"choice_index": index}

    def test_unknown_choice_lists_the_choices(self, get, post):
        get.return_value = _response(200, instance(QUALITATIVE))
        result = run(write_tools.record_metric_value(UUID_A, "Medium"))
        assert "Low, High" in result
        post.assert_not_called()

    def test_not_a_number(self, get, post):
        result = run(write_tools.record_metric_value(UUID_A, "lots"))
        assert "'lots' is not a number" in result
        post.assert_not_called()

    def test_computed_metric_is_refused(self, get, post):
        get.return_value = _response(200, instance(QUANTITATIVE, is_derived=True))
        result = run(write_tools.record_metric_value(UUID_A, "1"))
        assert "computed from its formula" in result
        post.assert_not_called()

    def test_backend_refusal_is_reported(self, get, post):
        post.return_value = _response(400, text='{"timestamp": ["future"]}')
        result = run(write_tools.record_metric_value(UUID_A, "1"))
        assert "400" in result


NUMERIC = [
    ("9007199254740993", 9007199254740993),
    ("92.5", 92.5),
    ("1e3", 1000),
    ("-4", -4),
]


@pytest.mark.parametrize("text,result", NUMERIC)
def test_numbers_are_kept_exact(text, result):
    value = write_tools._sample_value(QUANTITATIVE, text)
    assert value == {"result": result}
    assert type(value["result"]) is type(result)


@pytest.mark.parametrize("text", ["nan", "inf", "-Infinity", "", "lots"])
def test_non_finite_or_non_numbers_are_refused(text):
    with pytest.raises(ValueError, match="is not a number"):
        write_tools._sample_value(QUANTITATIVE, text)


@pytest.mark.parametrize("sent,received", [(92.5, "92.5"), (7, "7"), ("3", "3")])
def test_json_numbers_reach_the_tool_as_text(sent, received):
    assert TypeAdapter(write_tools.MetricValue).validate_python(sent) == received


def test_a_boolean_is_not_a_number():
    with pytest.raises(Exception):
        TypeAdapter(write_tools.MetricValue).validate_python(True)


@pytest.mark.parametrize("text", ["", "   "])
def test_a_blank_choice_is_refused_even_with_nameless_choices(text):
    nameless = {"category": "qualitative", "choices_definition": [{"ref_id": "L"}]}
    with pytest.raises(ValueError):
        write_tools._sample_value(nameless, text)


def test_a_name_wins_over_a_position():
    numbered = {
        "category": "qualitative",
        "choices_definition": [{"name": "2"}, {"name": "1"}],
    }
    assert write_tools._sample_value(numbered, "1") == {"choice_index": 2}


def test_a_position_out_of_range_is_refused():
    with pytest.raises(ValueError, match="Low, High"):
        write_tools._sample_value(QUALITATIVE, "3")


def test_recording_is_flagged_as_overwriting():
    hints = server._annotations(write_tools.record_metric_value, is_read=False)
    assert (hints.destructive_hint, hints.idempotent_hint) == (True, False)
