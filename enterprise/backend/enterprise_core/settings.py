"""
Enterprise settings — imports everything from the community settings and
applies EE-only overrides (license, extra routes, serializer path, etc.).

DJANGO_BASE_DIR must be set by the launch script (manage.sh / Dockerfile)
so that all path-dependent settings resolve correctly.
"""

import os
import structlog

from ciso_assistant.settings import *  # noqa: F403, F401

logger = structlog.getLogger(__name__)

# --- Library path fallback ---
# In EE the library directory may sit outside the usual relative path.
_lib_path = BASE_DIR / "library/libraries"  # noqa: F405
if not _lib_path.is_dir():
    _lib_path = BASE_DIR.parent.parent / "backend" / "library" / "libraries"  # noqa: F405
LIBRARIES_PATH = library_path = _lib_path

# --- EE module wiring ---
MODULE_PATHS["serializers"] = "enterprise_core.serializers"  # noqa: F405

REST_FRAMEWORK["DEFAULT_PERMISSION_CLASSES"].append(  # noqa: F405
    "enterprise_core.permissions.LicensePermission"
)

ROUTES["client-settings"] = {  # noqa: F405
    "viewset": "enterprise_core.views.ClientSettingsViewSet",
    "basename": "client-settings",
}

ROUTES["custom-email-templates"] = {  # noqa: F405
    "viewset": "enterprise_core.views.CustomEmailTemplateViewSet",
    "basename": "custom-email-templates",
}

ROUTES["custom-word-templates"] = {  # noqa: F405
    "viewset": "enterprise_core.views.CustomWordTemplateViewSet",
    "basename": "custom-word-templates",
}

ROUTES["custom-doc-html-templates"] = {  # noqa: F405
    "viewset": "enterprise_core.views.CustomDocHtmlTemplateViewSet",
    "basename": "custom-doc-html-templates",
}

MODULES["enterprise_core"] = {  # noqa: F405
    "path": "",
    "module": "enterprise_core.urls",
}

INSTALLED_APPS.append("enterprise_core")  # noqa: F405

CONFIGURABLE_DEFAULT_ROLE = True
"""
If set to `True`, `Folder.default_role` is editable by users (folder form and API),
and the upgrade migration assigns the baseline reader role to content-holding folders.

Otherwise `Folder.default_role` is immutable: the root folder carries the baseline
reader role, re-pinned by `startup()` at every boot, and no other folder gets one.
"""

DELEGATED_USER_CREATION = True
"""
If set to `True`, `startup()` provisions the builtin User creator role (`add_user`
and `view_user` only) and its "Global - User creator" group, so that non-admins
such as domain managers can create users.

Otherwise neither the role nor the group is created.
"""

# --- License ---
LICENSE_SEATS = int(os.environ.get("LICENSE_SEATS", 1))
LICENSE_EXPIRATION = os.environ.get("LICENSE_EXPIRATION", "unset")
LICENSE_GRACE_PERIOD_DAYS = int(os.environ.get("LICENSE_GRACE_PERIOD_DAYS", 30))
"""
Number of days after `LICENSE_EXPIRATION` during which write operations stay
allowed. Capped at 30 days (see `enterprise_core.license.grace_period`): a
higher value still results in 30 days.
"""
BACKUP_RESTORE_VALIDATORS.append("enterprise_core.license.check_restored_seats")  # noqa: F405
INSTANCE_STATUS_EXTENSIONS.append("enterprise_core.instance_status")  # noqa: F405
DOCUMENT_ACCESS_HANDLERS.append("enterprise_core.document_access.can_email_links")  # noqa: F405

# --- Startup banner ---
logger.info("Launching CISO Assistant Enterprise")
logger.info(
    "Enterprise startup information",
    feature_flags=FEATURE_FLAGS,  # noqa: F405
    module_paths=MODULE_PATHS,  # noqa: F405
)
logger.info("License information", seats=LICENSE_SEATS, expiration=LICENSE_EXPIRATION)
