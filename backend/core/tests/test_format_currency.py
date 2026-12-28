"""Formatting of currency amounts in reports and analytics.

The abbreviation used to break at the unit boundaries: 999,999 printed as
"1000K", and a negative amount skipped the abbreviation entirely.
"""

import pytest

from core.utils import format_currency


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (0, "0 €"),
        (999, "999 €"),
        (1_000, "1K €"),
        (1_500, "2K €"),
        (999_499, "999K €"),
        (1_000_000, "1.0M €"),
        (1_500_000, "1.5M €"),
        (1_000_000_000, "1.0B €"),
    ],
)
def test_abbreviates_large_amounts(value, expected):
    assert format_currency(value, "€") == expected


@pytest.mark.parametrize("value", [999_500, 999_999])
def test_an_amount_that_rounds_to_a_thousand_kilo_shows_as_millions(value):
    assert format_currency(value, "€") == "1.0M €"


@pytest.mark.parametrize("value", [999_950_000, 999_999_999])
def test_an_amount_that_rounds_to_a_thousand_million_shows_as_billions(value):
    assert format_currency(value, "€") == "1.0B €"


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (-1_500, "-2K €"),
        (-1_500_000, "-1.5M €"),
        (-999_999, "-1.0M €"),
    ],
)
def test_negative_amounts_keep_their_sign_and_are_abbreviated(value, expected):
    assert format_currency(value, "€") == expected


def test_currency_symbol_goes_after_the_amount_for_euro():
    assert format_currency(1_000, "€") == "1K €"


def test_currency_symbol_goes_before_the_amount_for_dollar():
    assert format_currency(1_000, "$") == "$1K"


def test_a_missing_currency_is_marked():
    assert format_currency(1_000, "") == "1000 *"


def test_a_non_numeric_amount_is_left_alone():
    assert format_currency("n/a", "€") == "n/a €"
