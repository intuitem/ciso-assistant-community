from .views import *
from .search import global_search
from sec_intel.views import (
    SecurityAdvisoryViewSet,
    CWEViewSet,
    TTPCatalogViewSet,
    TacticViewSet,
    TechniqueViewSet,
)
from threat_modeling.views import ThreatModelViewSet
from tprm.views import (
    EntityScoreViewSet,
    EntityEbiosCriteriaChangeViewSet,
    EntityTierChangeViewSet,
    SolutionTierChangeViewSet,
    TierViewSet,
    EntityViewSet,
    RepresentativeViewSet,
    SolutionViewSet,
    EntityAssessmentViewSet,
    ContractViewSet,
)
from library.views import (
    LibraryDraftViewSet,
    MappingLibrariesList,
    RequirementKnowledgeView,
    RequirementMappingKnowledgeView,
    StoredLibraryViewSet,
    LoadedLibraryViewSet,
)
from custom_fields.views import CustomFieldDefinitionViewSet
from iam.views import headless_account_not_served, headless_password_reset_not_served
from notifications.views import NotificationChannelsView, NotificationViewSet
import importlib


from django.urls import include, path, re_path
from rest_framework import routers

from django.conf import settings

router = routers.DefaultRouter()
router.register(r"folders", FolderViewSet, basename="folders")
router.register(r"notifications", NotificationViewSet, basename="notifications")
router.register(r"roles", RoleViewSet, basename="roles")
router.register(
    r"custom-fields",
    CustomFieldDefinitionViewSet,
    basename="custom-fields",
)
router.register(r"entities", EntityViewSet, basename="entities")
router.register(
    r"entity-assessments", EntityAssessmentViewSet, basename="entity-assessments"
)
router.register(r"solutions", SolutionViewSet, basename="solutions")
router.register(r"entity-scores", EntityScoreViewSet, basename="entity-scores")
router.register(r"tiers", TierViewSet, basename="tiers")
router.register(
    r"entity-tier-changes", EntityTierChangeViewSet, basename="entity-tier-changes"
)
router.register(
    r"entity-ebios-criteria-changes",
    EntityEbiosCriteriaChangeViewSet,
    basename="entity-ebios-criteria-changes",
)
router.register(
    r"solution-tier-changes",
    SolutionTierChangeViewSet,
    basename="solution-tier-changes",
)
router.register(r"representatives", RepresentativeViewSet, basename="representatives")
router.register(r"contracts", ContractViewSet, basename="contracts")
router.register(r"perimeters", PerimeterViewSet, basename="perimeters")
router.register(r"risk-matrices", RiskMatrixViewSet, basename="risk-matrices")
router.register(r"vulnerabilities", VulnerabilityViewSet, basename="vulnerabilities")
router.register(r"risk-assessments", RiskAssessmentViewSet, basename="risk-assessments")
router.register(r"threats", ThreatViewSet, basename="threats")
router.register(r"ttp-catalogs", TTPCatalogViewSet, basename="ttp-catalogs")
router.register(r"tactics", TacticViewSet, basename="tactics")
router.register(r"techniques", TechniqueViewSet, basename="techniques")
router.register(r"threat-models", ThreatModelViewSet, basename="threat-models")
router.register(
    r"security-advisories", SecurityAdvisoryViewSet, basename="security-advisories"
)
router.register(r"cwes", CWEViewSet, basename="cwes")
router.register(r"risk-scenarios", RiskScenarioViewSet, basename="risk-scenarios")
router.register(r"applied-controls", AppliedControlViewSet, basename="applied-controls")
router.register(r"policies", PolicyViewSet, basename="policies")
router.register(r"risk-acceptances", RiskAcceptanceViewSet, basename="risk-acceptances")
router.register(r"validation-flows", ValidationFlowViewSet, basename="validation-flows")
router.register(
    r"reference-controls", ReferenceControlViewSet, basename="reference-controls"
)
router.register(
    r"asset-capabilities", AssetCapabilityViewSet, basename="asset-capabilities"
)
router.register(
    r"asset-tier-changes", AssetTierChangeViewSet, basename="asset-tier-changes"
)
router.register(r"assets", AssetViewSet, basename="assets")
router.register(r"asset-class", AssetClassViewSet, basename="asset-class")

router.register(r"actors", ActorViewSet, basename="actors")

router.register(r"teams", TeamViewSet, basename="teams")

router.register(r"users", UserViewSet, basename="users")
router.register(r"user-groups", UserGroupViewSet, basename="user-groups")
router.register(r"idp-groups", IdPGroupViewSet, basename="idp-groups")
router.register(r"role-assignments", RoleAssignmentViewSet, basename="role-assignments")
router.register(r"frameworks", FrameworkViewSet, basename="frameworks")
router.register(r"evidences", EvidenceViewSet, basename="evidences")
router.register(
    r"evidence-revisions", EvidenceRevisionViewSet, basename="evidence-revisions"
)
router.register(
    r"compliance-assessments",
    ComplianceAssessmentViewSet,
    basename="compliance-assessments",
)
router.register(
    r"campaigns",
    CampaignViewSet,
    basename="campaigns",
)
router.register(
    r"organisation-objectives",
    OrganisationObjectiveViewSet,
    basename="organisation-objectives",
)
router.register(
    r"organisation-issues",
    OrganisationIssueViewSet,
    basename="organisation-issues",
)
router.register(r"requirement-nodes", RequirementViewSet, basename="requirement-nodes")
router.register(
    r"requirement-assessments",
    RequirementAssessmentViewSet,
    basename="requirement-assessments",
)
router.register(
    r"requirement-assignments",
    RequirementAssignmentViewSet,
    basename="requirement-assignments",
)
router.register(r"stored-libraries", StoredLibraryViewSet, basename="stored-libraries")
router.register(r"loaded-libraries", LoadedLibraryViewSet, basename="loaded-libraries")
router.register(r"library-drafts", LibraryDraftViewSet, basename="library-drafts")
router.register(
    r"requirement-mapping-sets",
    RequirementMappingSetViewSet,
    basename="requirement-mapping-sets",
)
router.register(
    r"filtering-labels",
    FilteringLabelViewSet,
    basename="filtering-labels",
)
router.register(
    r"library-filtering-labels",
    LibraryFilteringLabelViewSet,
    basename="library-filtering-labels",
)
router.register(
    r"security-exceptions",
    SecurityExceptionViewSet,
    basename="security-exceptions",
)
router.register(
    r"findings-assessments", FindingsAssessmentViewSet, basename="findings-assessments"
)
router.register(r"findings", FindingViewSet, basename="findings")
router.register(r"commitments", CommitmentRegisterViewSet, basename="commitments")
router.register(r"incidents", IncidentViewSet, basename="incidents")
router.register(r"timeline-entries", TimelineEntryViewSet, basename="timeline-entries")
router.register(r"comments", CommentViewSet, basename="comments")
router.register(r"task-templates", TaskTemplateViewSet, basename="task-templates")
router.register(r"task-nodes", TaskNodeViewSet, basename="task-nodes")
router.register(r"terminologies", TerminologyViewSet, basename="terminologies")
router.register(
    r"object-classifications",
    ObjectClassificationViewSet,
    basename="object-classifications",
)
router.register(
    r"classification-levels",
    ClassificationLevelViewSet,
    basename="classification-levels",
)
router.register(r"questions", QuestionViewSet, basename="questions")
router.register(r"question-choices", QuestionChoiceViewSet, basename="question-choices")
router.register(r"answers", AnswerViewSet, basename="answers")
router.register(r"quick-forms", QuickFormViewSet, basename="quick-forms")
router.register(
    r"quick-form-publications",
    QuickFormPublicationViewSet,
    basename="quick-form-publications",
)
router.register(r"my-requests", MyRequestViewSet, basename="my-requests")
router.register(r"quick-form-pages", QuickFormPageViewSet, basename="quick-form-pages")
router.register(
    r"quick-form-responses",
    QuickFormResponseViewSet,
    basename="quick-form-responses",
)
router.register(r"presets", PresetViewSet, basename="presets")
router.register(r"journeys", JourneyViewSet, basename="journeys")
router.register(r"journey-steps", JourneyStepViewSet, basename="journey-steps")

ROUTES = settings.ROUTES
MODULES = settings.MODULES.values()

for route in ROUTES:
    view_module = importlib.import_module(ROUTES[route]["viewset"].rsplit(".", 1)[0])
    router.register(
        route,
        getattr(view_module, ROUTES[route]["viewset"].rsplit(".")[-1]),
        basename=ROUTES[route].get("basename"),
    )


urlpatterns = [
    path(
        "notification-channels/",
        NotificationChannelsView.as_view(),
        name="notification-channels",
    ),
    path("", include(router.urls)),
    path("iam/", include("iam.urls")),
    path("serdes/", include("serdes.urls")),
    path("data-wizard/", include("data_wizard.urls")),
    path("settings/", include("global_settings.urls")),
    path("user-preferences/", UserPreferencesView.as_view(), name="user-preferences"),
    path("chat/", include("chat.urls")),
    path("ebios-rm/", include("ebios_rm.urls")),
    path("", include("doc_management.urls")),
    path("privacy/", include("privacy.urls")),
    path("resilience/", include("resilience.urls")),
    path("automation/", include("automation.urls")),
    path("crq/", include("crq.urls")),
    path("pmbok/", include("pmbok.urls")),
    path("workflows/", include("automation.workflows.urls")),
    path("metrology/", include("metrology.urls")),
    path("", include("portals.urls")),
    path("csrf/", get_csrf_token, name="get_csrf_token"),
    path("health/", healthcheck, name="healthcheck"),
    path("build/", get_build, name="get_build"),
    path(
        "evidences/<uuid:pk>/upload/",
        UploadAttachmentView.as_view(),
        name="upload",
    ),
    path(
        "evidences/upload/<str:token>/",
        EvidenceTokenUploadView.as_view(),
        name="evidence-token-upload",
    ),
    path(
        "evidence-revisions/<uuid:pk>/upload/",
        UploadAttachmentView.as_view(),
        name="upload",
    ),
    path("get_counters/", get_counters_view, name="get_counters_view"),
    path("get_metrics/", get_metrics_view, name="get_metrics_view"),
    path(
        "analytics/export/xlsx/",
        get_analytics_export_xlsx,
        name="get_analytics_export_xlsx",
    ),
    path(
        "get_audits_metrics/", get_audits_metrics_view, name="get_audits_metrics_view"
    ),
    path(
        "get_combined_assessments_status/",
        get_combined_assessments_status_view,
        name="get_combined_assessments_status_view",
    ),
    path(
        "get_governance_calendar_data/",
        get_governance_calendar_data_view,
        name="get_governance_calendar_data_view",
    ),
    path("agg_data/", get_agg_data, name="get_agg_data"),
    path("composer_data/", get_composer_data, name="get_composer_data"),
    path("i18n/", include("django.conf.urls.i18n")),
    path(
        "accounts/oidc/", include("iam.sso.oidc.urls")
    ),  # NOTE: This has to be placed before the allauth urls, otherwise our OIDC login implementation will not be used
    path(
        "accounts/saml/", include("iam.sso.saml.urls")
    ),  # NOTE: This has to be placed before the allauth urls, otherwise our ACS implementation will not be used
    path("accounts/", include("allauth.urls")),
    path(
        "_allauth/<str:client>/v1/auth/password/<str:action>",
        headless_password_reset_not_served,
    ),  # NOTE: This has to be placed before the allauth urls, otherwise allauth's own password reset will be served
    re_path(
        r"^_allauth/(?P<client>[^/]+)/v1/account/(?:password/change|email|phone)$",
        headless_account_not_served,
    ),
    path("_allauth/", include("allauth.headless.urls")),
    path(
        "requirement-assessments/<uuid:pk>/suggestions/applied-controls/",
        RequirementAssessmentViewSet.create_suggested_applied_controls,
    ),
    path(
        "compliance-assessments/<uuid:pk>/suggestions/applied-controls/",
        ComplianceAssessmentViewSet.create_suggested_applied_controls,
    ),
    path(
        "compliance-assessments/<uuid:pk>/action-plan/",
        ComplianceAssessmentActionPlanList.as_view(),
    ),
    path(
        "compliance-assessments/<uuid:pk>/action-plan/budget-overview/",
        ComplianceAssessmentActionPlanBudgetOverview.as_view(),
    ),
    path(
        "compliance-assessments/<uuid:pk>/evidences-list/",
        ComplianceAssessmentEvidenceList.as_view(),
    ),
    path(
        "findings-assessments/<uuid:pk>/action-plan/budget-overview/",
        FindingsAssessmentActionPlanBudgetOverview.as_view(),
    ),
    path(
        "risk-assessments/<uuid:pk>/action-plan/",
        RiskAssessmentActionPlanList.as_view(),
    ),
    path(
        "risk-assessments/<uuid:pk>/action-plan/budget-overview/",
        RiskAssessmentActionPlanBudgetOverview.as_view(),
    ),
    path(
        "mapping-libraries/",
        MappingLibrariesList.as_view(),
    ),
    path(
        "library-knowledge/requirements/",
        RequirementKnowledgeView.as_view(),
        name="library-knowledge-requirements",
    ),
    path(
        "library-knowledge/mappings/",
        RequirementMappingKnowledgeView.as_view(),
        name="library-knowledge-mappings",
    ),
    path(
        "folders/<uuid:pk>/users/",
        UserRolesOnFolderList.as_view(),
        name="user-perms-on-folder-list",
    ),
    path("search/", global_search, name="global-search"),
    path("quick-start/", QuickStartView.as_view(), name="quick-start"),
    path("content-types/", ContentTypeListView.as_view(), name="content-types-list"),
    path(
        "task-nodes/<uuid:pk>/evidences/",
        TaskNodeEvidenceList.as_view(),
    ),
]

# Additional modules take precedence over the default modules
for index, module in enumerate(MODULES):
    urlpatterns.insert(index, (path(module["path"], include(module["module"]))))

if settings.DEBUG:
    # Browsable API is only available in DEBUG mode
    urlpatterns += [
        path("api-auth/", include("rest_framework.urls", namespace="rest_framework")),
    ]
