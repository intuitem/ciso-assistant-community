"""The users list carries no DISTINCT (it costs a full sort at scale), so a
to-many filter must not repeat a user."""

import pytest
from rest_framework.test import APIRequestFactory, force_authenticate

from core.views import UserViewSet
from core.models import Actor, AppliedControl
from iam.models import Folder, Role, RoleAssignment, User, UserGroup
from tprm.models import Entity, Representative

pytestmark = pytest.mark.django_db


def test_representative_entity_filter_lists_each_user_once():
    admin = User.objects.create_superuser(email="admin@unique.test")
    vendor = Entity.objects.create(name="Vendor", folder=Folder.get_root_folder())
    rep = User.objects.create(email="rep@unique.test", is_third_party=True)
    for email in ("rep-a@unique.test", "rep-b@unique.test"):
        Representative.objects.create(entity=vendor, email=email, user=rep)

    request = APIRequestFactory().get(
        "/api/users/", {"representative__entity": str(vendor.id)}
    )
    force_authenticate(request, user=admin)
    response = UserViewSet.as_view({"get": "list"})(request)

    assert [row["id"] for row in response.data["results"]] == [str(rep.id)]


def owners_seen_by(requester, value):
    request = APIRequestFactory().get(
        "/api/users/", {"is_applied_control_owner": value, "limit": 500}
    )
    force_authenticate(request, user=requester)
    response = UserViewSet.as_view({"get": "list"})(request)
    return [row["email"] for row in response.data["results"]]


def test_applied_control_owner_filter_counts_only_visible_controls():
    root = Folder.get_root_folder()
    admin = User.objects.create_superuser(email="admin@owners.test")
    seen = Folder.objects.create(name="Seen", content_type=Folder.ContentType.DOMAIN)
    hidden = Folder.objects.create(
        name="Hidden", content_type=Folder.ContentType.DOMAIN
    )

    def owner(email, *folders):
        # In the reader's domain, so the users themselves are visible to it.
        user = User.objects.create(email=email, folder=seen)
        actor, _ = Actor.objects.get_or_create(user=user)
        for i, folder in enumerate(folders):
            AppliedControl.objects.create(name=f"{email} {i}", folder=folder).owner.add(
                actor
            )
        return user

    owner("twice@owners.test", seen, seen)  # two controls, listed once
    owner("hidden@owners.test", hidden)
    owner("none@owners.test")

    reader = User.objects.create(email="reader@owners.test")
    group = UserGroup.objects.create(folder=seen, name="readers")
    assignment = RoleAssignment.objects.create(
        user_group=group,
        role=Role.objects.get(name="BI-RL-AUD"),
        folder=root,
        is_recursive=True,
    )
    assignment.perimeter_folders.add(seen)
    group.user_set.add(reader)

    assert sorted(owners_seen_by(admin, "true")) == [
        "hidden@owners.test",
        "twice@owners.test",
    ]
    assert "none@owners.test" in owners_seen_by(admin, "false")
    assert "twice@owners.test" not in owners_seen_by(admin, "false")
    # The reader cannot see the hidden control, so its owner does not count.
    assert "hidden@owners.test" not in owners_seen_by(reader, "true")
    assert "twice@owners.test" in owners_seen_by(reader, "true")
