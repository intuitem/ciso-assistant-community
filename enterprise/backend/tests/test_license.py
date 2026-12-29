"""Editor counting and the license fields of the instance status."""

from datetime import datetime, timedelta, timezone
from io import StringIO

import pytest
from django.contrib.auth.models import Permission
from django.core.management import call_command
from django.test import override_settings
from prometheus_client import REGISTRY
from rest_framework.test import APIRequestFactory

from enterprise_core import instance_status, permissions, views
from enterprise_core.license import (
    check_restored_seats,
    effective_expiration,
    get_editors,
    grace_period,
    seat_limit_reachable,
)
from iam.models import Role, RoleAssignment, User

READ = ["view_folder", "view_asset", "view_appliedcontrol"]
WRITE = READ + ["add_asset", "change_asset", "delete_asset"]


def _user_with(email, folder, codenames, **extra):
    user = User.objects.create_user(email=email, password="password", **extra)
    role = Role.objects.create(name=f"role of {email}")
    role.permissions.set(Permission.objects.filter(codename__in=codenames))
    assignment = RoleAssignment.objects.create(
        user=user, role=role, folder=folder, is_recursive=True
    )
    assignment.perimeter_folders.add(folder)
    return user


@pytest.mark.django_db
class TestEditors:
    def test_reader_is_not_editor(self, domain):
        user = _user_with("reader@ee-tests.com", domain, READ)

        assert user not in get_editors()

    def test_writer_is_editor(self, domain):
        user = _user_with("writer@ee-tests.com", domain, WRITE)

        assert list(get_editors()) == [user]

    def test_non_seat_permissions_do_not_make_an_editor(self, domain):
        user = _user_with(
            "notified@ee-tests.com",
            domain,
            READ + ["change_notification", "delete_notification"],
        )

        assert user not in get_editors()

    def test_third_parties_hold_no_seat(self, domain):
        _user_with("vendor@ee-tests.com", domain, WRITE, is_third_party=True)

        assert not get_editors().exists()


@pytest.mark.django_db
class TestSeatLimit:
    def test_seat_limit_reachable_counts_seat_eligible_users(self):
        """Seat checks are skipped below this bound, so it must count every
        user get_editors() could return, and only those."""
        User.objects.create_user(email="a@ee-tests.com", password="password")
        User.objects.create_user(email="b@ee-tests.com", password="password")
        User.objects.create_user(
            email="tp@ee-tests.com", password="password", is_third_party=True
        )
        inactive = User.objects.create_user(
            email="gone@ee-tests.com", password="password"
        )
        inactive.is_active = False
        inactive.save()

        assert seat_limit_reachable(1)
        assert seat_limit_reachable(2)
        assert not seat_limit_reachable(3)

    def test_restored_backup_may_not_exceed_seats(self, domain):
        _user_with("w1@ee-tests.com", domain, WRITE)
        _user_with("w2@ee-tests.com", domain, WRITE)

        with override_settings(LICENSE_SEATS=1):
            assert check_restored_seats() == "errorLicenseSeatsExceeded"
        with override_settings(LICENSE_SEATS=2):
            assert check_restored_seats() is None

    def test_restore_check_skips_the_scan_below_reach(self, domain, monkeypatch):
        _user_with("w1@ee-tests.com", domain, WRITE)

        def scan():
            raise AssertionError("editor scan should be skipped")

        monkeypatch.setattr("enterprise_core.license.get_editors", scan)
        with override_settings(LICENSE_SEATS=1000):
            assert check_restored_seats() is None


@pytest.mark.django_db
class TestInstanceStatus:
    def test_status_line_ends_with_license_fields(self, domain):
        _user_with("writer@ee-tests.com", domain, WRITE)
        out = StringIO()

        with override_settings(LICENSE_SEATS=5, LICENSE_EXPIRATION="2027-08-29"):
            call_command("status", stdout=out)

        line = out.getvalue().strip()
        assert line.endswith(" seats=5 editors=1 expiration=2027-08-29")

    def test_metrics_publish_license_gauges(self, domain):
        _user_with("writer@ee-tests.com", domain, WRITE)

        with override_settings(LICENSE_SEATS=5, LICENSE_EXPIRATION="2027-08-29"):
            instance_status.update_metrics()

        expected_ts = datetime(2027, 8, 29, tzinfo=timezone.utc).timestamp()
        assert REGISTRY.get_sample_value("ciso_assistant_nb_seats") == 5
        assert REGISTRY.get_sample_value("ciso_assistant_nb_editors") == 1
        assert (
            REGISTRY.get_sample_value("ciso_assistant_license_expiration")
            == expected_ts
        )

    def test_unset_expiration_is_published_as_minus_one(self):
        with override_settings(LICENSE_EXPIRATION="unset"):
            instance_status.update_metrics()

        assert REGISTRY.get_sample_value("ciso_assistant_license_expiration") == -1


EXPIRATION = datetime(2026, 1, 31)


class TestGracePeriod:
    @pytest.mark.parametrize(
        "configured, expected_days",
        [(30, 30), (10, 10), (0, 0), (60, 30), (-5, 0)],
    )
    def test_grace_period_is_capped(self, configured, expected_days):
        with override_settings(LICENSE_GRACE_PERIOD_DAYS=configured):
            assert grace_period() == timedelta(days=expected_days)

    def test_effective_expiration_adds_the_grace_period(self):
        with override_settings(LICENSE_GRACE_PERIOD_DAYS=10):
            # End of the expiration day, then ten days of grace
            assert effective_expiration(EXPIRATION) == datetime(2026, 2, 11)


@pytest.mark.django_db
class TestGracePeriodEnforcement:
    """Writes pass until the grace period ends; the status tells the two
    phases apart."""

    def _at(self, monkeypatch, now):
        class FrozenDatetime(datetime):
            @classmethod
            def now(cls, tz=None):
                return now

        monkeypatch.setattr(permissions, "datetime", FrozenDatetime)
        monkeypatch.setattr(views, "datetime", FrozenDatetime)

    @pytest.fixture(autouse=True)
    def _license(self, monkeypatch):
        monkeypatch.setenv("LICENSE_EXPIRATION", "2026-01-31")
        with override_settings(
            LICENSE_EXPIRATION="2026-01-31", LICENSE_GRACE_PERIOD_DAYS=10
        ):
            yield

    def _write_allowed(self):
        request = APIRequestFactory().post("/")
        return permissions.LicensePermission().has_permission(request, None)

    def test_before_expiration(self, monkeypatch, admin_client):
        self._at(monkeypatch, datetime(2026, 1, 31, 12))

        assert self._write_allowed()
        assert admin_client.get("/api/license-status/").json() == {
            "status": "active",
            # Counted to the expiration date, not to the end of the grace period
            "days_left": 0,
            "in_grace_period": False,
        }

    def test_countdown_before_expiration_ignores_the_grace_period(
        self, monkeypatch, admin_client
    ):
        """The renewal warning is driven by days_left: it must reach the
        notification threshold before the license expires."""
        self._at(monkeypatch, datetime(2026, 1, 25, 12))

        assert admin_client.get("/api/license-status/").json() == {
            "status": "active",
            "days_left": 6,
            "in_grace_period": False,
        }

    def test_during_grace_period(self, monkeypatch, admin_client):
        self._at(monkeypatch, datetime(2026, 2, 5, 12))

        assert self._write_allowed()
        assert admin_client.get("/api/license-status/").json() == {
            "status": "active",
            "days_left": 5,
            "in_grace_period": True,
            "grace_period_end": "2026-02-10",
        }

    def test_after_grace_period(self, monkeypatch, admin_client):
        self._at(monkeypatch, datetime(2026, 2, 11, 12))

        assert not self._write_allowed()
        assert admin_client.get("/api/license-status/").json() == {
            "status": "expired",
            "days_expired": 0,
        }

    def test_cap_applies_to_enforcement(self, monkeypatch):
        with override_settings(LICENSE_GRACE_PERIOD_DAYS=60):
            self._at(monkeypatch, datetime(2026, 3, 2, 23))
            assert self._write_allowed()
            self._at(monkeypatch, datetime(2026, 3, 3, 1))
            assert not self._write_allowed()
