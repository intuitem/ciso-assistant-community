"""Failed logins are recorded: a log line, and a LOGIN_FAILED audit entry.
A first second factor ends the logins made without it."""

import structlog
from allauth.mfa.models import Authenticator
from allauth.mfa.signals import authenticator_added
from auditlog.models import LogEntry
from django.contrib.auth import SESSION_KEY, get_user_model
from django.contrib.auth.signals import user_login_failed
from django.contrib.contenttypes.models import ContentType
from django.contrib.sessions.models import Session
from django.dispatch import receiver
from django.utils import timezone
from knox import crypto

from core.custom_middleware import resolve_client_ip

logger = structlog.get_logger(__name__)

# Audit log action of a failed login, after django-auditlog's own (0 to 3).
LOGIN_FAILED_ACTION = 4
# A file export (backup, table, report), logged by core.custom_middleware.
EXPORT_ACTION = 5


@receiver(user_login_failed)
def record_failed_login(sender, credentials, request=None, **kwargs):
    # allauth passes the email as "email", other callers of authenticate() as
    # "username".
    username = credentials.get("email") or credentials.get("username")
    if username is None:
        return
    remote_addr = resolve_client_ip(request)

    logger.info("Failed login attempt", remote_addr=remote_addr, username=username)

    LogEntry.objects.create(
        action=LOGIN_FAILED_ACTION,
        content_type=ContentType.objects.get_for_model(get_user_model()),
        object_repr=username,
        remote_addr=remote_addr,
        additional_data={"username": username},
    )


@receiver(authenticator_added)
def end_logins_made_before_mfa(sender, request, user, authenticator, **kwargs):
    from iam.views import _revoke_login_tokens

    recovery_codes = Authenticator.Type.RECOVERY_CODES
    if (
        authenticator.type == recovery_codes
        or Authenticator.objects.filter(user=user)
        .exclude(type=recovery_codes)
        .exclude(pk=authenticator.pk)
        .exists()
    ):
        return
    # A session that confirmed the password just before could still remove the
    # factor or read its recovery codes. Sessions are not indexed by user.
    sessions = Session.objects.filter(expire_date__gt=timezone.now())
    for session in sessions.exclude(pk=request.session.session_key).iterator():
        if session.get_decoded().get(SESSION_KEY) == str(user.pk):
            session.delete()
    # The web app sends its own login token along; that one stays.
    _, _, token = request.META.get("HTTP_AUTHORIZATION", "").partition(" ")
    _revoke_login_tokens(user, keep_digest=crypto.hash_token(token) if token else None)
