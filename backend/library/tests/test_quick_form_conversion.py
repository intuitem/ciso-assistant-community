import copy
from pathlib import Path

import pytest
import yaml

from library.builder import BuilderError
from library.quick_form_editor import (
    framework_to_quick_form_object,
    quick_form_to_framework_object,
)

LIBRARIES = Path(__file__).resolve().parent.parent / "libraries"
FRAMEWORK_URN = "urn:acme:risk:framework:conv"
QUICK_FORM_URN = "urn:acme:risk:quick_form:conv"


def _shipped(name, kind):
    return yaml.safe_load((LIBRARIES / f"{name}.yaml").read_text())["objects"][kind][0]


def _questions(items):
    return {u: q for item in items for u, q in (item.get("questions") or {}).items()}


def test_scale_questions_keep_their_levels_as_choices():
    framework, _ = quick_form_to_framework_object(
        _shipped("quick-form-dpia", "quick_forms"), framework_urn=FRAMEWORK_URN
    )
    severity = _questions(framework["requirement_nodes"])[
        "urn:acme:risk:req_node:conv:illegitimate_access:question:severity"
    ]
    assert len(severity["choices"]) == 4


def test_named_choices_and_form_settings():
    source = _shipped("quick-form-vendor-review-request", "quick_forms")
    framework, _ = quick_form_to_framework_object(source, framework_urn=FRAMEWORK_URN)
    assert "scores_definition" not in framework
    tiering, _ = quick_form_to_framework_object(
        _shipped("quick-form-solution-tiering", "quick_forms"),
        framework_urn=FRAMEWORK_URN,
    )
    regulated = _questions(tiering["requirement_nodes"])[
        "urn:acme:risk:req_node:conv:context:question:regulated"
    ]
    assert [c["urn"].rsplit(":", 1)[1] for c in regulated["choices"]] == [
        "yes",
        "no",
        "unsure",
    ]


def test_conditions_that_do_not_fit_are_dropped_and_reported():
    framework, dropped = quick_form_to_framework_object(
        _shipped("quick-form-pre-dpia-screening", "quick_forms"),
        framework_urn=FRAMEWORK_URN,
    )
    assert dropped
    assert not any(
        n.get("visibility_expression") for n in framework["requirement_nodes"]
    )


def _framework(nodes):
    return {
        "urn": "urn:acme:risk:framework:src",
        "ref_id": "src",
        "name": "Src",
        "requirement_nodes": nodes,
    }


def test_sections_flatten_into_pages_under_their_conditions():
    base = "urn:acme:risk:req_node:src"
    question = {
        "type": "unique_choice",
        "text": "Cloud?",
        "choices": [{"urn": f"{base}:a:question:1:choice:yes", "value": "Yes"}],
    }
    quick_form, dropped = framework_to_quick_form_object(
        _framework(
            [
                {
                    "urn": f"{base}:a",
                    "ref_id": "a",
                    "assessable": True,
                    "depth": 1,
                    "questions": {f"{base}:a:question:1": question},
                },
                {
                    "urn": f"{base}:s",
                    "ref_id": "s",
                    "assessable": False,
                    "depth": 1,
                    "visibility_expression": 'answers["a:question:1"].answered',
                },
                {
                    "urn": f"{base}:s:b",
                    "ref_id": "b",
                    "parent_urn": f"{base}:s",
                    "assessable": True,
                    "depth": 2,
                    "questions": {
                        f"{base}:s:b:question:1": {"type": "text", "text": "Which?"}
                    },
                },
                {
                    "urn": f"{base}:s:c",
                    "ref_id": "c",
                    "parent_urn": f"{base}:s",
                    "assessable": True,
                    "depth": 2,
                },
                {
                    "ref_id": "d",
                    "assessable": True,
                    "depth": 1,
                    "questions": {
                        f"{base}:d:question:1": {"type": "text", "text": "Who?"}
                    },
                },
            ]
        ),
        quick_form_urn=QUICK_FORM_URN,
    )
    pages = {p["ref_id"]: p for p in quick_form["pages"]}
    assert list(pages) == ["a", "b", "d"]
    assert pages["b"]["visibility_expression"] == 'answers["a:question:1"].answered'
    assert dropped == []
    assert pages["d"]["questions"]
    assert pages["a"]["questions"]["urn:acme:risk:qf_page:conv:a:question:1"][
        "choices"
    ][0]["urn"].endswith(":choice:yes")


def test_framework_without_questions_is_refused():
    with pytest.raises(BuilderError):
        framework_to_quick_form_object(
            _framework(
                [
                    {
                        "urn": "urn:acme:risk:req_node:src:a",
                        "ref_id": "a",
                        "assessable": True,
                    }
                ]
            ),
            quick_form_urn=QUICK_FORM_URN,
        )


def test_source_framework_is_not_modified():
    source = _framework(
        [
            {
                "urn": "urn:legacy:risk:req_node:old:a",
                "ref_id": "b",
                "assessable": True,
                "questions": {
                    "urn:legacy:risk:req_node:old:a:question:1": {
                        "type": "text",
                        "text": "Q?",
                    }
                },
            }
        ]
    )
    source["outcomes_definition"] = [
        {"ref_id": "r", "expression": 'answers["a:question:1"].answered'}
    ]
    before = copy.deepcopy(source)
    framework_to_quick_form_object(source, quick_form_urn=QUICK_FORM_URN)
    assert source == before


def test_parent_cycle_is_refused():
    base = "urn:acme:risk:req_node:src"
    with pytest.raises(BuilderError):
        framework_to_quick_form_object(
            _framework(
                [
                    {
                        "urn": f"{base}:a",
                        "ref_id": "a",
                        "parent_urn": f"{base}:a",
                        "assessable": True,
                        "questions": {
                            f"{base}:a:question:1": {"type": "text", "text": "Q?"}
                        },
                    }
                ]
            ),
            quick_form_urn=QUICK_FORM_URN,
        )


def test_minted_urn_does_not_collide_with_an_existing_one():
    base = "urn:acme:risk:req_node:src"
    quick_form, _ = framework_to_quick_form_object(
        _framework(
            [
                {"urn": f"{base}:node0", "ref_id": "s", "assessable": False},
                {
                    "ref_id": "c",
                    "parent_urn": f"{base}:node0",
                    "assessable": True,
                    "questions": {
                        f"{base}:c:question:1": {"type": "text", "text": "Q?"}
                    },
                },
            ]
        ),
        quick_form_urn=QUICK_FORM_URN,
    )
    assert [p["ref_id"] for p in quick_form["pages"]] == ["c"]


def test_only_the_invalid_condition_is_dropped_among_repeated_ref_ids():
    base = "urn:acme:risk:req_node:src"
    nodes = [
        {
            "urn": f"{base}:{leaf}",
            "ref_id": "same",
            "assessable": True,
            "visibility_expression": expression,
            "questions": {f"{base}:{leaf}:question:1": {"type": "text", "text": "Q?"}},
        }
        for leaf, expression in (("x", "assessment.foo > 1"), ("y", "false"))
    ]
    quick_form, dropped = framework_to_quick_form_object(
        _framework(nodes), quick_form_urn=QUICK_FORM_URN
    )
    assert dropped == ["same"]
    assert [p.get("visibility_expression") for p in quick_form["pages"]] == [
        None,
        "false",
    ]


def test_quick_form_with_invalid_scales_is_refused():
    source = _shipped("quick-form-dpia", "quick_forms")
    source["scales_definition"] = "not a list"
    with pytest.raises(BuilderError):
        quick_form_to_framework_object(source, framework_urn=FRAMEWORK_URN)
