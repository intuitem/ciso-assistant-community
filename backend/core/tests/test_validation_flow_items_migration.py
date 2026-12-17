"""Every link of the old per-type tables survives the move to generic items, both ways."""

import pytest
from django.db import connection
from django.db.migrations.executor import MigrationExecutor

from core.models import (
    AppliedControl,
    Evidence,
    Policy,
    SecurityException,
    ValidationFlow,
    ValidationFlowItem,
)
from iam.models import Folder

BEFORE = ("core", "0213_terminology_hexcolor_order")


@pytest.fixture
def flow(transactional_db):
    return ValidationFlow.objects.create(folder=Folder.get_root_folder())


def to_latest():
    executor = MigrationExecutor(connection)
    executor.migrate(executor.loader.graph.leaf_nodes())


@pytest.mark.django_db(transaction=True)
def test_links_survive_both_ways(flow):
    root = Folder.get_root_folder()
    linked = {
        "policies": Policy.objects.create(name="Policy", folder=root),
        "evidences": Evidence.objects.create(name="Evidence", folder=root),
        "security_exceptions": SecurityException.objects.create(
            name="Exception", folder=root
        ),
    }
    for name, obj in linked.items():
        flow.set_items(name, [obj])
    before = set(ValidationFlowItem.objects.values_list("content_type", "object_id"))

    executor = MigrationExecutor(connection)
    executor.migrate([BEFORE])
    try:
        old = executor.loader.project_state(BEFORE).apps
        old_flow = old.get_model("core", "ValidationFlow").objects.get(pk=flow.pk)
        for name, obj in linked.items():
            assert [o.pk for o in getattr(old_flow, name).all()] == [obj.pk], name
    finally:
        to_latest()

    after = set(ValidationFlowItem.objects.values_list("content_type", "object_id"))
    assert after == before and len(after) == 3


@pytest.mark.django_db(transaction=True)
def test_rollback_refuses_to_lose_links(flow):
    control = AppliedControl.objects.create(
        name="Control", folder=Folder.get_root_folder()
    )
    flow.set_items("applied_controls", [control])
    with pytest.raises(RuntimeError):
        MigrationExecutor(connection).migrate([BEFORE])
    to_latest()
    assert list(flow.get_items("applied_controls")) == [control]
