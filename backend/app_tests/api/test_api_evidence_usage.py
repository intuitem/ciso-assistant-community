"""The tab counts of an evidence's page, in one request.

`GET /api/evidences/<id>/usage/` gives, for each kind of object an evidence is
attached to, how many of them the user may view. Each count is the one the
matching tab's list reports; the page used to ask every list for it, one
request per tab.
"""

import pytest
from django.contrib.auth.models import Permission
from rest_framework.test import APIClient

from core.models import AppliedControl, Evidence, EvidenceRevision
from iam.models import Folder, Role, RoleAssignment, User

pytestmark = pytest.mark.django_db

# The lists behind the tabs, by the name the page looks each count up under.
TAB_LISTS = {
    "evidencerevision": "/api/evidence-revisions/?evidence={id}&limit=1",
    "appliedcontrol": "/api/applied-controls/?evidences={id}&limit=1",
    "complianceassessment": "/api/compliance-assessments/?evidences={id}&limit=1",
    "requirementassessment": "/api/requirement-assessments/?evidences={id}&limit=1",
    "findingsassessment": "/api/findings-assessments/?evidences={id}&limit=1",
    "finding": "/api/findings/?evidences={id}&limit=1",
    "tasktemplate": "/api/task-templates/?evidences={id}&limit=1",
    "databreach": "/api/privacy/data-breaches/?evidences={id}&limit=1",
    "securityexception": "/api/security-exceptions/?evidences={id}&limit=1",
    "vulnerability": "/api/vulnerabilities/?evidences={id}&limit=1",
}

# Lists with visibility rules of their own: their tab asks them directly.
OWN_RULES = {"requirementassessment", "complianceassessment"}


def client_of(user):
    client = APIClient()
    client.force_authenticate(user)
    return client


def reader_of(folder, email):
    """A user who may view everything in `folder` and below, and nothing else."""
    user = User.objects.create_user(email)
    role = Role.objects.create(name=f"role-{email}", folder=folder)
    role.permissions.set(Permission.objects.filter(codename__startswith="view_"))
    RoleAssignment.objects.create(
        user=user, role=role, folder=folder, is_recursive=True
    ).perimeter_folders.add(folder)
    return client_of(user)


@pytest.fixture
def setup():
    root = Folder.get_root_folder()
    own = Folder.objects.create(
        parent_folder=root, name="Own", content_type=Folder.ContentType.DOMAIN
    )
    other = Folder.objects.create(
        parent_folder=root, name="Other", content_type=Folder.ContentType.DOMAIN
    )
    evidence = Evidence.objects.create(name="Access review export", folder=own)
    EvidenceRevision.objects.create(
        evidence=evidence, folder=own, link="https://example.com/export"
    )
    here = AppliedControl.objects.create(name="Access reviews", folder=own)
    there = AppliedControl.objects.create(name="Joiners and leavers", folder=other)
    here.evidences.add(evidence)
    there.evidences.add(evidence)
    return {
        "evidence": evidence,
        "admin": client_of(User.objects.create_superuser("usage-admin@tests.com")),
        "reader": reader_of(own, "usage-reader@tests.com"),
        "outsider": reader_of(other, "usage-outsider@tests.com"),
    }


def usage(client, evidence):
    return client.get(f"/api/evidences/{evidence.id}/usage/")


class TestEvidenceUsage:
    def test_it_counts_each_kind_of_object_the_evidence_is_attached_to(self, setup):
        res = usage(setup["admin"], setup["evidence"])
        assert res.status_code == 200, res.json()
        counts = res.json()
        assert set(counts) == set(TAB_LISTS) - OWN_RULES
        assert counts["appliedcontrol"] == 2
        assert counts["evidencerevision"] == 1
        assert sum(counts.values()) == 3

    def test_an_object_the_user_cannot_view_is_not_counted(self, setup):
        counts = usage(setup["reader"], setup["evidence"]).json()
        assert counts["appliedcontrol"] == 1
        assert counts["evidencerevision"] == 1

    @pytest.mark.parametrize("who", ["admin", "reader"])
    def test_each_count_is_the_one_its_tab_list_reports(self, setup, who):
        client, evidence = setup[who], setup["evidence"]
        counts = usage(client, evidence).json()
        for name in counts:
            listed = client.get(TAB_LISTS[name].format(id=evidence.id))
            assert listed.status_code == 200, (name, listed.json())
            assert counts[name] == listed.json()["count"], name

    def test_it_is_refused_on_an_evidence_the_user_cannot_view(self, setup):
        assert usage(setup["outsider"], setup["evidence"]).status_code == 404

    def test_it_needs_a_signed_in_user(self, setup):
        assert usage(APIClient(), setup["evidence"]).status_code == 401
