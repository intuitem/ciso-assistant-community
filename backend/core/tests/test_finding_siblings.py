"""The `siblings` action returns the previous/next finding within a binder,
reapplying the list's filter/ordering so the walk matches the displayed list."""

import pytest
from django.urls import reverse
from rest_framework.test import APIClient

from core.models import Finding, FindingsAssessment
from core.startup import startup
from iam.models import Folder, Permission, Role, RoleAssignment, User, UserGroup


@pytest.fixture
def admin_client(db) -> APIClient:
    startup(sender=None)
    admin = User.objects.create_superuser("admin@finding-siblings.com")
    UserGroup.objects.get(name="BI-UG-ADM").user_set.add(admin)
    client = APIClient()
    client.force_authenticate(user=admin)
    return client


@pytest.fixture
def binder(db) -> FindingsAssessment:
    folder = Folder.objects.create(
        parent_folder=Folder.get_root_folder(), name="Siblings domain"
    )
    return FindingsAssessment.objects.create(name="Pentest", folder=folder)


def _finding(binder: FindingsAssessment, ref_id: str, severity: int = 0) -> Finding:
    return Finding.objects.create(
        findings_assessment=binder,
        folder=binder.folder,
        name=ref_id,
        ref_id=ref_id,
        severity=severity,
    )


def _siblings(client: APIClient, finding: Finding, **params) -> dict:
    url = reverse("findings-siblings", kwargs={"pk": str(finding.id)})
    response = client.get(url, params)
    assert response.status_code == 200, response.content
    return response.json()


def _walk(client: APIClient, head_id: str, params: dict) -> list[str]:
    """Follow `next` from the head, refusing revisits so a cycle fails instead of
    looping forever."""
    order = [head_id]
    seen = {head_id}
    current = head_id
    while True:
        res = client.get(reverse("findings-siblings", kwargs={"pk": current}), params)
        nxt = res.json()["next"]
        if nxt is None:
            return order
        assert nxt not in seen, f"revisit {nxt}"
        seen.add(nxt)
        order.append(nxt)
        current = nxt


@pytest.mark.django_db
def test_walk_visits_every_finding_once_even_with_ties(admin_client, binder) -> None:
    # Repeated severities make the sort column all ties; only the pk tiebreaker
    # makes the order total. The walk must still visit each finding once.
    findings = [
        Finding.objects.create(
            findings_assessment=binder,
            folder=binder.folder,
            name=f"f{i}",
            ref_id=f"F.{i:03d}",
            severity=i % 3,
        )
        for i in range(20)
    ]
    expected = [
        row["id"]
        for row in admin_client.get(
            reverse("findings-list"),
            {
                "findings_assessment": str(binder.id),
                "ordering": "severity",
                "limit": 100,
            },
        ).json()["results"]
    ]
    assert _walk(admin_client, expected[0], {"ordering": "severity"}) == expected
    assert set(expected) == {str(f.id) for f in findings}


@pytest.mark.django_db
def test_default_order_follows_ref_id(admin_client, binder) -> None:
    a = _finding(binder, "F.01")
    b = _finding(binder, "F.02")
    c = _finding(binder, "F.03")
    assert _siblings(admin_client, b) == {"previous": str(a.id), "next": str(c.id)}


@pytest.mark.django_db
def test_first_has_no_previous_last_has_no_next(admin_client, binder) -> None:
    a = _finding(binder, "F.01")
    b = _finding(binder, "F.02")
    c = _finding(binder, "F.03")
    assert _siblings(admin_client, a)["previous"] is None
    assert _siblings(admin_client, a)["next"] == str(b.id)
    assert _siblings(admin_client, c)["next"] is None
    assert _siblings(admin_client, c)["previous"] == str(b.id)


@pytest.mark.django_db
def test_follows_the_carried_ordering(admin_client, binder) -> None:
    # Distinct severities so the order is unambiguous: asc → low=0, mid=1, high=2.
    low = _finding(binder, "F.01", severity=0)
    high = _finding(binder, "F.02", severity=2)
    mid = _finding(binder, "F.03", severity=1)
    assert _siblings(admin_client, mid, ordering="severity") == {
        "previous": str(low.id),
        "next": str(high.id),
    }


@pytest.mark.django_db
def test_current_excluded_by_filter_returns_nulls(admin_client, binder) -> None:
    # Carried filter excludes the current finding: no neighbours, no 500.
    _finding(binder, "F.01", severity=0)
    current = _finding(binder, "F.02", severity=1)
    _finding(binder, "F.03", severity=0)
    assert _siblings(admin_client, current, severity=0) == {
        "previous": None,
        "next": None,
    }


@pytest.mark.django_db
def test_scoped_to_the_binder(admin_client, binder) -> None:
    # A finding in another binder is never a neighbour, even in the same order.
    other = FindingsAssessment.objects.create(name="Other", folder=binder.folder)
    a = _finding(binder, "F.01")
    _finding(other, "F.02")
    assert _siblings(admin_client, a) == {"previous": None, "next": None}


@pytest.mark.django_db
def test_finding_without_a_binder_has_no_siblings(admin_client, binder) -> None:
    orphan = Finding.objects.create(folder=binder.folder, name="orphan", ref_id="F.01")
    assert _siblings(admin_client, orphan) == {"previous": None, "next": None}


@pytest.mark.django_db
def test_rbac_a_hidden_finding_is_not_a_neighbour(binder) -> None:
    startup(sender=None)
    a = _finding(binder, "F.01")
    b = _finding(binder, "F.02")
    # Same binder, a folder the reader can't see: only RBAC can keep it out.
    hidden_folder = Folder.objects.create(
        parent_folder=Folder.get_root_folder(), name="Hidden"
    )
    hidden = Finding.objects.create(
        findings_assessment=binder, folder=hidden_folder, name="hidden", ref_id="F.03"
    )

    reader = User.objects.create_user(email="reader@finding-siblings.com")
    role = Role.objects.create(name="SiblingsReader", folder=binder.folder)
    role.permissions.set(
        Permission.objects.filter(codename__in=["view_folder", "view_finding"])
    )
    group = UserGroup.objects.create(name="SiblingsGroup", folder=binder.folder)
    group.user_set.add(reader)
    assignment = RoleAssignment.objects.create(
        user_group=group, role=role, folder=binder.folder, is_recursive=True
    )
    assignment.perimeter_folders.add(binder.folder)
    client = APIClient()
    client.force_authenticate(user=reader)

    # The hidden finding is in the binder and sorts after b, but the walk stops at
    # b: never a neighbour, and 404 as a pivot.
    assert _siblings(client, a) == {"previous": None, "next": str(b.id)}
    assert _siblings(client, b) == {"previous": str(a.id), "next": None}
    url = reverse("findings-siblings", kwargs={"pk": str(hidden.id)})
    assert client.get(url).status_code == 404
