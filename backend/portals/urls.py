from django.urls import include, path
from rest_framework import routers

from .views import (
    DocumentAccessRequestViewSet,
    FrameworkSnapshotViewSet,
    PortalPresetViewSet,
    PortalViewSet,
    PublicAccessFileView,
    PublicAccessRequestView,
    PublicAccessView,
    PublicDocumentServeView,
    PublicDocumentViewSet,
    PublicFrameworkSnapshotExportView,
    PublicFrameworkSnapshotView,
    PublicPortalView,
    PublicPrimaryPortalView,
)

router = routers.DefaultRouter()
router.register(r"portal-presets", PortalPresetViewSet, basename="portal-presets")
router.register(r"portals", PortalViewSet, basename="portals")
router.register(r"public-documents", PublicDocumentViewSet, basename="public-documents")
router.register(
    r"document-access-requests",
    DocumentAccessRequestViewSet,
    basename="document-access-requests",
)
router.register(
    r"framework-snapshots", FrameworkSnapshotViewSet, basename="framework-snapshots"
)

urlpatterns = [
    path("", include(router.urls)),
    path(
        "public/portals/primary/",
        PublicPrimaryPortalView.as_view(),
        name="public-primary-portal",
    ),
    path(
        "public/portals/<str:token>/",
        PublicPortalView.as_view(),
        name="public-portal",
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
    path(
        "public/documents/<str:token>/",
        PublicDocumentServeView.as_view(),
        name="public-document",
    ),
    path(
        "public/snapshots/<str:token>/export/",
        PublicFrameworkSnapshotExportView.as_view(),
        name="public-snapshot-export",
    ),
    path(
        "public/snapshots/<str:token>/",
        PublicFrameworkSnapshotView.as_view(),
        name="public-snapshot",
    ),
]
