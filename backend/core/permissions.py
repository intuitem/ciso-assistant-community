from rest_framework import permissions
from rest_framework.request import Request
from django.contrib.auth import get_user_model

from global_settings.utils import ff_is_enabled
from iam.models import RoleAssignment, Folder, Permission

User = get_user_model()


class RBACPermissions(permissions.DjangoObjectPermissions):
    """this is the DRF custom permission model enforcing our RBAC logic"""

    perms_map = {
        "GET": ["%(app_label)s.view_%(model_name)s"],
        "OPTIONS": [],
        "HEAD": ["%(app_label)s.view_%(model_name)s"],
        "POST": ["%(app_label)s.add_%(model_name)s"],
        "PUT": ["%(app_label)s.change_%(model_name)s"],
        "PATCH": ["%(app_label)s.change_%(model_name)s"],
        "DELETE": ["%(app_label)s.delete_%(model_name)s"],
    }

    def has_permission(self, request: Request, view) -> bool:
        """we don't need this check, as we have queryset for list and serializers for create
        see https://www.django-rest-framework.org/api-guide/permissions/"""
        return True

    def has_object_permission(self, request: Request, view, obj):
        if not request.method:
            return False

        # Built-in objects are code-managed and cannot be deleted through the API,
        # regardless of the caller's permissions. Update immutability is enforced
        # field-by-field in the serializer (see BUILTIN_EDITABLE_FIELDS), so that
        # models may keep specific fields editable on built-in rows.
        if request.method == "DELETE" and getattr(obj, "builtin", False):
            return False

        perms = self.get_required_permissions(request.method, type(obj))
        if not perms:
            return False
        _codename = perms[0].split(".")[1]

        # Check for view action permission overrides
        current_action = getattr(view, "action", None)

        if current_action:
            permission_overrides = getattr(view, "permission_overrides", {})
            _codename = permission_overrides.get(current_action, _codename)

        perm = Permission.objects.get(codename=_codename)

        # any user is allowed to view itself
        if obj == request.user and perm.codename == "view_user":
            return True

        if request.method in ["GET", "OPTIONS", "HEAD"] and perm.codename.startswith(
            "view_"
        ):
            return RoleAssignment.is_object_readable(request.user, type(obj), obj.id)

        return RoleAssignment.is_access_allowed(
            user=request.user,
            perm=perm,
            folder=Folder.get_folder(obj),
        )


class IsGlobalAdmin(permissions.BasePermission):
    def has_permission(self, request, view):
        from iam.delegation import is_delegated

        if is_delegated():
            return False
        user = request.user
        return bool(user and user.is_authenticated and user.is_admin())


class FeatureFlagRequired(permissions.BasePermission):
    """Deny access unless the feature flag named by the view's ``feature_flag``
    attribute is enabled. Server-side counterpart to the UI flag gating, so a
    flag-off / community build cannot reach the endpoint via the API."""

    message = "This feature is not enabled."

    def has_permission(self, request, view):
        flag = getattr(view, "feature_flag", None)
        if not flag:
            return True
        flags = (flag,) if isinstance(flag, str) else flag
        return any(ff_is_enabled(f) for f in flags)
