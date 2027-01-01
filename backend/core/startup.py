import os

from django.core.management import call_command
from structlog import get_logger

from django.conf import settings
from django.db import transaction
from core.utils import RoleCodename, UserGroupCodename

logger = get_logger(__name__)

READER_PERMISSIONS_LIST = [
    "view_customfielddefinition",
    "view_compliance_assessment_full",
    "view_object_audittrail",
    "view_appliedcontrol",
    "view_commitment",
    "view_asset",
    "view_complianceassessment",
    "view_entityscore",
    "view_entity",
    "view_tier",
    "view_entitytierchange",
    "view_entityebioscriteriachange",
    "view_assettierchange",
    "view_solutiontierchange",
    "view_entityassessment",
    "view_evidence",
    "view_evidencerevision",
    "view_documentcontainer",
    "view_documenttemplate",
    "view_manageddocument",
    "view_documentrevision",
    "view_documentattachment",
    "view_folder",
    "view_framework",
    "view_ttpcatalog",
    "view_tactic",
    "view_technique",
    "view_threatmodel",
    "view_threatmodelnode",
    "view_threatmodeledge",
    "view_loadedlibrary",
    "view_policy",
    "view_perimeter",
    "view_referencecontrol",
    "view_representative",
    "view_requirementassessment",
    "view_requirementassignment",
    "view_requirementmapping",
    "view_requirementmappingset",
    "view_requirementnode",
    "view_question",
    "view_questionchoice",
    "view_answer",
    "view_quickform",
    "view_quickformpage",
    "view_quickformresponse",
    "view_quickformpublication",
    "view_riskacceptance",
    "view_riskassessment",
    "view_riskmatrix",
    "view_riskscenario",
    "view_validationflow",
    "view_solution",
    "view_solutionsubcontractor",
    "view_contract",
    "view_storedlibrary",
    "view_threat",
    "view_securityadvisory",
    "view_cwe",
    "view_vulnerability",
    "view_user",
    "view_user_full",
    "view_actor",
    "view_team",
    "view_usergroup",
    "view_ebiosrmstudy",
    "view_fearedevent",
    "view_roto",
    "view_stakeholder",
    "view_strategicscenario",
    "view_attackpath",
    "view_operationalscenario",
    "view_terminology",
    "view_objectclassification",
    "view_classificationlevel",
    "view_securityexception",
    "view_finding",
    "view_findingsassessment",
    "view_postureassessment",
    "view_postureresult",
    "view_incident",
    "view_timelineentry",
    "view_comment",
    "view_tasknode",
    "view_tasktemplate",
    "view_businessimpactanalysis",
    "view_assetassessment",
    "view_escalationthreshold",
    "view_doraincidentreport",
    "view_assetclass",
    "view_assetcapability",
    # privacy,
    "view_processing",
    "view_purpose",
    "view_personaldata",
    "view_datasubject",
    "view_datarecipient",
    "view_datacontractor",
    "view_datatransfer",
    "view_rightrequest",
    "view_databreach",
    "view_dpiarequirementchange",
    # campaigns,
    "view_campaign",
    "view_organisationobjective",
    "view_organisationissue",
    # operating modes
    "view_elementaryaction",
    "view_operatingmode",
    "view_killchain",
    # crq
    "view_quantitativeriskstudy",
    "view_quantitativeriskscenario",
    "view_quantitativeriskhypothesis",
    # workflows
    "view_workflow",
    "view_workflowversion",
    "view_workflownode",
    "view_workflowedge",
    "view_workflowvariable",
    "view_conditiongroup",
    "view_condition",
    "view_workflowinstance",
    "view_workflowtoken",
    "view_workflowinstancelog",
    "view_workflowsecret",
    "view_workflowtrigger",
    # pmbok
    "view_genericcollection",
    "view_accreditation",
    "view_project",
    "view_responsibilityrole",
    "view_responsibilitymatrix",
    "view_responsibilitymatrixactivity",
    "view_responsibilitymatrixactor",
    "view_responsibilityassignment",
    # metrology
    "view_metricdefinition",
    "view_metricinstance",
    "view_custommetricsample",
    "view_dashboard",
    "view_dashboardwidget",
    # integrations
    "view_syncmapping",
    "view_filteringlabel",
    "view_libraryfilteringlabel",
    # presets
    "view_preset",
    "view_presetjourney",
    "view_presetjourneystep",
    # portals
    "view_portal",
    "view_portalpreset",
    "view_publicdocument",
    "view_frameworksnapshot",
    # chat
    "add_chatsession",
    "view_chatsession",
    "change_chatsession",
    "delete_chatsession",
    "view_chatmessage",
    "view_indexeddocument",
    # Questionnaire Autopilot — read-only at this role. AgentAction is the
    # AI's audit trail and must stay immutable; QuestionnaireRun is shared
    # across users in a domain. Write permissions live in ANALYST and up.
    "view_questionnairerun",
    "view_questionnairequestion",
    "view_agentrun",
    "view_agentaction",
    # notifications
    "view_notification",
    "change_notification",
    "delete_notification",
    "view_importmapping",
]

BASELINE_READER_PERMISSIONS_LIST = [
    "view_securityadvisory",
    "view_cwe",
    "view_technique",
    "view_ttpcatalog",
    "view_tactic",
    "view_responsibilityrole",
    "view_metricdefinition",
    "view_metricinstance",
    "view_terminology",
    "view_riskmatrix",
    "view_framework",
    "view_question",
    "view_questionchoice",
    "view_quickform",
    "view_quickformpage",
    "view_requirementnode",
    "view_referencecontrol",
    "view_elementaryaction",
    "view_asset",
    "view_threat",
    "view_evidence",
    "view_evidencerevision",
    "view_comment",
    "view_appliedcontrol",
    "view_policy",
    "view_vulnerability",
    "view_folder",
    "view_actor",
    "view_user",
    "view_team",
    "view_storedlibrary",
    "view_loadedlibrary",
    "view_filteringlabel",
    "view_libraryfilteringlabel",
    "view_organisationobjective",
    "view_organisationissue",
    "view_assetclass",
    "view_assetcapability",
    "view_objectclassification",
    "view_classificationlevel",
    "view_entity",
    "view_tier",
    "view_entitytierchange",
    "view_entityebioscriteriachange",
    "view_assettierchange",
    "view_solutiontierchange",
    "view_documenttemplate",
    "view_published_documentcontainer",
    "view_customfielddefinition",
    "view_requirementmapping",
    "view_requirementmappingset",
    # notifications
    "view_notification",
    "view_importmapping",
]

APPROVER_PERMISSIONS_LIST = [
    "view_customfielddefinition",
    "view_compliance_assessment_full",
    "view_perimeter",
    "view_riskassessment",
    "view_appliedcontrol",
    "view_commitment",
    "view_policy",
    "view_riskscenario",
    "view_riskacceptance",
    "approve_riskacceptance",
    "view_validationflow",
    "change_validationflow",
    "view_asset",
    "view_threat",
    "view_securityadvisory",
    "view_cwe",
    "view_vulnerability",
    "view_referencecontrol",
    "view_folder",
    "view_usergroup",
    "view_riskmatrix",
    "view_complianceassessment",
    "view_requirementassessment",
    "view_requirementnode",
    "view_question",
    "view_questionchoice",
    "view_answer",
    "view_quickform",
    "view_quickformpage",
    "view_quickformresponse",
    "approve_quickformresponse",
    "view_quickformpublication",
    "view_evidence",
    "view_evidencerevision",
    "view_documentcontainer",
    "view_documenttemplate",
    "view_manageddocument",
    "view_documentrevision",
    "view_documentattachment",
    "view_framework",
    "view_ttpcatalog",
    "view_tactic",
    "view_technique",
    "view_threatmodel",
    "view_threatmodelnode",
    "view_threatmodeledge",
    "view_storedlibrary",
    "view_loadedlibrary",
    "view_user",
    "view_actor",
    "view_team",
    "view_requirementmappingset",
    "view_requirementmapping",
    "view_ebiosrmstudy",
    "view_fearedevent",
    "view_roto",
    "view_stakeholder",
    "view_strategicscenario",
    "view_attackpath",
    "view_operationalscenario",
    "view_terminology",
    "view_objectclassification",
    "view_classificationlevel",
    "view_securityexception",
    "view_finding",
    "view_findingsassessment",
    "view_postureassessment",
    "view_postureresult",
    "view_incident",
    "view_timelineentry",
    "view_tasknode",
    "view_tasktemplate",
    "view_businessimpactanalysis",
    "view_assetassessment",
    "view_escalationthreshold",
    "view_doraincidentreport",
    "view_assetclass",
    "view_assetcapability",
    # campaigns,
    "view_campaign",
    "view_organisationobjective",
    "view_organisationissue",
    # privacy,
    "view_processing",
    "view_dpiarequirementchange",
    "view_purpose",
    "view_personaldata",
    "view_datasubject",
    "view_datarecipient",
    "view_datacontractor",
    "view_datatransfer",
    "view_rightrequest",
    # operating modes
    "view_elementaryaction",
    "view_operatingmode",
    "view_killchain",
    # crq
    "view_quantitativeriskstudy",
    "view_quantitativeriskscenario",
    "view_quantitativeriskhypothesis",
    # workflows
    "view_workflow",
    "view_workflowversion",
    "view_workflownode",
    "view_workflowedge",
    "view_workflowvariable",
    "view_conditiongroup",
    "view_condition",
    "view_workflowinstance",
    "view_workflowtoken",
    "view_workflowinstancelog",
    "view_workflowsecret",
    "view_workflowtrigger",
    # pmbok
    "view_genericcollection",
    "view_accreditation",
    "view_project",
    "view_responsibilityrole",
    "view_responsibilitymatrix",
    "view_responsibilitymatrixactivity",
    "view_responsibilitymatrixactor",
    "view_responsibilityassignment",
    # integrations
    "view_syncmapping",
    # presets
    "view_preset",
    "view_presetjourney",
    "view_presetjourneystep",
    # portals
    "view_portal",
    "view_portalpreset",
    "view_publicdocument",
    "view_frameworksnapshot",
    # chat
    "add_chatsession",
    "view_chatsession",
    "change_chatsession",
    "delete_chatsession",
    "view_chatmessage",
    "view_indexeddocument",
    # Questionnaire Autopilot — read-only at this role. AgentAction is the
    # AI's audit trail and must stay immutable; QuestionnaireRun is shared
    # across users in a domain. Write permissions live in ANALYST and up.
    "view_questionnairerun",
    "view_questionnairequestion",
    "view_agentrun",
    "view_agentaction",
    # notifications
    "view_notification",
    "change_notification",
    "delete_notification",
]

ANALYST_PERMISSIONS_LIST = [
    "view_customfielddefinition",
    "view_compliance_assessment_full",
    "view_object_audittrail",
    "add_filteringlabel",
    "view_filteringlabel",
    "view_libraryfilteringlabel",
    "add_appliedcontrol",
    "add_asset",
    "add_complianceassessment",
    "add_evidence",
    "add_policy",
    "add_perimeter",
    "add_riskacceptance",
    "add_riskassessment",
    "add_riskscenario",
    "add_entity",
    "add_entityassessment",
    "add_solution",
    "add_solutionsubcontractor",
    "add_contract",
    "add_threat",
    "add_securityadvisory",
    "add_cwe",
    "add_vulnerability",
    "change_appliedcontrol",
    "change_asset",
    "change_complianceassessment",
    "add_auditpreparation",
    "change_auditpreparation",
    "change_entity",
    "change_entityassessment",
    "change_evidence",
    "change_policy",
    "change_perimeter",
    "change_referencecontrol",
    "change_vulnerability",
    "change_requirementassessment",
    "add_answer",
    "change_answer",
    "add_requirementassignment",
    "change_requirementassignment",
    "delete_requirementassignment",
    "view_requirementassignment",
    "transition_requirementassignment",
    "transition_commitment",
    "change_riskacceptance",
    "change_riskassessment",
    "change_riskscenario",
    "change_solution",
    "change_solutionsubcontractor",
    "change_contract",
    "change_threat",
    "change_securityadvisory",
    "change_cwe",
    "add_validationflow",
    "view_validationflow",
    "change_validationflow",
    "delete_appliedcontrol",
    "delete_asset",
    "delete_complianceassessment",
    "delete_entity",
    "delete_entityassessment",
    "delete_evidence",
    "delete_policy",
    "delete_perimeter",
    "delete_referencecontrol",
    "delete_vulnerability",
    "delete_riskacceptance",
    "delete_riskassessment",
    "delete_riskscenario",
    "delete_solution",
    "delete_solutionsubcontractor",
    "delete_contract",
    "delete_threat",
    "delete_securityadvisory",
    "delete_cwe",
    "view_appliedcontrol",
    "view_commitment",
    "view_asset",
    "view_complianceassessment",
    "view_auditpreparation",
    "view_entityscore",
    "add_entityscore",
    "change_entityscore",
    "delete_entityscore",
    "view_entity",
    "view_tier",
    "view_entitytierchange",
    "view_entityebioscriteriachange",
    "add_assettierchange",
    "view_assettierchange",
    "view_solutiontierchange",
    "view_entityassessment",
    "view_evidence",
    "view_folder",
    "view_framework",
    "view_ttpcatalog",
    "view_tactic",
    "view_technique",
    "add_threatmodel",
    "view_threatmodel",
    "change_threatmodel",
    "delete_threatmodel",
    "add_threatmodelnode",
    "view_threatmodelnode",
    "change_threatmodelnode",
    "delete_threatmodelnode",
    "add_threatmodeledge",
    "view_threatmodeledge",
    "change_threatmodeledge",
    "delete_threatmodeledge",
    "view_loadedlibrary",
    "view_policy",
    "view_perimeter",
    "view_referencecontrol",
    "view_securityadvisory",
    "view_cwe",
    "view_vulnerability",
    "view_representative",
    "view_requirementassessment",
    "view_requirementmapping",
    "view_requirementmappingset",
    "view_requirementnode",
    "view_question",
    "view_questionchoice",
    "view_answer",
    "view_quickform",
    "view_quickformpage",
    "view_quickformresponse",
    "approve_quickformresponse",
    "view_quickformpublication",
    "add_quickformresponse",
    "change_quickformresponse",
    "delete_quickformresponse",
    "view_riskacceptance",
    "view_riskassessment",
    "view_riskmatrix",
    "view_riskscenario",
    "view_solution",
    "view_solutionsubcontractor",
    "view_contract",
    "view_storedlibrary",
    "view_threat",
    "view_user",
    "view_actor",
    "view_team",
    "view_usergroup",
    "add_ebiosrmstudy",
    "view_ebiosrmstudy",
    "change_ebiosrmstudy",
    "delete_ebiosrmstudy",
    "add_fearedevent",
    "view_fearedevent",
    "change_fearedevent",
    "delete_fearedevent",
    "add_roto",
    "view_roto",
    "change_roto",
    "delete_roto",
    "add_stakeholder",
    "view_stakeholder",
    "change_stakeholder",
    "delete_stakeholder",
    "add_strategicscenario",
    "view_strategicscenario",
    "change_strategicscenario",
    "delete_strategicscenario",
    "add_attackpath",
    "view_attackpath",
    "change_attackpath",
    "delete_attackpath",
    "add_operationalscenario",
    "view_operationalscenario",
    "change_operationalscenario",
    "delete_operationalscenario",
    "view_terminology",
    "view_objectclassification",
    "view_classificationlevel",
    "view_securityexception",
    "add_securityexception",
    "change_securityexception",
    "delete_securityexception",
    "add_finding",
    "view_finding",
    "change_finding",
    "delete_finding",
    "add_findingsassessment",
    "view_findingsassessment",
    "change_findingsassessment",
    "delete_findingsassessment",
    "add_postureassessment",
    "view_postureassessment",
    "change_postureassessment",
    "delete_postureassessment",
    "add_postureresult",
    "view_postureresult",
    "change_postureresult",
    "delete_postureresult",
    "add_incident",
    "view_incident",
    "change_incident",
    "delete_incident",
    "add_timelineentry",
    "view_timelineentry",
    "change_timelineentry",
    "delete_timelineentry",
    # comments
    "add_comment",
    "view_comment",
    "change_comment",
    "delete_comment",
    # tasks
    "add_tasktemplate",
    "view_tasktemplate",
    "change_tasktemplate",
    "delete_tasktemplate",
    "view_tasknode",
    "change_tasknode",
    "delete_tasknode",
    # resilience,
    "add_businessimpactanalysis",
    "view_businessimpactanalysis",
    "change_businessimpactanalysis",
    "delete_businessimpactanalysis",
    "add_escalationthreshold",
    "view_escalationthreshold",
    "change_escalationthreshold",
    "delete_escalationthreshold",
    "add_assetassessment",
    "view_assetassessment",
    "change_assetassessment",
    "delete_assetassessment",
    "add_doraincidentreport",
    "view_doraincidentreport",
    "change_doraincidentreport",
    "view_assetclass",
    "view_assetcapability",
    # campaigns,
    "view_campaign",
    "view_organisationobjective",
    "view_organisationissue",
    # privacy,
    "add_processing",
    "change_processing",
    "view_processing",
    "delete_processing",
    "add_purpose",
    "change_purpose",
    "view_purpose",
    "delete_purpose",
    "add_personaldata",
    "change_personaldata",
    "view_personaldata",
    "delete_personaldata",
    "add_datasubject",
    "change_datasubject",
    "view_datasubject",
    "delete_datasubject",
    "add_datarecipient",
    "change_datarecipient",
    "view_datarecipient",
    "delete_datarecipient",
    "add_datacontractor",
    "change_datacontractor",
    "view_datacontractor",
    "delete_datacontractor",
    "add_datatransfer",
    "change_datatransfer",
    "view_datatransfer",
    "delete_datatransfer",
    # operating modes
    "view_elementaryaction",
    "add_elementaryaction",
    "change_elementaryaction",
    "delete_elementaryaction",
    "view_operatingmode",
    "add_operatingmode",
    "change_operatingmode",
    "delete_operatingmode",
    "view_killchain",
    "add_killchain",
    "change_killchain",
    "delete_killchain",
    # crq
    "view_quantitativeriskstudy",
    "add_quantitativeriskstudy",
    "change_quantitativeriskstudy",
    "delete_quantitativeriskstudy",
    "view_quantitativeriskscenario",
    "add_quantitativeriskscenario",
    "change_quantitativeriskscenario",
    "delete_quantitativeriskscenario",
    "view_quantitativeriskhypothesis",
    "add_quantitativeriskhypothesis",
    "change_quantitativeriskhypothesis",
    "delete_quantitativeriskhypothesis",
    "add_evidencerevision",
    "view_evidencerevision",
    "change_evidencerevision",
    "delete_evidencerevision",
    # document management
    "add_documentcontainer",
    "view_documentcontainer",
    "change_documentcontainer",
    "delete_documentcontainer",
    "add_documenttemplate",
    "view_documenttemplate",
    "change_documenttemplate",
    "delete_documenttemplate",
    "add_manageddocument",
    "view_manageddocument",
    "change_manageddocument",
    "delete_manageddocument",
    "add_documentrevision",
    "view_documentrevision",
    "change_documentrevision",
    "delete_documentrevision",
    "view_documentedit",
    "add_documentattachment",
    "view_documentattachment",
    "change_documentattachment",
    "delete_documentattachment",
    "add_rightrequest",
    "change_rightrequest",
    "view_rightrequest",
    "delete_rightrequest",
    "add_databreach",
    "change_databreach",
    "view_databreach",
    "delete_databreach",
    "view_dpiarequirementchange",
    # workflows — view-only for v1 (analyst is a workflow consumer, not an
    # author/operator yet); expand when the analyst tier is fleshed out.
    "view_workflow",
    "view_workflowversion",
    "view_workflownode",
    "view_workflowedge",
    "view_workflowvariable",
    "view_conditiongroup",
    "view_condition",
    "view_workflowinstance",
    "view_workflowtoken",
    "view_workflowinstancelog",
    "view_workflowsecret",
    "view_workflowtrigger",
    # pmbok
    "view_genericcollection",
    "add_genericcollection",
    "change_genericcollection",
    "delete_genericcollection",
    "view_accreditation",
    "add_accreditation",
    "change_accreditation",
    "delete_accreditation",
    "view_project",
    "add_project",
    "change_project",
    "delete_project",
    "view_responsibilityrole",
    "add_responsibilityrole",
    "change_responsibilityrole",
    "delete_responsibilityrole",
    "view_responsibilitymatrix",
    "add_responsibilitymatrix",
    "change_responsibilitymatrix",
    "delete_responsibilitymatrix",
    "view_responsibilitymatrixactivity",
    "add_responsibilitymatrixactivity",
    "change_responsibilitymatrixactivity",
    "delete_responsibilitymatrixactivity",
    "view_responsibilitymatrixactor",
    "add_responsibilitymatrixactor",
    "change_responsibilitymatrixactor",
    "delete_responsibilitymatrixactor",
    "view_responsibilityassignment",
    "add_responsibilityassignment",
    "change_responsibilityassignment",
    "delete_responsibilityassignment",
    # metrology
    "view_metricdefinition",
    "view_metricinstance",
    "add_metricinstance",
    "change_metricinstance",
    "delete_metricinstance",
    "view_custommetricsample",
    "add_custommetricsample",
    "change_custommetricsample",
    "delete_custommetricsample",
    "view_dashboard",
    "add_dashboard",
    "change_dashboard",
    "delete_dashboard",
    "view_dashboardwidget",
    "add_dashboardwidget",
    "change_dashboardwidget",
    "delete_dashboardwidget",
    # integrations
    "view_integrationconfiguration",
    "add_syncmapping",
    "view_syncmapping",
    "change_syncmapping",
    "delete_syncmapping",
    # presets
    "view_preset",
    "view_presetjourney",
    "add_preset",
    "add_presetjourney",
    "change_preset",
    "change_presetjourney",
    "delete_preset",
    "delete_presetjourney",
    "view_presetjourneystep",
    "change_presetjourneystep",
    # portals
    "view_portal",
    "add_portal",
    "change_portal",
    "delete_portal",
    "view_portalpreset",
    "add_portalpreset",
    "change_portalpreset",
    "delete_portalpreset",
    "view_publicdocument",
    "add_publicdocument",
    "change_publicdocument",
    "delete_publicdocument",
    "view_frameworksnapshot",
    "add_frameworksnapshot",
    "change_frameworksnapshot",
    "delete_frameworksnapshot",
    # visitors' personal data: only for those who can change portals
    "view_documentaccessrequest",
    "change_documentaccessrequest",
    "delete_documentaccessrequest",
    # chat
    "add_chatsession",
    "view_chatsession",
    "change_chatsession",
    "delete_chatsession",
    "view_chatmessage",
    "add_indexeddocument",
    "view_indexeddocument",
    "delete_indexeddocument",
    "add_questionnairerun",
    "view_questionnairerun",
    "change_questionnairerun",
    "delete_questionnairerun",
    "add_questionnairequestion",
    "view_questionnairequestion",
    "change_questionnairequestion",
    "delete_questionnairequestion",
    "add_agentrun",
    "view_agentrun",
    "change_agentrun",
    "delete_agentrun",
    "add_agentaction",
    "view_agentaction",
    "change_agentaction",
    "delete_agentaction",
    # notifications
    "view_notification",
    "change_notification",
    "delete_notification",
    "add_importmapping",
    "view_importmapping",
    "change_importmapping",
]

DOMAIN_MANAGER_PERMISSIONS_LIST = [
    "add_customfielddefinition",
    "view_customfielddefinition",
    "change_customfielddefinition",
    "delete_customfielddefinition",
    "view_compliance_assessment_full",
    "view_object_audittrail",
    "add_filteringlabel",
    "view_filteringlabel",
    "view_libraryfilteringlabel",
    "add_appliedcontrol",
    "add_asset",
    "add_complianceassessment",
    "add_entity",
    "add_entityassessment",
    "add_evidence",
    "add_folder",
    "add_policy",
    "add_perimeter",
    "add_riskacceptance",
    "add_riskassessment",
    "add_riskmatrix",
    "add_riskscenario",
    "add_solution",
    "add_solutionsubcontractor",
    "add_contract",
    "add_threat",
    "add_securityadvisory",
    "add_cwe",
    "change_appliedcontrol",
    "change_asset",
    "change_complianceassessment",
    "add_auditpreparation",
    "change_auditpreparation",
    "change_entity",
    "change_entityassessment",
    "change_evidence",
    "change_folder",
    "change_policy",
    "change_perimeter",
    "change_referencecontrol",
    "add_representative",
    "change_representative",
    "change_requirementassessment",
    "add_answer",
    "change_answer",
    "add_requirementassignment",
    "change_requirementassignment",
    "delete_requirementassignment",
    "view_requirementassignment",
    "transition_requirementassignment",
    "transition_commitment",
    "change_riskacceptance",
    "change_riskassessment",
    "change_riskmatrix",
    "change_riskscenario",
    "change_solution",
    "change_solutionsubcontractor",
    "change_contract",
    "change_threat",
    "change_securityadvisory",
    "change_cwe",
    "add_validationflow",
    "view_validationflow",
    "change_validationflow",
    "delete_validationflow",
    "delete_appliedcontrol",
    "delete_asset",
    "delete_complianceassessment",
    "delete_entity",
    "delete_entityassessment",
    "delete_evidence",
    "delete_folder",
    "delete_policy",
    "delete_perimeter",
    "delete_referencecontrol",
    "delete_representative",
    "delete_riskacceptance",
    "delete_riskassessment",
    "delete_riskmatrix",
    "add_vulnerability",
    "view_vulnerability",
    "change_vulnerability",
    "delete_vulnerability",
    "delete_riskscenario",
    "delete_solution",
    "delete_solutionsubcontractor",
    "delete_contract",
    "delete_threat",
    "delete_securityadvisory",
    "delete_cwe",
    "view_appliedcontrol",
    "view_commitment",
    "view_asset",
    "view_complianceassessment",
    "view_auditpreparation",
    "view_entityscore",
    "add_entityscore",
    "change_entityscore",
    "delete_entityscore",
    "view_entity",
    "view_tier",
    "view_entitytierchange",
    "view_entityebioscriteriachange",
    "add_assettierchange",
    "view_assettierchange",
    "view_solutiontierchange",
    "add_tier",
    "change_tier",
    "delete_tier",
    "view_entityassessment",
    "view_evidence",
    "view_folder",
    "add_framework",
    "view_framework",
    "change_framework",
    "delete_framework",
    "add_ttpcatalog",
    "view_ttpcatalog",
    "change_ttpcatalog",
    "delete_ttpcatalog",
    "add_threatmodel",
    "view_threatmodel",
    "change_threatmodel",
    "delete_threatmodel",
    "add_threatmodelnode",
    "view_threatmodelnode",
    "change_threatmodelnode",
    "delete_threatmodelnode",
    "add_threatmodeledge",
    "view_threatmodeledge",
    "change_threatmodeledge",
    "delete_threatmodeledge",
    "add_tactic",
    "view_tactic",
    "change_tactic",
    "delete_tactic",
    "add_technique",
    "view_technique",
    "change_technique",
    "delete_technique",
    "view_loadedlibrary",
    "view_policy",
    "view_perimeter",
    "view_referencecontrol",
    "view_securityadvisory",
    "view_cwe",
    "view_representative",
    "view_requirementassessment",
    "view_requirementmapping",
    "view_requirementmappingset",
    "view_requirementnode",
    "add_requirementnode",
    "change_requirementnode",
    "delete_requirementnode",
    "view_question",
    "add_question",
    "change_question",
    "delete_question",
    "view_questionchoice",
    "add_questionchoice",
    "change_questionchoice",
    "delete_questionchoice",
    "view_answer",
    "view_quickform",
    "view_quickformpage",
    "view_quickformresponse",
    "approve_quickformresponse",
    "view_quickformpublication",
    "add_quickformpublication",
    "change_quickformpublication",
    "delete_quickformpublication",
    "add_quickformresponse",
    "change_quickformresponse",
    "delete_quickformresponse",
    "add_quickform",
    "change_quickform",
    "delete_quickform",
    "add_quickformpage",
    "change_quickformpage",
    "delete_quickformpage",
    "view_riskacceptance",
    "view_riskassessment",
    "view_riskmatrix",
    "view_riskscenario",
    "view_solution",
    "view_solutionsubcontractor",
    "view_contract",
    "view_storedlibrary",
    "view_threat",
    "view_user",
    "view_actor",
    "add_team",
    "view_team",
    "change_team",
    "delete_team",
    "view_usergroup",
    "change_usergroup",
    "delete_usergroup",
    "add_ebiosrmstudy",
    "view_ebiosrmstudy",
    "change_ebiosrmstudy",
    "delete_ebiosrmstudy",
    "add_fearedevent",
    "view_fearedevent",
    "change_fearedevent",
    "delete_fearedevent",
    "add_roto",
    "view_roto",
    "change_roto",
    "delete_roto",
    "add_stakeholder",
    "view_stakeholder",
    "change_stakeholder",
    "delete_stakeholder",
    "add_strategicscenario",
    "view_strategicscenario",
    "change_strategicscenario",
    "delete_strategicscenario",
    "add_attackpath",
    "view_attackpath",
    "change_attackpath",
    "delete_attackpath",
    "add_operationalscenario",
    "view_operationalscenario",
    "change_operationalscenario",
    "delete_operationalscenario",
    "view_terminology",
    "view_objectclassification",
    "view_classificationlevel",
    "view_securityexception",
    "add_securityexception",
    "change_securityexception",
    "delete_securityexception",
    "add_finding",
    "view_finding",
    "change_finding",
    "delete_finding",
    "add_findingsassessment",
    "view_findingsassessment",
    "change_findingsassessment",
    "delete_findingsassessment",
    "add_postureassessment",
    "view_postureassessment",
    "change_postureassessment",
    "delete_postureassessment",
    "add_postureresult",
    "view_postureresult",
    "change_postureresult",
    "delete_postureresult",
    "add_incident",
    "view_incident",
    "change_incident",
    "delete_incident",
    "add_timelineentry",
    "view_timelineentry",
    "change_timelineentry",
    "delete_timelineentry",
    # comments
    "add_comment",
    "view_comment",
    "change_comment",
    "delete_comment",
    # tasks
    "add_tasktemplate",
    "view_tasktemplate",
    "change_tasktemplate",
    "delete_tasktemplate",
    "view_tasknode",
    "change_tasknode",
    "delete_tasknode",
    # resilience,
    "add_businessimpactanalysis",
    "view_businessimpactanalysis",
    "change_businessimpactanalysis",
    "delete_businessimpactanalysis",
    "add_escalationthreshold",
    "view_escalationthreshold",
    "change_escalationthreshold",
    "delete_escalationthreshold",
    "add_assetassessment",
    "view_assetassessment",
    "change_assetassessment",
    "delete_assetassessment",
    "add_doraincidentreport",
    "view_doraincidentreport",
    "change_doraincidentreport",
    "delete_doraincidentreport",
    "view_assetclass",
    "view_assetcapability",
    # campaigns,
    "add_campaign",
    "view_campaign",
    "change_campaign",
    "delete_campaign",
    # objectives,
    "add_organisationobjective",
    "view_organisationobjective",
    "change_organisationobjective",
    "delete_organisationobjective",
    # issues,
    "add_organisationissue",
    "view_organisationissue",
    "change_organisationissue",
    "delete_organisationissue",
    # privacy,
    "add_processing",
    "change_processing",
    "view_processing",
    "delete_processing",
    "add_purpose",
    "change_purpose",
    "view_purpose",
    "delete_purpose",
    "add_personaldata",
    "change_personaldata",
    "view_personaldata",
    "delete_personaldata",
    "add_datasubject",
    "change_datasubject",
    "view_datasubject",
    "delete_datasubject",
    "add_datarecipient",
    "change_datarecipient",
    "view_datarecipient",
    "delete_datarecipient",
    "add_datacontractor",
    "change_datacontractor",
    "view_datacontractor",
    "delete_datacontractor",
    "add_datatransfer",
    "change_datatransfer",
    "view_datatransfer",
    "delete_datatransfer",
    # operating modes
    "view_elementaryaction",
    "add_elementaryaction",
    "change_elementaryaction",
    "delete_elementaryaction",
    "view_operatingmode",
    "add_operatingmode",
    "change_operatingmode",
    "delete_operatingmode",
    "view_killchain",
    "add_killchain",
    "change_killchain",
    "delete_killchain",
    # crq
    "view_quantitativeriskstudy",
    "add_quantitativeriskstudy",
    "change_quantitativeriskstudy",
    "delete_quantitativeriskstudy",
    "view_quantitativeriskscenario",
    "add_quantitativeriskscenario",
    "change_quantitativeriskscenario",
    "delete_quantitativeriskscenario",
    "view_quantitativeriskhypothesis",
    "add_quantitativeriskhypothesis",
    "change_quantitativeriskhypothesis",
    "delete_quantitativeriskhypothesis",
    "add_evidencerevision",
    "view_evidencerevision",
    "change_evidencerevision",
    "delete_evidencerevision",
    # document management
    "add_documentcontainer",
    "view_documentcontainer",
    "change_documentcontainer",
    "delete_documentcontainer",
    "add_documenttemplate",
    "view_documenttemplate",
    "change_documenttemplate",
    "delete_documenttemplate",
    "add_manageddocument",
    "view_manageddocument",
    "change_manageddocument",
    "delete_manageddocument",
    "add_documentrevision",
    "view_documentrevision",
    "change_documentrevision",
    "delete_documentrevision",
    "view_documentedit",
    "add_documentattachment",
    "view_documentattachment",
    "change_documentattachment",
    "delete_documentattachment",
    "add_rightrequest",
    "change_rightrequest",
    "view_rightrequest",
    "delete_rightrequest",
    "add_databreach",
    "change_databreach",
    "view_databreach",
    "delete_databreach",
    "view_dpiarequirementchange",
    # workflows
    "view_workflow",
    "add_workflow",
    "change_workflow",
    "delete_workflow",
    "view_workflowversion",
    "add_workflowversion",
    "change_workflowversion",
    "delete_workflowversion",
    "view_workflownode",
    "add_workflownode",
    "change_workflownode",
    "delete_workflownode",
    "view_workflowedge",
    "add_workflowedge",
    "change_workflowedge",
    "delete_workflowedge",
    "view_workflowvariable",
    "add_workflowvariable",
    "change_workflowvariable",
    "delete_workflowvariable",
    "view_conditiongroup",
    "add_conditiongroup",
    "change_conditiongroup",
    "delete_conditiongroup",
    "view_condition",
    "add_condition",
    "change_condition",
    "delete_condition",
    "view_workflowinstance",
    "add_workflowinstance",
    "change_workflowinstance",
    "delete_workflowinstance",
    "view_workflowtoken",
    "change_workflowtoken",
    "view_workflowinstancelog",
    "view_workflowsecret",
    "add_workflowsecret",
    "change_workflowsecret",
    "delete_workflowsecret",
    "view_workflowtrigger",
    "change_workflowtrigger",
    # pmbok
    "view_genericcollection",
    "add_genericcollection",
    "change_genericcollection",
    "delete_genericcollection",
    "view_accreditation",
    "add_accreditation",
    "change_accreditation",
    "delete_accreditation",
    "view_project",
    "add_project",
    "change_project",
    "delete_project",
    "view_responsibilityrole",
    "add_responsibilityrole",
    "change_responsibilityrole",
    "delete_responsibilityrole",
    "view_responsibilitymatrix",
    "add_responsibilitymatrix",
    "change_responsibilitymatrix",
    "delete_responsibilitymatrix",
    "view_responsibilitymatrixactivity",
    "add_responsibilitymatrixactivity",
    "change_responsibilitymatrixactivity",
    "delete_responsibilitymatrixactivity",
    "view_responsibilitymatrixactor",
    "add_responsibilitymatrixactor",
    "change_responsibilitymatrixactor",
    "delete_responsibilitymatrixactor",
    "view_responsibilityassignment",
    "add_responsibilityassignment",
    "change_responsibilityassignment",
    "delete_responsibilityassignment",
    # metrology
    "view_metricdefinition",
    "add_metricdefinition",
    "change_metricdefinition",
    "delete_metricdefinition",
    "view_metricinstance",
    "add_metricinstance",
    "change_metricinstance",
    "delete_metricinstance",
    "view_custommetricsample",
    "add_custommetricsample",
    "change_custommetricsample",
    "delete_custommetricsample",
    "view_dashboard",
    "add_dashboard",
    "change_dashboard",
    "delete_dashboard",
    "view_dashboardwidget",
    "add_dashboardwidget",
    "change_dashboardwidget",
    "delete_dashboardwidget",
    # integrations
    "view_integrationconfiguration",
    "add_syncmapping",
    "view_syncmapping",
    "change_syncmapping",
    "delete_syncmapping",
    # presets
    "view_preset",
    "view_presetjourney",
    "add_preset",
    "add_presetjourney",
    "change_preset",
    "change_presetjourney",
    "delete_preset",
    "delete_presetjourney",
    "view_presetjourneystep",
    "change_presetjourneystep",
    # portals
    "view_portal",
    "add_portal",
    "change_portal",
    "delete_portal",
    "view_portalpreset",
    "add_portalpreset",
    "change_portalpreset",
    "delete_portalpreset",
    "view_publicdocument",
    "add_publicdocument",
    "change_publicdocument",
    "delete_publicdocument",
    "view_frameworksnapshot",
    "add_frameworksnapshot",
    "change_frameworksnapshot",
    "delete_frameworksnapshot",
    # visitors' personal data: only for those who can change portals
    "view_documentaccessrequest",
    "change_documentaccessrequest",
    "delete_documentaccessrequest",
    # chat
    "add_chatsession",
    "view_chatsession",
    "change_chatsession",
    "delete_chatsession",
    "view_chatmessage",
    "add_indexeddocument",
    "view_indexeddocument",
    "delete_indexeddocument",
    "add_questionnairerun",
    "view_questionnairerun",
    "change_questionnairerun",
    "delete_questionnairerun",
    "add_questionnairequestion",
    "view_questionnairequestion",
    "change_questionnairequestion",
    "delete_questionnairequestion",
    "add_agentrun",
    "view_agentrun",
    "change_agentrun",
    "delete_agentrun",
    "add_agentaction",
    "view_agentaction",
    "change_agentaction",
    "delete_agentaction",
    # notifications
    "view_notification",
    "change_notification",
    "delete_notification",
    "add_importmapping",
    "view_importmapping",
    "change_importmapping",
    "delete_importmapping",
]

ADMINISTRATOR_PERMISSIONS_LIST = [
    "add_customfielddefinition",
    "view_customfielddefinition",
    "change_customfielddefinition",
    "delete_customfielddefinition",
    "view_central_auditlog",
    "view_compliance_assessment_full",
    "view_object_audittrail",
    "add_user",
    "view_user",
    "view_user_full",
    "view_actor",
    "add_team",
    "view_team",
    "change_team",
    "delete_team",
    "change_user",
    "delete_user",
    "view_usergroup",
    "change_usergroup",
    "delete_usergroup",
    "add_idpgroup",
    "view_idpgroup",
    "change_idpgroup",
    "delete_idpgroup",
    "add_event",
    "view_event",
    "change_event",
    "delete_event",
    "add_asset",
    "view_asset",
    "change_asset",
    "delete_asset",
    "add_assetclass",
    "view_assetclass",
    "change_assetclass",
    "delete_assetclass",
    "view_assetcapability",
    "add_threat",
    "view_threat",
    "change_threat",
    "delete_threat",
    "add_securityadvisory",
    "view_securityadvisory",
    "change_securityadvisory",
    "delete_securityadvisory",
    "add_cwe",
    "view_cwe",
    "change_cwe",
    "delete_cwe",
    "add_referencecontrol",
    "view_referencecontrol",
    "change_referencecontrol",
    "delete_referencecontrol",
    "add_vulnerability",
    "view_vulnerability",
    "change_vulnerability",
    "delete_vulnerability",
    "add_folder",
    "change_folder",
    "view_folder",
    "delete_folder",
    "add_perimeter",
    "change_perimeter",
    "delete_perimeter",
    "view_perimeter",
    "add_riskassessment",
    "view_riskassessment",
    "change_riskassessment",
    "delete_riskassessment",
    "add_appliedcontrol",
    "view_appliedcontrol",
    "view_commitment",
    "change_appliedcontrol",
    "delete_appliedcontrol",
    "add_policy",
    "view_policy",
    "change_policy",
    "delete_policy",
    "add_riskscenario",
    "view_riskscenario",
    "change_riskscenario",
    "delete_riskscenario",
    "add_riskacceptance",
    "view_riskacceptance",
    "change_riskacceptance",
    "delete_riskacceptance",
    "approve_riskacceptance",
    "add_validationflow",
    "view_validationflow",
    "change_validationflow",
    "delete_validationflow",
    "add_riskmatrix",
    "view_riskmatrix",
    "change_riskmatrix",
    "delete_riskmatrix",
    "add_complianceassessment",
    "view_complianceassessment",
    "view_auditpreparation",
    "change_complianceassessment",
    "add_auditpreparation",
    "change_auditpreparation",
    "delete_complianceassessment",
    "view_requirementassessment",
    "change_requirementassessment",
    "add_answer",
    "change_answer",
    "add_requirementassignment",
    "change_requirementassignment",
    "delete_requirementassignment",
    "view_requirementassignment",
    "transition_requirementassignment",
    "transition_commitment",
    # evidence
    "add_evidence",
    "view_evidence",
    "change_evidence",
    "delete_evidence",
    "add_evidencerevision",
    "view_evidencerevision",
    "change_evidencerevision",
    "delete_evidencerevision",
    # document management
    "add_documentcontainer",
    "view_documentcontainer",
    "view_published_documentcontainer",
    "change_documentcontainer",
    "delete_documentcontainer",
    "add_documenttemplate",
    "view_documenttemplate",
    "change_documenttemplate",
    "delete_documenttemplate",
    "add_manageddocument",
    "view_manageddocument",
    "change_manageddocument",
    "delete_manageddocument",
    "add_documentrevision",
    "view_documentrevision",
    "change_documentrevision",
    "delete_documentrevision",
    "view_documentedit",
    "add_documentattachment",
    "view_documentattachment",
    "change_documentattachment",
    "delete_documentattachment",
    "add_framework",
    "view_framework",
    "change_framework",
    "delete_framework",
    "add_ttpcatalog",
    "view_ttpcatalog",
    "change_ttpcatalog",
    "delete_ttpcatalog",
    "add_threatmodel",
    "view_threatmodel",
    "change_threatmodel",
    "delete_threatmodel",
    "add_threatmodelnode",
    "view_threatmodelnode",
    "change_threatmodelnode",
    "delete_threatmodelnode",
    "add_threatmodeledge",
    "view_threatmodeledge",
    "change_threatmodeledge",
    "delete_threatmodeledge",
    "add_tactic",
    "view_tactic",
    "change_tactic",
    "delete_tactic",
    "add_technique",
    "view_technique",
    "change_technique",
    "delete_technique",
    "view_requirementnode",
    "add_requirementnode",
    "change_requirementnode",
    "delete_requirementnode",
    "view_question",
    "view_questionchoice",
    "view_answer",
    "view_quickform",
    "view_quickformpage",
    "view_quickformresponse",
    "approve_quickformresponse",
    "view_quickformpublication",
    "add_quickformpublication",
    "change_quickformpublication",
    "delete_quickformpublication",
    "add_quickformresponse",
    "change_quickformresponse",
    "delete_quickformresponse",
    "add_quickform",
    "change_quickform",
    "delete_quickform",
    "add_quickformpage",
    "change_quickformpage",
    "delete_quickformpage",
    "add_question",
    "change_question",
    "delete_question",
    "add_questionchoice",
    "change_questionchoice",
    "delete_questionchoice",
    "view_storedlibrary",
    "add_storedlibrary",
    "delete_storedlibrary",
    "view_loadedlibrary",
    "add_loadedlibrary",
    "delete_loadedlibrary",
    "view_librarydraft",
    "add_librarydraft",
    "change_librarydraft",
    "delete_librarydraft",
    "backup",
    "restore",
    "view_globalsettings",
    "change_globalsettings",
    "view_mailerconfiguration",
    "change_mailerconfiguration",
    "view_mailer",
    "add_mailer",
    "change_mailer",
    "delete_mailer",
    "view_mailerhealth",
    "view_customemailtemplate",
    "add_customemailtemplate",
    "change_customemailtemplate",
    "delete_customemailtemplate",
    "view_customwordtemplate",
    "add_customwordtemplate",
    "change_customwordtemplate",
    "delete_customwordtemplate",
    "view_customdochtmltemplate",
    "add_customdochtmltemplate",
    "change_customdochtmltemplate",
    "delete_customdochtmltemplate",
    "view_ssosettings",
    "change_ssosettings",
    "view_requirementmappingset",
    "add_requirementmappingset",
    "delete_requirementmappingset",
    "view_requirementmapping",
    "add_entity",
    "change_entity",
    "view_entityscore",
    "add_entityscore",
    "change_entityscore",
    "delete_entityscore",
    "view_entity",
    "view_tier",
    "view_entitytierchange",
    "view_entityebioscriteriachange",
    "add_assettierchange",
    "view_assettierchange",
    "view_solutiontierchange",
    "add_tier",
    "change_tier",
    "delete_tier",
    "delete_entity",
    "add_representative",
    "change_representative",
    "view_representative",
    "delete_representative",
    "add_solution",
    "add_solutionsubcontractor",
    "change_solution",
    "change_solutionsubcontractor",
    "view_solution",
    "view_solutionsubcontractor",
    "delete_solution",
    "delete_solutionsubcontractor",
    "add_contract",
    "change_contract",
    "view_contract",
    "delete_contract",
    "add_entityassessment",
    "change_entityassessment",
    "view_entityassessment",
    "delete_entityassessment",
    "add_filteringlabel",
    "view_filteringlabel",
    "change_filteringlabel",
    "delete_filteringlabel",
    "add_libraryfilteringlabel",
    "view_libraryfilteringlabel",
    "change_libraryfilteringlabel",
    "delete_libraryfilteringlabel",
    "add_ebiosrmstudy",
    "view_ebiosrmstudy",
    "change_ebiosrmstudy",
    "delete_ebiosrmstudy",
    "add_fearedevent",
    "view_fearedevent",
    "change_fearedevent",
    "delete_fearedevent",
    "add_roto",
    "view_roto",
    "change_roto",
    "delete_roto",
    "add_stakeholder",
    "view_stakeholder",
    "change_stakeholder",
    "delete_stakeholder",
    "add_strategicscenario",
    "view_strategicscenario",
    "change_strategicscenario",
    "delete_strategicscenario",
    "add_attackpath",
    "view_attackpath",
    "change_attackpath",
    "delete_attackpath",
    "add_operationalscenario",
    "view_operationalscenario",
    "change_operationalscenario",
    "delete_operationalscenario",
    "view_elementaryaction",
    "add_elementaryaction",
    "change_elementaryaction",
    "delete_elementaryaction",
    "view_operatingmode",
    "add_operatingmode",
    "change_operatingmode",
    "delete_operatingmode",
    "view_killchain",
    "add_killchain",
    "change_killchain",
    "delete_killchain",
    "view_securityexception",
    "add_securityexception",
    "change_securityexception",
    "delete_securityexception",
    "add_finding",
    "view_finding",
    "change_finding",
    "delete_finding",
    "add_findingsassessment",
    "view_findingsassessment",
    "change_findingsassessment",
    "delete_findingsassessment",
    "add_postureassessment",
    "view_postureassessment",
    "change_postureassessment",
    "delete_postureassessment",
    "add_postureresult",
    "view_postureresult",
    "change_postureresult",
    "delete_postureresult",
    # privacy,
    "add_processing",
    "change_processing",
    "view_processing",
    "delete_processing",
    "add_purpose",
    "change_purpose",
    "view_purpose",
    "delete_purpose",
    "add_personaldata",
    "change_personaldata",
    "view_personaldata",
    "delete_personaldata",
    "add_datasubject",
    "change_datasubject",
    "view_datasubject",
    "delete_datasubject",
    "add_datarecipient",
    "change_datarecipient",
    "view_datarecipient",
    "delete_datarecipient",
    "add_datacontractor",
    "change_datacontractor",
    "view_datacontractor",
    "delete_datacontractor",
    "add_datatransfer",
    "change_datatransfer",
    "view_datatransfer",
    "delete_datatransfer",
    "add_rightrequest",
    "change_rightrequest",
    "view_rightrequest",
    "delete_rightrequest",
    "add_databreach",
    "change_databreach",
    "view_databreach",
    "delete_databreach",
    "view_dpiarequirementchange",
    # incidents,
    "add_incident",
    "view_incident",
    "change_incident",
    "delete_incident",
    "add_timelineentry",
    "view_timelineentry",
    "change_timelineentry",
    "delete_timelineentry",
    # comments
    "add_comment",
    "view_comment",
    "change_comment",
    "delete_comment",
    # tasks,
    "add_tasktemplate",
    "view_tasktemplate",
    "change_tasktemplate",
    "delete_tasktemplate",
    "view_tasknode",
    "change_tasknode",
    "delete_tasknode",
    # resilience,
    "add_businessimpactanalysis",
    "view_businessimpactanalysis",
    "change_businessimpactanalysis",
    "delete_businessimpactanalysis",
    "add_escalationthreshold",
    "view_escalationthreshold",
    "change_escalationthreshold",
    "delete_escalationthreshold",
    "add_assetassessment",
    "view_assetassessment",
    "change_assetassessment",
    "delete_assetassessment",
    "add_doraincidentreport",
    "view_doraincidentreport",
    "change_doraincidentreport",
    "delete_doraincidentreport",
    # campaigns,
    "add_campaign",
    "view_campaign",
    "change_campaign",
    "delete_campaign",
    # objectives,
    "add_organisationobjective",
    "view_organisationobjective",
    "change_organisationobjective",
    "delete_organisationobjective",
    # issues,
    "add_organisationissue",
    "view_organisationissue",
    "change_organisationissue",
    "delete_organisationissue",
    # crq,
    "view_quantitativeriskstudy",
    "add_quantitativeriskstudy",
    "change_quantitativeriskstudy",
    "delete_quantitativeriskstudy",
    "view_quantitativeriskscenario",
    "add_quantitativeriskscenario",
    "change_quantitativeriskscenario",
    "delete_quantitativeriskscenario",
    "view_quantitativeriskhypothesis",
    "add_quantitativeriskhypothesis",
    "change_quantitativeriskhypothesis",
    "delete_quantitativeriskhypothesis",
    # terminologies
    "add_terminology",
    "view_terminology",
    "view_objectclassification",
    "view_classificationlevel",
    "change_terminology",
    "delete_terminology",
    # classifications
    "add_objectclassification",
    "change_objectclassification",
    "delete_objectclassification",
    "add_classificationlevel",
    "change_classificationlevel",
    "delete_classificationlevel",
    # workflows
    "view_workflow",
    "add_workflow",
    "change_workflow",
    "delete_workflow",
    "view_workflowversion",
    "add_workflowversion",
    "change_workflowversion",
    "delete_workflowversion",
    "view_workflownode",
    "add_workflownode",
    "change_workflownode",
    "delete_workflownode",
    "view_workflowedge",
    "add_workflowedge",
    "change_workflowedge",
    "delete_workflowedge",
    "view_workflowvariable",
    "add_workflowvariable",
    "change_workflowvariable",
    "delete_workflowvariable",
    "view_conditiongroup",
    "add_conditiongroup",
    "change_conditiongroup",
    "delete_conditiongroup",
    "view_condition",
    "add_condition",
    "change_condition",
    "delete_condition",
    "view_workflowinstance",
    "add_workflowinstance",
    "change_workflowinstance",
    "delete_workflowinstance",
    "view_workflowtoken",
    "change_workflowtoken",
    "view_workflowinstancelog",
    "view_workflowsecret",
    "add_workflowsecret",
    "change_workflowsecret",
    "delete_workflowsecret",
    "view_workflowtrigger",
    "change_workflowtrigger",
    # pmbok
    "view_genericcollection",
    "add_genericcollection",
    "change_genericcollection",
    "delete_genericcollection",
    "view_accreditation",
    "add_accreditation",
    "change_accreditation",
    "delete_accreditation",
    "view_project",
    "add_project",
    "change_project",
    "delete_project",
    "view_responsibilityrole",
    "add_responsibilityrole",
    "change_responsibilityrole",
    "delete_responsibilityrole",
    "view_responsibilitymatrix",
    "add_responsibilitymatrix",
    "change_responsibilitymatrix",
    "delete_responsibilitymatrix",
    "view_responsibilitymatrixactivity",
    "add_responsibilitymatrixactivity",
    "change_responsibilitymatrixactivity",
    "delete_responsibilitymatrixactivity",
    "view_responsibilitymatrixactor",
    "add_responsibilitymatrixactor",
    "change_responsibilitymatrixactor",
    "delete_responsibilitymatrixactor",
    "view_responsibilityassignment",
    "add_responsibilityassignment",
    "change_responsibilityassignment",
    "delete_responsibilityassignment",
    # metrology
    "view_metricdefinition",
    "add_metricdefinition",
    "change_metricdefinition",
    "delete_metricdefinition",
    "view_metricinstance",
    "add_metricinstance",
    "change_metricinstance",
    "delete_metricinstance",
    "view_custommetricsample",
    "add_custommetricsample",
    "change_custommetricsample",
    "delete_custommetricsample",
    "view_dashboard",
    "add_dashboard",
    "change_dashboard",
    "delete_dashboard",
    "view_dashboardwidget",
    "add_dashboardwidget",
    "change_dashboardwidget",
    "delete_dashboardwidget",
    # roles,
    "add_role",
    "view_role",
    "change_role",
    "delete_role",
    "view_permission",
    "view_roleassignment",
    # integrations
    "add_integrationconfiguration",
    "view_integrationconfiguration",
    "change_integrationconfiguration",
    "delete_integrationconfiguration",
    "add_syncmapping",
    "view_syncmapping",
    "change_syncmapping",
    "delete_syncmapping",
    # webhooks
    "add_webhookendpoint",
    "view_webhookendpoint",
    "change_webhookendpoint",
    "delete_webhookendpoint",
    "view_webhookeventtype",
    # presets
    "view_preset",
    "view_presetjourney",
    "add_preset",
    "add_presetjourney",
    "change_preset",
    "change_presetjourney",
    "delete_preset",
    "delete_presetjourney",
    "view_presetjourneystep",
    "change_presetjourneystep",
    # portals
    "view_portal",
    "add_portal",
    "change_portal",
    "delete_portal",
    "view_portalpreset",
    "add_portalpreset",
    "change_portalpreset",
    "delete_portalpreset",
    "view_publicdocument",
    "add_publicdocument",
    "change_publicdocument",
    "delete_publicdocument",
    "view_frameworksnapshot",
    "add_frameworksnapshot",
    "change_frameworksnapshot",
    "delete_frameworksnapshot",
    # visitors' personal data: only for those who can change portals
    "view_documentaccessrequest",
    "change_documentaccessrequest",
    "delete_documentaccessrequest",
    # chat
    "add_chatsession",
    "view_chatsession",
    "change_chatsession",
    "delete_chatsession",
    "view_chatmessage",
    "add_indexeddocument",
    "view_indexeddocument",
    "change_indexeddocument",
    "delete_indexeddocument",
    "add_questionnairerun",
    "view_questionnairerun",
    "change_questionnairerun",
    "delete_questionnairerun",
    "add_questionnairequestion",
    "view_questionnairequestion",
    "change_questionnairequestion",
    "delete_questionnairequestion",
    "add_agentrun",
    "view_agentrun",
    "change_agentrun",
    "delete_agentrun",
    "add_agentaction",
    "view_agentaction",
    "change_agentaction",
    "delete_agentaction",
    # notifications
    "view_notification",
    "change_notification",
    "delete_notification",
    "add_importmapping",
    "view_importmapping",
    "change_importmapping",
    "delete_importmapping",
]

THIRD_PARTY_RESPONDENT_PERMISSIONS_LIST = [
    "view_complianceassessment",
    "view_requirementassessment",
    "change_requirementassessment",
    "view_question",
    "view_questionchoice",
    "view_answer",
    "add_answer",
    "change_answer",
    "view_evidence",
    "add_evidence",
    "change_evidence",
    "delete_evidence",
    "add_evidencerevision",
    "view_evidencerevision",
    "change_evidencerevision",
    "delete_evidencerevision",
    "view_folder",
    "view_requirementassignment",
    "transition_requirementassignment",
    # The third party owns their tasks like their evidences, bounded to the enclave by
    # the role assignment. `transition_commitment` is deliberately separate: promising
    # a date is governed by the commitment sides, not by write access.
    "view_tasktemplate",
    "add_tasktemplate",
    "change_tasktemplate",
    "delete_tasktemplate",
    "transition_commitment",
    "add_comment",
    "view_comment",
    "change_comment",
    "delete_comment",
    # notifications
    "view_notification",
    "change_notification",
    "delete_notification",
]

AUDITEE_PERMISSIONS_LIST = [
    "view_complianceassessment",
    "view_requirementassessment",
    "change_requirementassessment",
    "view_question",
    "view_questionchoice",
    "view_answer",
    "add_answer",
    "change_answer",
    "add_quickformresponse",
    "view_evidence",
    "add_evidence",
    "change_evidence",
    "delete_evidence",
    "view_evidencerevision",
    "add_evidencerevision",
    "change_evidencerevision",
    "delete_evidencerevision",
    "view_folder",
    "view_requirementassignment",
    "transition_requirementassignment",
    "transition_commitment",
    "view_appliedcontrol",
    "view_commitment",
    "add_appliedcontrol",
    "change_appliedcontrol",
    "delete_appliedcontrol",
    "view_framework",
    "view_ttpcatalog",
    "view_tactic",
    "view_technique",
    # comments
    "add_comment",
    "view_comment",
    "change_comment",
    "delete_comment",
    # notifications
    "view_notification",
    "change_notification",
    "delete_notification",
]


TECHNICAL_TESTER_PERMISSIONS_LIST = [
    "add_postureassessment",
    "view_postureassessment",
    "change_postureassessment",
    "delete_postureassessment",
    "add_postureresult",
    "view_postureresult",
    "change_postureresult",
    "delete_postureresult",
    "view_asset",
    "view_framework",
    "view_ttpcatalog",
    "view_tactic",
    "view_technique",
    "view_requirementnode",
    "view_folder",
    "view_perimeter",
    "view_securityexception",
    "add_findingsassessment",
    "view_findingsassessment",
    "change_findingsassessment",
    "delete_findingsassessment",
    "add_finding",
    "view_finding",
    "change_finding",
    "delete_finding",
    # notifications
    "view_notification",
    "change_notification",
    "delete_notification",
]


# Users always live in the root folder, so this role only has an effect when
# granted on Global. It deliberately excludes change/delete: editing and removing
# users stays with administrators.
USER_CREATOR_PERMISSIONS_LIST = [
    "add_user",
    "view_user",
]


def seed_feature_flag_defaults():
    """Fill in flags the stored row has never heard of.

    A flag added by a release is absent from an existing row, and `ff_is_enabled`
    reads that row: a missing key is False whatever the field declares, so an
    on-by-default flag would land off while the UI, which reads the serializer,
    shows it on. Only fills gaps — a choice already made is left alone.
    """
    from global_settings.models import GlobalSettings
    from global_settings.utils import (
        apply_flag_requirements,
        clear_feature_flags_cache,
        get_feature_flag_defaults,
    )

    try:
        row, _ = GlobalSettings.objects.get_or_create(
            name=GlobalSettings.Names.FEATURE_FLAGS, defaults={"value": {}}
        )
        stored = row.value if isinstance(row.value, dict) else {}
        missing = {
            name: value
            for name, value in get_feature_flag_defaults().items()
            if name not in stored
        }
        if not missing:
            return
        value = {**stored, **missing}
        # Seeding must not switch a module back on: a new flag that needs one
        # that is off starts off, as if that one had just been turned off.
        # Seeded on, the next save of the flags would turn it on again.
        apply_flag_requirements(
            value, turned_off={name for name, enabled in value.items() if not enabled}
        )
        row.value = value
        row.save(update_fields=["value"])
        clear_feature_flags_cache()
        logger.info("Seeded feature flag defaults", flags=sorted(missing))
        # A new install only: on an existing one, its administrators have chosen.
        if not stored:
            from library.starters import load_starters

            load_starters({}, value)
    except Exception:
        logger.error("Could not seed feature flag defaults", exc_info=True)


def normalize_third_party_workspaces():
    """One workspace per third party per domain, merging the per-assessment ones.

    Here rather than in a migration: it reuses the service the API calls, so it needs
    real models, safe to read only once every migration has run. Idempotent.
    """
    from tprm.services import normalize_entity_workspaces, return_audits_to_workspaces

    try:
        # First, so the merge below counts the workspaces these audits return to.
        return_audits_to_workspaces()
    except Exception:
        logger.error("Could not return audits to third-party workspaces", exc_info=True)

    try:
        rows = normalize_entity_workspaces(apply=True)
    except Exception:
        logger.error("Could not normalise third-party workspaces", exc_info=True)
        return
    for row in rows:
        if row["error"]:
            # One awkward entity must not block a startup.
            logger.warning(
                "Could not normalise third-party workspace",
                entity=row["entity"].name,
                domain=row["domain"].name,
                error=row["error"],
            )
        else:
            logger.info(
                "Normalised third-party workspace",
                entity=row["entity"].name,
                action=row["action"],
            )


def ensure_admin_user():
    """Ensure the designated superuser exists and is in the admin group.

    - FORCE_CREATE_ADMIN + email + user doesn't exist: create superuser
    - FORCE_CREATE_ADMIN + email + user exists: promote to superuser
    - Admin group empty + email + user doesn't exist: create superuser
    - Always: sync all is_superuser users into the admin group
    """
    from iam.models import Folder, User, UserGroup

    administrators = UserGroup.objects.get(
        name="BI-UG-ADM", folder=Folder.get_root_folder()
    )
    admin_group_empty = (
        User.objects.filter(user_groups=administrators).distinct().count() == 0
    )

    superuser_email = settings.CISO_ASSISTANT_SUPERUSER_EMAIL
    if superuser_email:
        superuser_exists = User.objects.filter(email=superuser_email).exists()

        if not superuser_exists and (settings.FORCE_CREATE_ADMIN or admin_group_empty):
            try:
                User.objects.create_superuser(email=superuser_email, is_superuser=True)
            except Exception as e:
                logger.error("Error creating superuser", exc_info=True)
        elif superuser_exists and settings.FORCE_CREATE_ADMIN:
            user = User.objects.get(email=superuser_email)
            if not user.is_superuser:
                user.is_superuser = True
                user.save(update_fields=["is_superuser", "is_active"])

    for u in User.objects.filter(is_superuser=True):
        u.user_groups.add(administrators)


@transaction.atomic
def ensure_global_group(
    group_codename: UserGroupCodename,
    role_codename: RoleCodename,
    *,
    is_recursive: bool,
):
    """Create a builtin group on the root folder, granting `role_codename` on
    Global, unless the group already exists.

    Atomic so that an existing group is always fully provisioned: a run
    interrupted between the writes must not leave the group without its grant,
    since the existence check would then skip it at every later startup.
    """
    from iam.models import Folder, Role, RoleAssignment, UserGroup

    root_folder = Folder.get_root_folder()
    if UserGroup.objects.filter(name=group_codename.value, folder=root_folder).exists():
        return
    group = UserGroup.objects.create(
        name=group_codename.value, folder=root_folder, builtin=True
    )
    ra = RoleAssignment.objects.create(
        user_group=group,
        role=Role.objects.get(name=role_codename.value, builtin=True),
        is_recursive=is_recursive,
        builtin=True,
        folder=root_folder,
    )
    ra.perimeter_folders.add(root_folder)


def ensure_user_creator_group():
    """Sync the User creator role and ensure its Global group exists.

    Only called when `DELEGATED_USER_CREATION` is set. Turning the setting off
    later leaves an existing role, group and memberships in place.

    The assignment is non-recursive on purpose: users always live in the root
    folder, so the grant is only meaningful on Global itself.
    """
    from django.contrib.auth.models import Permission

    from iam.models import Role

    role, _ = Role.objects.get_or_create(
        name=RoleCodename.USER_CREATOR.value, builtin=True
    )
    role.permissions.set(
        Permission.objects.filter(codename__in=USER_CREATOR_PERMISSIONS_LIST)
    )
    ensure_global_group(
        UserGroupCodename.GLOBAL_USER_CREATOR,
        RoleCodename.USER_CREATOR,
        is_recursive=False,
    )


def startup(sender=None, **kwargs):
    """
    Implement CISO Assistant 1.0 default Roles and User Groups during migrate.
    This makes sure root folder and global groups are defined before any other
    object is created.  Create superuser if CISO_ASSISTANT_SUPERUSER_EMAIL defined.

    Connected to ``post_migrate`` without a sender filter.  Django emits
    that signal once per app in ``INSTALLED_APPS`` order, but only for apps
    that have a ``models`` module.  We wait for the last such app so that
    every permission row (including those from apps after ``core`` such as
    ``integrations`` and ``webhooks``) already exists when we call
    ``role.permissions.set()``.
    """
    from django.apps import apps

    migratable = [c for c in apps.get_app_configs() if c.models_module is not None]
    if sender != migratable[-1]:
        return

    from django.contrib.auth.models import Permission

    from core.models import (
        AssetCapability,
        AssetClass,
        ObjectClassification,
        Terminology,
    )
    from iam.models import ConnectionProfile, Folder, Role, User
    from tprm.models import Entity
    from privacy.models import create_default_privacy_terminologies
    from global_settings.models import GlobalSettings
    from integrations.models import IntegrationProvider

    print("startup handler: initialize database")

    # atomic: a crash before the default role is set must not leave a root that later boots treat as existing
    with transaction.atomic():
        # if root folder does not exist, then create it
        root_created = Folder._init_root_folder()
        # if main entity does not exist, then create it
        if not Entity.get_main_entity():
            main = Entity.objects.create(
                name="Main", folder=Folder.get_root_folder(), builtin=True
            )
            main.owned_folders.add(Folder.get_root_folder())

        # Sync builtin role permissions — all permission rows exist at this point
        for name, perm_list in (
            ("BI-RL-AUD", READER_PERMISSIONS_LIST),
            ("BI-RL-BSL", BASELINE_READER_PERMISSIONS_LIST),
            ("BI-RL-APP", APPROVER_PERMISSIONS_LIST),
            ("BI-RL-ANA", ANALYST_PERMISSIONS_LIST),
            ("BI-RL-DMA", DOMAIN_MANAGER_PERMISSIONS_LIST),
            ("BI-RL-ADM", ADMINISTRATOR_PERMISSIONS_LIST),
            (
                RoleCodename.THIRD_PARTY_RESPONDENT.value,
                THIRD_PARTY_RESPONDENT_PERMISSIONS_LIST,
            ),
            (RoleCodename.AUDITEE.value, AUDITEE_PERMISSIONS_LIST),
            (RoleCodename.TECHNICAL_TESTER.value, TECHNICAL_TESTER_PERMISSIONS_LIST),
        ):
            role, _ = Role.objects.get_or_create(name=name, builtin=True)
            role.permissions.set(Permission.objects.filter(codename__in=perm_list))

        ConnectionProfile.sync_builtin()

        # When nothing installed makes the default role configurable, it is
        # hard-coded: the root folder carries the baseline reader role and nothing
        # else is configurable (the folder serializer excludes the field).
        # Re-pinning it at every boot is what makes it hard-coded rather than
        # merely seeded. Folder trees are one level deep here, so root-only
        # ambience reproduces exactly what `is_published` used to expose.
        # A root created just now gets the same seed as iam 0029 gives migrated installs.
        if root_created or not getattr(settings, "CONFIGURABLE_DEFAULT_ROLE", False):
            root_folder = Folder.get_root_folder()
            baseline_reader_role = Role.objects.get(name="BI-RL-BSL")
            if root_folder.default_role_id != baseline_reader_role.id:
                root_folder.default_role = baseline_reader_role
                root_folder.save()

    # backfill builtin groups (e.g. technical tester) on pre-existing domains
    for folder in Folder.objects.filter(
        content_type=Folder.ContentType.DOMAIN, create_iam_groups=True
    ):
        Folder.create_default_ug_and_ra(folder)
    # global builtin groups, each granting its role on the whole tree
    for group_codename, role_codename in (
        (UserGroupCodename.ADMINISTRATOR, RoleCodename.ADMINISTRATOR),
        (UserGroupCodename.GLOBAL_READER, RoleCodename.READER),
        (UserGroupCodename.ANALYST, RoleCodename.ANALYST),
        (UserGroupCodename.GLOBAL_APPROVER, RoleCodename.APPROVER),
        (UserGroupCodename.GLOBAL_AUDITEE, RoleCodename.AUDITEE),
    ):
        ensure_global_group(group_codename, role_codename, is_recursive=True)

    if getattr(settings, "DELEGATED_USER_CREATION", False):
        ensure_user_creator_group()

    # Create default Qualifications
    try:
        Terminology.create_default_qualifications()
    except Exception as e:
        logger.error("Error creating default qualifications", exc_info=True)

    # Create default accreditation status
    try:
        Terminology.create_default_accreditations_status()
    except Exception as e:
        logger.error("Error creating default accreditation status", exc_info=True)

    # Create default accreditation category
    try:
        Terminology.create_default_accreditations_category()
    except Exception as e:
        logger.error("Error creating default accreditation category", exc_info=True)

    # Create default privacy terminologies (processing natures, personal data categories)
    try:
        create_default_privacy_terminologies()
    except Exception as e:
        logger.error("Error creating default privacy terminologies", exc_info=True)

    # Create default AssetClass
    try:
        AssetClass.create_default_values()
    except Exception as e:
        logger.error("Error creating default AssetClass", exc_info=True)

    # Create default AssetCapability
    try:
        AssetCapability.create_default_values()
    except Exception as e:
        logger.error("Error creating default AssetCapability", exc_info=True)

    # Create default Terminologies
    try:
        Terminology.create_default_roto_risk_origins()
    except Exception as e:
        logger.error("Error creating default ROTO Risk Origins", exc_info=True)

    try:
        Terminology.create_default_roto_target_objective_categories()
    except Exception as e:
        logger.error(
            "Error creating default ROTO Target Objective Categories", exc_info=True
        )

    # Create default Entity Relationships
    try:
        Terminology.create_default_entity_relationships()
    except Exception as e:
        logger.error("Error creating default Entity Relationships", exc_info=True)

    try:
        Terminology.create_default_entity_score_providers()
    except Exception as e:
        logger.error("Error creating default Entity Score Providers", exc_info=True)

    try:
        from tprm.models import Tier

        Tier.create_default_tiers()
    except Exception as e:
        logger.error("Error creating default Tiers", exc_info=True)

    try:
        Terminology.create_default_metric_units()
    except Exception as e:
        logger.error("Error creating default Metric Units", exc_info=True)

    try:
        Terminology.create_default_asset_lifecycle_stages()
    except Exception as e:
        logger.error("Error creating default Asset Lifecycle Stages", exc_info=True)

    try:
        Terminology.create_default_asset_security_tiers()
    except Exception as e:
        logger.error("Error creating default Asset Security Tiers", exc_info=True)

    try:
        Terminology.create_default_project_statuses()
    except Exception as e:
        logger.error("Error creating default Project Statuses", exc_info=True)

    try:
        Terminology.create_default_project_health()
    except Exception as e:
        logger.error("Error creating default Project Health", exc_info=True)

    try:
        ObjectClassification.create_default_classifications()
    except Exception as e:
        logger.error("Error creating default classifications", exc_info=True)

    try:
        from pmbok.models import ResponsibilityRole

        ResponsibilityRole.create_default_roles()
    except Exception as e:
        logger.error("Error creating default Responsibility Roles", exc_info=True)

    # Init integration providers

    try:
        IntegrationProvider.objects.get_or_create(
            name="jira",
            defaults={"provider_type": IntegrationProvider.ProviderType.ITSM},
        )
    except Exception as e:
        logger.error("Error creating Jira IntegrationProvider", exc_info=True)
    try:
        IntegrationProvider.objects.get_or_create(
            name="servicenow",
            defaults={"provider_type": IntegrationProvider.ProviderType.ITSM},
        )
    except Exception as e:
        logger.error("Error creating servicenow IntegrationProvider", exc_info=True)
    try:
        IntegrationProvider.objects.get_or_create(
            name="glpi",
            defaults={"provider_type": IntegrationProvider.ProviderType.ITSM},
        )
    except Exception as e:
        logger.error("Error creating GLPI IntegrationProvider", exc_info=True)

    call_command("storelibraries")
    call_command("autoloadlibraries")
    call_command("sync_event_types")

    # Runs here (not in doc_management post_migrate) so the root folder the
    # template folder FK needs already exists.
    try:
        call_command("sync_document_templates")
    except Exception as e:
        logger.error("Error syncing built-in document templates", exc_info=True)

    try:
        call_command("backfill_builtin_metrics")
    except Exception as e:
        logger.error("Error backfilling builtin metrics", exc_info=True)

    seed_feature_flag_defaults()

    normalize_third_party_workspaces()

    ensure_admin_user()

    # reset global setings in case of an issue
    default_settings = GlobalSettings.GENERAL_DEFAULT_VALUE

    try:
        global_settings, _ = GlobalSettings.objects.get_or_create(
            name="general", defaults={"value": default_settings}
        )
        current_value = global_settings.value or {}

        ebios_radar_max = current_value.get("ebios_radar_max")

        if ebios_radar_max is None or ebios_radar_max == 0:
            # This cannot be None or 0, revert to default values
            logger.warning(
                "ebios radar settings are invalid (None or 0). Reverting to default settings."
            )
            # Merge defaults first, then apply current values to preserve user settings
            # Finally force-reset the invalid ebios_radar_max to default
            updated_value = {**default_settings, **current_value}
            updated_value["ebios_radar_max"] = default_settings["ebios_radar_max"]
            global_settings.value = updated_value
            global_settings.save()
            logger.info(
                "Global settings have been reset to defaults due to invalid ebios_radar_max."
            )
    except Exception as e:
        logger.error(f"Failed to reset global settings: {e}")

    vulnerability_sla_defaults = {
        "critical": 15,
        "high": 30,
        "medium": 90,
        "low": 180,
        "info": 365,
    }
    try:
        sla_settings, sla_created = GlobalSettings.objects.get_or_create(
            name="vulnerability-sla",
            defaults={
                "value": vulnerability_sla_defaults,
                "folder": Folder.get_root_folder(),
            },
        )
        if not sla_created and not sla_settings.value:
            sla_settings.value = vulnerability_sla_defaults
            sla_settings.save(update_fields=["value"])
    except Exception as e:
        logger.error(f"Failed to create vulnerability SLA settings: {e}")

    sec_intel_defaults = {
        "kev_feed_enabled": False,
        "epss_feed_enabled": False,
        "nvd_enrich_enabled": False,
        "network_timeout": 30,
    }
    try:
        sec_intel_settings, created = GlobalSettings.objects.get_or_create(
            name="sec-intel-feeds",
            defaults={
                "value": sec_intel_defaults,
                "folder": Folder.get_root_folder(),
            },
        )
        if not created and not sec_intel_settings.value:
            sec_intel_settings.value = sec_intel_defaults
            sec_intel_settings.save(update_fields=["value"])
    except Exception as e:
        logger.error(f"Failed to create sec-intel-feeds settings: {e}")

    # Pre-warm the chat knowledge graph (reads YAML files, no DB needed)
    if getattr(settings, "ENABLE_CHAT", False):
        try:
            from chat.knowledge_graph import get_graph

            get_graph()
        except Exception as e:
            logger.debug("knowledge_graph_prewarm_skipped", error=e)
