from django.urls import include, path

from .document_access_views import (
    DocumentAccessRequestViewSet,
    PublicAccessFileView,
    PublicAccessRequestView,
    PublicAccessView,
)
from .views import (
    AuditedModelsView,
    LicenseStatusView,
    ObjectAuditTrailView,
    TimelineEntriesView,
    get_build,
    LogEntryViewSet,
    PermissionViewSet,
    RoleViewSet,
)
from rest_framework.routers import DefaultRouter

router = DefaultRouter()
router.register(r"log-entries", LogEntryViewSet, basename="log-entries")
router.register(r"permissions", PermissionViewSet, basename="permissions")
# Custom-role management is an enterprise-only feature.
# The enterprise viewsets override the community ones (so this one override the community read-only `RoleViewSet` (`"roles"` route)).
router.register(r"roles", RoleViewSet, basename="roles")
router.register(
    r"document-access-requests",
    DocumentAccessRequestViewSet,
    basename="document-access-requests",
)

urlpatterns = [
    path("", include(router.urls)),
    path("build/", get_build, name="get_build"),
    path("license-status/", LicenseStatusView.as_view(), name="license-status"),
    path(
        "object-audit-trail/",
        ObjectAuditTrailView.as_view(),
        name="object-audit-trail",
    ),
    path("audited-models/", AuditedModelsView.as_view(), name="audited-models"),
    path(
        "insights-timeline/",
        TimelineEntriesView.as_view(),
        name="insights-timeline",
    ),
    path(
        "public/portals/primary/access-requests/",
        PublicAccessRequestView.as_view(),
        name="public-primary-portal-access-requests",
    ),
    path(
        "public/portals/<str:token>/access-requests/",
        PublicAccessRequestView.as_view(),
        name="public-portal-access-requests",
    ),
    path(
        "public/access/<str:token>/", PublicAccessView.as_view(), name="public-access"
    ),
    path(
        "public/access/<str:token>/file/",
        PublicAccessFileView.as_view(),
        name="public-access-file",
    ),
]
