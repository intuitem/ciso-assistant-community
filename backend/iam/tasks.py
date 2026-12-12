import structlog
from django.utils.translation import gettext_lazy as _
from huey.contrib.djhuey import db_task

from iam.models import User

logger = structlog.get_logger(__name__)


@db_task()
def send_password_reset_email(user_id):
    user = User.objects.filter(pk=user_id).first()
    if user is None or not user.is_local:
        return
    try:
        user.mailing(
            email_template_name="registration/password_reset_email.html",
            subject=_("CISO Assistant: Password Reset"),
        )
    except Exception as e:
        logger.error(
            "Failed to send password reset email", recipient=user.email, error=e
        )
