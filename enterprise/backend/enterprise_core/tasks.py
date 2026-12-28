from django.contrib.auth.models import Permission
from huey import crontab
from huey.contrib.djhuey import db_periodic_task, db_task

from core.email_utils import send_templated_notification
from iam.models import RoleAssignment
from notifications.service import notify

from portals.models import DocumentAccessRequest, Portal


@db_periodic_task(crontab(hour="22", minute="45"))
def document_access_request_cleanup():
    from .document_access import delete_old_requests

    delete_old_requests()


@db_task()
def send_document_access_requested_notification(portal_id, by_email):
    """Tell the people who can approve access that a visitor is waiting. One inbox row
    per portal, however many visitors ask."""
    portal = Portal.objects.filter(id=portal_id).first()
    # Re-checked at run time: someone may have answered since.
    if (
        portal is None
        or not portal.access_requests.filter(
            status=DocumentAccessRequest.Status.PENDING
        ).exists()
    ):
        return
    permissions = Permission.objects.filter(codename="change_documentaccessrequest")
    permission = permissions.get()
    users = [
        user
        for user in RoleAssignment.users_with_permission_anywhere(permissions)
        if RoleAssignment.is_access_allowed(user, permission, portal.folder)
    ]
    context = {"portal_name": portal.name}
    notify("document_access_requested", users, portal, context)
    if by_email:
        for user in users:
            send_templated_notification(
                "document_access_requested", context, user.email
            )
