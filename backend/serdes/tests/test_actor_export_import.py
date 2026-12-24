"""Actors and commitments survive a domain export / import round-trip (SUP-2272).

Users and teams never travel: they are referenced by email / name and matched
against what exists on the importing instance; entities through the import's
own id map. What finds no match is dropped and reported, never created.
"""

import io
from datetime import date

import pytest
from django.contrib.auth.models import Permission

from core.models import (
    Actor,
    Commitment,
    ComplianceAssessment,
    Evidence,
    Framework,
    Perimeter,
    RiskAcceptance,
    StoredLibrary,
    TaskTemplate,
    Team,
)
from core.utils import build_initial_field_visibility
from iam.models import Folder, Role, RoleAssignment, User
from serdes.domain_io import export_domain, import_objects, process_uploaded_file
from tprm.models import Entity, EntityAssessment, Representative


@pytest.fixture
def admin_user():
    root = Folder.get_root_folder()
    user = User.objects.create(email="actor-export-admin@test.com", password="test")
    role = Role.objects.create(name="actor-export-all-perms")
    role.permissions.set(Permission.objects.all())
    assignment = RoleAssignment.objects.create(
        user=user, role=role, folder=root, is_recursive=True
    )
    assignment.perimeter_folders.add(root)
    return user


@pytest.fixture
def domain():
    return Folder.objects.create(
        name="Actor Source",
        parent_folder=Folder.get_root_folder(),
        content_type=Folder.ContentType.DOMAIN,
    )


def actor_of(user):
    return Actor.objects.get(user=user)


def round_trip(domain, user):
    """Export, drop the source domain (as on another instance), import back."""
    dump = process_uploaded_file(io.BytesIO(export_domain(domain, user).content))
    domain.delete()
    result = import_objects(
        dump, domain_name="Actor Imported", load_missing_libraries=True, user=user
    )
    assert result["message"] == "Import successful"
    return result


@pytest.mark.django_db
def test_owners_are_matched_by_email_and_by_entity(domain, admin_user):
    alice = User.objects.create(email="Alice@client.test", password="x")
    vendor = Entity.objects.create(name="Vendor", folder=domain)
    evidence = Evidence.objects.create(name="Pentest", folder=domain)
    evidence.owner.set([actor_of(alice), Actor.objects.get(entity=vendor)])

    result = round_trip(domain, admin_user)

    imported = Evidence.objects.get(folder__name="Actor Imported")
    imported_vendor = Entity.objects.get(folder__name="Actor Imported")
    assert set(imported.owner.all()) == {
        actor_of(alice),
        Actor.objects.get(entity=imported_vendor),
    }
    assert result["unresolved_actors"] == []


@pytest.mark.django_db
def test_missing_user_is_dropped_and_reported(domain, admin_user):
    gone = User.objects.create(email="gone@client.test", password="x")
    kept = User.objects.create(email="kept@client.test", password="x")
    evidence = Evidence.objects.create(name="Policy", folder=domain)
    evidence.owner.set([actor_of(gone), actor_of(kept)])
    dump = process_uploaded_file(io.BytesIO(export_domain(domain, admin_user).content))
    domain.delete()
    gone.delete()

    result = import_objects(
        dump, domain_name="Actor Imported", load_missing_libraries=True, user=admin_user
    )

    imported = Evidence.objects.get(folder__name="Actor Imported")
    assert list(imported.owner.all()) == [actor_of(kept)]
    assert result["unresolved_actors"] == ["gone@client.test"]


@pytest.mark.django_db
def test_team_needs_a_unique_name_and_main_entity_maps_to_ours(domain, admin_user):
    root = Folder.get_root_folder()
    other_domain = Folder.objects.create(
        name="Other", parent_folder=root, content_type=Folder.ContentType.DOMAIN
    )
    unique = Team.objects.create(name="SOC", folder=root)
    twin = Team.objects.create(name="Twins", folder=root)
    Team.objects.create(name="Twins", folder=other_domain)
    main = Entity.get_main_entity()
    evidence = Evidence.objects.create(name="Logs", folder=domain)
    evidence.owner.set(
        [
            Actor.objects.get(team=unique),
            Actor.objects.get(team=twin),
            Actor.objects.get(entity=main),
        ]
    )

    result = round_trip(domain, admin_user)

    imported = Evidence.objects.get(folder__name="Actor Imported")
    assert set(imported.owner.all()) == {
        Actor.objects.get(team=unique),
        Actor.objects.get(entity=main),
    }
    assert result["unresolved_actors"] == ["Twins"]


@pytest.mark.django_db
def test_main_entity_wins_over_its_exported_copy(domain, admin_user):
    """An assessment of the main entity drags it into the dump, and the import
    recreates it as a plain entity: owners must still land on our main one."""
    main = Entity.get_main_entity()
    EntityAssessment.objects.create(name="Self check", folder=domain, entity=main)
    evidence = Evidence.objects.create(name="Charter", folder=domain)
    evidence.owner.set([Actor.objects.get(entity=main)])

    round_trip(domain, admin_user)

    assert Entity.objects.filter(name=main.name, builtin=False).exists()
    imported = Evidence.objects.get(folder__name="Actor Imported")
    assert list(imported.owner.all()) == [Actor.objects.get(entity=main)]


@pytest.mark.django_db
def test_user_fk_is_restored(domain, admin_user):
    approver = User.objects.create(email="approver@client.test", password="x")
    RiskAcceptance.objects.create(name="Accept", folder=domain, approver=approver)

    round_trip(domain, admin_user)

    assert (
        RiskAcceptance.objects.get(folder__name="Actor Imported").approver == approver
    )


@pytest.fixture
def framework():
    StoredLibrary.objects.filter(
        urn="urn:intuitem:risk:library:enisa-sme-cra-maturity"
    ).last().load()
    return Framework.objects.get(
        urn="urn:intuitem:risk:framework:enisa-sme-cra-maturity"
    )


@pytest.mark.django_db
def test_audit_task_keeps_assignee_and_commitment_history(
    domain, admin_user, framework
):
    respondent = User.objects.create(email="respondent@vendor.test", password="x")
    author = User.objects.create(email="author@client.test", password="x")
    perimeter = Perimeter.objects.create(name="Scope", folder=domain)
    audit = ComplianceAssessment.objects.create(
        name="Vendor audit",
        framework=framework,
        perimeter=perimeter,
        folder=domain,
        field_visibility=build_initial_field_visibility(framework),
    )
    audit.authors.set([actor_of(author)])
    task = TaskTemplate.objects.create(
        name="Send the SOC 2 report", folder=domain, task_date=date(2027, 3, 1)
    )
    task.compliance_assessments.set([audit])
    task.assigned_to.set([actor_of(respondent)])
    first = Commitment.objects.create(
        target=task,
        state="committed",
        committed_eta=date(2027, 1, 15),
        committed_by=actor_of(respondent),
        is_current=False,
    )
    second = Commitment.objects.create(
        target=task,
        state="committed",
        committed_eta=date(2027, 3, 1),
        committed_by=actor_of(respondent),
        notes="Auditor delayed",
    )

    round_trip(domain, admin_user)

    imported_audit = ComplianceAssessment.objects.get(folder__name="Actor Imported")
    assert list(imported_audit.authors.all()) == [actor_of(author)]
    imported_task = TaskTemplate.objects.get(folder__name="Actor Imported")
    assert list(imported_task.compliance_assessments.all()) == [imported_audit]
    assert list(imported_task.assigned_to.all()) == [actor_of(respondent)]
    cycles = list(imported_task.commitments.all())
    assert [(c.committed_eta, c.is_current, c.notes, c.created_at) for c in cycles] == [
        (first.committed_eta, False, None, first.created_at),
        (second.committed_eta, True, "Auditor delayed", second.created_at),
    ]
    # The history shows updated_at as the closing time of a closed cycle.
    assert cycles[0].updated_at == first.updated_at
    assert all(c.committed_by == actor_of(respondent) for c in cycles)
    assert all(c.folder == imported_task.folder for c in cycles)
    assert imported_task.commitment_state == "committed"


@pytest.mark.django_db
def test_dump_without_actor_keys_still_imports(domain, admin_user):
    """Exports made before SUP-2272 carry no actor / commitment keys."""
    evidence = Evidence.objects.create(name="Old", folder=domain)
    evidence.owner.set([actor_of(admin_user)])
    TaskTemplate.objects.create(name="Old task", folder=domain)
    dump = process_uploaded_file(io.BytesIO(export_domain(domain, admin_user).content))
    for obj in dump["objects"]:
        for key in ("owner", "assigned_to", "commitments"):
            obj["fields"].pop(key, None)
    domain.delete()

    result = import_objects(
        dump, domain_name="Actor Imported", load_missing_libraries=True, user=admin_user
    )

    assert result["unresolved_actors"] == []
    assert not Evidence.objects.get(folder__name="Actor Imported").owner.exists()


@pytest.mark.django_db
def test_restored_representatives_can_open_their_questionnaire(
    domain, admin_user, framework
):
    from core.utils import UserGroupCodename

    rep = User.objects.create(
        email="rep@vendor.test", password="x", is_third_party=True
    )
    vendor = Entity.objects.create(name="Vendor", folder=domain)
    audit = ComplianceAssessment.objects.create(
        name="Vendor questionnaire",
        framework=framework,
        perimeter=Perimeter.objects.create(name="Scope", folder=domain),
        folder=domain,
        field_visibility=build_initial_field_visibility(framework),
    )
    audit.create_requirement_assessments()
    assessment = EntityAssessment.objects.create(
        name="Vendor review", folder=domain, entity=vendor, compliance_assessment=audit
    )
    assessment.representatives.set([rep])

    round_trip(domain, admin_user)

    imported = EntityAssessment.objects.get(name="Vendor review")
    assert list(imported.representatives.all()) == [rep]
    enclave = imported.compliance_assessment.folder
    assert enclave.content_type == Folder.ContentType.ENCLAVE
    assert rep.user_groups.filter(
        folder=enclave, name=UserGroupCodename.THIRD_PARTY_RESPONDENT
    ).exists()
    # Assignments do not travel, and a respondent sees only the rows assigned to them.
    imported_audit = imported.compliance_assessment
    assignment = imported_audit.requirement_assignments.get()
    assert list(assignment.actor.all()) == [actor_of(rep)]
    assert (
        assignment.requirement_assessments.count()
        == imported_audit.requirement_assessments.count()
        > 0
    )


@pytest.mark.django_db
def test_promise_without_its_accountable_actor_is_reopened(domain, admin_user):
    """Nobody on the owner side would let anyone close it (core.commitment)."""
    gone = User.objects.create(email="gone@vendor.test", password="x")
    task = TaskTemplate.objects.create(
        name="Patch the VPN", folder=domain, task_date=date(2027, 3, 1)
    )
    task.assigned_to.set([actor_of(gone)])
    promise = Commitment.objects.create(
        target=task,
        state="committed",
        committed_eta=date(2027, 3, 1),
        committed_by=actor_of(gone),
    )
    dump = process_uploaded_file(io.BytesIO(export_domain(domain, admin_user).content))
    domain.delete()
    gone.delete()

    result = import_objects(
        dump, domain_name="Actor Imported", load_missing_libraries=True, user=admin_user
    )

    assert result["unresolved_actors"] == ["gone@vendor.test"]
    imported = TaskTemplate.objects.get(folder__name="Actor Imported")
    cycles = list(imported.commitments.all())
    assert [(c.state, c.is_current, c.committed_eta) for c in cycles] == [
        ("committed", False, promise.committed_eta),
        ("in_negotiation", True, promise.committed_eta),
    ]
    assert cycles[0].created_at == promise.created_at
    assert imported.commitment_state == "in_negotiation"


@pytest.mark.django_db
def test_internal_account_is_not_linked_as_a_vendor_contact(domain, admin_user):
    """Linked, an internal account would act for the vendor (Actor.get_all_for_user):
    the API refuses it, so the import must too."""
    internal = User.objects.create(email="staff@client.test", password="x")
    contact = User.objects.create(
        email="contact@vendor.test", password="x", is_third_party=True
    )
    vendor = Entity.objects.create(name="Vendor", folder=domain)
    Representative.objects.create(entity=vendor, email=internal.email, user=internal)
    Representative.objects.create(entity=vendor, email=contact.email, user=contact)

    result = round_trip(domain, admin_user)

    imported = Representative.objects.filter(entity__folder__name="Actor Imported")
    assert imported.get(email=internal.email).user is None
    assert imported.get(email=contact.email).user == contact
    assert result["unresolved_actors"] == ["staff@client.test"]
