"""The personal-data endpoint can be filtered by several processings at once,
so a dependent picker (e.g. the data-breach form) can narrow personal data to
the processings the user selected."""

import pytest
from knox.models import AuthToken
from rest_framework.test import APIClient

from core.models import Terminology
from core.startup import startup
from iam.models import Folder, User, UserGroup
from privacy.models import PersonalData, Processing

URL = "/api/privacy/personal-data/"


@pytest.fixture
def client(db) -> APIClient:
    startup(sender=None)
    admin = User.objects.create_superuser("admin@personal-data-filter-tests.com")
    UserGroup.objects.get(name="BI-UG-ADM").user_set.add(admin)
    client = APIClient()
    client.credentials(
        HTTP_AUTHORIZATION=f"Token {AuthToken.objects.create(user=admin)[1]}"
    )
    return client


@pytest.fixture
def domain(db) -> Folder:
    return Folder.objects.create(
        parent_folder=Folder.get_root_folder(), name="Personal data filter domain"
    )


@pytest.fixture
def category(client) -> Terminology:
    return Terminology.objects.get(
        field_path=Terminology.FieldPath.PERSONAL_DATA_CATEGORY,
        name="privacy_contact_details",
    )


def _ids(response) -> set[str]:
    return {row["id"] for row in response.json()["results"]}


@pytest.fixture
def data(client, domain, category) -> dict[str, object]:
    payroll = Processing.objects.create(name="Payroll", folder=domain)
    hiring = Processing.objects.create(name="Hiring", folder=domain)
    other = Processing.objects.create(name="Other", folder=domain)
    return {
        "payroll": payroll,
        "hiring": hiring,
        "other": other,
        "payroll_pd": PersonalData.objects.create(
            processing=payroll, name="Salary", category=category
        ),
        "hiring_pd": PersonalData.objects.create(
            processing=hiring, name="Resume", category=category
        ),
        "other_pd": PersonalData.objects.create(
            processing=other, name="Unrelated", category=category
        ),
    }


@pytest.mark.django_db
def test_single_processing_filter(client, data) -> None:
    response = client.get(URL, {"processing": str(data["payroll"].id)})
    assert response.status_code == 200, response.content
    assert _ids(response) == {str(data["payroll_pd"].id)}


@pytest.mark.django_db
def test_multiple_processings_filter_returns_their_union(client, data) -> None:
    response = client.get(
        URL,
        {"processing": f"{data['payroll'].id},{data['hiring'].id}"},
    )
    assert response.status_code == 200, response.content
    assert _ids(response) == {
        str(data["payroll_pd"].id),
        str(data["hiring_pd"].id),
    }


@pytest.mark.django_db
def test_repeated_processing_params_returns_union(client, data) -> None:
    # The model table sends one processing param per selected value
    # (processing=a&processing=b). Without QueryArrayWidget the CSV widget keeps
    # only the last one, silently narrowing the result to a single processing.
    response = client.get(
        URL,
        {"processing": [str(data["payroll"].id), str(data["hiring"].id)]},
    )
    assert response.status_code == 200, response.content
    assert _ids(response) == {
        str(data["payroll_pd"].id),
        str(data["hiring_pd"].id),
    }


@pytest.mark.django_db
def test_category_filter_accepts_multiple_values(client, domain) -> None:
    # The category ForeignKey filter must stay multi-select: redeclaring Meta
    # without inheriting GenericFilterSet.Meta drops its filter_overrides and
    # silently downgrades category to single-select.
    categories = list(
        Terminology.objects.filter(
            field_path=Terminology.FieldPath.PERSONAL_DATA_CATEGORY
        )[:2]
    )
    assert len(categories) == 2
    processing = Processing.objects.create(name="Proc", folder=domain)
    pd_a = PersonalData.objects.create(
        processing=processing, name="A", category=categories[0]
    )
    pd_b = PersonalData.objects.create(
        processing=processing, name="B", category=categories[1]
    )
    response = client.get(
        URL, {"category": [str(categories[0].id), str(categories[1].id)]}
    )
    assert response.status_code == 200, response.content
    assert _ids(response) == {str(pd_a.id), str(pd_b.id)}


@pytest.mark.django_db
def test_no_filter_returns_all(client, data) -> None:
    response = client.get(URL)
    assert response.status_code == 200, response.content
    assert _ids(response) == {
        str(data["payroll_pd"].id),
        str(data["hiring_pd"].id),
        str(data["other_pd"].id),
    }
