"""Actors and commitments survive a domain export / import round-trip (SUP-2272).

Users and teams never travel: they are referenced by email / name and matched
against what exists on the importing instance; entities through the import's
own id map. What finds no match is dropped and reported, never created.
"""

import io
import json
import zipfile
from datetime import date

import pytest
from django.conf import settings
from django.contrib.auth.models import Permission
from django.core.exceptions import ValidationError
from rest_framework.exceptions import PermissionDenied
from rest_framework.exceptions import ValidationError as DRFValidationError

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
    dump = process_uploaded_file(
        io.BytesIO(export_domain(domain, user, include_assignments=True).content)
    )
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
    dump = process_uploaded_file(
        io.BytesIO(export_domain(domain, admin_user, include_assignments=True).content)
    )
    domain.delete()
    gone.delete()

    result = import_objects(
        dump, domain_name="Actor Imported", load_missing_libraries=True, user=admin_user
    )

    imported = Evidence.objects.get(folder__name="Actor Imported")
    assert list(imported.owner.all()) == [actor_of(kept)]
    assert result["unresolved_actors"] == ["gone@client.test"]


@pytest.mark.django_db
def test_only_root_teams_match_and_main_entity_maps_to_ours(domain, admin_user):
    """A team outside the root folder belongs to some domain, maybe another
    client's: a name alone must not link the import to it."""
    root = Folder.get_root_folder()
    other_domain = Folder.objects.create(
        name="Other client", parent_folder=root, content_type=Folder.ContentType.DOMAIN
    )
    soc = Team.objects.create(name="SOC", folder=root)
    elsewhere = Team.objects.create(name="Security", folder=other_domain)
    main = Entity.get_main_entity()
    evidence = Evidence.objects.create(name="Logs", folder=domain)
    evidence.owner.set(
        [
            Actor.objects.get(team=soc),
            Actor.objects.get(team=elsewhere),
            Actor.objects.get(entity=main),
        ]
    )

    result = round_trip(domain, admin_user)

    imported = Evidence.objects.get(folder__name="Actor Imported")
    assert set(imported.owner.all()) == {
        Actor.objects.get(team=soc),
        Actor.objects.get(entity=main),
    }
    assert result["unresolved_actors"] == ["Security"]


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


def grant_at_root(user, *codenames):
    role = Role.objects.create(name=f"role-{user.email}")
    role.permissions.set(Permission.objects.filter(codename__in=codenames))
    assignment = RoleAssignment.objects.create(
        user=user, role=role, folder=Folder.get_root_folder(), is_recursive=True
    )
    assignment.perimeter_folders.add(Folder.get_root_folder())


@pytest.mark.django_db
def test_approver_is_restored_only_if_allowed_to_decide(domain, admin_user):
    """The API refuses an approver without approve_riskacceptance: so does the import."""
    approver = User.objects.create(email="approver@client.test", password="x")
    grant_at_root(approver, "approve_riskacceptance")
    # Allowed on the source domain alone, which does not travel.
    local = User.objects.create(email="local@client.test", password="x")
    role = Role.objects.create(name="local-approver")
    role.permissions.set(Permission.objects.filter(codename="approve_riskacceptance"))
    RoleAssignment.objects.create(
        user=local, role=role, folder=domain, is_recursive=True
    ).perimeter_folders.add(domain)
    RiskAcceptance.objects.create(name="Allowed", folder=domain, approver=approver)
    RiskAcceptance.objects.create(name="Not here", folder=domain, approver=local)

    result = round_trip(domain, admin_user)

    imported = RiskAcceptance.objects.filter(folder__name="Actor Imported")
    assert imported.get(name="Allowed").approver == approver
    assert imported.get(name="Not here").approver is None
    assert result["unresolved_actors"] == ["local@client.test"]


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
    dump = process_uploaded_file(
        io.BytesIO(export_domain(domain, admin_user, include_assignments=True).content)
    )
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
    # The source had no assignment (as in older dumps): one is made over every row.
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
    dump = process_uploaded_file(
        io.BytesIO(export_domain(domain, admin_user, include_assignments=True).content)
    )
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
    # A message key, translated where it is shown.
    from core.generators import _note_text

    assert cycles[1].notes == Commitment.REOPENED_ON_IMPORT
    assert _note_text(cycles[1].notes, "fr").startswith("Rouvert à l'import")
    assert _note_text("Auditor delayed", "fr") == "Auditor delayed"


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


@pytest.mark.django_db
def test_exact_email_wins_and_case_alone_is_ambiguous(domain, admin_user):
    """Uniqueness is case-sensitive: never pick one of two accounts at random."""
    exact = User.objects.create(email="Bob@client.test", password="x")
    User.objects.create(email="bob@client.test", password="x")
    shouted = User.objects.create(email="BOB@client.test", password="x")
    Evidence.objects.create(name="Exact", folder=domain).owner.set([actor_of(exact)])
    Evidence.objects.create(name="Ambiguous", folder=domain).owner.set(
        [actor_of(shouted)]
    )
    dump = process_uploaded_file(
        io.BytesIO(export_domain(domain, admin_user, include_assignments=True).content)
    )
    domain.delete()
    shouted.delete()

    result = import_objects(
        dump, domain_name="Actor Imported", load_missing_libraries=True, user=admin_user
    )

    imported = Evidence.objects.filter(folder__name="Actor Imported")
    assert list(imported.get(name="Exact").owner.all()) == [actor_of(exact)]
    assert not imported.get(name="Ambiguous").owner.exists()
    assert result["unresolved_actors"] == ["BOB@client.test"]


@pytest.mark.django_db
def test_export_masks_actors_the_exporter_cannot_see(domain, admin_user):
    """As the API does: a reader of the domain alone does not see accounts, which
    live in the root folder, so their emails stay out of the dump."""
    reader = User.objects.create(email="reader@client.test", password="x")
    role = Role.objects.create(name="domain-reader")
    role.permissions.set(Permission.objects.filter(codename__startswith="view_"))
    RoleAssignment.objects.create(
        user=reader, role=role, folder=domain, is_recursive=True
    ).perimeter_folders.add(domain)
    alice = User.objects.create(email="alice@client.test", password="x")
    task = TaskTemplate.objects.create(
        name="Patch", folder=domain, task_date=date(2027, 3, 1)
    )
    task.assigned_to.set([actor_of(alice), actor_of(reader)])
    Commitment.objects.create(
        target=task,
        state="committed",
        committed_eta=date(2027, 3, 1),
        committed_by=actor_of(alice),
    )

    response = export_domain(domain, reader, include_assignments=True)

    dump = process_uploaded_file(io.BytesIO(response.content))
    (exported,) = [o for o in dump["objects"] if o["model"] == "core.tasktemplate"]
    assert sorted(exported["fields"]["assigned_to"], key=len) == [
        {},
        {"user": "reader@client.test"},
    ]
    assert exported["fields"]["commitments"][0]["committed_by"] == {}
    assert dump["meta"]["hidden_actors"] == 2
    assert b"alice@client.test" not in response.content
    # The importer is told, since nothing in the dump says who they were.
    domain.delete()
    result = import_objects(
        dump, domain_name="Actor Imported", load_missing_libraries=True, user=admin_user
    )
    assert result["hidden_actors"] == 2


@pytest.mark.django_db
def test_requirement_assignments_keep_their_rows_status_and_actors(
    domain, admin_user, framework
):
    """Without them a respondent saw every row and could edit a submitted one."""
    from core.models import RequirementAssignment

    rep1 = User.objects.create(email="rep1@client.test", password="x")
    rep2 = User.objects.create(email="rep2@client.test", password="x")
    audit = ComplianceAssessment.objects.create(
        name="Internal audit",
        framework=framework,
        perimeter=Perimeter.objects.create(name="Scope", folder=domain),
        folder=domain,
        field_visibility=build_initial_field_visibility(framework),
    )
    audit.create_requirement_assessments()
    rows = list(audit.requirement_assessments.order_by("requirement__urn"))
    half = len(rows) // 2
    for user, status, part in (
        (rep1, "submitted", rows[:half]),
        (rep2, "closed", rows[half:]),
    ):
        assignment = RequirementAssignment.objects.create(
            compliance_assessment=audit, folder=domain, status=status
        )
        assignment.actor.set([actor_of(user)])
        assignment.requirement_assessments.set(part)

    result = round_trip(domain, admin_user)

    imported = ComplianceAssessment.objects.get(folder__name="Actor Imported")
    restored = {
        a.actor.get(): a
        for a in imported.requirement_assignments.prefetch_related("actor")
    }
    assert set(restored) == {actor_of(rep1), actor_of(rep2)}
    assert restored[actor_of(rep1)].status == "submitted"
    assert restored[actor_of(rep2)].status == "closed"
    assert {
        ra.requirement.urn
        for ra in restored[actor_of(rep1)].requirement_assessments.all()
    } == {ra.requirement.urn for ra in rows[:half]}
    assert restored[actor_of(rep2)].requirement_assessments.count() == len(rows) - half
    assert all(
        ra.compliance_assessment == imported
        for a in restored.values()
        for ra in a.requirement_assessments.all()
    )
    assert result["unresolved_actors"] == []


def exported(domain, user):
    """The export's data.json, as an editable dict."""
    with zipfile.ZipFile(
        io.BytesIO(export_domain(domain, user, include_assignments=True).content)
    ) as zipf:
        return json.loads(zipf.read("data.json"))


def as_zip(dump: dict) -> io.BytesIO:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as zipf:
        zipf.writestr("data.json", json.dumps(dump))
    buffer.seek(0)
    return buffer


def task_commitments(dump: dict) -> list:
    (task,) = [o for o in dump["objects"] if o["model"] == "core.tasktemplate"]
    return task["fields"]["commitments"]


@pytest.fixture
def promised_task(domain):
    task = TaskTemplate.objects.create(
        name="Rotate keys", folder=domain, task_date=date(2027, 3, 1)
    )
    Commitment.objects.create(
        target=task, state="committed", committed_eta=date(2027, 3, 1)
    )
    return task


@pytest.mark.django_db
@pytest.mark.parametrize(
    "tamper",
    [
        lambda entries: entries[0].update(state="banana"),
        lambda entries: entries[0].update(committed_eta="next spring"),
        lambda entries: entries.append({"state": "in_negotiation", "is_current": True}),
    ],
    ids=["unknown state", "bad date", "two current cycles"],
)
def test_invalid_commitments_are_refused_before_anything_is_created(
    domain, admin_user, promised_task, tamper
):
    dump = exported(domain, admin_user)
    tamper(task_commitments(dump))
    domain.delete()

    with pytest.raises(ValidationError) as error:
        import_objects(
            dump, domain_name="Tampered", load_missing_libraries=True, user=admin_user
        )

    assert "commitments" in str(error.value)
    assert not Folder.objects.filter(name="Tampered").exists()


@pytest.mark.django_db
def test_commitment_values_are_stored_as_validated(domain, admin_user, promised_task):
    """Raw, the string "false" is truthy: two current cycles would hit the database."""
    dump = exported(domain, admin_user)
    entries = task_commitments(dump)
    entries.insert(0, {"state": "declined", "is_current": "false"})
    domain.delete()

    import_objects(
        dump, domain_name="Actor Imported", load_missing_libraries=True, user=admin_user
    )

    imported = TaskTemplate.objects.get(folder__name="Actor Imported")
    assert {(c.state, c.is_current) for c in imported.commitments.all()} == {
        ("declined", False),
        ("committed", True),
    }


@pytest.mark.django_db
def test_v2_dumps_still_import_and_newer_ones_are_refused(domain, admin_user):
    Evidence.objects.create(name="Kept", folder=domain)
    dump = exported(domain, admin_user)
    domain.delete()

    dump["meta"]["schema_version"] = 2
    import_objects(
        process_uploaded_file(as_zip(dump)),
        domain_name="From v2",
        load_missing_libraries=True,
        user=admin_user,
    )
    assert Evidence.objects.filter(folder__name="From v2", name="Kept").exists()

    dump["meta"]["schema_version"] = settings.SCHEMA_VERSION + 1
    with pytest.raises(DRFValidationError, match="backupGreaterVersionError"):
        process_uploaded_file(as_zip(dump))


def restore_queries(domain, count: int) -> int:
    """Queries of the two post-passes for `count` tasks, each with an assignee and
    two commitment cycles, one of them current."""
    from django.db import connection
    from django.test.utils import CaptureQueriesContext

    from serdes.domain_io import ActorResolver, restore_actor_links, restore_commitments

    User.objects.get_or_create(email="assignee@client.test")
    objects, ids = [], {}
    for i in range(count):
        task = TaskTemplate.objects.create(name=f"Task {count}-{i}", folder=domain)
        ids[f"t{count}-{i}"] = task.id
        objects.append(
            {
                "model": "core.tasktemplate",
                "id": f"t{count}-{i}",
                "fields": {
                    "assigned_to": [{"user": "assignee@client.test"}],
                    "commitments": [
                        {
                            "state": "committed",
                            "is_current": False,
                            "created_at": "2026-01-01T00:00:00+00:00",
                        },
                        {"state": "in_negotiation", "is_current": True},
                    ],
                },
            }
        )
    with CaptureQueriesContext(connection) as queries:
        actors = ActorResolver(ids)
        restore_actor_links(objects, ids, actors)
        restore_commitments(objects, ids, actors)
    return len(queries)


@pytest.mark.django_db
def test_restore_passes_do_not_query_per_object(domain):
    assert restore_queries(domain, 20) == restore_queries(domain, 5)


@pytest.mark.django_db
def test_restored_owners_are_in_the_audit_trail(domain, admin_user):
    """Written in bulk, the links send no m2m_changed: the log entries auditlog
    would have written come from the import, stamped with whoever imports."""
    from auditlog.context import set_actor
    from auditlog.models import LogEntry

    from core.models import AppliedControl

    alice = User.objects.create(email="alice@client.test", password="x")
    control = AppliedControl.objects.create(name="MFA", folder=domain)
    control.owner.set([actor_of(alice)])
    dump = process_uploaded_file(
        io.BytesIO(export_domain(domain, admin_user, include_assignments=True).content)
    )
    domain.delete()

    with set_actor(admin_user):
        import_objects(
            dump,
            domain_name="Actor Imported",
            load_missing_libraries=True,
            user=admin_user,
        )

    imported = AppliedControl.objects.get(folder__name="Actor Imported")
    (entry,) = LogEntry.objects.get_for_object(imported).filter(
        changes__has_key="owner"
    )
    assert entry.changes["owner"] == {
        "type": "m2m",
        "operation": "add",
        "objects": [str(actor_of(alice))],
    }
    assert entry.actor == admin_user
    assert entry.object_repr == str(imported)


@pytest.mark.django_db
def test_export_without_assignments_holds_the_objects_only(
    domain, admin_user, framework
):
    """A row is then what its serializer exports: nobody is named, and neither
    commitments nor requirement assignments travel."""
    from django.apps import apps

    from core.models import RequirementAssignment
    from serdes.utils import import_export_serializer_class

    alice = User.objects.create(email="alice@client.test", password="x")
    team = Team.objects.create(name="Blue Team", folder=Folder.get_root_folder())
    vendor = Entity.objects.create(name="Vendor", folder=domain)
    evidence = Evidence.objects.create(name="Policy", folder=domain)
    evidence.owner.set(
        [
            actor_of(alice),
            actor_of(admin_user),
            Actor.objects.get(team=team),
            Actor.objects.get(entity=vendor),
        ]
    )
    task = TaskTemplate.objects.create(
        name="Patch", folder=domain, task_date=date(2027, 3, 1)
    )
    task.assigned_to.set([actor_of(alice)])
    Commitment.objects.create(
        target=task,
        state="committed",
        committed_eta=date(2027, 3, 1),
        committed_by=actor_of(alice),
    )
    audit = ComplianceAssessment.objects.create(
        name="Internal audit",
        framework=framework,
        perimeter=Perimeter.objects.create(name="Scope", folder=domain),
        folder=domain,
        field_visibility=build_initial_field_visibility(framework),
    )
    audit.create_requirement_assessments()
    assignment = RequirementAssignment.objects.create(
        compliance_assessment=audit, folder=domain, status="submitted"
    )
    assignment.actor.set([actor_of(alice)])
    assignment.requirement_assessments.set(audit.requirement_assessments.all())

    content = export_domain(domain, admin_user).content

    with zipfile.ZipFile(io.BytesIO(content)) as zipf:
        raw = zipf.read("data.json")
    for name in (b"alice@client.test", admin_user.email.encode(), b"Blue Team"):
        assert name not in raw
    exported_objects = json.loads(raw)["objects"]
    assert "core.requirementassignment" not in {o["model"] for o in exported_objects}
    for obj in exported_objects:
        serializer = import_export_serializer_class(apps.get_model(obj["model"]))
        assert set(obj["fields"]) == set(serializer().fields), obj["model"]

    dump = process_uploaded_file(io.BytesIO(content))
    domain.delete()
    result = import_objects(
        dump, domain_name="Actor Imported", load_missing_libraries=True, user=admin_user
    )
    assert result["unresolved_actors"] == []
    assert result["hidden_actors"] == 0
    assert not Evidence.objects.get(folder__name="Actor Imported").owner.exists()
    imported = TaskTemplate.objects.get(folder__name="Actor Imported")
    assert not imported.assigned_to.exists()
    assert imported.commitment_state == Commitment.State.UNDEFINED
    imported_audit = ComplianceAssessment.objects.get(folder__name="Actor Imported")
    assert not imported_audit.requirement_assignments.exists()


@pytest.mark.django_db
def test_assignment_rights_are_needed_only_to_export_assignments(domain):
    reader = User.objects.create(email="reader@client.test", password="x")
    role = Role.objects.create(name="reader-without-assignments")
    role.permissions.set(
        Permission.objects.filter(codename__startswith="view_").exclude(
            codename__in=["view_commitment", "view_requirementassignment"]
        )
    )
    RoleAssignment.objects.create(
        user=reader, role=role, folder=domain, is_recursive=True
    ).perimeter_folders.add(domain)

    assert export_domain(domain, reader).status_code == 200
    with pytest.raises(PermissionDenied):
        export_domain(domain, reader, include_assignments=True)


@pytest.mark.django_db
@pytest.mark.parametrize(
    "query, named",
    [
        ("", False),
        ("?include_assignments=false", False),
        ("?include_assignments=true", True),
    ],
)
def test_export_endpoint_sends_assignments_only_on_request(
    domain, admin_user, query, named
):
    from rest_framework.test import APIClient

    alice = User.objects.create(email="alice@client.test", password="x")
    Evidence.objects.create(name="Policy", folder=domain).owner.set([actor_of(alice)])
    client = APIClient()
    client.force_authenticate(admin_user)

    response = client.get(f"/api/folders/{domain.id}/export/{query}")

    assert response.status_code == 200
    with zipfile.ZipFile(io.BytesIO(response.content)) as zipf:
        assert (b"alice@client.test" in zipf.read("data.json")) is named


@pytest.mark.django_db
def test_questionnaire_exported_without_assignments_comes_back_unassigned(
    domain, admin_user, framework
):
    from core.utils import UserGroupCodename, ensure_audit_assignment
    from tprm.services import create_enclave_audit

    rep = User.objects.create(
        email="rep@vendor.test", password="x", is_third_party=True
    )
    vendor = Entity.objects.create(name="Vendor", folder=domain)
    # The contact's record is exported, email included; its account link is not.
    Representative.objects.create(entity=vendor, email="rep@vendor.test", user=rep)
    assessment = EntityAssessment.objects.create(
        name="Vendor review", folder=domain, entity=vendor
    )
    assessment.representatives.set([rep])
    audit = create_enclave_audit(assessment, framework)
    audit.requirement_assignments.update(status="submitted")

    dump = process_uploaded_file(io.BytesIO(export_domain(domain, admin_user).content))
    domain.delete()
    import_objects(
        dump, domain_name="Actor Imported", load_missing_libraries=True, user=admin_user
    )

    imported = EntityAssessment.objects.get(name="Vendor review")
    imported_audit = imported.compliance_assessment
    assert imported_audit.folder.content_type == Folder.ContentType.ENCLAVE
    assert not imported.representatives.exists()
    assert Representative.objects.get(email="rep@vendor.test").user is None
    assert not rep.user_groups.filter(
        name=UserGroupCodename.THIRD_PARTY_RESPONDENT
    ).exists()
    assert not imported_audit.requirement_assignments.exists()
    # Set up again, the representative starts a new round on the whole questionnaire.
    imported.representatives.set([rep])
    assignment = ensure_audit_assignment(imported_audit)
    assert assignment.status == "draft"
    assert (
        assignment.requirement_assessments.count()
        == imported_audit.requirement_assessments.count()
        > 0
    )


@pytest.mark.django_db
@pytest.mark.parametrize("case", ["no workspace", "workspace in another domain"])
def test_assignment_follows_its_questionnaire_into_the_workspace(
    domain, admin_user, framework, case
):
    """Neither dump carries the workspace, so the import makes one: an assignment
    left in the domain folder is out of the respondent's reach."""
    from core.models import RequirementAssignment
    from tprm.services import create_enclave_audit

    rep = User.objects.create(
        email="rep@vendor.test", password="x", is_third_party=True
    )
    scope = Perimeter.objects.create(name="Scope", folder=domain)
    home = domain
    if case == "workspace in another domain":
        # Reached through its perimeter, which is in the exported domain.
        home = Folder.objects.create(
            name="Elsewhere",
            parent_folder=Folder.get_root_folder(),
            content_type=Folder.ContentType.DOMAIN,
        )
    assessment = EntityAssessment.objects.create(
        name="Vendor review",
        folder=home,
        perimeter=scope,
        entity=Entity.objects.create(name="Vendor", folder=home),
    )
    assessment.representatives.set([rep])
    audit = create_enclave_audit(assessment, framework)
    if case == "no workspace":
        workspace = audit.folder
        ComplianceAssessment.objects.filter(pk=audit.pk).update(folder=domain)
        audit.requirement_assessments.update(folder=domain)
        audit.requirement_assignments.update(folder=domain)
        workspace.delete()

    dump = process_uploaded_file(
        io.BytesIO(export_domain(domain, admin_user, include_assignments=True).content)
    )
    assert not [o for o in dump["objects"] if o["model"] == "iam.folder"]
    import_objects(
        dump, domain_name="Actor Imported", load_missing_libraries=True, user=admin_user
    )

    imported = (
        EntityAssessment.objects.exclude(pk=assessment.pk).get().compliance_assessment
    )
    assert imported.folder.content_type == Folder.ContentType.ENCLAVE
    assignment = imported.requirement_assignments.get()
    assert assignment.folder == imported.folder
    assert assignment.id in RoleAssignment.get_viewable_object_ids(
        rep, RequirementAssignment
    )
