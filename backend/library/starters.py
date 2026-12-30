"""The shipped forms a module cannot work without, loaded with it."""

from types import MappingProxyType

import structlog
from core.models import LoadedLibrary, StoredLibrary
from django.contrib.auth.models import Permission
from django.db import transaction
from iam.models import Folder, RoleAssignment

logger = structlog.get_logger(__name__)

# {feature flag: libraries}. One form per need: a second tiering method for vendors
# would have everyone choose between the two.
STARTERS = MappingProxyType(
    {
        "project_management": ("urn:intuitem:risk:library:app-qualification",),
        "tprm": ("urn:intuitem:risk:library:vendor-tiering",),
        "dpias": (
            "urn:intuitem:risk:library:pre-dpia-screening",
            "urn:intuitem:risk:library:dpia",
        ),
    }
)


def load_starters(before: dict, after: dict) -> None:
    """Load the forms of the modules on in `after` but not in `before`. Only then: one
    removed later stays removed. Never fails the change that turned them on."""
    for flag, urns in STARTERS.items():
        if before.get(flag) or not after.get(flag):
            continue
        for urn in urns:
            if LoadedLibrary.objects.filter(urn=urn).exists():
                continue
            stored = StoredLibrary.objects.filter(urn=urn).order_by("-version").first()
            if stored is None:
                continue
            try:
                # Undone alone, or a database error would undo the caller's work too.
                with transaction.atomic():
                    error = stored.load()
            except Exception as e:
                error = e
            if error:
                logger.error("Failed to load a starter form", urn=urn, error=error)


def load_starters_as(user, before: dict, after: dict) -> None:
    """Same, on behalf of `user`: nothing is loaded for who may not load libraries."""
    if RoleAssignment.is_access_allowed(
        user=user,
        perm=Permission.objects.get(codename="add_loadedlibrary"),
        folder=Folder.get_root_folder(),
    ):
        load_starters(before, after)
