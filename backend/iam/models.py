"""IAM model for CISO Assistant
Inspired from Azure IAM model"""

from __future__ import annotations
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import timedelta
from functools import reduce
from operator import or_
from typing import Any, Literal, Optional, Final
from typing import TYPE_CHECKING, cast
import secrets
import uuid
from allauth.account.models import EmailAddress
from django.core.cache import cache
from django.utils import timezone
from django.db import IntegrityError, models, transaction
from django.db.utils import OperationalError, ProgrammingError
from django.contrib.auth.base_user import AbstractBaseUser, BaseUserManager
from django.contrib.auth.hashers import make_password
from django.contrib.auth.models import AnonymousUser, Permission
from django.utils.translation import gettext_lazy as _, override as translation_override
from django.urls.base import reverse_lazy
from django.db.models import (
    BooleanField,
    Case,
    Exists,
    F,
    Func,
    OuterRef,
    Q,
    QuerySet,
    Value,
    When,
)
from django.db.models.functions import Lower
from django.db.models.lookups import Exact
from django.core.exceptions import ValidationError
from knox.models import AuthToken

from core.utils import (
    BUILTIN_USERGROUP_CODENAMES,
    get_translated_builtin_role_name,
)
from core.base_models import (
    AbstractBaseModel,
    ActorSyncManager,
    ActorSyncMixin,
    NameDescriptionMixin,
    _IAMNotImplemented,
    _IAMSpecialCase,
)
from core.utils import UserGroupCodename, RoleCodename
from django.utils.http import urlsafe_base64_encode
from django.contrib.auth.tokens import default_token_generator
from django.utils.encoding import force_bytes
from django.template.loader import render_to_string
from core import mailer
from django.core.validators import validate_email
from django.conf import settings

import structlog

logger = structlog.get_logger(__name__)

from auditlog.registry import auditlog
from auditlog.signals import pre_log
from allauth.idp.oidc.models import Client, Token
from allauth.socialaccount.models import SocialApp
from core.context import focus_folder_id_var
from iam.delegation import delegation_allows

ALLOWED_PERMISSION_APPS = (
    "core",
    "ebios_rm",
    "tprm",
    "privacy",
    "resilience",
    "crq",
    "pmbok",
    "iam",
    "global_settings",
    "portals",
    "automation",
    "chat",
    "custom_fields",
    "data_wizard",
    "doc_management",
    "integrations",
    "notifications",
    "sec_intel",
    "threat_modeling",
)

IGNORED_PERMISSION_MODELS = (
    "personalaccesstoken",
    "role",
    "roleassignment",
    "usergroup",
    "ssosettings",
    "historicalmetric",
    "idpgroup",
    "scimtoken",
    "serviceaccount",
    # Internal: access is gated through the parent object, never by these permissions
    "answerattachment",
    "conditionbranch",
    "customfieldchoice",
    "customfieldvalue",
    "demomanifest",
    "documentreference",
    "flowevent",
    "posturerun",
    "producedobjectlink",
    "quickformapplication",
    "quickformoutcome",
    "requirementassignmentevent",
    "requirementnodeattachment",
    "syncevent",
    # Served without RBAC: a global catalog and a cache
    "integrationprovider",
    "integrationschemacache",
    # Stale content types of removed models
    "cacheversion",
    "processingnature",
    # Never checked; mail settings are gated by *_mailerconfiguration
    "mailer",
    "mailerhealth",
)

# System-written, served read-only: only view (and custom rights) are ever checked
READ_ONLY_PERMISSION_MODELS = (
    "actor",
    "assetcapability",
    "chatmessage",
    "commitment",
    "documentedit",
    "dpiarequirementchange",
    "entitytierchange",
    "quickformpage",
    "responsibilityassignment",
    "responsibilityrole",
    "solutiontierchange",
    "workflowinstancelog",
)

# Created only by the system; users still delete their own notifications
SYSTEM_MANAGED_PERMISSIONS = (
    "add_notification",
    "add_workflowtoken",
    "delete_workflowtoken",
    "add_workflowtrigger",
    "delete_workflowtrigger",
)

ADMINISTRATOR_ONLY_PERMISSIONS = (
    "change_indexeddocument",
    "add_integrationconfiguration",
    "change_integrationconfiguration",
    "delete_integrationconfiguration",
)

IGNORED_PERMISSIONS = (
    Q(content_type__model__in=IGNORED_PERMISSION_MODELS)
    | Q(
        codename__in=[
            f"{action}_{model}"
            for model in READ_ONLY_PERMISSION_MODELS
            for action in ("add", "change", "delete")
        ]
    )
    | Q(codename__in=SYSTEM_MANAGED_PERMISSIONS)
    | Q(codename__in=ADMINISTRATOR_ONLY_PERMISSIONS)
)


def get_permission_catalog() -> QuerySet[Permission]:
    """Return the permissions a custom role or a service account may be granted."""
    return Permission.objects.filter(
        content_type__app_label__in=ALLOWED_PERMISSION_APPS
    ).exclude(IGNORED_PERMISSIONS)


type NativePermissionPrefix = Literal["view", "add", "change", "delete"]
"""Default permission prefixes available for all models (django-native)."""

type UniquePermissionPrefix = Literal["approve", "backup", "restore", "transition"]
"""Unique permission prefixes (only used by a single specific custom builtin `Permission`)."""

type PermissionPrefix = NativePermissionPrefix | UniquePermissionPrefix
"""All possible permission prefixes (both the native and special ones)."""


def _get_root_folder() -> Optional[Folder]:
    """helper function outside of class to facilitate serialization
    to be used only in Folder class
    Returns None only before the IAM tables/migrations are ready so Django's
    pre-migration checks can instantiate models without failing.
    """
    try:
        return Folder.objects.only("id", "content_type").get(
            content_type=Folder.ContentType.ROOT
        )
    except Folder.DoesNotExist:
        return None
    except OperationalError, ProgrammingError:
        return None


_ENCLAVE_FOLDER_CONTENT_TYPE_STRING: Final[str] = "EN"

# ASCII whitespace, trimmed alike by Folder.clean() and the ref_id unique index.
_REF_ID_WHITESPACE: Final[str] = " \t\n\r\x0b\x0c"


def _trimmed_ref_id(expression=None) -> Func:
    # TRIM(string, characters) reads the same on SQLite and PostgreSQL.
    return Func(
        expression if expression is not None else F("ref_id"),
        Value(_REF_ID_WHITESPACE),
        function="TRIM",
        output_field=models.CharField(),
    )


def _trimmed_ref_id_literal(expression=None) -> Func:
    # _trimmed_ref_id() with the characters written into the SQL, not bound:
    # SQLite only matches an indexed expression whose constants are literals.
    # Queries only: the constraint keeps _trimmed_ref_id(), so its migration stays.
    return Func(
        expression if expression is not None else F("ref_id"),
        function="TRIM",
        template=f"%(function)s(%(expressions)s, '{_REF_ID_WHITESPACE}')",
        output_field=models.CharField(),
    )


class Folder(NameDescriptionMixin):
    """A folder is a container for other folders or any object
    Folders are organized in a tree structure, with a single root folder
    Folders are the base perimeter for role assignments
    """

    IAM_NOT_IMPLEMENTED = _IAMNotImplemented()
    """
    Sentinel value set to a model `IAM_SCOPE_FIELD` attribute when this model isn't supported by the IAM.

    If an IAM function (e.g. `is_object_readable` is invoked with this model/an object of this model it will raise an `IAMNotImplementedError`.
    """
    IAM_SPECIAL_CASE = _IAMSpecialCase()
    """
    Sentinel value set to a model `IAM_SCOPE_FIELD` attribute is supported by the IAM even though it doesn't have any clearly defined IAM scope field.
    """

    class IAMNotImplementedError(NotImplementedError):
        """Exception raised when the IAM is invoked with a `IAM_NOT_IMPLEMENTED`/undefined `IAM_SCOPE_FIELD` model."""

        pass

    class InconsistencyError(Exception):
        """Exception raised during `Folder.save` execution if an attempt to save an inconsistent(invalid) folder is made."""

        pass

    @staticmethod
    def _init_root_folder() -> bool:
        """Create the root `Folder` if it doesn't exist yet; return whether it was created."""
        _, created = Folder.objects.get_or_create(
            content_type=Folder.ContentType.ROOT,
            builtin=True,
            # same as iam 0020 sets on migrated installs; the root must keep IAM groups enabled
            defaults={"name": "Global", "create_iam_groups": True},
        )
        return created

    @staticmethod
    def get_root_folder() -> Optional[Folder]:
        """Return the root `Folder`."""

        return _get_root_folder()

    @staticmethod
    def get_root_folder_id() -> uuid.UUID | None:
        folder = Folder.get_root_folder()
        return getattr(folder, "id", None)

    def is_root(self) -> bool:
        return self.id == self.get_root_folder_id()

    @staticmethod
    def get_focused_folder_id() -> Optional[uuid.UUID]:
        return focus_folder_id_var.get()

    class ContentType(models.TextChoices):
        """content type for a folder"""

        ROOT = "GL", _("GLOBAL")
        DOMAIN = "DO", _("DOMAIN")
        ENCLAVE = _ENCLAVE_FOLDER_CONTENT_TYPE_STRING, _("ENCLAVE")
        PERSONAL = "PE", _("PERSONAL")

    content_type = models.CharField(
        max_length=2, choices=ContentType.choices, default=ContentType.DOMAIN
    )

    ref_id = models.CharField(
        max_length=100, null=True, blank=True, verbose_name=_("reference id")
    )

    parent_folder = models.ForeignKey(
        "self",
        null=True,
        on_delete=models.CASCADE,
        verbose_name=_("parent folder"),
        default=_get_root_folder,
    )
    descendants = models.ManyToManyField(
        "self",
        symmetrical=False,
        related_name="ancestors",
    )
    builtin = models.BooleanField(default=False)
    create_iam_groups = models.BooleanField(
        default=False,
        help_text=_("Automatically provision IAM groups for domain folders."),
    )
    default_role = models.ForeignKey(
        "Role",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="default_role_folders",
        help_text=_(
            "Role whose permissions are granted, on this folder only, to the members of the standard IAM groups of its sub-folders (enclaves excluded). Only roles containing view permissions exclusively are eligible."
        ),
    )

    filtering_labels = models.ManyToManyField(
        "core.FilteringLabel",
        blank=True,
        verbose_name=_("Labels"),
        related_name="folders",
    )

    fields_to_check = ["name"]

    class Meta:
        """for Model"""

        verbose_name = _("Folder")
        verbose_name_plural = _("Folders")

        constraints = [
            models.CheckConstraint(
                condition=(
                    ~Q(content_type=_ENCLAVE_FOLDER_CONTENT_TYPE_STRING)
                    | Q(default_role__isnull=True)
                ),
                name="enclave_default_role_must_be_null",
            ),
            # Backstop for clean(): blank ref_ids are not identifiers.
            # TRIM(NULL) is NULL, so this also leaves NULLs out of the index.
            models.UniqueConstraint(
                Lower(_trimmed_ref_id()),
                condition=~Q(Exact(_trimmed_ref_id(), Value(""))),
                name="folder_ref_id_unique",
            ),
        ]

    def __str__(self) -> str:
        return self.name.__str__()

    def clean(self) -> None:
        # Whitespace-only is blank, and blank is stored as NULL.
        if self.ref_id is not None:
            self.ref_id = self.ref_id.strip(_REF_ID_WHITESPACE) or None
        errors = {}
        if self.ref_id and Folder.ref_id_in_use(self.ref_id, exclude_pk=self.pk):
            errors["ref_id"] = [self._ref_id_taken_message()]
        # Report a name clash alongside, so both can be fixed at once.
        try:
            super().clean()
        except ValidationError as e:
            errors = e.update_error_dict(errors)
        if errors:
            raise ValidationError(errors)

    @staticmethod
    def ref_id_in_use(ref_id: str, exclude_pk=None) -> bool:
        """Whether another folder holds *ref_id*."""
        return (
            Folder.filter_by_ref_id(Folder.objects.all(), ref_id)
            .exclude(pk=exclude_pk)
            .exists()
        )

    @staticmethod
    def filter_by_ref_id(queryset: QuerySet[Folder], ref_id: str) -> QuerySet[Folder]:
        """Folders of *queryset* holding *ref_id*, compared as the unique index does."""
        return queryset.alias(
            normalized_ref_id=Lower(_trimmed_ref_id_literal())
        ).filter(
            # The index's own condition, so the partial index can serve the lookup.
            ~Q(Exact(_trimmed_ref_id_literal(), Value(""))),
            normalized_ref_id=Lower(_trimmed_ref_id_literal(Value(ref_id))),
        )

    def _ref_id_taken_message(self) -> str:
        # Unique across all folders, so the message must not say where it is used:
        # the holder may be a folder the user cannot see.
        return f"{self.ref_id} is already used. Please choose another value."

    @staticmethod
    def _lock_folder_tree() -> None:
        """
        Acquire a SQL `FOR UPDATE` lock to ensure there's no race condition related to folder operations.
        (e.g. Avoiding checking on a stale `Folder.descendants` snapshot)

        (Perform a `SELECT ... FOR UPDATE` on the root folder).

        This lock is purely for Postgre (the `FOR UPDATE` isn't added to the SQLite SQL query).

        But SQLite don't need this anyway as the SQLite `transation.atomic()` already protect from this race condition.
        """
        root_folder_id = Folder.get_root_folder_id()
        if root_folder_id is None:
            return
        try:
            Folder.objects.select_for_update().get(pk=root_folder_id)
        except Folder.DoesNotExist:
            pass

    def _update_descendants_at_creation(self):
        """Update the `ancestor.descendants` `ManyToManyField` for each `ancestor` of the newly created `self` `Folder` instance."""
        parent_folder = self.parent_folder
        if parent_folder is None:
            return

        ancestors = [parent_folder]
        ancestors.extend(Folder.objects.filter(descendants=parent_folder))

        for ancestor in ancestors:
            ancestor.descendants.add(self)

    def _update_descendants_on_parent_folder_change(self, old_instance: Folder):
        """
        Update the `descendants` of both the old and new ancestors of this `Folder`.

        The `old_instance` argument MUST be `self` as it's currently stored in the DB (equal to `Folder.objects.get(pk=self.pk)`).

        If `self.parent_folder` didn't change (compared to the current `old_instance` `Folder` stored in the DB), this function does nothing.
        """

        if old_instance.parent_folder_id == self.parent_folder_id:
            return

        old_ancestors = list(Folder.objects.filter(descendants=self))
        old_ancestor_id_set = {ancestor.id for ancestor in old_ancestors}

        new_parent = self.parent_folder

        if new_parent is None:
            new_ancestors = []
        else:
            new_ancestors = list(Folder.objects.filter(descendants=new_parent))
            new_ancestors.append(new_parent)

        new_ancestor_id_set = {ancestor.id for ancestor in new_ancestors}

        descendant_model = Folder.descendants.through
        descendant_ids = self.descendants.all().values_list("id", flat=True)
        descendant_and_self_ids = descendant_ids.union(
            Folder.objects.filter(id=self.id).values_list("id", flat=True)
        )

        added_ancestors = [
            ancestor
            for ancestor in new_ancestors
            if ancestor.id not in old_ancestor_id_set
        ]
        deleted_ancestors = [
            ancestor
            for ancestor in old_ancestors
            if ancestor.id not in new_ancestor_id_set
        ]

        for ancestor in added_ancestors:
            descendant_model.objects.bulk_create(
                (
                    descendant_model(
                        from_folder_id=ancestor.id, to_folder_id=descendant_id
                    )
                    for descendant_id in descendant_and_self_ids
                ),
                batch_size=1000,
                ignore_conflicts=True,
            )

        descendant_model.objects.filter(
            from_folder_id__in=[ancestor.id for ancestor in deleted_ancestors],
            to_folder_id__in=descendant_and_self_ids,
        ).delete()

    def save(self, *args, **kwargs):
        try:
            self._save_in_tree_lock(*args, **kwargs)
        except IntegrityError as e:
            # SQLite takes no tree lock, so a concurrent write can slip past clean().
            if "folder_ref_id_unique" not in str(e):
                raise
            raise ValidationError({"ref_id": self._ref_id_taken_message()}) from e

    def _save_in_tree_lock(self, *args, **kwargs):
        """
        **WARNING:** This function can raise an `Folder.InconsistencyError` `Exception`.

        This Exception is raised if the `Folder` creation/update would cause some kind of incosistency (a violation of the Folder invariants).
        """

        is_create = self._state.adding
        is_root_folder = self.parent_folder is None
        has_root_content_type = self.content_type == Folder.ContentType.ROOT

        with transaction.atomic():
            self._lock_folder_tree()

            if is_create:
                if is_root_folder:
                    root_folder_already_exists = Folder.objects.filter(
                        parent_folder=None
                    ).exists()

                    if root_folder_already_exists:
                        raise Folder.InconsistencyError(
                            "There can't be more than one root folder."
                        )

                if has_root_content_type:
                    root_content_type_already_exists = Folder.objects.filter(
                        content_type=Folder.ContentType.ROOT
                    ).exists()

                    if root_content_type_already_exists:
                        raise Folder.InconsistencyError(
                            "There can't be more than one folder with a ROOT content_type."
                        )

            else:
                # If it's a `Folder` modification (not a create).
                current_folder = Folder.objects.get(pk=self.pk)

                old_content_type = current_folder.content_type
                new_content_type = self.content_type

                if old_content_type != new_content_type:
                    if new_content_type == Folder.ContentType.ROOT:
                        raise Folder.InconsistencyError(
                            "Can't change a non-root ContentType folder to a ROOT ContentType."
                        )

                    if old_content_type == Folder.ContentType.ROOT:
                        raise Folder.InconsistencyError(
                            "Can't change a root ContentType to another ContentType."
                        )

                old_parent_folder = current_folder.parent_folder
                new_parent_folder = self.parent_folder

                if old_parent_folder is None:
                    if not self.builtin:
                        raise Folder.InconsistencyError(
                            "The root folder builtin field MUST be True."
                        )

                if new_parent_folder != old_parent_folder:
                    if old_parent_folder is None:
                        raise Folder.InconsistencyError(
                            "The root folder parent_folder field can't be changed."
                        )

                    if is_root_folder:
                        raise Folder.InconsistencyError(
                            "A folder can't be changed in a root folder (a parentless folder)."
                        )

                    if new_parent_folder == self:
                        raise Folder.InconsistencyError(
                            "A folder can't have itself as a parent."
                        )

                    if self.descendants.filter(pk=new_parent_folder.pk).exists():
                        raise Folder.InconsistencyError(
                            "A folder can't have one of its descendants as a parent (as it would create a cycle in the folder tree)."
                        )

            if is_create:
                super().save(*args, **kwargs)
                self._update_descendants_at_creation()
            else:
                assert current_folder is not None, (
                    "The `current_folder` (snapshot of `self` as it exists in the DB) MUST NOT be `None`."
                )
                self._update_descendants_on_parent_folder_change(current_folder)
                super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        with transaction.atomic():
            self._lock_folder_tree()

            if self.content_type == Folder.ContentType.ROOT:
                raise Folder.InconsistencyError("The root folder can't be deleted.")

            super().delete(*args, **kwargs)

    def get_sub_folders(self, include_self: bool = False) -> QuerySet[Folder]:
        """Return the list of subfolders through the cached tree."""

        subfolders = self.descendants.all()
        if include_self:
            subfolders = Folder.objects.filter(Q(id=self.id) | Q(id__in=subfolders))

        return subfolders

    def get_parent_folders(self, include_self: bool = False) -> list[Folder]:
        """Return the list of parent folders (oredered from nearest parent to the furthest (root folder))."""

        # We use `self.ancestors` instead of (`while (current_parent := current_parent.parent_folder) is not None`) to avoid N+1 queries.
        # As this would perform one SQL query each time we read the `current_parent.parent_folder` attribute.
        parent_folders = list(self.ancestors.all())
        parent_map = {
            parent_folder.id: parent_folder for parent_folder in parent_folders
        }
        ordered_parent_folders = []

        if include_self:
            ordered_parent_folders.append(self)

        current_parent = self

        while (current_parent_id := current_parent.parent_folder_id) is not None:
            current_parent = parent_map.get(current_parent_id)
            assert current_parent is not None, (
                "The `self.ancestors` relationship is inconsistent with the parent_folder FOREIGN KEY chain."
            )

            ordered_parent_folders.append(current_parent)

        return ordered_parent_folders

    def get_folder_full_path(self, *, include_root: bool = False) -> list[Folder]:
        """
        Get the full path of the folder including its parents.
        If include_root is True, the root folder is included in the path.
        """

        folders = list(self.get_parent_folders())
        # We use `get_parent_folders` and `folder_map` to be able to get the `self` `Folder` full path with just 1 query.
        # Otherwise we would execute 1 query for each `last_folder.parent_folder` attribute access.
        folder_map = {folder.id: folder for folder in folders}

        reversed_folder_path: list[Folder] = [self]
        while True:
            last_folder = reversed_folder_path[-1]
            parent_folder_id = last_folder.parent_folder_id

            if parent_folder_id is None:
                break

            parent_folder = folder_map.get(parent_folder_id)
            if parent_folder is None:
                raise AssertionError(
                    f"parent_folder(id={parent_folder_id}) not found in folder(id={self.id}) ancestors."
                )

            reversed_folder_path.append(parent_folder)

        if not include_root:
            reversed_folder_path.pop()

        folder_path = reversed_folder_path[::-1]
        return folder_path

    def get_folder_full_path_string(self, *, include_root: bool = False) -> str:
        """
        Return a stringified slash-separated folder path.
        This string is unique per-folder.
        """
        if self.id == self.get_root_folder_id():
            # The root folder should only return its own name (as it has no ancestors).
            return self.name

        return "/".join(
            f.name for f in self.get_folder_full_path(include_root=include_root)
        )

    @staticmethod
    def _navigate_structure(start, path):
        """
        Navigate through a mixed structure of objects and dictionaries.

        :param start: The initial object or dictionary from which to start navigating.
        :param path: A list of strings representing the path to navigate, with each element
                     being an attribute name (for objects) or a key (for dictionaries).
        :return: The value found at the end of the path, or None if any part of the path is invalid.
        """
        current = start
        for p in path:
            if isinstance(current, dict):
                # For dictionaries
                current = current.get(p, None)
            else:
                # For objects
                try:
                    current = getattr(current, p, None)
                except AttributeError:
                    # If the attribute doesn't exist and current is not a dictionary
                    return None
            if current is None:
                return None
        return current

    @staticmethod
    def get_folder(obj: Any):
        """
        Return the folder of an object using navigation through mixed structures.
        For a folder, it is the object itself
        """
        if isinstance(obj, Folder):
            return obj
        # Define paths to try in order. Each path is a list representing the traversal path.
        # NOTE: There are probably better ways to represent these, but it works.
        # NOTE: This list is not complete.
        paths = [
            ["matrix", "folder"],
            ["folder"],
            ["parent_folder"],
            ["perimeter", "folder"],
            ["user", "folder"],
            ["team", "folder"],
            ["entity", "folder"],
            ["provider_entity", "folder"],
            ["solution", "provider_entity", "folder"],
            ["processing", "folder"],
            ["journey", "folder"],
            ["questionnaire_run", "folder"],
            ["agent_run", "folder"],
            ["collection", "folder"],
        ]

        # Attempt to traverse each path until a valid folder is found or all paths are exhausted.
        for path in paths:
            folder = Folder._navigate_structure(obj, path)
            if folder is not None:
                return folder

        # If no folder is found after trying all paths, gracefully fall back
        return None

    def get_user_roles(self) -> dict[str, list[str]]:
        """
        For a given folder, retrieves all users with roles on it
        and returns a dictionary mapping each user's email to a list of their
        role codenames.

        This function correctly handles roles that are:
        - Assigned directly to a user.
        - Assigned to a user group the user belongs to.
        - Assigned to a user group of a team the user is in.
        - Inherited from parent folders via recursive role assignments.
        """
        from core.models import Team

        folder_path_ids = [self.id] + [f.id for f in self.get_parent_folders()]

        role_assignment_filter = Q(is_recursive=False, perimeter_folders=self) | Q(
            is_recursive=True, perimeter_folders__id__in=folder_path_ids
        )

        direct_perms_qs = (
            RoleAssignment.objects.filter(role_assignment_filter, user__isnull=False)
            .annotate(user_pk=F("user__id"))
            .order_by()
        )

        # Query for roles granted to users via groups.
        # The ORM traverses the UserGroup -> User relationship.
        group_perms_qs = (
            RoleAssignment.objects.filter(
                role_assignment_filter, user_group__isnull=False
            )
            .annotate(user_pk=F("user_group__user__id"))
            .order_by()
        )

        # Same filters as Team.inherited_user_groups.
        team_perms_qs = [
            RoleAssignment.objects.filter(
                role_assignment_filter,
                Team.inheritable("user_group"),
                **{f"user_group__teams__{person}__is_third_party": False},
            )
            .annotate(user_pk=F(f"user_group__teams__{person}__id"))
            .order_by()
            for person in ("leader", "deputies", "members")
        ]

        # Combine the querysets into a single one.
        # order_by() drops the default ordering Django 6.1 applies to unions.
        all_roles_qs = direct_perms_qs.union(group_perms_qs, *team_perms_qs).order_by()

        user_roles = defaultdict(list)
        for item in all_roles_qs:
            # Filter out nulls that can occur if a role has no roles
            # or a group has no users.
            if item.user_pk and item.role:
                user_roles[item.user_pk].append(item.role)

        return dict(user_roles)

    # The built-in roles a domain's IAM groups give, each with the name of its
    # group. A custom role's group carries the role's own name.
    IAM_GROUP_BUILTIN_ROLES: Final = {
        RoleCodename.READER.value: UserGroupCodename.READER.value,
        RoleCodename.APPROVER.value: UserGroupCodename.APPROVER.value,
        RoleCodename.ANALYST.value: UserGroupCodename.ANALYST.value,
        RoleCodename.DOMAIN_MANAGER.value: UserGroupCodename.DOMAIN_MANAGER.value,
        RoleCodename.AUDITEE.value: UserGroupCodename.AUDITEE.value,
        RoleCodename.TECHNICAL_TESTER.value: UserGroupCodename.TECHNICAL_TESTER.value,
    }

    @staticmethod
    def iam_group_roles() -> QuerySet["Role"]:
        """The roles a domain's IAM groups are created for: six built-in ones and
        every custom role. The dedicated role of a service account is not one."""
        dedicated = ServiceAccount.objects.filter(role=OuterRef("pk"))
        return Role.objects.filter(
            Q(builtin=True, name__in=list(Folder.IAM_GROUP_BUILTIN_ROLES))
            | (Q(builtin=False) & ~Exists(dedicated))
        )

    @staticmethod
    def iam_group_name(role: "Role") -> str:
        """The name of the group that gives `role` on a domain, for a role of
        `iam_group_roles`."""
        return Folder.IAM_GROUP_BUILTIN_ROLES[role.name] if role.builtin else role.name

    @staticmethod
    def iam_group_role(name: str) -> Optional["Role"]:
        """The role whose group on a domain carries `name`, None if there is none."""
        return next(
            (
                role
                for role in Folder.iam_group_roles()
                if Folder.iam_group_name(role) == name
            ),
            None,
        )

    @staticmethod
    def uncreated_iam_groups(user, folder_id) -> list["UserGroup"]:
        """Stand-ins for the IAM groups `user` could give on one domain and that
        do not exist yet.

        One unsaved group per role, when `user` holds change_usergroup on the
        domain: what `get_or_create_iam_group` would create there. Its id,
        `<domain id>:<role id>`, says what to ask for. With the groups that exist,
        they are every group that can be given on the domain. One domain at a
        time on purpose: every domain times every role is not a list to build.
        """
        folder = Folder.objects.filter(
            id=folder_id,
            content_type=Folder.ContentType.DOMAIN,
            id__in=RoleAssignment.get_allowed_folder_ids(user, ("change", UserGroup)),
        ).first()
        if folder is None:
            return []
        existing = set(
            UserGroup.objects.filter(folder=folder).values_list("name", flat=True)
        )
        return [
            UserGroup(
                id=f"{folder.id}:{role.id}", name=name, folder=folder, builtin=True
            )
            for role in Folder.iam_group_roles()
            if (name := Folder.iam_group_name(role)) not in existing
        ]

    class IamGroupNameTaken(Exception):
        """Another group of the domain carries the name of the group asked for."""

    @staticmethod
    def get_or_create_iam_group(folder: "Folder", role: "Role") -> "UserGroup":
        """The group that gives `role` on the domain `folder`, created if missing.

        The only place a domain's IAM group and its role assignment are created,
        so the caller chooses nothing but the domain and the role: the group is
        builtin and sits in the domain, the assignment is stored in the root
        folder, recursive, with the domain as its perimeter. Locking the domain's
        row serialises concurrent first uses, which would otherwise create the
        group twice.

        A group found under the name is the role's only if generation made it:
        builtin, and with no assignment or one for this role. Any other group
        raises IamGroupNameTaken: giving it the role would give the role to
        whoever is in it. Its assignment is created if it has none, and never
        changed if it has one.
        """
        if folder.content_type != Folder.ContentType.DOMAIN:
            raise ValueError("IAM groups are created in domains only")
        if not Folder.iam_group_roles().filter(pk=role.pk).exists():
            raise ValueError(f"No IAM group is created for the role {role.name}")
        name = Folder.iam_group_name(role)

        with transaction.atomic():
            Folder.objects.select_for_update().filter(pk=folder.pk).first()
            group = UserGroup.objects.filter(name=name, folder=folder).first()
            if group is None:
                group = UserGroup.objects.create(name=name, folder=folder, builtin=True)
            else:
                roles = set(group.roleassignment_set.values_list("role_id", flat=True))
                if not group.builtin or (roles and role.pk not in roles):
                    raise Folder.IamGroupNameTaken(
                        f"{folder.name}: another group is named {name}"
                    )
            assignment, created = RoleAssignment.objects.get_or_create(
                user_group=group,
                role=role,
                folder=Folder.get_root_folder(),
                defaults={"builtin": role.builtin, "is_recursive": True},
            )
            # An assignment that exists is left as it was set: asking for the
            # group is not a right to change what it gives.
            if created:
                assignment.perimeter_folders.add(folder)
        return group

    @staticmethod
    def create_default_ug_and_ra(folder: "Folder"):
        """Create every IAM group of a domain whose `create_iam_groups` forces
        them. Without the flag, each group is created on first use."""
        if (
            folder.content_type != Folder.ContentType.DOMAIN
            or not folder.create_iam_groups
        ):
            return

        with transaction.atomic():
            for role in Folder.iam_group_roles():
                try:
                    group = Folder.get_or_create_iam_group(folder, role)
                    # Forcing the groups also puts back what generation gives.
                    for assignment in group.roleassignment_set.filter(
                        role=role, folder=Folder.get_root_folder()
                    ):
                        Folder._ensure_recursive_assignment(assignment)
                        assignment.perimeter_folders.add(folder)
                except Folder.IamGroupNameTaken:
                    # The other roles still get their group.
                    logger.warning(
                        "IAM group not created: its name is taken",
                        folder=folder,
                        role=role.name,
                    )

    @staticmethod
    def unused_iam_groups(folders) -> QuerySet["UserGroup"]:
        """The IAM groups of the domains `folders` that nothing uses.

        A group is in use when anything refers to it (a user, an IdP group or a
        team in it, a portal or a quick form that names it as its audience, the
        SSO settings that list it as a default group: see `UserGroup.uses`), or
        when it carries anything but the assignment generation gave it: another
        assignment, an edited one, or another perimeter folder.
        """
        # What `get_or_create_iam_group` creates: the role the name stands for,
        # stored in the root folder, recursive.
        generated = Q(folder=Folder.get_root_folder(), is_recursive=True) & reduce(
            or_,
            (
                Q(role__builtin=True, role__name=role_name, user_group__name=group_name)
                for role_name, group_name in Folder.IAM_GROUP_BUILTIN_ROLES.items()
            ),
            Q(role__builtin=False, role__name=F("user_group__name")),
        )
        other_assignments = RoleAssignment.objects.filter(
            user_group=OuterRef("pk")
        ).exclude(generated)
        other_perimeters = RoleAssignment.perimeter_folders.through.objects.filter(
            roleassignment__user_group=OuterRef("pk")
        ).exclude(folder_id=OuterRef("folder_id"))
        return UserGroup.objects.filter(
            ~UserGroup.uses(),
            ~Exists(other_assignments),
            ~Exists(other_perimeters),
            builtin=True,
            folder__in=folders,
            folder__content_type=Folder.ContentType.DOMAIN,
        )

    @staticmethod
    def delete_unused_iam_groups(folders) -> dict:
        """Delete the IAM groups of the domains `folders` that nothing uses, with
        their assignments. Returns how many each domain lost, by domain id. The
        groups are locked before they are tested, and only locked ones are
        deleted: a membership or an audience written meanwhile either makes its
        group in use or fails once the group is gone, and is never accepted then
        lost."""
        with transaction.atomic():
            # A group created after this point is not locked, and is left alone.
            # Matched here and not in the query: on a large instance the ids
            # are more than a query takes as parameters.
            locked = set(
                UserGroup.lock_before_removal(
                    UserGroup.objects.filter(builtin=True, folder__in=folders)
                )
            )
            unused = {
                pk: folder_id
                for pk, folder_id in Folder.unused_iam_groups(folders).values_list(
                    "pk", "folder_id"
                )
                if pk in locked
            }
            ids = list(unused)
            for start in range(0, len(ids), 500):
                batch = ids[start : start + 500]
                RoleAssignment.objects.filter(user_group_id__in=batch).delete()
                UserGroup.objects.filter(pk__in=batch).delete()
        return dict(Counter(unused.values()))

    @staticmethod
    def _ensure_recursive_assignment(role_assignment: "RoleAssignment") -> None:
        if not role_assignment.is_recursive:
            role_assignment.is_recursive = True
            role_assignment.save(update_fields=["is_recursive"])

    @staticmethod
    def _get_empty_id_queryset() -> QuerySet[uuid.UUID]:
        """Return an empty folder ID queryset. (`Folder.objects.none().values_list("id", flat=True).order_by()`)"""
        return Folder.objects.none().values_list("id", flat=True).order_by()


class FolderMixin(models.Model):
    """
    Add foreign key to Folder, defaults to root folder
    """

    folder = models.ForeignKey(
        Folder,
        on_delete=models.CASCADE,
        related_name="%(class)s_folder",
        default=Folder.get_root_folder_id,
    )

    def get_folder_full_path(self, *, include_root: bool = False) -> list[Folder]:
        folders = ([self.folder] + [f for f in self.folder.get_parent_folders()])[::-1]
        if include_root:
            return folders
        return folders[1:] if len(folders) > 1 else folders

    class Meta:
        abstract = True


class UserGroup(NameDescriptionMixin, FolderMixin):
    """UserGroup objects contain users and can be used as principals in role assignments"""

    builtin = models.BooleanField(default=False)

    class Meta:
        """for Model"""

        verbose_name = _("user group")
        verbose_name_plural = _("user groups")

    def __str__(self) -> str:
        if self.builtin:
            role_codename = BUILTIN_USERGROUP_CODENAMES.get(self.name, self.name)
            role_name = get_translated_builtin_role_name(role_codename)
        else:
            role_name = self.name
        return f"{self.folder.name} - {role_name}"

    def get_name_display(self) -> str:
        return self.name

    # The models that put people in a group. The others that point at a group
    # name it to restrict access: the audience of a portal, of a quick form.
    MEMBER_MODELS = frozenset({"iam.User", "iam.IdPGroup", "core.Team"})

    @staticmethod
    def sso_default_ids() -> list[str]:
        """The groups the SSO settings give to a user created at first sign-in.
        Ids in a settings row, not a relation: nothing in the database ties them
        to their groups."""
        from global_settings.models import GlobalSettings

        sso = GlobalSettings.objects.filter(name=GlobalSettings.Names.SSO).first()
        return ((sso.value or {}).get("default_user_groups") or []) if sso else []

    @staticmethod
    def lock_before_removal(groups) -> list:
        """Lock `groups`, and the SSO settings that may list them, until the
        transaction ends, and return the ids locked. To call before testing
        what uses them: a membership, an audience or an SSO default written
        meanwhile then either shows in that test or fails once the group is
        gone, and is never accepted then lost. Saving the SSO settings holds
        the same row and checks its ids under it. Always the settings first,
        then the groups in one order, so that two callers cannot deadlock."""
        from global_settings.models import GlobalSettings

        GlobalSettings.objects.select_for_update().filter(
            name=GlobalSettings.Names.SSO
        ).first()
        return list(
            groups.select_for_update().order_by("pk").values_list("pk", flat=True)
        )

    @staticmethod
    def _use_relations(*, beyond_members: bool) -> list:
        """The relations through which something uses a group, read from the
        model registry so that one added later counts without being listed
        here. A group's role assignments are what it gives, not a use of it."""
        return [
            relation
            for relation in UserGroup._meta.related_objects
            if relation.related_model is not RoleAssignment
            and not (
                beyond_members
                and relation.related_model._meta.label in UserGroup.MEMBER_MODELS
            )
        ]

    @staticmethod
    def uses(*, beyond_members: bool = False) -> Q:
        """A condition on groups: something refers to the group.
        `beyond_members` leaves out the people in the group and keeps what is
        configured with it: an audience (left without its last audience group, a
        portal or a quick form is open to everyone) and the SSO default groups
        (a first sign-in fails on a group that no longer exists)."""
        used = Q(pk__in=UserGroup.sso_default_ids())
        for relation in UserGroup._use_relations(beyond_members=beyond_members):
            used |= Q(
                Exists(
                    relation.related_model._base_manager.filter(
                        **{relation.field.name: OuterRef("pk")}
                    )
                )
            )
        return used

    @staticmethod
    def configured_with(groups) -> list[models.Model]:
        """The objects configured with one of `groups`: what
        `uses(beyond_members=True)` tests, as objects. A portal or a quick form
        that names one as its audience, the SSO settings that list one."""
        from global_settings.models import GlobalSettings

        found = [
            audience
            for relation in UserGroup._use_relations(beyond_members=True)
            for audience in relation.related_model._base_manager.filter(
                **{f"{relation.field.name}__in": groups}
            ).distinct()
        ]
        if groups.filter(pk__in=UserGroup.sso_default_ids()).exists():
            found += GlobalSettings.objects.filter(name=GlobalSettings.Names.SSO)
        return found

    def save(self, *args, **kwargs):
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        super().delete(*args, **kwargs)


def is_supported_language(code) -> bool:
    return isinstance(code, str) and code in {c for c, _ in settings.LANGUAGES}


def default_language() -> str:
    """The instance-wide default, used when nothing better is known."""
    try:
        from global_settings.models import GlobalSettings

        general = GlobalSettings.objects.filter(name="general").first()
        if general and isinstance(general.value, dict):
            candidate = general.value.get("default_language", "en")
            return candidate if is_supported_language(candidate) else "en"
    except ImportError, OperationalError, ProgrammingError:
        # Called during startup and from migrations, before the table exists.
        pass
    return "en"


def default_date_format() -> str:
    """The instance-wide default date format, used when the user has no preference."""
    try:
        from global_settings.models import GlobalSettings

        general = GlobalSettings.objects.filter(name="general").first()
        if general and isinstance(general.value, dict):
            candidate = general.value.get("default_date_format", "auto")
            if isinstance(candidate, str) and candidate in User.DATE_FORMATS:
                return candidate
    except ImportError, OperationalError, ProgrammingError:
        # Called during startup and from migrations, before the table exists.
        pass
    return "auto"


def resolve_language(code) -> str:
    """An explicit, supported language, else the instance default."""
    return code if is_supported_language(code) else default_language()


class UserManager(BaseUserManager):
    use_in_migrations = True

    def _create_user(
        self,
        email: str,
        password: Optional[str],
        mailing: bool,
        initial_group: Optional[UserGroup],
        **extra_fields,
    ):
        """
        Create and save a user with the given email, and password.
        If mailing is set, send a welcome mail
        If initial_group is given, put the new user in this group
        On mail error, raise a corresponding exception, but the user is properly created
        TODO: find a better way to manage mailing error
        """
        from global_settings.utils import default_can_use_pat

        validate_email(email)
        email = self.normalize_email(email)
        user = cast(
            "User",
            self.model(
                email=email,
                first_name=extra_fields.get("first_name", ""),
                last_name=extra_fields.get("last_name", ""),
                is_superuser=extra_fields.get("is_superuser", False),
                is_active=extra_fields.get("is_active", True),
                is_third_party=extra_fields.get("is_third_party", False),
                observation=extra_fields.get("observation"),
                folder=_get_root_folder(),
                keep_local_login=extra_fields.get("keep_local_login", False),
                can_connect_apps=extra_fields.get("can_connect_apps", False),
                # unspecified: the organisation default, whoever creates the user
                can_use_pat=extra_fields["can_use_pat"]
                if "can_use_pat" in extra_fields
                else default_can_use_pat(),
                expiry_date=extra_fields.get("expiry_date"),
                is_jit_provisioned=extra_fields.get("is_jit_provisioned", False),
            ),
        )
        if password:
            user.password = make_password(password)
        else:
            user.set_unusable_password()
        if not isinstance(user.preferences, dict):
            user.preferences = {}
        # An explicit language wins over the instance default: a third-party
        # representative gets their invitation in their own language.
        user.preferences["lang"] = resolve_language(extra_fields.get("language"))
        user.preferences["date_format"] = default_date_format()

        user.save(using=self._db)
        user.user_groups.set(extra_fields.get("user_groups", []))
        if initial_group:
            initial_group.user_set.add(user)

        # create an EmailAddress object for the newly created user
        # this is required by allauth
        EmailAddress.objects.create(
            user=user,
            email=user.email,
            verified=True,
            primary=True,
        )

        logger.info("user created sucessfully", user=user)

        if mailing:
            template_name = (
                "registration/first_connexion_email.html"
                if user.is_local
                else "registration/first_connexion_email_sso.html"
            )
            try:
                user.mailing(
                    email_template_name=template_name,
                    subject=_("Welcome to CISO Assistant!"),
                )
            except Exception as exception:
                print(f"sending email to {email} failed")
                raise exception
        return user

    def create_user(self, email: str, password: str | None = None, **extra_fields):
        """create a normal user following Django convention"""
        logger.info("creating user", email=email)
        extra_fields.setdefault("is_superuser", False)
        return self._create_user(
            email=email,
            password=password,
            mailing=mailer.mailing_enabled(),
            initial_group=None,
            **extra_fields,
        )

    def create_superuser(self, email: str, password: str | None = None, **extra_fields):
        """create a superuser following Django convention"""
        logger.info("creating superuser", email=email)
        extra_fields.setdefault("is_superuser", True)
        if extra_fields.get("is_superuser") is not True:
            raise ValueError("Superuser must have is_superuser=True.")
        superuser = self._create_user(
            email=email,
            password=password,
            mailing=(not password) and mailer.mailing_enabled(),
            initial_group=UserGroup.objects.get(name="BI-UG-ADM"),
            keep_local_login=True,
            **extra_fields,
        )
        return superuser


class CaseInsensitiveUserManager(UserManager, ActorSyncManager):
    def get_by_natural_key(self, username):
        """
        By default, Django does a case-sensitive check on usernames™.
        Overriding this method fixes it.
        """
        return self.get(**{self.model.USERNAME_FIELD + "__iexact": username})


class User(ActorSyncMixin, AbstractBaseUser, AbstractBaseModel, FolderMixin):
    """a user is a principal corresponding to a human"""

    last_name = models.CharField(_("last name"), max_length=150, blank=True)
    first_name = models.CharField(_("first name"), max_length=150, blank=True)
    email = models.CharField(max_length=100, unique=True)
    first_login = models.BooleanField(default=True)
    preferences = models.JSONField(default=dict)
    DATE_FORMATS = {"auto", "iso", "ddmmyyyy", "mmddyyyy", "long_dmy", "long_mdy"}
    keep_local_login = models.BooleanField(
        default=False,
        help_text=_(
            "If True allow the user to log in using the normal login form even with SSO forced."
        ),
    )
    can_connect_apps = models.BooleanField(
        default=False,
        help_text=_(
            "If True allow the user to connect AI apps (MCP) with their account."
        ),
    )
    can_use_pat = models.BooleanField(
        default=True,
        help_text=_("If True allow the user to create and use personal access tokens."),
    )
    is_third_party = models.BooleanField(default=False)
    is_active = models.BooleanField(
        _("active"),
        default=True,
        help_text=_(
            "Designates whether this user should be treated as active. "
            "Unselect this instead of deleting accounts."
        ),
    )
    date_joined = models.DateTimeField(_("date joined"), default=timezone.now)
    is_superuser = models.BooleanField(
        _("superuser status"),
        default=False,
        help_text=_(
            "Designates that this user has all permissions without explicitly assigning them."
        ),
    )
    user_groups = models.ManyToManyField(
        UserGroup,
        verbose_name=_("user groups"),
        blank=True,
        help_text=_(
            "The user groups this user belongs to. A user will get all permissions "
            "granted to each of their user groups."
        ),
    )
    idp_groups = models.ManyToManyField(
        "IdPGroup",
        related_name="users",
        blank=True,
        verbose_name=_("IdP groups"),
        help_text=_(
            "External IdP groups this user belongs to (SCIM-managed). The user "
            "additionally inherits the user groups granted by each IdP group."
        ),
    )
    observation = models.TextField(
        null=True, blank=True, verbose_name="Notes about a user"
    )
    expiry_date = models.DateField(
        blank=True,
        null=True,
        verbose_name=_("Expiry date"),
    )
    scim_external_id = models.CharField(
        max_length=512,
        blank=True,
        null=True,
        unique=True,
        verbose_name=_("SCIM external ID"),
    )
    is_scim_managed = models.BooleanField(
        default=False,
        verbose_name=_("SCIM managed"),
        help_text=_(
            "True when this account is provisioned/owned by SCIM. Independent of "
            "scim_external_id, which the provisioning client may omit (RFC 7643)."
        ),
    )
    is_jit_provisioned = models.BooleanField(
        default=False,
        verbose_name=_("JIT provisioned"),
        help_text=_(
            "True when this account was auto-provisioned on first SSO login. Like "
            "SCIM-managed accounts, it stays SSO-only regardless of the global "
            "'Force SSO' setting, unless 'Keep local login' is set."
        ),
    )
    objects = CaseInsensitiveUserManager()

    # USERNAME_FIELD is used as the unique identifier for the user
    # and is required by Django to be set to a non-empty value.
    # See https://docs.djangoproject.com/en/3.2/topics/auth/customizing/#django.contrib.auth.models.CustomUser.USERNAME_FIELD
    USERNAME_FIELD = "email"
    REQUIRED_FIELDS = []

    class Meta:
        """for Model"""

        verbose_name = _("user")
        verbose_name_plural = _("users")
        #        swappable = 'AUTH_USER_MODEL'
        permissions = (
            ("backup", "backup"),
            ("restore", "restore"),
            # See the full-view-permissions ADR.
            ("view_user_full", "Can view users' full record"),
        )

    def delete(self, *args, **kwargs):
        super().delete(*args, **kwargs)
        logger.info("user deleted", user=self)

    def save(self, *args, **kwargs):
        if self.is_superuser and not self.is_active:
            # avoid deactivation of superuser
            self.is_active = True
        if (
            not self.is_local
            and not (self.is_scim_managed and self.keep_local_login)
            and self.has_usable_password()
        ):
            # A new unusable hash would change the auth hash and revoke OAuth tokens
            self.set_unusable_password()
        update_fields = kwargs.get("update_fields")
        previous_email = None
        if not self._state.adding and (
            update_fields is None or "email" in update_fields
        ):
            previous_email = (
                User.objects.filter(pk=self.pk).values_list("email", flat=True).first()
            )
        with transaction.atomic():
            super().save(*args, **kwargs)
            if previous_email is not None and previous_email != self.email:
                self._sync_email_addresses()
        logger.info("user saved", user=self)

    def _sync_email_addresses(self):
        """Point allauth's EmailAddress rows at the current email, and only it.

        allauth finds users by these rows (SSO email authentication): a row left
        on a former address would log whoever holds that address next into this
        account."""
        EmailAddress.objects.filter(email__iexact=self.email).exclude(
            user=self
        ).delete()
        EmailAddress.objects.filter(user=self).exclude(
            email__iexact=self.email
        ).delete()
        address = (
            EmailAddress.objects.filter(user=self)
            .order_by("-primary", "-verified")
            .first()
        )
        if address is None:
            EmailAddress.objects.create(
                user=self, email=self.email, verified=True, primary=True
            )
        elif not (address.verified and address.primary):
            address.verified = address.primary = True
            address.save(update_fields=["verified", "primary"])

    def __str__(self):
        return (
            f"{self.first_name} {self.last_name}"
            if self.first_name and self.last_name
            else self.email
        )

    def get_full_name(self) -> str:
        """get user's full name (i.e. first_name + last_name)"""
        try:
            full_name = f"{self.first_name} {self.last_name}"
            return full_name
        except:
            return ""

    def get_short_name(self) -> str:
        """get user's short name (i.e. first_name or email before @))"""
        return self.first_name if self.first_name else self.email.split("@")[0]

    def get_emails(self) -> list[str]:
        return [self.email]

    def get_preferences(self) -> dict:
        """
        Return normalized user preferences, backfilling defaults in memory.
        Ensures the returned dict always has a 'lang' key.
        Does not persist changes — callers that need to save must do so explicitly.
        """
        prefs = self.preferences
        if not isinstance(prefs, dict):
            prefs = {}
            self.preferences = prefs
        if not is_supported_language(prefs.get("lang")):
            prefs["lang"] = default_language()
        stored_format = prefs.get("date_format")
        if not isinstance(stored_format, str) or stored_format not in self.DATE_FORMATS:
            prefs["date_format"] = default_date_format()
        ui = prefs.get("ui") if isinstance(prefs.get("ui"), dict) else {}
        if ui.get("theme") not in ("light", "dark", "system"):
            ui["theme"] = "system"
        prefs["ui"] = ui
        return prefs

    def language_code(self) -> str:
        """Just the language, resolved against the instance default. Unlike
        get_preferences() this normalizes nothing else, so a read path that
        only needs the language doesn't pay for — or mutate — the rest of the
        preferences dict. Matters on list endpoints, which call it per row.
        """
        prefs = self.preferences if isinstance(self.preferences, dict) else {}
        code = prefs.get("lang")
        return code if is_supported_language(code) else default_language()

    # Maps Django HTML template names to YAML template keys
    _TEMPLATE_KEY_MAP = {
        "registration/first_connexion_email.html": "welcome",
        "registration/first_connexion_email_sso.html": "welcome_sso",
        "registration/password_reset_email.html": "password_reset",
        "tprm/third_party_email.html": "questionnaire_assignment",
    }

    def mailing(self, email_template_name, subject, object="", object_id="", pk=False):
        """
        Sending a mail to a user for password resetting or creation.
        Tries the YAML-based template system first (supports custom overrides),
        falls back to the legacy Django HTML templates.
        """
        template_key = self._TEMPLATE_KEY_MAP.get(email_template_name)
        if template_key:
            from core.email_utils import is_email_template_enabled

            # If call to render_email_template (below) fails because the template is disabled (from settings->templates->email templates),
            # it will still send an email using fallback to legacy Django HTML templates.
            # This prevents it
            if not is_email_template_enabled(template_key):
                logger.info(
                    "Email template is disabled in settings, skipping send",
                    template_key=template_key,
                    recipient=self.email,
                )
                return False

        user_lang = self.get_preferences().get("lang", "en")
        uid = urlsafe_base64_encode(force_bytes(self.pk))
        token = default_token_generator.make_token(self)

        questionnaire_url = (
            f"{settings.CISO_ASSISTANT_URL}/{object}/{object_id}"
            if object
            else settings.CISO_ASSISTANT_URL
        )

        # Build context for the YAML template system
        context = {
            "set_password_url": f"{settings.CISO_ASSISTANT_URL}/first-connexion?uidb64={uid}&token={token}",
            "reset_password_url": f"{settings.CISO_ASSISTANT_URL}/password-reset/confirm?uidb64={uid}&token={token}",
            "questionnaire_url": questionnaire_url
            if object
            else settings.CISO_ASSISTANT_URL,
        }

        # Try YAML template system (supports custom overrides and Markdown)
        if template_key:
            try:
                from core.email_utils import render_email_template

                rendered = render_email_template(
                    template_key, context, locale=user_lang
                )
                if rendered:
                    subject = rendered["subject"]
                    body = rendered["body"]
                    html_body = rendered.get("html_body")
                    return self._send_email(subject, body, html_body)
            except Exception as e:
                logger.warning(
                    "YAML template rendering failed, falling back to Django template",
                    template_key=template_key,
                    exc_info=e,
                )

        # Fallback to legacy Django HTML templates
        header = {
            "email": self.email,
            "root_url": settings.CISO_ASSISTANT_URL,
            "uid": uid,
            "user": self,
            "token": token,
            "protocol": "https",
            "pk": str(pk) if pk else None,
            "object": object,
            "object_id": object_id,
            "questionnaire_url": questionnaire_url,
        }
        with translation_override(user_lang):
            email = render_to_string(email_template_name, header)
            subject = str(subject)

        self._send_email(subject, email, email)

    def _send_email(self, subject, body, html_body=None):
        """Send through the configured mailers; core.mailer handles failover."""
        try:
            mailer.send(subject, body, self.email, html_body=html_body)
        except Exception as error:
            logger.error(
                "Email delivery failed",
                recipient=self.email,
                subject=subject,
                error=error,
            )
            raise
        logger.info("Email sent successfully", recipient=self.email, subject=subject)

    def get_user_groups(self):
        """get the list of user groups containing the user in the form (group_name, builtin)"""
        return [(x.__str__(), x.builtin) for x in self.user_groups.all()]

    def get_roles(self):
        """get the list of roles attached to the user — directly via its user
        groups, via the user groups of its teams and, when IdP-group role
        inheritance is enabled, via the user groups granted by its IdP groups
        (groups-of-groups closure). Kept consistent with the inheritance-aware
        ``permissions`` and ``is_admin()`` so the current-user payload (and the
        role-name nav gating it drives) matches what the user can actually do."""
        from core.models import Team
        from global_settings.utils import idp_group_role_inheritance_enabled

        roles = set(
            self.user_groups.all()
            .values_list("roleassignment__role__name", flat=True)
            .distinct()
        )
        roles |= set(
            Team.inherited_user_groups(self)
            .values_list("roleassignment__role__name", flat=True)
            .distinct()
        )
        if idp_group_role_inheritance_enabled():
            roles |= set(
                self.idp_groups.all()
                .values_list("user_groups__roleassignment__role__name", flat=True)
                .distinct()
            )
        # Groups with no role assignment yield NULL through the join; never
        # surface a null role name in the payload.
        roles.discard(None)
        return list(roles)

    @property
    def is_auditee(self) -> bool:
        """True when the user holds the auditee role on at least one domain."""
        from core.utils import get_respondent_scoped_folder_ids

        return len(get_respondent_scoped_folder_ids(self)) > 0

    @property
    def has_backup_permission(self) -> bool:
        return RoleAssignment.is_access_allowed(
            user=self,
            perm=Permission.objects.get(codename="backup"),
            folder=Folder.get_root_folder(),
        )

    @property
    def has_restore_permission(self) -> bool:
        return RoleAssignment.is_access_allowed(
            user=self,
            perm=Permission.objects.get(codename="restore"),
            folder=Folder.get_root_folder(),
        )

    @property
    def edit_url(self) -> str:
        """get the edit url of the user"""
        return str(
            reverse_lazy(f"{self.__class__.__name__.lower()}-update", args=[self.id])
        )

    @property
    def username(self):
        return self.email

    @staticmethod
    def get_admin_users() -> QuerySet["User"]:
        from global_settings.utils import idp_group_role_inheritance_enabled

        q = Q(user_groups__name="BI-UG-ADM")
        if idp_group_role_inheritance_enabled():
            q |= Q(idp_groups__user_groups__name="BI-UG-ADM")
        return User.objects.filter(q).distinct()

    def is_admin(self) -> bool:
        from global_settings.utils import idp_group_role_inheritance_enabled

        # UserGroup.objects, not self.user_groups: the related manager inherits
        # the viewset's visibility-filtered prefetch, which would hide exactly
        # the membership this answer is about.
        if UserGroup.objects.filter(user=self, name="BI-UG-ADM").exists():
            return True
        return (
            idp_group_role_inheritance_enabled()
            and self.idp_groups.filter(user_groups__name="BI-UG-ADM").exists()
        )

    @property
    def is_local(self) -> bool:
        """
        Indicates whether the user can log in using a local password
        """
        from global_settings.models import GlobalSettings

        if (
            self.is_scim_managed or self.is_jit_provisioned
        ) and not self.keep_local_login:
            return False

        try:
            sso_settings = GlobalSettings.objects.get(
                name=GlobalSettings.Names.SSO
            ).value
        except GlobalSettings.DoesNotExist:
            sso_settings = {}

        return self.is_active and (
            self.keep_local_login
            or not sso_settings.get("is_enabled", False)
            or not sso_settings.get("force_sso", False)
        )

    @property
    def is_sso(self) -> bool:
        """
        Indicates whether the user has a linked SSO (social) account.
        """
        from allauth.socialaccount.models import SocialAccount

        return SocialAccount.objects.filter(user=self).exists()

    def has_mfa_enabled(self) -> bool:
        """
        Check if the user has Multi-Factor Authentication (MFA) enabled.
        Returns True if the user has any active MFA authenticators (TOTP, WebAuthn, etc.).
        """
        # Through the reverse relation, so a prefetch (UserViewSet) answers it.
        return self.authenticator_set.exists()


class Role(NameDescriptionMixin, FolderMixin):
    """A role is a list of permissions"""

    permissions = models.ManyToManyField(
        Permission,
        verbose_name=_("permissions"),
        blank=True,
    )
    builtin = models.BooleanField(default=False)

    def save(self, *args, **kwargs):
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        super().delete(*args, **kwargs)

    def __str__(self) -> str:
        if self.builtin:
            return get_translated_builtin_role_name(self.name)
        return self.name

    fields_to_check = ["name"]


@dataclass
class GrantFolderSet:
    """
    Represent the directly allowed folders ID set (folders on which the user directly has a specific permission).

    Directly allowed means the user directly has the permission on it (not thanks to `RoleAssignment` recursion (`is_recursive=True`)).
    """

    non_recursive_grant_folder_ids: list[uuid.UUID]
    """Represent the list of folder IDs on which the user has the granted permission (non-recursively)."""
    recursive_grant_folder_ids: list[uuid.UUID]
    """
    Represent the list of folder IDs on which the user has the granted permission (recursively).

    **WARNING:** This doesn't contain the IDs of the indirectly allowed folders.
    """

    def get_allowed_folders(self) -> QuerySet[Folder]:
        """Return the `QuerySet` of **ALL** the allowed folder of this `GrantFolderSet` (including the indirectly allowed ones)."""

        non_recursive_ids = self.non_recursive_grant_folder_ids
        recursive_ids = self.recursive_grant_folder_ids

        covered_folders = Folder.objects.filter(
            Q(id__in=non_recursive_ids)
            | Q(id__in=recursive_ids)
            | Q(ancestors__in=recursive_ids)
        )
        return covered_folders

    @staticmethod
    def none() -> GrantFolderSet:
        """Return an empty `GrantFolderSet` (meaning the permission wasn't granted on any folder)."""
        return GrantFolderSet(
            non_recursive_grant_folder_ids=[],
            recursive_grant_folder_ids=[],
        )


class RoleAssignment(NameDescriptionMixin, FolderMixin):
    """fundamental class for CISO Assistant RBAC model, similar to Azure IAM model"""

    if TYPE_CHECKING:
        perimeter_folders: Any  # pragma: no cover
    perimeter_folders = models.ManyToManyField(
        "Folder", verbose_name=_("Domain"), related_name="perimeter_folders"
    )
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, on_delete=models.CASCADE
    )
    user_group = models.ForeignKey(UserGroup, null=True, on_delete=models.CASCADE)
    role = models.ForeignKey(Role, on_delete=models.CASCADE, verbose_name=_("Role"))
    is_recursive = models.BooleanField(_("sub folders are visible"), default=False)
    builtin = models.BooleanField(default=False)

    def save(self, *args, **kwargs):
        if (
            self.user_group_id is not None
            and self.role.builtin
            and self.role.name == RoleCodename.THIRD_PARTY_RESPONDENT.value
            and self.folder.content_type != Folder.ContentType.ENCLAVE
        ):
            # Recursive by design: anywhere but a third-party workspace, the
            # respondent role would open a whole domain to the third party.
            # Groups only, as that is how a third party gets the role. A direct
            # assignment is a service account's, stored in the root folder
            # whatever it reaches.
            raise ValidationError("respondentRoleOnlyInThirdPartyWorkspace")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        super().delete(*args, **kwargs)

    def __str__(self) -> str:
        folder_names = list(self.perimeter_folders.values_list("name", flat=True))
        role_name = self.role.name

        principal_type = "user_group" if self.user_group else "user"
        principal_name = self.user_group.name if self.user_group else self.user

        return f"id={self.id}, folders={folder_names}, is_recursive={self.is_recursive}, role={role_name}, {principal_type}: {principal_name}"

    @staticmethod
    def get_role_assignments_from_user(
        user: AbstractBaseUser | AnonymousUser,
    ) -> QuerySet[RoleAssignment]:
        if not isinstance(user, User):
            return RoleAssignment.objects.none()

        if not user.is_active:
            return RoleAssignment.objects.none()

        from core.models import Team
        from global_settings.utils import idp_group_role_inheritance_enabled

        filter_query = (
            Q(user=user)
            | Q(user_group__user=user)
            | Q(user_group__in=Team.inherited_user_groups(user).values("id"))
        )

        if idp_group_role_inheritance_enabled():
            filter_query |= Q(user_group__idp_groups__users=user)

        user_role_assignments = RoleAssignment.objects.filter(filter_query).distinct()

        if user.is_third_party:
            # A third party works in third-party workspaces only: an assignment
            # reaching any other folder grants it nothing, however it was made.
            user_role_assignments = user_role_assignments.exclude(
                perimeter_folders__in=Folder.objects.exclude(
                    content_type=Folder.ContentType.ENCLAVE
                )
            )

        return user_role_assignments

    @staticmethod
    def _resolve_permission(
        permission: tuple[PermissionPrefix, type[models.Model]] | Permission,
    ) -> Permission:
        """
        Resolve and return a django `Permission` based on a `(permission_type, model)` tuple, example:

        ```
        permission = RoleAssignment._resolve_permission(("view", AppliedControl))
        assert isisntance(permission, Permission)
        assert permission.codename == "view_appliedcontrol"
        ```

        If a `Permission` `permission` is passed to this function, the function will return the `permission` itself.
        """
        if isinstance(permission, Permission):
            return permission

        perm_prefix, model = permission

        if model is User and perm_prefix in ("backup", "restore"):
            codename = perm_prefix
        else:
            model_name = model.__name__.lower()
            codename = f"{perm_prefix}_{model_name}"

        permission = Permission.objects.get(codename=codename)
        return permission

    @staticmethod
    def is_access_allowed(
        user: AbstractBaseUser | AnonymousUser,
        perm: Permission,
        folder: Folder,
    ) -> bool:
        """Return `True` if the `user` `User` has the `perm` `Permission` on the `folder` `Folder`, return `False` otherwise."""
        from core.models import FilteringLabel

        if not isinstance(user, User):
            return False

        if not delegation_allows(perm.codename):
            return False

        model = perm.content_type.model_class()
        perm_prefix = perm.codename.split("_")[0]

        if model is Permission:
            # Everyone can view permissions, no one can add/change/delete them.
            return perm_prefix == "view"

        if perm_prefix == "add" and model is FilteringLabel:
            # If the `user` has the `"add_filteringlabel"` permission on any folder.
            # Then he can add a `FilteringLabel` in ALL the folders (in any folder).
            stored_assignments, _ = RoleAssignment._get_permission_grant_sources(
                user, perm
            )
            return stored_assignments.exists()

        focused_folder_id = Folder.get_focused_folder_id()
        if focused_folder_id is not None:
            is_folder_focused = (
                folder.id == focused_folder_id
                or folder.ancestors.filter(id=focused_folder_id).exists()
            )
            # We don't want the focus mode to hide the root folder (when the user has access to it).
            # As it would hide import global objects (see PR #4470).
            # So we don't return `False` if the `folder` is the root folder.
            if (not is_folder_focused) and (not folder.is_root()):
                return False

        grant_folder_set = RoleAssignment._get_grant_folder_set(user, perm)
        non_recursive_ids = set(grant_folder_set.non_recursive_grant_folder_ids)
        recursive_ids = set(grant_folder_set.recursive_grant_folder_ids)

        if folder.id in non_recursive_ids or folder.id in recursive_ids:
            return True

        if not recursive_ids:
            return False

        return folder.ancestors.filter(id__in=recursive_ids).exists()

    @staticmethod
    def is_object_accessible(
        user: AbstractBaseUser | AnonymousUser,
        perm_prefix: PermissionPrefix,
        model: type[models.Model],
        id: uuid.UUID,
    ) -> bool:
        """
        Return `True` if the `user` has the (`perm_prefix`, `model`) permission on the specific object identified by `id`.

        Return `False` otherwise.
        """
        from core.models import Actor

        if not isinstance(user, User):
            return False

        if model is Permission:
            # Everyone can view permissions, no one can add/change/delete them.
            return perm_prefix == "view"

        obj = model.objects.filter(id=id).first()
        if obj is None:
            return False

        if model is Actor:
            if not isinstance(obj, Actor):
                raise AssertionError("Unreachable.")

            # The actor accessibility check is based on its `actor.specific` type (`User`/`Team`/`Entity`).
            obj = obj.specific
            model = type(obj)

        permission = RoleAssignment._resolve_permission((perm_prefix, model))

        # Not all objects (`obj`) have a `folder` field.
        # So we need `get_iam_folder_id` to resolve their folder (IAM folder).
        iam_scope_folder_id = RoleAssignment.get_iam_folder_id(obj)

        if not isinstance(iam_scope_folder_id, uuid.UUID):
            raise ValueError(
                f"IAM scope folder not found for object {obj!r} of type {model.__qualname__!r}!"
            )

        iam_folder = Folder.objects.get(id=iam_scope_folder_id)

        from core.utils import respondent_hidden_rows

        hidden = respondent_hidden_rows(user, model)
        if hidden is not None and model.objects.filter(hidden, id=obj.id).exists():
            return False
        return RoleAssignment.is_access_allowed(user, permission, iam_folder)

    @staticmethod
    def is_object_readable(
        user: AbstractBaseUser | AnonymousUser, model: type[models.Model], id: uuid.UUID
    ) -> bool:
        return RoleAssignment.is_object_accessible(user, "view", model, id)

    @staticmethod
    def _get_default_role_folder_ids(
        principal: AbstractBaseUser | AnonymousUser | UserGroup,
    ) -> QuerySet[uuid.UUID]:
        """Return the folder IDs of the folders whose `default_role` is granted to the `principal` principal."""

        if isinstance(principal, User) and principal.is_third_party:
            # Third-parties shouldn't be granted any `folder.default_role` (Defense-in-depth protection).
            # (as they should only have rights on `ENCLAVE` folders).
            return Folder._get_empty_id_queryset()

        if isinstance(principal, UserGroup):
            role_assignments = RoleAssignment.objects.filter(user_group=principal)
        else:
            role_assignments = RoleAssignment.get_role_assignments_from_user(principal)

        # Only role assignments linked to a (obviously non-NULL) `UserGroup(builtin=True)` can grant the `default_role`.
        # (This prevents default roles from being granted to service accounts (`ServiceAccount`) (as their role assignments can't have a non-NULL `role_assignment.user_group`)).
        # (This also prevent custom user groups from granting default roles).
        # These role assignments can grant default roles (`folder.default_role`) in their ancestor folders.
        default_role_granting_role_assignments = role_assignments.filter(
            user_group__builtin=True
        )

        # Candidate folder which `default_role` may be granted to the `principal`.
        unfiltered_default_role_folder_candidates = (
            default_role_granting_role_assignments.values_list(
                "perimeter_folders__id", flat=True
            ).distinct()
        )

        # Enclaved folders are excluded from the `default_role` mechanism (as we don't want third-parties to be granted default roles).
        default_role_folder_candidates = (
            Folder.objects.filter(
                id__in=unfiltered_default_role_folder_candidates,
            )
            .exclude(
                content_type=Folder.ContentType.ENCLAVE,
            )
            .exclude(
                ancestors__content_type=Folder.ContentType.ENCLAVE,
            )
        )

        # A user can be granted folder's `default_role` ONLY IF he has an "default role granting `RoleAssignment`" on its folder subtree.
        default_role_folders = Folder.objects.filter(
            Q(
                descendants__in=Folder.objects.filter(
                    id__in=default_role_folder_candidates
                )
            )
            | Q(id__in=default_role_folder_candidates),
            default_role__isnull=False,
        )

        default_role_folder_ids = (
            default_role_folders.values_list("id", flat=True).distinct().order_by()
        )
        return default_role_folder_ids

    @staticmethod
    def _get_permission_grant_sources(
        principal: AbstractBaseUser | AnonymousUser | UserGroup,
        permission: Permission | None,
    ) -> tuple[QuerySet[RoleAssignment], QuerySet[Folder]]:
        """
        Return a tuple containing:

        - `role_assignments`: The `principal`'s role assignments to this `permission`.
        - `default_role_folders`: The folders which grants this `permission` to the user with their `folder.default_role`.
        """
        if isinstance(principal, User):
            role_assignments = RoleAssignment.get_role_assignments_from_user(principal)
        elif isinstance(principal, UserGroup):
            role_assignments = RoleAssignment.objects.filter(user_group=principal)
        else:
            role_assignments = RoleAssignment.objects.none()

        default_role_folders = Folder.objects.filter(
            id__in=RoleAssignment._get_default_role_folder_ids(principal)
        )

        if permission is not None:
            role_assignments = role_assignments.filter(role__permissions=permission)
            default_role_folders = default_role_folders.filter(
                default_role__permissions=permission
            )

        return role_assignments, default_role_folders

    @staticmethod
    def _get_grant_folder_set(
        user: AbstractBaseUser | AnonymousUser,
        permission: tuple[PermissionPrefix, type[models.Model]] | Permission,
    ) -> GrantFolderSet:
        """Return the set of allowed folders IDs (as a `GrantFolderSet`)."""
        if not isinstance(user, User):
            return GrantFolderSet.none()

        permission = RoleAssignment._resolve_permission(permission)
        if not delegation_allows(permission.codename):
            return GrantFolderSet.none()

        role_assignments, default_role_folders = (
            RoleAssignment._get_permission_grant_sources(user, permission)
        )

        # `.order_by()` disable the model's default ordering (which can cause problems for `.union` (unioned querysets)).
        role_assignment_pairs = role_assignments.order_by().values_list(
            "perimeter_folders__id", "is_recursive"
        )
        default_role_pairs = (
            default_role_folders.annotate(
                grant_is_recursive=Value(False, output_field=BooleanField())
            )
            .order_by()
            .values_list("id", "grant_is_recursive")
        )
        directly_accessible_folder_pairs = role_assignment_pairs.union(
            default_role_pairs
        ).order_by()

        non_recursive_grant_folder_ids: list[uuid.UUID] = []
        recursive_grant_folder_ids: list[uuid.UUID] = []

        for folder_id, is_recursive in directly_accessible_folder_pairs:
            if folder_id is None:
                # A `RoleAssignment` with no `perimeter_folders` will have a `None` `folder_id`.
                continue
            if is_recursive:
                recursive_grant_folder_ids.append(folder_id)
            else:
                non_recursive_grant_folder_ids.append(folder_id)

        return GrantFolderSet(
            non_recursive_grant_folder_ids=non_recursive_grant_folder_ids,
            recursive_grant_folder_ids=recursive_grant_folder_ids,
        )

    @staticmethod
    def _get_directly_granted_permissions(
        principal: AbstractBaseUser | AnonymousUser | UserGroup,
        permission: Permission | None = None,
    ) -> QuerySet:
        """
        Return a `QuerySet` of 4-tuples containing these values:

        - `folder_id`: Folder ID of the permission is assigned to (`folder.id`).
        - `perm_codename`: Permission codename (`permission.codename`).
        - `perm_name`: Permission name (`permission.name`).
        - `is_recursive`: Is the permission granted to the `descendants` of the `folder_id` `Folder`.

        **WARNING:** Rare (but yet theorically possible) edge case to keep in mind.

        - `folder_id` can be `None` (if a `RoleAssignment` has no `perimeter_folders`).
        - `perm_codename` and `perm_name` can be `None` (if a `Role` has no permissions)
        """
        role_assignments, default_role_folders = (
            RoleAssignment._get_permission_grant_sources(principal, permission)
        )

        role_assignments_granted_permissions = role_assignments.values_list(
            "perimeter_folders__id",
            "role__permissions__codename",
            "role__permissions__name",
            "is_recursive",
        )
        default_role_granted_permissions = default_role_folders.annotate(
            # Default role permissions are always non-recursive.
            is_recursive=Value(False, output_field=BooleanField())
        ).values_list(
            "id",
            "default_role__permissions__codename",
            "default_role__permissions__name",
            "is_recursive",
        )

        # `.order_by()` disable the model's default ordering (which can cause problems for `.union` (unioned querysets)).
        directly_granted_permissions = (
            role_assignments_granted_permissions.order_by()
            .union(default_role_granted_permissions.order_by())
            .order_by()
        )
        return directly_granted_permissions

    @staticmethod
    def get_allowed_folder_ids(
        user: AbstractBaseUser | AnonymousUser,
        permission: tuple[PermissionPrefix, type[models.Model]] | Permission,
        *,
        base_folder: Optional[Folder] = None,
    ) -> QuerySet[uuid.UUID]:
        """
        Return the `QuerySet` of allowed folder IDs for a specific permission.

        The `permission` is either a (`perm_prefix`, `model`) pair (e.g. `("view", AppliedControl)`) or a django `Permission`.

        Example:
        ```
        def can_add_applied_control(user: User, applied_control: AppliedControl) -> bool:
            allowed_folder_ids = RoleAssignment.get_allowed_folder_ids(user, ("add", AppliedControl))

            allowed_to_add = Folder.objects.filter(
                id=applied_control.folder.id,
                id__in=allowed_folder_ids,
            ).exists()
            return allowed_to_add
        ```

        If `base_folder` is specified, only descendant folder IDs of `base_folder` will be retained.

        If `base_folder` is specified AND the `focus_folder_id_var` context variable is set THEN:

        Both the `base_folder` and the `focused_folder` will compete to be the become the effective base folder (`effective_focused_folder`).

        - If `base_folder` is a descendant of (or equal to) `focused_folder`, `base_folder` becomes the effective base folder (it's the narrower scope).
        - If `focused_folder` is a descendant of `base_folder`, `focused_folder` becomes the effective base folder (it's the narrower scope).
        - Otherwise (`base_folder` and `focused_folder` are in disjoint subtrees), NO folder is allowed: an empty `QuerySet` is returned.
        """

        if not isinstance(user, User):
            return Folder._get_empty_id_queryset()

        grant_folder_set = RoleAssignment._get_grant_folder_set(user, permission)

        focused_folder_id = Folder.get_focused_folder_id()
        effective_base_folder_id = base_folder.id if base_folder is not None else None

        if focused_folder_id is not None:
            if base_folder is None:
                effective_base_folder_id = focused_folder_id

            elif base_folder.id != focused_folder_id:
                base_is_descendant_of_focus = base_folder.ancestors.filter(
                    pk=focused_folder_id
                ).exists()

                if base_is_descendant_of_focus:
                    # `base_folder` is the narrower scope.
                    effective_base_folder_id = base_folder.id
                elif Folder.objects.filter(
                    id=focused_folder_id, ancestors=base_folder.id
                ).exists():
                    # The focused folder is the narrower scope.
                    effective_base_folder_id = focused_folder_id
                else:
                    # If `base_folder` and the focused folder are in disjoint subtrees.
                    # Then their subtree intersection is empty (so the user can't access any folder).
                    return Folder._get_empty_id_queryset()

        allowed_folders = grant_folder_set.get_allowed_folders()

        if effective_base_folder_id is not None:
            folder_filter = Q(id=effective_base_folder_id) | Q(
                ancestors=effective_base_folder_id
            )

            if focused_folder_id is not None:
                # We don't want the focus mode to hide the root folder (when the user has access to it).
                # As it would hide import global objects (see PR #4470).
                root_folder_id = Folder.get_root_folder_id()
                if root_folder_id is not None:
                    folder_filter |= Q(id=root_folder_id)

            allowed_folders = allowed_folders.filter(folder_filter)

        allowed_folder_ids = (
            allowed_folders.values_list("id", flat=True)
            .distinct()
            # `.order_by()` disable the model's default ordering (which can cause problems for `.union` (unioned querysets)).
            .order_by()
        )
        return allowed_folder_ids

    @staticmethod
    def _get_actor_accessible_ids_by_perm(
        user: AbstractBaseUser | AnonymousUser, perm_prefix: NativePermissionPrefix
    ) -> QuerySet[uuid.UUID]:
        from core.models import Actor, Team
        from tprm.models import Entity

        user_folder_ids = RoleAssignment.get_allowed_folder_ids(
            user, (perm_prefix, User)
        )
        team_folder_ids = RoleAssignment.get_allowed_folder_ids(
            user, (perm_prefix, Team)
        )
        entity_folder_ids = RoleAssignment.get_allowed_folder_ids(
            user, (perm_prefix, Entity)
        )

        allowed_actors = Actor.objects.annotate(
            iam_folder_id=Case(
                When(user__isnull=False, then=F("user__folder_id")),
                When(team__isnull=False, then=F("team__folder_id")),
                default=F("entity__folder_id"),
            ),
        ).filter(
            Q(user__isnull=False, iam_folder_id__in=user_folder_ids)
            | Q(team__isnull=False, iam_folder_id__in=team_folder_ids)
            | Q(entity__isnull=False, iam_folder_id__in=entity_folder_ids)
        )

        allowed_actor_ids = allowed_actors.values_list("id", flat=True)
        return allowed_actor_ids

    @staticmethod
    def _get_permission_accessible_ids(
        perm_prefix: NativePermissionPrefix,
    ) -> QuerySet[uuid.UUID]:
        # No user (even admin) SHALL be able to change/delete `Permission` objects.
        if perm_prefix != "view":
            return Permission.objects.none().values_list("id", flat=True)

        return get_permission_catalog().values_list("id", flat=True)

    @staticmethod
    def get_iam_folder_field(model: type[models.Model]) -> str:
        """
        Return the folder ID field with which the IAM perform permission checks on.

        Examples:
        ```
        assert get_iam_folder_field(Folder) == "id"
        assert get_iam_folder_field(AppliedControl) == "folder_id"
        assert get_iam_folder_field(RiskScenario) == "risk_assessment__folder_id"
        ```
        """
        if model is Folder:
            return "id"

        field_names = {f.name for f in model._meta.get_fields()}

        if "folder" in field_names:
            return "folder_id"

        # TRACE: model.IAM_SCOPE_FIELD
        iam_scope_field_name = getattr(
            model, "IAM_SCOPE_FIELD", Folder.IAM_NOT_IMPLEMENTED
        )

        # If `model.IAM_SCOPE_FIELD` can be set to these special values to disable the IAM for the objects of this model.
        if iam_scope_field_name in [
            Folder.IAM_NOT_IMPLEMENTED,
            Folder.IAM_SPECIAL_CASE,
        ]:
            raise Folder.IAMNotImplementedError(
                f"IAM not implemented for model {model.__qualname__}"
            )

        if iam_scope_field_name in field_names:
            scope_model = model._meta.get_field(iam_scope_field_name).related_model
            return f"{iam_scope_field_name}__{RoleAssignment.get_iam_folder_field(scope_model)}"

        raise NotImplementedError(f"Model {model.__qualname__} not supported.")

    @staticmethod
    def get_iam_folder_id(obj: models.Model) -> uuid.UUID:
        """
        Return the folder ID field with which the IAM perform permission checks on.

        (Some object don't have `folder` field we need this function to get the IAM folder of a generic (unknown type) object (`obj`)).
        """

        model = type(obj)
        iam_folder_field = RoleAssignment.get_iam_folder_field(model)

        if iam_folder_field == "id":
            return obj.id

        if iam_folder_field == "folder_id":
            return obj.folder_id

        scope_field = iam_folder_field.split("__", 1)[0]
        return RoleAssignment.get_iam_folder_id(getattr(obj, scope_field))

    @staticmethod
    def _get_accessible_ids(
        user: AbstractBaseUser | AnonymousUser,
        perm_prefix: Literal["view", "change", "delete"],
        model: type[models.Model],
        # The `folder` argument name should be replaced by `base_folder` (we should do it later as it will cause a lot of line changes throughout the codebase)
        folder: Optional[Folder],
    ) -> QuerySet[uuid.UUID]:
        """
        Return all the accessible object IDs for the `perm_prefix` permission (prefix) on the `user` have on the `model`.

        E.g. `RoleAssignment._get_accessible_ids(user, "view", AppliedControl, None)` will return all the `AppliedControl` object IDs the `user` has the permission to view.

        The last argument (`folder`) serves as the base folder (only objects IDs from the `folder` subtree will be kept).

        If `folder` is set to `None` the base folder will be the root folder (meaning no objects will be filtered out by it as any object is in the root folder subtree).
        """
        from core.models import Actor

        if folder is None:
            folder = Folder.get_root_folder()

        if perm_prefix not in ("view", "change", "delete"):
            raise AssertionError(
                f"The following permission prefix isn't allowed for this function: {perm_prefix!r}"
            )

        if not isinstance(user, User):
            return model.objects.none().values_list("id", flat=True)

        if model is Permission:
            return RoleAssignment._get_permission_accessible_ids(perm_prefix)

        if model is Actor:
            return RoleAssignment._get_actor_accessible_ids_by_perm(user, perm_prefix)

        allowed_folder_ids = RoleAssignment.get_allowed_folder_ids(
            user, (perm_prefix, model), base_folder=folder
        )
        iam_folder_field = RoleAssignment.get_iam_folder_field(model)

        accessible_object_ids_query = Q(
            **{f"{iam_folder_field}__in": allowed_folder_ids}
        )

        from core.utils import respondent_hidden_rows

        hidden = respondent_hidden_rows(user, model)
        if hidden is not None:
            accessible_object_ids_query &= ~hidden

        accessible_object_ids = model.objects.filter(
            accessible_object_ids_query
        ).values_list("id", flat=True)

        return accessible_object_ids

    @staticmethod
    def get_viewable_object_ids(
        user: AbstractBaseUser | AnonymousUser,
        model: type[models.Model],
        folder: Optional[Folder] = None,
    ) -> QuerySet[uuid.UUID]:
        """
        Return the `QuerySet`(iterable) of `model` objects IDs the `user` is allowed to view.

        The `folder` argument is an optional `Folder` used to only get objects IDs under the `folder` `Folder` subtree.
        """
        return RoleAssignment._get_accessible_ids(user, "view", model, folder)

    @staticmethod
    def get_changeable_object_ids(
        user: AbstractBaseUser | AnonymousUser,
        model: type[models.Model],
        folder: Optional[Folder] = None,
    ) -> QuerySet[uuid.UUID]:
        """
        Return the `QuerySet`(iterable) of `model` objects IDs the `user` is allowed to change(edit).

        The `folder` argument is an optional `Folder` used to only get objects IDs under the `folder` `Folder` subtree.
        """
        return RoleAssignment._get_accessible_ids(user, "change", model, folder)

    @staticmethod
    def get_deletable_object_ids(
        user: AbstractBaseUser | AnonymousUser,
        model: type[models.Model],
        folder: Optional[Folder] = None,
    ) -> QuerySet[uuid.UUID]:
        """
        Return the `QuerySet`(iterable) of `model` objects IDs the `user` is allowed to delete(edit).

        The `folder` argument is an optional `Folder` used to only get objects IDs under the `folder` `Folder` subtree.
        """
        return RoleAssignment._get_accessible_ids(user, "delete", model, folder)

    def is_user_assigned(self, user: User) -> bool:
        """Determines if a user is assigned to the role assignment"""
        if user == self.user:
            return True
        if self.user_group is None:
            return False
        return self.user_group in user.user_groups.all()

    @staticmethod
    def has_permission_anywhere(
        principal: AbstractBaseUser | AnonymousUser | UserGroup, codename: str
    ) -> bool:
        """
        Return `True` if the `principal` has the `codename` (e.g. `"view_appliedcontrol"`) django `Permission` on any `Folder`.

        Or return `False` otherwise.
        """
        if not isinstance(principal, (User, UserGroup)):
            return False
        if not delegation_allows(codename):
            return False

        permission = Permission.objects.get(codename=codename)
        return RoleAssignment._get_directly_granted_permissions(
            principal, permission
        ).exists()

    @staticmethod
    def users_with_permission_anywhere(
        permissions: QuerySet[Permission],
    ) -> QuerySet["User"]:
        """
        Batch form of `has_permission_anywhere` for users: the users holding any
        of `permissions` on any `Folder`, in one query instead of one per user.

        Same grant sources as `_get_permission_grant_sources`: the user's own,
        group, team group and (when inherited) IdP-group role
        assignments, and the `folder.default_role` a builtin-group assignment
        grants on its folders and their ancestors, outside enclaves and never to
        third parties. Inactive users hold nothing.
        """
        from core.models import Team
        from global_settings.utils import idp_group_role_inheritance_enabled

        roles = Role.objects.filter(permissions__in=permissions)
        default_role_folders = Folder.objects.filter(
            default_role__permissions__in=permissions
        )
        # Folders whose builtin-group assignments grant one of those default roles.
        default_role_grant_folders = (
            Folder.objects.filter(
                Q(id__in=default_role_folders) | Q(ancestors__in=default_role_folders)
            )
            .exclude(content_type=Folder.ContentType.ENCLAVE)
            .exclude(ancestors__content_type=Folder.ContentType.ENCLAVE)
        )

        group_paths = ["user_groups"]
        if idp_group_role_inheritance_enabled():
            group_paths.append("idp_groups__user_groups")
        grants = [Q(roleassignment__role__in=roles)]
        for path in group_paths:
            grants.append(Q(**{f"{path}__roleassignment__role__in": roles}))
            grants.append(
                Q(
                    **{
                        f"{path}__builtin": True,
                        f"{path}__roleassignment__perimeter_folders__in": (
                            default_role_grant_folders
                        ),
                    },
                    is_third_party=False,
                )
            )

        # Same filters as Team.inherited_user_groups, from the user side.
        team_groups = UserGroup.objects.filter(Team.inheritable())
        team_groups_with_permission = (
            team_groups.filter(roleassignment__role__in=roles),
            team_groups.filter(
                builtin=True,
                roleassignment__perimeter_folders__in=default_role_grant_folders,
            ),
        )
        for team_path in ("led_teams", "deputy_teams", "teams"):
            for groups in team_groups_with_permission:
                grants.append(
                    Q(**{f"{team_path}__user_groups__in": groups}, is_third_party=False)
                )

        # One semi-join per grant source: OR-ing them in a single filter would
        # join every relation at once.
        holders = Q()
        for grant in grants:
            holders |= Q(id__in=User.objects.filter(grant).values("id"))

        # Same rule as get_role_assignments_from_user: a third party holds only
        # what reaches third-party workspaces and nothing else.
        workspace_assignments = RoleAssignment.objects.filter(role__in=roles).exclude(
            perimeter_folders__in=Folder.objects.exclude(
                content_type=Folder.ContentType.ENCLAVE
            )
        )
        third_party_holders = User.objects.filter(
            Q(roleassignment__in=workspace_assignments)
            | Q(user_groups__roleassignment__in=workspace_assignments),
            is_third_party=True,
        ).values("id")
        return User.objects.filter(
            (holders & Q(is_third_party=False)) | Q(id__in=third_party_holders),
            is_active=True,
        )

    @staticmethod
    def get_permissions(
        principal: AbstractBaseUser | AnonymousUser | UserGroup,
    ) -> dict[str, dict[str, str]]:
        """
        Get all permissions attached to a user/group (direct or indirect).

        Returns: {codename: {"str": Permission.name}}
        """

        if not isinstance(principal, (User, UserGroup)):
            return {}

        return {
            codename: {"str": name}
            for _, codename, name, _ in (
                RoleAssignment._get_directly_granted_permissions(principal)
            )
            # `codename` can be `None` for a `Role` with no permission.
            if codename is not None
        }

    @classmethod
    def get_permissions_per_folder(
        cls,
        principal: AbstractBaseUser | AnonymousUser | UserGroup,
        is_recursive: bool = False,
    ) -> dict[str, set[str]]:
        """
        Return a `folder.id => permission.codename` listing all the permissions (identified by their codenames) granted for each `folder`.

        If `is_recursive` is `True`: the indirectly allowed folders are included (meaning `RoleAssignment.is_recursive` isn't ignored).
        """

        if not isinstance(principal, (User, UserGroup)):
            return {}

        directly_assigned_codenames: dict[uuid.UUID, set[str]] = defaultdict(set)
        recursively_assigned_codenames: dict[uuid.UUID, set[str]] = defaultdict(set)

        for (
            folder_id,
            codename,
            _,
            is_grant_recursive,
        ) in RoleAssignment._get_directly_granted_permissions(principal):
            if folder_id is None or codename is None:
                continue

            directly_assigned_codenames[folder_id].add(codename)
            if is_recursive and is_grant_recursive:
                recursively_assigned_codenames[folder_id].add(codename)

        folder_id_to_codenames: dict[str, set[str]] = defaultdict(set)
        for folder_id, codenames in directly_assigned_codenames.items():
            folder_id_to_codenames[str(folder_id)] |= codenames

        if len(recursively_assigned_codenames) > 0:
            recursive_folder_ids = list(recursively_assigned_codenames.keys())

            for (
                folder_id,
                descendant_folder_id,
            ) in Folder.descendants.through.objects.filter(
                from_folder_id__in=recursive_folder_ids
            ).values_list("from_folder_id", "to_folder_id"):
                folder_id_to_codenames[str(descendant_folder_id)] |= (
                    recursively_assigned_codenames[folder_id]
                )

        return folder_id_to_codenames


@dataclass(frozen=True, slots=True)
class FolderDisplayContext:
    """Information needed to render a folder path in the UI."""

    folder: Folder
    absolute_path: tuple[str, ...]
    relative_path: tuple[str, ...]
    minimal_context: tuple[str, ...]
    depth: int


# -----------------------------
# Personal Access Token
# -----------------------------


class PersonalAccessToken(models.Model):
    """
    Personal Access Token model.
    """

    name = models.CharField(max_length=255)
    auth_token = models.ForeignKey(AuthToken, on_delete=models.CASCADE)

    IAM_SCOPE_FIELD = Folder.IAM_NOT_IMPLEMENTED

    @property
    def created(self):
        return self.auth_token.created

    @property
    def expiry(self):
        return self.auth_token.expiry

    @property
    def digest(self):
        return self.auth_token.digest

    def __str__(self):
        return f"{self.auth_token.user.email} : {self.name} : {self.auth_token.digest}"


# -----------------------------
# IdP groups (SCIM federation)
# -----------------------------


class IdPGroup(AbstractBaseModel, FolderMixin):
    """External IdP group provisioned via SCIM. ``users`` is SCIM-managed;
    ``user_groups`` (the CISO groups it grants) is admin-managed. Folder-scoped
    (defaults to the root folder) so it participates in RBAC like UserGroup."""

    class Source(models.TextChoices):
        SCIM = "scim", _("SCIM")
        SSO = "sso", _("SSO")

    name = models.CharField(max_length=512, unique=True, verbose_name=_("Name"))
    user_groups = models.ManyToManyField(
        UserGroup,
        related_name="idp_groups",
        blank=True,
        verbose_name=_("User groups"),
    )
    source = models.CharField(
        max_length=8,
        choices=Source.choices,
        null=True,
        blank=True,
        verbose_name=_("Source"),
    )

    class Meta:
        verbose_name = _("IdP group")
        verbose_name_plural = _("IdP groups")

    def __str__(self):
        return self.name


class SCIMToken(models.Model):
    """Knox-backed bearer token for SCIM 2.0 provisioning. Admin-only."""

    name = models.CharField(max_length=255, default="SCIM provisioning token")
    auth_token = models.ForeignKey(
        AuthToken,
        on_delete=models.CASCADE,
        related_name="scim_token",
    )

    IAM_SCOPE_FIELD = Folder.IAM_NOT_IMPLEMENTED

    class Meta:
        verbose_name = "SCIM token"
        verbose_name_plural = "SCIM tokens"

    @property
    def created(self):
        return self.auth_token.created

    @property
    def digest(self):
        return self.auth_token.digest

    def __str__(self):
        return f"{self.name} : {self.auth_token.digest}"


class ServiceAccount(AbstractBaseModel):
    """Machine principal with local or federated authentication."""

    SECRET_PREFIX = "ca_sa."
    _SECRET_PREVIEW_VISIBLE_CHARS = 3
    _SECRET_PREVIEW_MASK = "•" * 8

    class IdentitySource(models.TextChoices):
        LOCAL = "local", _("Local")
        FEDERATED = "federated", _("Federated")

    # Capped at 100 to match allauth's Client.name, which it's copied into verbatim.
    name = models.CharField(max_length=100, unique=True, verbose_name=_("Name"))
    description = models.TextField(blank=True, null=True)
    identity_source = models.CharField(
        max_length=16,
        choices=IdentitySource.choices,
        default=IdentitySource.LOCAL,
        verbose_name=_("Identity source"),
    )
    client = models.OneToOneField(
        Client,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="service_account",
    )
    social_app = models.ForeignKey(
        SocialApp,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="federated_service_accounts",
    )
    federated_subject = models.CharField(max_length=255, null=True, blank=True)
    user = models.OneToOneField(
        User,
        on_delete=models.PROTECT,
        related_name="service_account",
    )
    role = models.ForeignKey(
        Role,
        on_delete=models.PROTECT,
        related_name="service_accounts",
    )
    created_by = models.ForeignKey(
        User,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="created_service_accounts",
    )
    is_active = models.BooleanField(default=True)
    expiry_date = models.DateField(
        blank=True,
        null=True,
        verbose_name=_("Expiry date"),
    )
    previous_secret_hash = models.CharField(max_length=200, null=True, blank=True)
    previous_secret_expires_at = models.DateTimeField(null=True, blank=True)
    secret_preview = models.CharField(max_length=32, blank=True, default="")

    # The IAM let you perform an action on the `ServiceAccount` if you have the appropriate permission in its `user.folder`.
    IAM_SCOPE_FIELD = "user"

    class Meta:
        verbose_name = _("Service account")
        verbose_name_plural = _("Service accounts")
        unique_together = (("social_app", "federated_subject"),)

    @property
    def role_assignment(self) -> RoleAssignment | None:
        return RoleAssignment.objects.filter(user=self.user, role=self.role).first()

    @classmethod
    def generate_secret(cls) -> str:
        # token_urlsafe rather than allauth's default (Django's SECRET_KEY
        # charset): the secret travels in form-encoded token requests and
        # shell command lines, where &, +, %, ! and $ corrupt or split the
        # value. 32 bytes = 43 chars of [A-Za-z0-9_-], ~256 bits.
        return cls.SECRET_PREFIX + secrets.token_urlsafe(32)

    @classmethod
    def secret_preview_for(cls, secret: str) -> str:
        visible = secret[: len(cls.SECRET_PREFIX) + cls._SECRET_PREVIEW_VISIBLE_CHARS]
        return visible + cls._SECRET_PREVIEW_MASK

    def deactivate(self):
        """Disable the account and revoke local tokens."""
        self.is_active = False
        self.save(update_fields=["is_active", "updated_at"])
        if self.identity_source == self.IdentitySource.LOCAL:
            self.client.set_grant_types([])
            self.client.save(update_fields=["grant_types"])
            Token.objects.filter(client=self.client).delete()
        self.user.is_active = False
        self.user.save(update_fields=["is_active"])

    def activate(self):
        self.is_active = True
        self.save(update_fields=["is_active", "updated_at"])
        if self.identity_source == self.IdentitySource.LOCAL:
            self.client.set_grant_types([Client.GrantType.CLIENT_CREDENTIALS])
            self.client.save(update_fields=["grant_types"])
        self.user.is_active = True
        self.user.save(update_fields=["is_active"])

    def rotate_secret(self, grace_period: timedelta | None = None) -> str:
        """Rotate the local secret and revoke outstanding tokens."""
        if self.identity_source != self.IdentitySource.LOCAL:
            raise ValueError(
                "Federated service accounts have no local secret to rotate."
            )
        plain_secret = self.generate_secret()
        if grace_period:
            self.previous_secret_hash = self.client.secret  # already hashed
            self.previous_secret_expires_at = timezone.now() + grace_period
        else:
            self.previous_secret_hash = None
            self.previous_secret_expires_at = None
        self.secret_preview = self.secret_preview_for(plain_secret)
        self.save(
            update_fields=[
                "previous_secret_hash",
                "previous_secret_expires_at",
                "secret_preview",
                "updated_at",
            ]
        )
        self.client.set_secret(plain_secret)
        self.client.save(update_fields=["secret"])
        Token.objects.filter(client=self.client).delete()
        return plain_secret

    def delete(self, *args, **kwargs):
        client, user, role = self.client, self.user, self.role
        with transaction.atomic():
            result = super().delete(*args, **kwargs)
            if client is not None:
                client.delete()  # cascades outstanding OIDC tokens
            user.delete()  # cascades the role assignment
            if not role.builtin:
                role.delete()
        return result

    def __str__(self):
        return self.name


class ConnectedAppUse(models.Model):
    """When a user authorized an app, and when its tokens were last accepted.

    Kept apart from allauth's Token rows: access tokens are replaced every hour,
    and the date would go with them.
    """

    THROTTLE = timedelta(minutes=1)

    IAM_SCOPE_FIELD = Folder.IAM_NOT_IMPLEMENTED

    user = models.ForeignKey(
        User, on_delete=models.CASCADE, related_name="connected_app_uses"
    )
    client = models.ForeignKey(Client, on_delete=models.CASCADE, related_name="+")
    authorized_at = models.DateTimeField(null=True, blank=True)
    last_used_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["user", "client"], name="unique_connected_app_use"
            )
        ]

    @classmethod
    def record(cls, user_id, client_id) -> None:
        # this runs on every call: within THROTTLE, the cache answers and the
        # database is not touched
        key = f"connected-app-use:{user_id}:{client_id}"
        if not cache.add(key, True, cls.THROTTLE.total_seconds()):
            return
        cls.objects.update_or_create(
            user_id=user_id,
            client_id=client_id,
            defaults={"last_used_at": timezone.now()},
        )

    @classmethod
    def record_authorization(cls, user_id, client_id) -> None:
        cls.objects.update_or_create(
            user_id=user_id,
            client_id=client_id,
            defaults={"authorized_at": timezone.now()},
        )


class ConnectionProfile(models.Model):
    """What an AI app may do once connected: read always, plus any of create,
    update and delete. It only narrows: the app never gets more than the user
    who connects it, and never the control plane."""

    ACTIONS = ("read", "create", "update", "delete")

    IAM_SCOPE_FIELD = Folder.IAM_NOT_IMPLEMENTED

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    name = models.CharField(max_length=100, unique=True)
    description = models.TextField(blank=True, default="")
    can_create = models.BooleanField(default=False)
    can_update = models.BooleanField(default=False)
    can_delete = models.BooleanField(default=False)
    builtin = models.BooleanField(default=False)
    is_default = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["name"]

    def __str__(self) -> str:
        return self.name

    @property
    def actions(self) -> list[str]:
        allowed = {
            "read": True,
            "create": self.can_create,
            "update": self.can_update,
            "delete": self.can_delete,
        }
        return [action for action in self.ACTIONS if allowed[action]]

    @property
    def rank(self) -> tuple[int, ...]:
        return (len(self.actions), self.can_delete, self.can_update)

    @staticmethod
    def builtin_name(create: bool, update: bool, delete: bool) -> str:
        words = ["create"] * create + ["update"] * update + ["delete"] * delete
        if not words:
            return "Read only"
        if len(words) == 1:
            return f"Read and {words[0]}"
        return "Read, " + ", ".join(words[:-1]) + f" and {words[-1]}"

    @classmethod
    def default(cls) -> "ConnectionProfile | None":
        return cls.objects.filter(is_default=True).first()

    @classmethod
    def matching(cls, create: bool, update: bool, delete: bool):
        return cls.objects.filter(
            builtin=True, can_create=create, can_update=update, can_delete=delete
        ).first()

    @classmethod
    def sync_builtin(cls) -> None:
        """One built-in profile per combination of create, update and delete."""
        for create in (False, True):
            for update in (False, True):
                for delete in (False, True):
                    cls.objects.update_or_create(
                        name=cls.builtin_name(create, update, delete),
                        defaults={
                            "can_create": create,
                            "can_update": update,
                            "can_delete": delete,
                            "is_default": not (create or update or delete),
                            "builtin": True,
                        },
                    )


class AppGrant(models.Model):
    """Which profile a connection uses. Keyed by user and client, not by token:
    allauth issues new tokens at each refresh and copies no data across."""

    IAM_SCOPE_FIELD = Folder.IAM_NOT_IMPLEMENTED

    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="app_grants")
    client = models.ForeignKey(Client, on_delete=models.CASCADE, related_name="+")
    # deleting a profile must go through revoking its connections, or their
    # tokens would outlive the grant
    profile = models.ForeignKey(
        ConnectionProfile, on_delete=models.PROTECT, related_name="grants"
    )
    # {folder id: ["read", "update", ...]}: the nearest one wins over the
    # profile. Stored now, read once domain overrides ship.
    folder_overrides = models.JSONField(default=dict, blank=True)
    granted_at = models.DateTimeField(default=timezone.now)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["user", "client"], name="unique_app_grant")
        ]

    @classmethod
    def consent(cls, user_id, client_id, profile) -> "AppGrant":
        grant, _ = cls.objects.update_or_create(
            user_id=user_id,
            client_id=client_id,
            defaults={"profile": profile, "granted_at": timezone.now()},
        )
        return grant


common_exclude = ["created_at", "updated_at"]
# `preferences` is personal UI state (language, theme, date format, hidden
# modules) with no security meaning, and every toggle would otherwise log the
# whole blob, burying the User events that matter. `password` stays tracked so
# the *change* is still auditable, but the hash itself is redacted rather than
# half-masked as auditlog would do by default.
auditlog.register(
    User,
    m2m_fields={"user_groups", "idp_groups"},
    exclude_fields=common_exclude + ["preferences"],
    mask_fields=["password"],
    mask_callable="iam.utils.redact_audited_secret",
)
auditlog.register(
    Folder,
    exclude_fields=common_exclude,
)
auditlog.register(
    IdPGroup,
    m2m_fields={"user_groups"},
    exclude_fields=common_exclude,
)
auditlog.register(
    RoleAssignment,
    m2m_fields={"perimeter_folders"},
    exclude_fields=common_exclude,
)
auditlog.register(Role, exclude_fields=common_exclude)
auditlog.register(ConnectionProfile, exclude_fields=common_exclude)
auditlog.register(UserGroup, exclude_fields=common_exclude)
auditlog.register(PersonalAccessToken)
auditlog.register(SCIMToken)
auditlog.register(ServiceAccount, exclude_fields=common_exclude)
auditlog.register(
    SocialApp,
    exclude_fields=["secret", "key"],
    mask_fields=["settings"],
    mask_callable="iam.utils.mask_social_app_settings",
)


def _skip_builtin_rbac(sender, instance, **kwargs):
    if getattr(instance, "builtin", False):
        return False
    return True


for _rbac_model in (RoleAssignment, Role, UserGroup):
    pre_log.connect(_skip_builtin_rbac, sender=_rbac_model)


_APP_ACCESS_FIELDS = ("can_connect_apps", "can_use_pat", "is_third_party", "is_active")


def _note_lost_app_access(sender, instance, update_fields=None, **kwargs):
    # unticking the flag or deactivating is a decision about this person: their
    # connections must not come back if it is reverted, so the tokens go
    instance._lost_app_access = None
    instance._lost_pat = False
    if instance._state.adding or (
        update_fields is not None and not set(update_fields) & set(_APP_ACCESS_FIELDS)
    ):
        return
    before = User.objects.filter(pk=instance.pk).values(*_APP_ACCESS_FIELDS).first()
    if not before:
        return
    after = {
        f: getattr(instance, f)
        if update_fields is None or f in update_fields
        else before[f]
        for f in _APP_ACCESS_FIELDS
    }
    instance._lost_pat = (
        before["can_use_pat"]
        and not before["is_third_party"]
        and not (after["can_use_pat"] and not after["is_third_party"])
    )
    if before["is_active"] and not after["is_active"]:
        instance._lost_app_access = "all"
    elif before["can_connect_apps"] and not after["can_connect_apps"]:
        instance._lost_app_access = "mcp"


def _revoke_lost_app_access(sender, instance, **kwargs):
    if getattr(instance, "_lost_pat", False):
        instance._lost_pat = False
        AuthToken.objects.filter(
            user=instance, personalaccesstoken__isnull=False
        ).delete()
    lost = getattr(instance, "_lost_app_access", None)
    instance._lost_app_access = None
    if lost == "all":
        from iam.mcp_access import revoke_app_tokens

        revoke_app_tokens([instance.pk])
    elif lost == "mcp":
        from iam.mcp_access import revoke_mcp_connections

        revoke_mcp_connections(instance.pk)


models.signals.pre_save.connect(_note_lost_app_access, sender=User)
models.signals.post_save.connect(_revoke_lost_app_access, sender=User)
