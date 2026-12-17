"""Documents on request: personal links for trust center visitors."""

import secrets
from datetime import timedelta

from django.conf import settings
from django.db import transaction
from django.db.models import Q
from django.utils import timezone
from django.utils.formats import date_format
from django.utils.html import escape
from django.utils.translation import override

from core import mailer
from core.email_utils import (
    MarkdownSafe,
    is_email_template_enabled,
    send_templated_notification,
)
from global_settings.utils import general_setting_is_enabled

from portals.access import digest
from portals.models import DocumentAccessRequest, Portal, PublicDocument
from portals.serializers import _tile_refs

from .tasks import send_document_access_requested_notification

EMAIL_TEMPLATE = "document_access_granted"
# Submissions per day. The form emails whatever address it is given.
RECIPIENT_DAILY_LIMIT = 5
PORTAL_DAILY_LIMIT = 200
RETENTION = timedelta(days=365)


def can_email_links():
    """Whether a personal link can reach a visitor at all."""
    return (
        general_setting_is_enabled("notifications_enable_mailing")
        and mailer.mailing_enabled()
        and is_email_template_enabled(EMAIL_TEMPLATE)
    )


def is_served(portal, document):
    """Whether `portal` is live and still shows `document`."""
    return bool(
        portal
        and document
        and portal.is_public
        and portal.enabled
        and portal.status == Portal.Status.PUBLISHED
        and document.token in _tile_refs(portal.content)[1]
    )


def grant(access, user=None):
    """Approve `access` and return its link, which cannot be read back later."""
    token = secrets.token_urlsafe(32)
    now = timezone.now()
    access.status = DocumentAccessRequest.Status.APPROVED
    access.token_hash = digest(token)
    access.expires_at = now + timedelta(days=access.portal.access_link_days)
    access.decided_by = user
    access.decided_at = now
    access.save()
    return f"{str(settings.CISO_ASSISTANT_URL).rstrip('/')}/trust/access/{token}"


def email_links(granted):
    """Send the visitor one email for `granted`, a list of (access, link)."""
    first = granted[0][0]
    # The visitor's name and company stay out of the email: anyone can type anything there.
    with override(first.language):
        # Month spelled out: the visitor can be anywhere.
        expiry_date = date_format(timezone.localdate(first.expires_at), "DATE_FORMAT")
    context = {
        "portal_name": first.portal_name,
        "document_links": MarkdownSafe(
            "\n".join(
                f"- {escape(access.document_name)}: <{link}>"
                for access, link in granted
            )
        ),
        "expiry_date": expiry_date,
    }
    transaction.on_commit(
        lambda: send_templated_notification(
            EMAIL_TEMPLATE, context, first.email, locale=first.language
        )
    )


def daily_submissions(**filters):
    return (
        DocumentAccessRequest.objects.filter(
            accepted_at__gte=timezone.now() - timedelta(days=1), **filters
        )
        .order_by()
        .values("accepted_at", "email")
        .distinct()
        .count()
    )


def submit(portal, documents, visitor, language, terms_version):
    """Record one visitor's submission and email the links that need no approval.
    Returns the reason when nothing can be recorded, whoever the visitor is."""
    with transaction.atomic():
        # One submission at a time per portal, so the limits hold.
        portal = Portal.objects.select_for_update().get(pk=portal.pk)
        if terms_version != digest(portal.access_terms):
            return "terms_changed"
        if daily_submissions(portal=portal) >= PORTAL_DAILY_LIMIT:
            return "limit_reached"
        if daily_submissions(email=visitor["email"]) >= RECIPIENT_DAILY_LIMIT:
            # Not reported: it would tell who asked for documents before.
            return None
        # Locked and read again: an author may be restricting or revoking them.
        locked = PublicDocument.objects.select_for_update().in_bulk(
            [d.pk for d in documents]
        )
        documents = [
            locked[d.pk]
            for d in documents
            if d.pk in locked and is_served(portal, locked[d.pk])
        ]
        pending = set(
            DocumentAccessRequest.objects.filter(
                portal=portal,
                email=visitor["email"],
                status=DocumentAccessRequest.Status.PENDING,
            ).values_list("document_id", flat=True)
        )
        # On any portal: the author withdrew this document from this visitor.
        revoked = set(
            DocumentAccessRequest.objects.filter(
                email=visitor["email"],
                document__in=documents,
                status=DocumentAccessRequest.Status.REVOKED,
            ).values_list("document_id", flat=True)
        )
        now = timezone.now()
        # The inbox follows every submission, email only the first of the day.
        alerted_today = DocumentAccessRequest.objects.filter(
            Q(status=DocumentAccessRequest.Status.PENDING)
            | Q(decided_by__isnull=False),
            portal=portal,
            accepted_at__gte=now - timedelta(days=1),
        ).exists()
        waiting = False
        granted = []
        for document in documents:
            if document.id in pending:
                continue
            access = DocumentAccessRequest(
                **visitor,
                portal=portal,
                portal_name=portal.name,
                folder=portal.folder,
                document=document,
                document_name=document.name,
                language=language,
                accepted_terms=portal.access_terms,
                accepted_at=now,
            )
            if (
                document.access_mode == PublicDocument.AccessMode.REQUEST
                and document.id not in revoked
            ):
                granted.append((access, grant(access)))
            else:
                access.save()
                waiting = True
        if granted:
            email_links(granted)
        if waiting:
            transaction.on_commit(
                lambda: send_document_access_requested_notification(
                    str(portal.id), not alerted_today
                )
            )
    return None


def delete_old_requests():
    """Visitor details are kept 12 months after the link expired, or after the request
    when no link was ever sent."""
    limit = timezone.now() - RETENTION
    DocumentAccessRequest.objects.filter(expires_at__lt=limit).delete()
    DocumentAccessRequest.objects.filter(
        expires_at__isnull=True, created_at__lt=limit
    ).delete()
