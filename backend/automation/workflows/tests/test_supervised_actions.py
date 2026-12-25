from types import SimpleNamespace

import pytest
from iam.models import Folder

from automation.workflows.graph import save_graph
from automation.workflows.models import Workflow, WorkflowVersion
from automation.workflows.supervised import has_suggested_actions
from automation.workflows.tests.helpers import publisher_user
from automation.workflows.tests.test_unreachable_tool import edge, make_domain, node


def published_workflow(folder, name, outcome=None, publish=True):
    workflow = Workflow.objects.create(name=name, folder=folder)
    version = WorkflowVersion.objects.create(workflow=workflow, run_as=publisher_user())
    applies_to = {"model": "quick_form_response"}
    if outcome:
        applies_to["outcome"] = outcome
    start = node(
        "trigger",
        "start",
        trigger_config={"type": "manual", "applies_to": applies_to},
    )
    act = node("action", "act", label="Act", action_config={"type": "log", "message": "x"})
    end = node("end", "end")
    save_graph(
        version,
        {"nodes": [start, act, end], "edges": [edge(start, act), edge(act, end)]},
    )
    if publish:
        version.status = WorkflowVersion.Status.PUBLISHED
        version.save(update_fields=["status"])
    return workflow


def response(folder, outcomes=""):
    return SimpleNamespace(
        folder=folder,
        folder_id=folder.id,
        outcome_refs=outcomes,
    )


@pytest.mark.django_db
def test_offer_matches_outcome_and_folder():
    domain = make_domain("Queue domain")
    published_workflow(domain, "Close it", outcome="approved")
    obj = response(domain, "approved")

    assert has_suggested_actions(obj, "quick_form_response") is True
    assert has_suggested_actions(response(domain, "rejected"), "quick_form_response") is False


@pytest.mark.django_db
def test_an_offer_outside_the_folder_chain_is_ignored():
    domain = make_domain("Queue domain")
    foreign = make_domain("Foreign domain")
    published_workflow(foreign, "Foreign action")

    assert has_suggested_actions(response(domain), "quick_form_response") is False


@pytest.mark.django_db
def test_existing_serializer_field_uses_the_helper():
    from core.serializers import QuickFormResponseReadSerializer

    assert "has_suggested_actions" in QuickFormResponseReadSerializer().fields

@pytest.mark.django_db
def test_a_workflow_without_outcome_matches_any_response():
    domain = make_domain("Queue domain")
    published_workflow(domain, "Any outcome")
    assert has_suggested_actions(response(domain, "rejected"), "quick_form_response") is True


@pytest.mark.django_db
def test_inactive_or_unpublished_workflows_are_ignored():
    domain = make_domain("Queue domain")
    inactive = published_workflow(domain, "Inactive")
    inactive.is_active = False
    inactive.save(update_fields=["is_active"])
    published_workflow(domain, "Draft", publish=False)

    assert has_suggested_actions(response(domain), "quick_form_response") is False


@pytest.mark.django_db
def test_a_workflow_in_a_parent_folder_applies_to_a_child_response():
    parent = make_domain("Group")
    child = Folder.objects.create(
        name="Child",
        parent_folder=parent,
        content_type=Folder.ContentType.DOMAIN,
    )
    published_workflow(parent, "Parent action")
    assert has_suggested_actions(response(child), "quick_form_response") is True


@pytest.mark.django_db
def test_a_shared_cache_does_not_mix_two_responses():
    domain = make_domain("Queue domain")
    published_workflow(domain, "Close it", outcome="approved")
    cache = {}
    assert has_suggested_actions(
        response(domain, "approved"), "quick_form_response", cache
    ) is True
    assert has_suggested_actions(
        response(domain, "rejected"), "quick_form_response", cache
    ) is False
