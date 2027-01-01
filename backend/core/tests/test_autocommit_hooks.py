"""The autocommit_hooks fixture (conftest.py) must run on_commit callbacks as a
real commit would, or the tests relying on it prove nothing."""

import pytest
from django.db import transaction

pytestmark = pytest.mark.usefixtures("autocommit_hooks")


def test_outside_a_block_the_callback_runs_at_once():
    ran = []
    transaction.on_commit(lambda: ran.append("now"))
    assert ran == ["now"]


def test_inside_a_block_it_waits_for_the_outermost_one():
    ran = []
    with transaction.atomic():
        with transaction.atomic():
            transaction.on_commit(lambda: ran.append("committed"))
        assert ran == []
    assert ran == ["committed"]


def test_a_rolled_back_block_drops_its_callbacks():
    ran = []
    with transaction.atomic():
        transaction.on_commit(lambda: ran.append("outer"))
        with pytest.raises(RuntimeError), transaction.atomic():
            transaction.on_commit(lambda: ran.append("inner"))
            raise RuntimeError("roll back")
    assert ran == ["outer"]

    with pytest.raises(RuntimeError), transaction.atomic():
        transaction.on_commit(lambda: ran.append("rolled back"))
        raise RuntimeError("roll back")
    assert ran == ["outer"]
