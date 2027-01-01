"""License seats enforced through the API: editor rights granted by group
membership or by a role change, and active service accounts."""

import pytest
from django.contrib.auth.models import Permission
from django.test import override_settings

from core.models import Framework, RequirementNode, Team
from enterprise_core import license
from global_settings.models import GlobalSettings
from global_settings.utils import clear_feature_flags_cache
from iam.models import Folder, Role, RoleAssignment, User, UserGroup

SA_ENDPOINT = "/api/iam/service-accounts/"


def _fail_scan():
    raise AssertionError("editor scan should be skipped")


@pytest.mark.django_db
class TestUserGroupSeatCheck:
    """Joining a group that grants write rights takes a seat. The admin
    fixture already holds one."""

    def _join_analysts(self, admin_client, domain, user):
        analysts = UserGroup.objects.get(folder=domain, name="BI-UG-ANA")
        return admin_client.patch(
            f"/api/users/{user.id}/",
            {"user_groups": [str(analysts.id)]},
            format="json",
        )

    def test_refused_when_seats_are_used_up(self, admin_client, domain):
        user = User.objects.create_user("new@ee-tests.com")

        with override_settings(LICENSE_SEATS=1):
            response = self._join_analysts(admin_client, domain, user)

        assert response.status_code == 400
        assert "errorLicenseSeatsExceeded" in str(response.json())
        assert not user.user_groups.exists()

    def test_unlimited_license_skips_the_editor_scan(
        self, admin_client, domain, monkeypatch
    ):
        user = User.objects.create_user("new@ee-tests.com")
        monkeypatch.setattr("enterprise_core.serializers.get_editors", _fail_scan)

        with override_settings(LICENSE_SEATS=1000):
            response = self._join_analysts(admin_client, domain, user)

        assert response.status_code == 200, response.content
        assert user.user_groups.filter(folder=domain).exists()

    def test_one_editor_scan_for_all_submitted_groups(
        self, admin_client, domain, monkeypatch
    ):
        other = Folder.objects.create(
            parent_folder=Folder.get_root_folder(),
            name="EE other domain",
            content_type=Folder.ContentType.DOMAIN,
            create_iam_groups=True,
        )
        Folder.create_default_ug_and_ra(other)
        analysts = UserGroup.objects.filter(
            folder__in=[domain, other], name="BI-UG-ANA"
        )
        user = User.objects.create_user("new@ee-tests.com")
        scans = []

        def counted_scan():
            scans.append(1)
            return license.get_editors()

        monkeypatch.setattr("enterprise_core.serializers.get_editors", counted_scan)

        # Two seats, for the admin and the new user: in reach, so checked.
        with override_settings(LICENSE_SEATS=2):
            response = admin_client.patch(
                f"/api/users/{user.id}/",
                {"user_groups": [str(group.id) for group in analysts]},
                format="json",
            )

        assert response.status_code == 200, response.content
        assert len(scans) == 1


@pytest.mark.django_db
class TestThirdPartySeatCheck:
    """Existing third-party users hold no seat, so echoing their respondent
    groups while changing another field is allowed when seats are full."""

    def _respondent(self, admin_client, domain):
        entity = admin_client.post(
            "/api/entities/",
            {"name": "Vendor", "folder": str(domain.id)},
            format="json",
        ).json()
        admin_client.post(
            "/api/representatives/",
            {
                "entity": entity["id"],
                "email": "contact@vendor.test",
                "create_user": True,
            },
            format="json",
        )
        vendor = User.objects.get(email="contact@vendor.test")
        framework = Framework.objects.create(name="Questionnaire", folder=domain)
        RequirementNode.objects.create(
            name="Requirement",
            urn="urn:test:third-party-seat:requirement",
            ref_id="R.1",
            framework=framework,
            assessable=True,
            folder=domain,
        )
        response = admin_client.post(
            "/api/entity-assessments/",
            {
                "name": "Q1",
                "folder": str(domain.id),
                "entity": entity["id"],
                "create_audit": True,
                "framework": str(framework.id),
                "representatives": [str(vendor.id)],
            },
            format="json",
        )
        assert response.status_code == 201, response.content
        return vendor, UserGroup.objects.get(user=vendor, name="BI-UG-TPR")

    def test_update_allowed_when_seats_are_used_up(self, admin_client, domain):
        vendor, respondents = self._respondent(admin_client, domain)

        with override_settings(LICENSE_SEATS=1):
            editors_before = license.get_editors().count()
            assert editors_before == 1
            response = admin_client.patch(
                f"/api/users/{vendor.id}/",
                {
                    "email": "updated@vendor.test",
                    "user_groups": [str(respondents.id)],
                },
                format="json",
            )

        assert response.status_code == 200, response.content
        vendor.refresh_from_db()
        assert vendor.email == "updated@vendor.test"
        assert list(vendor.user_groups.values_list("pk", flat=True)) == [respondents.id]
        assert license.get_editors().count() == editors_before


@pytest.mark.django_db
class TestRoleSeatCheck:
    """Adding write permissions to a role turns its holders into editors."""

    def _readers_role(self, domain):
        role = Role.objects.create(name="custom readers")
        role.permissions.set(Permission.objects.filter(codename="view_asset"))
        group = UserGroup.objects.create(name="custom readers", folder=domain)
        group.user_set.add(User.objects.create_user("reader@ee-tests.com"))
        assignment = RoleAssignment.objects.create(
            user_group=group, role=role, folder=domain, is_recursive=True
        )
        assignment.perimeter_folders.add(domain)
        return role

    def _grant_write(self, admin_client, role):
        permission_ids = list(
            Permission.objects.filter(
                codename__in=["view_asset", "add_asset"]
            ).values_list("id", flat=True)
        )
        return admin_client.patch(
            f"/api/roles/{role.id}/", {"permissions": permission_ids}, format="json"
        )

    def test_refused_when_it_exceeds_seats(self, admin_client, domain):
        role = self._readers_role(domain)

        with override_settings(LICENSE_SEATS=1):
            response = self._grant_write(admin_client, role)

        assert response.status_code == 400
        assert "errorLicenseSeatsExceeded" in str(response.json())
        assert not role.permissions.filter(codename="add_asset").exists()

    def test_unlimited_license_skips_the_editor_scan(
        self, admin_client, domain, monkeypatch
    ):
        role = self._readers_role(domain)
        monkeypatch.setattr("enterprise_core.views.get_editors", _fail_scan)

        with override_settings(LICENSE_SEATS=1000):
            response = self._grant_write(admin_client, role)

        assert response.status_code == 200, response.content
        assert role.permissions.filter(codename="add_asset").exists()


@pytest.mark.django_db
class TestTeamSeatCheck:
    """Everyone in a team gets the team's user groups, so putting people in a
    team whose groups give write rights takes their seats. The admin holds one."""

    def _analysts(self, domain):
        return UserGroup.objects.get(folder=domain, name="BI-UG-ANA")

    def test_new_team_refused_when_seats_are_used_up(self, admin_client, domain):
        user = User.objects.create_user("new@ee-tests.com")

        with override_settings(LICENSE_SEATS=1):
            response = admin_client.post(
                "/api/teams/",
                {
                    "name": "analysts",
                    "folder": str(domain.id),
                    "members": [str(user.id)],
                    "user_groups": [str(self._analysts(domain).id)],
                },
                format="json",
            )

        assert response.status_code == 400
        assert "errorLicenseSeatsExceeded" in str(response.json())
        assert not Team.objects.filter(name="analysts").exists()

    def test_joining_a_team_refused_when_seats_are_used_up(self, admin_client, domain):
        user = User.objects.create_user("new@ee-tests.com")
        team = Team.objects.create(name="analysts", folder=domain)
        team.user_groups.add(self._analysts(domain))

        with override_settings(LICENSE_SEATS=1):
            response = admin_client.patch(
                f"/api/teams/{team.id}/", {"members": [str(user.id)]}, format="json"
            )

        assert response.status_code == 400
        assert "errorLicenseSeatsExceeded" in str(response.json())
        assert not team.members.exists()

    def test_assigning_from_the_group_refused_when_seats_are_used_up(
        self, admin_client, domain
    ):
        """The same write, started from the user group's add-members."""
        user = User.objects.create_user("new@ee-tests.com")
        team = Team.objects.create(name="analysts", folder=domain)
        team.members.add(user)
        analysts = self._analysts(domain)

        with override_settings(LICENSE_SEATS=1):
            response = admin_client.post(
                f"/api/user-groups/{analysts.id}/add-members/",
                {"teams": [str(team.id)]},
                format="json",
            )

        assert response.status_code == 400
        assert response.json() == {"error": "errorLicenseSeatsExceeded"}
        assert not team.user_groups.exists()

    def test_read_only_groups_take_no_seat(self, admin_client, domain):
        user = User.objects.create_user("new@ee-tests.com")
        readers = UserGroup.objects.get(folder=domain, name="BI-UG-AUD")

        with override_settings(LICENSE_SEATS=1):
            response = admin_client.post(
                "/api/teams/",
                {
                    "name": "readers",
                    "folder": str(domain.id),
                    "members": [str(user.id)],
                    "user_groups": [str(readers.id)],
                },
                format="json",
            )

        assert response.status_code == 201, response.content

    def test_unlimited_license_skips_the_editor_scan(
        self, admin_client, domain, monkeypatch
    ):
        user = User.objects.create_user("new@ee-tests.com")
        monkeypatch.setattr("enterprise_core.serializers.get_editors", _fail_scan)

        with override_settings(LICENSE_SEATS=1000):
            response = admin_client.post(
                "/api/teams/",
                {
                    "name": "analysts",
                    "folder": str(domain.id),
                    "members": [str(user.id)],
                    "user_groups": [str(self._analysts(domain).id)],
                },
                format="json",
            )

        assert response.status_code == 201, response.content


@pytest.mark.django_db
class TestReactivationSeatCheck:
    """A deactivated user holds no seat, so rights can reach one while seats
    are full. They take their seat when the user is reactivated. The admin
    fixture already holds one."""

    def _analysts(self, domain):
        return UserGroup.objects.get(folder=domain, name="BI-UG-ANA")

    def _reactivate(self, admin_client, user):
        return admin_client.patch(
            f"/api/users/{user.id}/", {"is_active": True}, format="json"
        )

    def test_team_rights_refused_when_seats_are_used_up(self, admin_client, domain):
        user = User.objects.create_user("off@ee-tests.com", is_active=False)
        team = Team.objects.create(name="analysts", folder=domain)
        team.user_groups.add(self._analysts(domain))

        with override_settings(LICENSE_SEATS=1):
            joined = admin_client.patch(
                f"/api/teams/{team.id}/", {"members": [str(user.id)]}, format="json"
            )
            response = self._reactivate(admin_client, user)

        assert joined.status_code == 200, joined.content
        assert response.status_code == 400
        assert "errorLicenseSeatsExceeded" in str(response.json())
        user.refresh_from_db()
        assert not user.is_active

    def test_direct_rights_refused_when_seats_are_used_up(self, admin_client, domain):
        user = User.objects.create_user("off@ee-tests.com", is_active=False)
        self._analysts(domain).user_set.add(user)

        with override_settings(LICENSE_SEATS=1):
            response = self._reactivate(admin_client, user)

        assert response.status_code == 400
        assert "errorLicenseSeatsExceeded" in str(response.json())
        user.refresh_from_db()
        assert not user.is_active

    def test_read_only_rights_take_no_seat(self, admin_client, domain):
        user = User.objects.create_user("off@ee-tests.com", is_active=False)
        team = Team.objects.create(name="readers", folder=domain)
        team.user_groups.add(UserGroup.objects.get(folder=domain, name="BI-UG-AUD"))
        team.members.add(user)

        with override_settings(LICENSE_SEATS=1):
            response = self._reactivate(admin_client, user)

        assert response.status_code == 200, response.content
        user.refresh_from_db()
        assert user.is_active

    def test_unlimited_license_skips_the_editor_scan(
        self, admin_client, domain, monkeypatch
    ):
        user = User.objects.create_user("off@ee-tests.com", is_active=False)
        self._analysts(domain).user_set.add(user)
        monkeypatch.setattr("enterprise_core.serializers.get_editors", _fail_scan)

        with override_settings(LICENSE_SEATS=1000):
            response = self._reactivate(admin_client, user)

        assert response.status_code == 200, response.content


@pytest.fixture
def service_accounts_enabled(app_config):
    flags, _ = GlobalSettings.objects.get_or_create(
        name=GlobalSettings.Names.FEATURE_FLAGS
    )
    flags.value = {**(flags.value or {}), "service_accounts": True}
    flags.save()
    # Direct ORM write: bypasses the serializer, the single invalidation point.
    clear_feature_flags_cache()


def _create_sa(admin_client, domain, name):
    return admin_client.post(
        SA_ENDPOINT,
        {
            "name": name,
            "permissions": list(
                Permission.objects.filter(codename="view_folder").values_list(
                    "id", flat=True
                )
            ),
            "folders": [str(domain.id)],
        },
        format="json",
    )


@pytest.fixture
def one_seat(settings):
    settings.LICENSE_SEATS = 1


@pytest.mark.django_db
@pytest.mark.usefixtures("service_accounts_enabled", "one_seat")
class TestServiceAccountSeatQuota:
    """At most one active service account per licensed seat."""

    def test_create_blocked_at_quota(self, admin_client, domain):
        assert _create_sa(admin_client, domain, "only-bot").status_code == 201

        response = _create_sa(admin_client, domain, "one-too-many")

        assert response.status_code == 400
        assert response.json()["error"] == ["errorServiceAccountSeatsExceeded"]

    def test_deactivation_frees_the_slot_and_reactivation_is_gated(
        self, admin_client, domain
    ):
        first = _create_sa(admin_client, domain, "first-bot").json()
        # deactivating is always allowed, and frees the slot
        response = admin_client.patch(
            f"{SA_ENDPOINT}{first['id']}/", {"is_active": False}, format="json"
        )
        assert response.status_code == 200

        assert _create_sa(admin_client, domain, "second-bot").status_code == 201

        # the slot is taken again: reactivating the first is refused
        response = admin_client.patch(
            f"{SA_ENDPOINT}{first['id']}/", {"is_active": True}, format="json"
        )
        assert response.status_code == 400
        assert response.json()["error"] == ["errorServiceAccountSeatsExceeded"]

        # updates that do not activate stay allowed on the inactive account
        response = admin_client.patch(
            f"{SA_ENDPOINT}{first['id']}/",
            {"description": "still editable"},
            format="json",
        )
        assert response.status_code == 200, response.content

    def test_service_account_users_hold_no_seat(self, admin_client, domain):
        from enterprise_core.license import get_editors
        from iam.models import ServiceAccount

        payload = _create_sa(admin_client, domain, "reporter").json()

        assert ServiceAccount.objects.get(id=payload["id"]).user not in get_editors()
