from datetime import datetime, timedelta

import structlog
from django.conf import settings
from django.contrib.auth.models import Permission
from django.db.models import Q, QuerySet

from iam.models import RoleAssignment, User

logger = structlog.get_logger(__name__)

# A license stays valid through the end of its expiration day, so one day is
# added to the configured expiration date.
LICENSE_EXPIRATION_DAY = timedelta(days=1)

# Upper bound of the grace period, whatever LICENSE_GRACE_PERIOD_DAYS says.
MAX_GRACE_PERIOD_DAYS = 30

# Permissions that grant write access but do not consume a license seat
NON_SEAT_PERMISSIONS = {
    "change_validationflow",
    "add_chatsession",
    "change_chatsession",
    "delete_chatsession",
    "change_notification",
    "delete_notification",
}


def grace_period() -> timedelta:
    """The configured grace period, kept within 0 to MAX_GRACE_PERIOD_DAYS days."""
    days = min(max(settings.LICENSE_GRACE_PERIOD_DAYS, 0), MAX_GRACE_PERIOD_DAYS)
    return timedelta(days=days)


def nominal_expiration(expiration_date: datetime) -> datetime:
    """Return the end of the expiration day, when the grace period starts."""
    return expiration_date + LICENSE_EXPIRATION_DAY


def effective_expiration(expiration_date: datetime) -> datetime:
    """Return the moment write operations stop being allowed: the end of the
    grace period. Single source of truth shared by license enforcement
    (permissions) and status reporting (views)."""
    return nominal_expiration(expiration_date) + grace_period()


def seat_permissions() -> QuerySet[Permission]:
    """The permissions that make their holder an editor, taking a seat: every
    write permission but NON_SEAT_PERMISSIONS."""
    return Permission.objects.filter(
        Q(codename__startswith="add_")
        | Q(codename__startswith="change_")
        | Q(codename__startswith="delete_")
    ).exclude(codename__in=NON_SEAT_PERMISSIONS)


def get_editors() -> QuerySet[User]:
    return (
        RoleAssignment.users_with_permission_anywhere(seat_permissions())
        .exclude(service_account__isnull=False)
        .filter(is_third_party=False)
    )


def seat_limit_reachable(seats: int) -> bool:
    """Whether the editor count could reach `seats`.

    Editors are drawn from these users only (same filters as get_editors), so
    while they number fewer than `seats` no seat check can fail and its per-user
    scan can be skipped. Unlimited licenses are issued with more seats than
    users: for them every seat check costs this one COUNT."""
    return (
        User.objects.exclude(service_account__isnull=False)
        .filter(is_active=True, is_third_party=False)
        .count()
        >= seats
    )


def check_restored_seats() -> str | None:
    """Backup restore validator (settings.BACKUP_RESTORE_VALIDATORS): a restored
    backup may not hold more editors than the license allows."""
    seats = settings.LICENSE_SEATS
    if not seat_limit_reachable(seats):
        return None
    editor_count = get_editors().count()
    if editor_count > seats:
        logger.error(
            "Backup exceeds license seats",
            editor_count=editor_count,
            license_seats=seats,
        )
        return "errorLicenseSeatsExceeded"
    return None
