"""A processing has at most one main purpose."""

import pytest
from knox.models import AuthToken
from rest_framework.test import APIClient

from core.startup import startup
from data_wizard.views import PurposeRecordConsumer
from iam.models import Folder, User, UserGroup
from privacy.models import Processing, Purpose

PURPOSES_URL = "/api/privacy/purposes/"


@pytest.fixture
def client(db):
    startup(sender=None)
    admin = User.objects.create_superuser("admin@main-purpose-tests.com")
    UserGroup.objects.get(name="BI-UG-ADM").user_set.add(admin)
    client = APIClient()
    client.credentials(
        HTTP_AUTHORIZATION=f"Token {AuthToken.objects.create(user=admin)[1]}"
    )
    return client


@pytest.fixture
def processings(client):
    domain = Folder.objects.create(
        parent_folder=Folder.get_root_folder(), name="Main purpose domain"
    )
    return [
        Processing.objects.create(name=name, folder=domain)
        for name in ("Payroll", "Hiring")
    ]


def _main(processing):
    return list(processing.purposes.filter(is_main=True).values_list("name", flat=True))


def test_marking_a_purpose_unmarks_the_previous_one(client, processings):
    payroll, hiring = processings
    Purpose.objects.create(name="Hire", processing=hiring, is_main=True)

    def create(name, **extra):
        response = client.post(
            PURPOSES_URL,
            {"name": name, "processing": str(payroll.id), **extra},
            format="json",
        )
        assert response.status_code == 201, response.content
        return response.json()["id"]

    first = create("Pay salaries", is_main=True)
    create("Declare taxes")
    assert _main(payroll) == ["Pay salaries"]
    create("Audit", is_main=True)
    assert _main(payroll) == ["Audit"]

    response = client.patch(f"{PURPOSES_URL}{first}/", {"is_main": True}, format="json")
    assert response.status_code == 200, response.content
    assert _main(payroll) == ["Pay salaries"]
    assert _main(hiring) == ["Hire"]


@pytest.mark.parametrize(
    "cell, expected",
    [({}, None), ({"is_main": ""}, None), ({"is_main": "yes"}, True)],
)
def test_import_only_sets_the_flag_when_the_column_says_so(processings, cell, expected):
    consumer = PurposeRecordConsumer.__new__(PurposeRecordConsumer)
    consumer._resolve_processing = lambda record: (processings[0], None)
    record = {"name": "Pay salaries", **cell}
    data, error = consumer.prepare_create(record, None)
    assert error is None
    assert data.get("is_main") is expected
    assert consumer._build_update_data(record, data).get("is_main") is expected
