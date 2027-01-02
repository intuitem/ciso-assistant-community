"""The third-party overview cards carry their vendor's criticality."""

import pytest
from django.contrib.auth.models import Permission
from knox.models import AuthToken
from rest_framework.test import APIClient

from iam.models import Folder, Role, RoleAssignment, User
from tprm.models import Entity, EntityAssessment, Solution, Tier
from tprm.tiers import set_entity_tier

URL = "/api/entity-assessments/metrics/"


@pytest.mark.django_db
def test_cards_carry_the_vendors_tier(authenticated_client):
    Tier.objects.all().delete()
    Tier.create_default_tiers()
    domain = Folder.objects.create(
        name="overview-domain",
        content_type=Folder.ContentType.DOMAIN,
        parent_folder=Folder.get_root_folder(),
    )
    tiered = Entity.objects.create(name="Tiered", folder=domain)
    untiered = Entity.objects.create(name="Untiered", folder=domain)
    set_entity_tier(tiered, Tier.objects.get(key="critical"))
    for entity in (tiered, untiered):
        EntityAssessment.objects.create(name=entity.name, folder=domain, entity=entity)

    rows = {r["provider"]: r for r in authenticated_client.get(URL).json()}
    assert rows["Tiered"]["entity_id"] == str(tiered.id)
    assert rows["Tiered"]["tier"]["name"] == "critical"
    assert rows["Tiered"]["tier"]["hexcolor"]
    assert rows["Untiered"]["tier"] is None


@pytest.mark.django_db
def test_a_vendor_out_of_reach_is_not_named():
    Tier.objects.all().delete()
    Tier.create_default_tiers()
    seen, hidden = (
        Folder.objects.create(
            name=name,
            content_type=Folder.ContentType.DOMAIN,
            parent_folder=Folder.get_root_folder(),
        )
        for name in ("seen", "hidden")
    )
    for folder in (seen, hidden):
        vendor = Entity.objects.create(name=f"{folder.name}-vendor", folder=folder)
        set_entity_tier(vendor, Tier.objects.get(key="critical"))
        assessment = EntityAssessment.objects.create(
            name=f"{folder.name}-review", folder=seen, entity=vendor
        )
        assessment.solutions.add(
            Solution.objects.create(
                name=f"{folder.name}-service", provider_entity=vendor
            )
        )
        assessment.reviewers.add(vendor.actor)

    user = User.objects.create(email="reader@example.com")
    role = Role.objects.create(name="reader")
    role.permissions.set(
        Permission.objects.filter(
            codename__in=(
                "view_entityassessment",
                "view_entity",
                "view_solution",
                "view_folder",
            )
        )
    )
    RoleAssignment.objects.create(
        user=user, role=role, folder=Folder.get_root_folder(), is_recursive=True
    ).perimeter_folders.add(seen)
    client = APIClient()
    client.credentials(
        HTTP_AUTHORIZATION=f"Token {AuthToken.objects.create(user=user)[1]}"
    )

    response = client.get(URL)
    rows = {r["provider"]: r for r in response.json()}
    assert rows["seen-vendor"]["solutions"] == "seen-service"
    assert rows["seen-vendor"]["tier"]["name"] == "critical"
    assert "seen-vendor" in rows["seen-vendor"]["reviewers"]
    assert rows["hidden-review"]["tier"] is None
    for name in ("hidden-vendor", "hidden-service"):
        assert name not in response.content.decode()
