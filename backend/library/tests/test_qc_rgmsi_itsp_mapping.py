"""Québec RGMSI / ITSP.10.033 mapping: every measure is paired with the
ITSP.10.033 item of the same identifier."""

from collections import Counter
from pathlib import Path

import pytest

from core.utils import yaml_safe_load

LIBRARIES = Path(__file__).resolve().parents[1] / "libraries"
QUEBEC = "urn:intuitem:risk:req_node:qc-rgmsi:"
ITSP = "urn:intuitem:risk:req_node:itsp.10.033:"
INVERSE = {"superset": "subset", "subset": "superset"}


def load(name):
    return yaml_safe_load((LIBRARIES / name).read_text())


def assessable_urns(name):
    framework = load(name)["objects"]["frameworks"][0]
    return {n["urn"] for n in framework["requirement_nodes"] if n["assessable"]}


@pytest.fixture(scope="module")
def mapping_sets():
    return load("mapping-qc-rgmsi-and-itsp.10.033.yaml")["objects"][
        "requirement_mapping_sets"
    ]


def test_every_measure_maps_to_the_item_of_the_same_identifier(mapping_sets):
    rows = mapping_sets[0]["requirement_mappings"]
    assert {row["source_requirement_urn"] for row in rows} == assessable_urns(
        "qc-rgmsi.yaml"
    )
    assert len(rows) == 1059
    itsp = assessable_urns("itsp.10.033.yaml")
    for row in rows:
        identifier = row["source_requirement_urn"].removeprefix(QUEBEC)
        assert row["target_requirement_urn"] == ITSP + identifier
        assert row["target_requirement_urn"] in itsp


def test_relationships(mapping_sets):
    rows = {
        row["source_requirement_urn"].removeprefix(QUEBEC): row
        for row in mapping_sets[0]["requirement_mappings"]
    }
    assert Counter(row["relationship"] for row in rows.values()) == {
        "equal": 995,
        "superset": 46,
        "subset": 8,
        "intersect": 10,
    }
    # Same statement, nothing added.
    assert rows["ac-01"]["relationship"] == "equal"
    assert rows["ac-01"]["rationale"] == "syntactic"
    # Québec sets parameters or adds statements.
    assert rows["ac-02"]["relationship"] == "superset"
    assert rows["ac-19"]["relationship"] == "superset"
    # Québec leaves out part of the statement, or names its own legislation.
    assert rows["ps-07"]["relationship"] == "subset"
    assert rows["pt-05"]["relationship"] == "intersect"
    # Québec allows no exception (stricter) and drops an approval (looser).
    assert rows["sc-401"]["relationship"] == "intersect"
    # Québec allows fewer product categories (stricter) and drops approvals.
    assert rows["sa-04(06)"]["relationship"] == "intersect"
    # Québec adds an alternative, not one more obligation.
    assert rows["ac-09(03)"]["relationship"] == "intersect"
    for row in rows.values():
        assert (row["relationship"] == "equal") or row.get("annotation")


def test_reverse_mapping(mapping_sets):
    assert len(mapping_sets) == 2
    forward = {
        (row["source_requirement_urn"], row["target_requirement_urn"]): row
        for row in mapping_sets[0]["requirement_mappings"]
    }
    assert len(forward) == len(mapping_sets[0]["requirement_mappings"])
    reverse = {
        (row["target_requirement_urn"], row["source_requirement_urn"]): row
        for row in mapping_sets[1]["requirement_mappings"]
    }
    # Each pair once, and the same pairs as the forward set.
    assert len(reverse) == len(mapping_sets[1]["requirement_mappings"])
    assert reverse.keys() == forward.keys()
    for pair, row in reverse.items():
        relationship = forward[pair]["relationship"]
        assert row["relationship"] == INVERSE.get(relationship, relationship)
