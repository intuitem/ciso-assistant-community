"""Documents do not travel in a domain export, so neither does the evidence
that stands for one: alone, it would arrive as an evidence that holds nothing."""

import io

import pytest

from core.models import AppliedControl, Evidence, EvidenceRevision
from doc_management.models import DocumentContainer, DocumentRevision, ManagedDocument
from iam.models import Folder, Role, RoleAssignment, User, UserGroup
from serdes.domain_io import export_domain, import_objects, process_uploaded_file
from serdes.utils import get_domain_export_objects


@pytest.fixture
def admin_user():
    root = Folder.get_root_folder()
    user = User.objects.create_user("document-evidence-export@test.com")
    group = UserGroup.objects.create(name="dex-admins", folder=root)
    group.user_set.add(user)
    RoleAssignment.objects.create(
        user_group=group,
        role=Role.objects.get(name="BI-RL-ADM"),
        folder=root,
        is_recursive=True,
    ).perimeter_folders.add(root)
    return user


@pytest.fixture
def domain():
    """A control backed by a published document and by a collected evidence."""
    domain = Folder.objects.create(
        name="DEX Source",
        parent_folder=Folder.get_root_folder(),
        content_type=Folder.ContentType.DOMAIN,
    )
    control = AppliedControl.objects.create(name="DEX control", folder=domain)
    procedure = DocumentContainer.objects.create(name="DEX procedure", folder=domain)
    managed = ManagedDocument.objects.create(container=procedure, folder=domain)
    DocumentRevision.objects.create(
        document=managed,
        folder=domain,
        version_number=1,
        status=DocumentRevision.Status.VALIDATED,
        content="Text",
    ).publish()
    procedure.attach_to([control])
    collected = Evidence.objects.create(name="DEX screenshot", folder=domain)
    EvidenceRevision.objects.create(
        evidence=collected, folder=domain, version=1, link="https://example.test/s"
    )
    control.evidences.add(collected)
    return domain


@pytest.mark.django_db
def test_the_export_leaves_out_the_evidence_of_a_document(domain):
    objects = get_domain_export_objects(domain)

    assert [e.name for e in objects["evidence"]] == ["DEX screenshot"]
    assert [r.evidence.name for r in objects["evidencerevision"]] == ["DEX screenshot"]


@pytest.mark.django_db
def test_the_import_brings_no_empty_evidence(domain, admin_user):
    response = export_domain(domain, admin_user)
    assert response.status_code == 200
    json_dump = process_uploaded_file(io.BytesIO(response.content))

    result = import_objects(
        json_dump,
        domain_name="DEX Imported",
        load_missing_libraries=True,
        user=admin_user,
    )
    assert result["message"] == "Import successful"

    control = AppliedControl.objects.get(folder__name="DEX Imported")
    assert [e.name for e in control.evidences.all()] == ["DEX screenshot"]
    assert not Evidence.objects.filter(
        folder__name="DEX Imported", name="DEX procedure"
    ).exists()
