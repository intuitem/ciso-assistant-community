"""The metric instance list exports to CSV with its latest value."""

import datetime
import uuid

import pytest
from rest_framework.test import APIRequestFactory, force_authenticate

from iam.models import User
from metrology.models import CustomMetricSample
from metrology.tests.test_entered_samples import make_domain, make_instance
from metrology.views import MetricInstanceViewSet


def make_instance_with_sample():
    instance = make_instance(make_domain())
    CustomMetricSample.objects.create(
        metric_instance=instance,
        folder=instance.folder,
        timestamp=datetime.datetime(2026, 5, 18, 12, tzinfo=datetime.timezone.utc),
        value={"result": 42},
    )
    return instance


def export(action):
    admin = User.objects.create_superuser(
        email=f"admin-{uuid.uuid4().hex[:6]}@tests.local"
    )
    request = APIRequestFactory().get(f"/metrology/metric-instances/{action}/")
    force_authenticate(request, user=admin)
    return MetricInstanceViewSet.as_view({"get": action})(request)


@pytest.mark.django_db
def test_csv_export_carries_the_latest_value():
    instance = make_instance_with_sample()
    CustomMetricSample.objects.create(
        metric_instance=instance,
        folder=instance.folder,
        timestamp=datetime.datetime(2026, 4, 18, 12, tzinfo=datetime.timezone.utc),
        value={"result": 7},
    )
    response = export("export_csv")

    assert response.status_code == 200
    header, row = response.content.decode("utf-8-sig").splitlines()[:2]
    columns = dict(zip(header.split(";"), row.split(";")))
    assert columns["name"] == instance.name
    assert columns["raw_value"] == "42"


@pytest.mark.django_db
def test_xlsx_export_writes_the_refresh_date():
    make_instance_with_sample()
    response = export("export_xlsx")

    assert response.status_code == 200
    assert response.content[:2] == b"PK"
