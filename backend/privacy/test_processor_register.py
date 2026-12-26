import io

import pytest
from django.urls import reverse
from knox.models import AuthToken
from openpyxl import load_workbook
from rest_framework.test import APIClient

from core.apps import startup
from core.models import Actor, AppliedControl, Asset, Terminology
from iam.models import Folder, User, UserGroup
from privacy.models import DataContractor, DataTransfer, PersonalData, Processing
from tprm.models import Entity, Representative


@pytest.fixture
def admin_client():
    startup(sender=None)
    admin = User.objects.create_superuser("admin@processor-register-tests.com")
    admin_group = UserGroup.objects.get(name="BI-UG-ADM")
    admin.folder = admin_group.folder
    admin.save()
    admin_group.user_set.add(admin)
    client = APIClient()
    token = AuthToken.objects.create(user=admin)
    client.credentials(HTTP_AUTHORIZATION=f"Token {token[1]}")
    return client


@pytest.mark.django_db
def test_processor_register_filter_and_export(admin_client):
    folder = Folder.objects.create(
        parent_folder=Folder.get_root_folder(), name="register folder"
    )
    client_a = Entity.objects.create(name="Client A", folder=folder)
    client_b = Entity.objects.create(name="Client B", folder=folder)
    hosting = Processing.objects.create(
        name="Hosting", folder=folder, role="privacy_data_processor"
    )
    hosting.controllers.set([client_a, client_b])
    payroll = Processing.objects.create(name="Payroll", folder=folder)
    assert payroll.role == "privacy_controller"

    url = reverse("processings-list")
    res = admin_client.get(url, {"role": "privacy_data_processor"})
    assert res.status_code == 200
    assert [p["name"] for p in res.json()["results"]] == ["Hosting"]
    res = admin_client.get(url, {"controllers": str(client_a.id)})
    assert [p["name"] for p in res.json()["results"]] == ["Hosting"]

    res = admin_client.get(
        reverse("processings-export-record-xlsx", kwargs={"pk": str(hosting.id)})
    )
    assert res.status_code == 200
    wb = load_workbook(io.BytesIO(res.content))
    assert "Security measures" in wb.sheetnames
    controllers = [
        row[0] for row in wb["Controllers"].iter_rows(min_row=2, values_only=True)
    ]
    assert sorted(controllers) == ["Client A", "Client B"]
    processing_sheet = list(wb["Processing"].iter_rows(values_only=True))
    role_col = processing_sheet[0].index("role")
    assert processing_sheet[1][role_col] == "Data Processor"


@pytest.mark.django_db
def test_controllers_only_kept_for_non_controller_roles(admin_client):
    folder = Folder.objects.create(
        parent_folder=Folder.get_root_folder(), name="role rule folder"
    )
    partner = Entity.objects.create(name="Partner", folder=folder)
    processing = Processing.objects.create(
        name="Shared CRM", folder=folder, role="privacy_data_processor"
    )
    processing.controllers.set([partner])
    url = reverse("processings-detail", kwargs={"pk": str(processing.id)})

    res = admin_client.patch(url, {"role": "privacy_joint_controller"}, format="json")
    assert res.status_code == 200
    assert list(processing.controllers.all()) == [partner]

    res = admin_client.patch(url, {"role": "privacy_controller"}, format="json")
    assert res.status_code == 200
    assert not processing.controllers.exists()

    res = admin_client.patch(url, {"controllers": [str(partner.id)]}, format="json")
    assert res.status_code == 200
    assert not processing.controllers.exists()


def _cells(response) -> list[str]:
    assert response.status_code == 200
    wb = load_workbook(io.BytesIO(response.content))
    return [
        str(value)
        for ws in wb.worksheets
        for row in ws.iter_rows(min_row=2, values_only=True)
        for value in row
        if value is not None
    ]


@pytest.mark.django_db
def test_xlsx_export_lists_the_linked_objects_the_reader_can_view(admin_client):
    root = Folder.get_root_folder()
    own = Folder.objects.create(
        parent_folder=root,
        name="Own domain",
        content_type=Folder.ContentType.DOMAIN,
        create_iam_groups=True,
    )
    Folder.create_default_ug_and_ra(own)
    other = Folder.objects.create(
        parent_folder=root, name="Other domain", content_type=Folder.ContentType.DOMAIN
    )
    analyst = User.objects.create_user("analyst@processor-register-tests.com")
    UserGroup.objects.get(name="BI-UG-ANA", folder=own).user_set.add(analyst)
    analyst_client = APIClient()
    token = AuthToken.objects.create(user=analyst)
    analyst_client.credentials(HTTP_AUTHORIZATION=f"Token {token[1]}")

    processing = Processing.objects.create(
        name="Hosting", folder=own, role="privacy_data_processor"
    )
    category = Terminology.objects.create(
        name="contact_details_test",
        field_path=Terminology.FieldPath.PERSONAL_DATA_CATEGORY,
        is_visible=True,
    )
    data = PersonalData.objects.create(processing=processing, category=category)
    for folder, prefix, country in ((own, "near", "FR"), (other, "far", "DE")):
        controller = Entity.objects.create(name=f"{prefix} controller", folder=folder)
        Representative.objects.create(
            entity=controller, email=f"{prefix}@contacts.example.com"
        )
        processing.controllers.add(controller)
        processing.associated_controls.add(
            AppliedControl.objects.create(
                name=f"{prefix} control", description=f"{prefix} details", folder=folder
            )
        )
        data.assets.add(Asset.objects.create(name=f"{prefix} asset", folder=folder))
        DataContractor.objects.create(
            name=f"contractor {country}",
            processing=processing,
            entity=Entity.objects.create(name=f"{prefix} host", folder=folder),
            relationship_type="privacy_sub_processor",
            country=country,
        )
        DataTransfer.objects.create(
            name=f"transfer {country}",
            processing=processing,
            entity=Entity.objects.create(name=f"{prefix} importer", folder=folder),
            country=country,
        )
        assignee = Entity.objects.create(name=f"{prefix} assignee", folder=folder)
        processing.assigned_to.add(Actor.objects.get(entity=assignee))
    processing.assigned_to.add(Actor.objects.get(user=analyst))

    url = reverse("processings-export-record-xlsx", kwargs={"pk": str(processing.id)})
    cells = _cells(analyst_client.get(url))
    assert not [cell for cell in cells if "far" in cell]
    for expected in (
        "near controller",
        "near@contacts.example.com",
        "near control",
        "near details",
        "near asset",
        "near host",
        "near importer",
    ):
        assert expected in cells
    assert any("near assignee" in cell and analyst.email in cell for cell in cells)
    # The contractor and transfer rows belong to the processing: they stay
    assert {"contractor DE", "transfer DE"} <= set(cells)

    cells = _cells(admin_client.get(url))
    for expected in (
        "far controller",
        "far@contacts.example.com",
        "far control",
        "far details",
        "far host",
        "far importer",
    ):
        assert expected in cells
    assert any("far asset" in cell and "near asset" in cell for cell in cells)
