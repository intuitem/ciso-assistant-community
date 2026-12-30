from pathlib import Path

import pytest
from core.models import LoadedLibrary, Preset, QuickForm, StoredLibrary
from core.startup import seed_feature_flag_defaults
from django.contrib.auth.models import Permission
from django.db import DatabaseError, transaction
from global_settings.models import GlobalSettings
from global_settings.utils import clear_feature_flags_cache
from iam.models import Folder, Role, RoleAssignment, User, UserGroup
from rest_framework.test import APIClient

from library import starters
from library.starters import STARTERS

URL = "/api/settings/feature-flags/"
SHIPPED = (
    "preset-security-in-projects",
    "quick-form-app-qualification",
    "quick-form-vendor-tiering",
    "quick-form-vendor-tiering-ebios-rm",
    "quick-form-dpia",
    "quick-form-pre-dpia-screening",
)
FORMS = {"app-qualification", "vendor-tiering", "dpia", "pre-dpia-screening"}


@pytest.fixture
def flags(db, monkeypatch):
    """Every module off and no form loaded, but the libraries in store."""
    # As shipped: the test setup empties it.
    monkeypatch.setattr(starters, "STARTERS", STARTERS)
    QuickForm.objects.all().delete()
    libraries = Path(__file__).parents[1] / "libraries"
    for name in SHIPPED:
        StoredLibrary.store_library_file(libraries / f"{name}.yaml")
    LoadedLibrary.objects.filter(
        urn__in=[f"urn:intuitem:risk:library:{form}" for form in FORMS]
    ).delete()
    row, _ = GlobalSettings.objects.get_or_create(name="feature-flags")
    row.value = {"project_management": False, "tprm": False, "dpias": False}
    row.save()
    clear_feature_flags_cache()
    return row


def loaded():
    return set(QuickForm.objects.values_list("ref_id", flat=True))


def client_of(user):
    client = APIClient()
    client.force_authenticate(user)
    return client


def admin():
    user = User.objects.create_user(email="flags-admin@test.local")
    UserGroup.objects.get(name="BI-UG-ADM").user_set.add(user)
    return client_of(user)


def turn(client, **flags):
    res = client.put(URL, flags, format="json")
    assert res.status_code == 200, res.content


def test_turning_a_module_on_loads_its_forms(flags):
    client = admin()
    turn(client, project_management=True, tprm=False)
    assert loaded() == {"app-qualification"}
    # Its steps come along: an analyst could not install them.
    preset = Preset.objects.get(urn__endswith="security-in-projects")
    # Journeys sends to the projects instead of starting it on its own.
    assert preset.for_projects
    turn(client, tprm=True, dpias=True)
    assert loaded() == FORMS


def test_a_form_removed_later_stays_removed(flags):
    client = admin()
    turn(client, tprm=True)
    LoadedLibrary.objects.get(urn__endswith=":vendor-tiering").delete()
    turn(client, tprm=True, incidents=False)
    seed_feature_flag_defaults()
    assert loaded() == set()


def test_who_may_not_load_libraries_loads_nothing(flags):
    user = User.objects.create_user(email="flags-only@test.local")
    role = Role.objects.create(name="flags only")
    role.permissions.set(
        Permission.objects.filter(
            codename__in=["view_globalsettings", "change_globalsettings"]
        )
    )
    root = Folder.get_root_folder()
    grant = RoleAssignment.objects.create(
        user=user, role=role, folder=root, is_recursive=True
    )
    grant.perimeter_folders.add(root)
    turn(client_of(user), project_management=True, tprm=True)
    flags.refresh_from_db()
    assert flags.value["project_management"] is True
    assert loaded() == set()


def test_a_new_install_starts_with_the_forms_of_its_modules(flags):
    # An upgrade: some flags are known, the missing ones are filled in.
    flags.value = {"incidents": True}
    flags.save()
    seed_feature_flag_defaults()
    assert loaded() == set()
    # A new install: none is. Third party is on by default, the others are not.
    flags.value = {}
    flags.save()
    seed_feature_flag_defaults()
    assert loaded() == {"vendor-tiering"}


def test_a_form_that_cannot_be_loaded_does_not_block_the_flag(flags):
    StoredLibrary.objects.filter(urn__endswith=":vendor-tiering").update(
        content={"quick_forms": "broken"}
    )
    turn(admin(), tprm=True)
    flags.refresh_from_db()
    assert flags.value["tprm"] is True
    assert loaded() == set()


def test_a_database_error_only_undoes_the_load(flags, monkeypatch):
    def fail(self):
        # As a failed `save()` does.
        with transaction.mark_for_rollback_on_error():
            raise DatabaseError("disk full")

    monkeypatch.setattr(StoredLibrary, "load", fail)
    with transaction.atomic():
        starters.load_starters({}, {"tprm": True})
        flags.value = {"tprm": True}
        flags.save()
    flags.refresh_from_db()
    assert flags.value == {"tprm": True}
