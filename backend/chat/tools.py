"""
Tool definitions for LLM function calling.
The LLM picks which tool to call and with what parameters.
Our code executes the safe, pre-built ORM queries.

Enum values for filters are derived from the Django models at import time,
so they stay in sync with model field choices without duplication.

Architecture:
    - Generic tools (query_objects, propose_create) are always available.
    - Contextual tools (attach_existing) use page context to scope operations.
    - PARENT_CHILD_MAP and ATTACHABLE_RELATIONS are declarative registries —
      adding a new relationship is a one-line addition.
"""

import re

import structlog

from django.apps import apps

logger = structlog.get_logger(__name__)


# Maps tool model param values to (app_label, model_name, display_name, url_slug)
MODEL_MAP = {
    "applied_control": (
        "core",
        "AppliedControl",
        "Applied Controls",
        "applied-controls",
    ),
    "asset": ("core", "Asset", "Assets", "assets"),
    "risk_scenario": ("core", "RiskScenario", "Risk Scenarios", "risk-scenarios"),
    "risk_assessment": (
        "core",
        "RiskAssessment",
        "Risk Assessments",
        "risk-assessments",
    ),
    "compliance_assessment": (
        "core",
        "ComplianceAssessment",
        "Compliance Assessments",
        "compliance-assessments",
    ),
    "finding": ("core", "Finding", "Findings", "findings"),
    "findings_assessment": (
        "core",
        "FindingsAssessment",
        "Findings Assessments",
        "findings-assessments",
    ),
    "threat": ("core", "Threat", "Threats", "threats"),
    "evidence": ("core", "Evidence", "Evidences", "evidences"),
    "vulnerability": ("core", "Vulnerability", "Vulnerabilities", "vulnerabilities"),
    "security_exception": (
        "core",
        "SecurityException",
        "Security Exceptions",
        "security-exceptions",
    ),
    "incident": ("core", "Incident", "Incidents", "incidents"),
    "risk_acceptance": (
        "core",
        "RiskAcceptance",
        "Risk Acceptances",
        "risk-acceptances",
    ),
    "requirement_assessment": (
        "core",
        "RequirementAssessment",
        "Requirement Assessments",
        "requirement-assessments",
    ),
    "framework": ("core", "Framework", "Frameworks", "frameworks"),
    "entity": ("tprm", "Entity", "Entities", "entities"),
    "solution": ("tprm", "Solution", "Solutions", "solutions"),
    "contract": ("tprm", "Contract", "Contracts", "contracts"),
    "entity_assessment": (
        "tprm",
        "EntityAssessment",
        "Entity Assessments",
        "entity-assessments",
    ),
    "ebios_rm_study": (
        "ebios_rm",
        "EbiosRMStudy",
        "EBIOS RM Studies",
        "ebios-rm/studies",
    ),
    "feared_event": (
        "ebios_rm",
        "FearedEvent",
        "Feared Events",
        "ebios-rm/feared-events",
    ),
    "ro_to": ("ebios_rm", "RoTo", "RoTo Couples", "ebios-rm/ro-to"),
    "stakeholder": ("ebios_rm", "Stakeholder", "Stakeholders", "ebios-rm/stakeholders"),
    "strategic_scenario": (
        "ebios_rm",
        "StrategicScenario",
        "Strategic Scenarios",
        "ebios-rm/strategic-scenarios",
    ),
    "attack_path": ("ebios_rm", "AttackPath", "Attack Paths", "ebios-rm/attack-paths"),
    "operational_scenario": (
        "ebios_rm",
        "OperationalScenario",
        "Operational Scenarios",
        "ebios-rm/operational-scenarios",
    ),
    "folder": ("iam", "Folder", "Domains", "folders"),
}

# Models the LLM is allowed to propose creating.
# Excludes complex models (framework, compliance_assessment, requirement_assessment, folder)
# and models that require special setup flows.
CREATABLE_MODELS = {
    "applied_control",
    "asset",
    "risk_scenario",
    "finding",
    "threat",
    "evidence",
    "vulnerability",
    "security_exception",
    "incident",
    "entity",
    "solution",
    "ebios_rm_study",
    "feared_event",
    "ro_to",
    "stakeholder",
    "strategic_scenario",
    "attack_path",
    "operational_scenario",
}

# --- Declarative relationship registries ---
# Adding a new contextual relationship = one line here. No logic changes needed.

# Filters that accept several values — one query answers "A or B" so the model
# never has to add counts up itself.
MULTI_VALUE_FILTERS = frozenset(
    {
        "status",
        "exclude_status",
        "treatment",
        "result",
        "priority",
        "category",
        "effort",
        "severity",
        "risk_level",
    }
)

# Parent → children via FK.  parent_model_key → [(child_model_key, fk_field_on_child)]
# Drives query scoping to the object on the current page. Creation is gated
# separately by CREATABLE_MODELS — requirement_assessments are auto-created by
# the framework, so they are queryable here but never proposed for creation.
PARENT_CHILD_MAP: dict[str, list[tuple[str, str]]] = {
    "risk_assessment": [
        ("risk_scenario", "risk_assessment"),
    ],
    "findings_assessment": [
        ("finding", "findings_assessment"),
    ],
    "compliance_assessment": [
        ("requirement_assessment", "compliance_assessment"),
    ],
    "ebios_rm_study": [
        ("feared_event", "ebios_rm_study"),
        ("ro_to", "ebios_rm_study"),
        ("stakeholder", "ebios_rm_study"),
        ("strategic_scenario", "ebios_rm_study"),
        ("attack_path", "ebios_rm_study"),
        ("operational_scenario", "ebios_rm_study"),
    ],
}

# Parent → attachable objects via M2M.  parent_model_key → [(related_model_key, m2m_field_on_parent)]
ATTACHABLE_RELATIONS: dict[str, list[tuple[str, str]]] = {
    "requirement_assessment": [
        ("applied_control", "applied_controls"),
        ("evidence", "evidences"),
    ],
    "risk_scenario": [
        ("applied_control", "applied_controls"),
        ("threat", "threats"),
        ("asset", "assets"),
        ("vulnerability", "vulnerabilities"),
    ],
    "finding": [
        ("applied_control", "applied_controls"),
        ("threat", "threats"),
        ("vulnerability", "vulnerabilities"),
        ("evidence", "evidences"),
    ],
    "findings_assessment": [
        ("evidence", "evidences"),
    ],
    "compliance_assessment": [
        ("asset", "assets"),
        ("evidence", "evidences"),
    ],
    "applied_control": [
        ("evidence", "evidences"),
    ],
}


def resolve_context_object(parsed_context, scope):
    """
    Load the object the user's page points at. page_context comes from the
    client, so its UUID is untrusted and resolves through the read scope.
    """
    if not parsed_context or not parsed_context.object_id:
        return None

    info = MODEL_MAP.get(parsed_context.model_key)
    if not info:
        return None

    try:
        model_class = apps.get_model(info[0], info[1])
    except LookupError:
        return None

    return scope.queryset(model_class).filter(id=parsed_context.object_id).first()


def _get_field_choices(
    app_label: str, model_name: str, field_name: str
) -> list[str] | None:
    """Extract choice values from a Django model field, returns None if field has no choices."""
    try:
        model = apps.get_model(app_label, model_name)
        field = model._meta.get_field(field_name)
        if field.choices:
            return [choice[0] for choice in field.choices if choice[0]]
    except LookupError, Exception:
        pass
    return None


def _build_filter_properties() -> tuple[dict, dict]:
    """
    Build filter properties for the tool schema and a valid-values lookup,
    both derived from actual Django model field choices.
    Returns (properties_dict, valid_values_dict).
    """
    valid_values = {
        "model": set(MODEL_MAP.keys()),
        "action": {"list", "count", "summary"},
        "risk_level_scope": {"current", "residual", "inherent"},
        "date_filter": {
            "overdue",
            "due_this_month",
            "expiring_this_month",
            "created_recently",
        },
    }

    # Derive enum values from model fields
    # Use AppliedControl as the reference for category/effort/status/priority
    category_choices = _get_field_choices("core", "AppliedControl", "category")
    effort_choices = _get_field_choices("core", "AppliedControl", "effort")
    treatment_choices = _get_field_choices("core", "RiskScenario", "treatment")
    result_choices = _get_field_choices("core", "RequirementAssessment", "result")

    properties = {}

    if treatment_choices:
        properties["treatment"] = {
            "type": "array",
            "items": {"type": "string", "enum": treatment_choices},
            "description": "Filter risk scenarios by treatment. Pass several to match any of them.",
        }

    if result_choices:
        properties["result"] = {
            "type": "array",
            "items": {"type": "string", "enum": result_choices},
            "description": (
                "Filter requirement assessments by compliance result. Pass SEVERAL "
                "values to match any of them — 'non-compliant or partially compliant' "
                "is result=['non_compliant','partially_compliant'] in ONE call, never "
                "two calls you add up."
            ),
        }

    if category_choices:
        properties["category"] = {
            "type": "array",
            "items": {"type": "string", "enum": category_choices},
            "description": (
                "Filter applied controls by their category sub-type. "
                "Only use this when the user explicitly asks to filter by category "
                "(e.g. 'show me technical controls'). Do NOT set this just because "
                "the user says 'controls' — that refers to the model, not the category."
            ),
        }

    if effort_choices:
        properties["effort"] = {
            "type": "array",
            "items": {"type": "string", "enum": effort_choices},
            "description": "Filter applied controls by effort level. Pass several to match any.",
        }

    return properties, valid_values


def _build_tools() -> tuple[list[dict], dict]:
    """Build the TOOLS list and VALID_VALUES dict. Called once at first use."""
    filter_properties, valid_values = _build_filter_properties()

    properties = {
        "model": {
            "type": "string",
            "enum": sorted(MODEL_MAP.keys()),
            "description": (
                "The type of object to query. Mapping: "
                "'controls'/'measures'/'mesures'/'contrôles' → applied_control, "
                "'assets'/'actifs' → asset, "
                "'risk scenarios'/'scénarios de risque' → risk_scenario, "
                "'risk assessments'/'analyses de risque' → risk_assessment, "
                "'audits'/'compliance assessments' → compliance_assessment, "
                "'findings'/'constats'/'observations'/'pentest findings' → finding, "
                "'findings assessments'/'follow-ups'/'suivis de constats'/'pentests' → findings_assessment, "
                "'threats'/'menaces' → threat, "
                "'evidences'/'preuves' → evidence, "
                "'vulnerabilities'/'vulnérabilités' → vulnerability, "
                "'exceptions' → security_exception, "
                "'incidents' → incident, "
                "'risk acceptances'/'acceptations de risque' → risk_acceptance, "
                "'requirement assessments'/'exigences' → requirement_assessment, "
                "'frameworks'/'référentiels' → framework, "
                "'entities'/'entités'/'third parties'/'tiers' → entity, "
                "'solutions' → solution, "
                "'contracts'/'contrats' → contract, "
                "'entity assessments'/'vendor, supplier or third-party assessments' → entity_assessment, "
                "'EBIOS RM studies'/'études EBIOS' → ebios_rm_study, "
                "'feared events'/'événements redoutés' → feared_event, "
                "'RoTo couples'/'couples SO/OV' → ro_to, "
                "'stakeholders'/'parties prenantes' → stakeholder, "
                "'strategic scenarios'/'scénarios stratégiques' → strategic_scenario, "
                "'attack paths'/'chemins d\\'attaque' → attack_path, "
                "'operational scenarios'/'scénarios opérationnels' → operational_scenario, "
                "'domains'/'domaines'/'folders'/'dossiers'/'projects'/'projets' → folder. "
                "IMPORTANT: when the user says 'controls' without further qualification, "
                "use applied_control as the model with NO category filter."
            ),
        },
        "action": {
            "type": "string",
            "enum": ["list", "count", "summary"],
            "description": "list: return objects, count: return count, summary: return breakdown by status/category/etc",
        },
        "domain": {
            "type": "string",
            "description": "Filter by domain/folder name (e.g. 'DEMO', 'Production')",
        },
        "status": {
            "type": "array",
            "items": {"type": "string"},
            "description": (
                "Filter by status (e.g. 'active', 'in_progress', 'to_do', 'done', "
                "'draft'). Pass several to match any of them."
            ),
        },
        "exclude_status": {
            "type": "array",
            "items": {"type": "string"},
            "description": (
                "Leave out objects with these statuses. Use it for negations: "
                "'not active' → ['active']; 'not done', 'still open' → the finished "
                "statuses (e.g. ['done', 'closed', 'resolved'])."
            ),
        },
        "linked_to": {
            "type": "string",
            "description": (
                "Name or ref_id of another object: keeps only objects related to it. "
                "E.g. assets supporting 'Production line control', controls of risk "
                "'RS.01', audits of entity 'Kestrava Cloud B.V.'."
            ),
        },
        "priority": {
            "type": "array",
            "items": {"type": "integer", "minimum": 1, "maximum": 4},
            "description": (
                "Filter by priority (1=critical/P1, 2=high/P2, 3=medium/P3, 4=low/P4). "
                "Pass several to match any of them."
            ),
        },
        "severity": {
            "type": "array",
            "items": {"type": "string"},
            "description": (
                "Filter by severity, several values to match any of them. "
                "Pass the label as the user says it — "
                "'critical', 'high', 'medium', 'low', 'info' for findings, "
                "vulnerabilities and security exceptions; "
                "'Critical', 'Major', 'Moderate', 'Minor', 'Low' for incidents. "
                "The label is resolved against the model's own severity scale, "
                "which is why a label is safer here than a number."
            ),
        },
        "risk_level": {
            "type": "array",
            "items": {"type": "string"},
            "description": (
                "Filter risk scenarios by risk level, several values to match any of "
                "them ('high or very high' is one call). Use the wording of the risk "
                "matrix in use (e.g. 'High', 'Élevé', 'Very High', 'VH'). Use this "
                "whenever the user asks how many risks are at a given level. "
                "Pair with risk_level_scope to pick which level is meant."
            ),
        },
        "risk_level_scope": {
            "type": "string",
            "enum": ["current", "residual", "inherent"],
            "description": (
                "Which risk level risk_level applies to. Default 'current' — use "
                "'residual' when the user says residual/après traitement, "
                "'inherent' when they say inherent/brut."
            ),
        },
        "date_filter": {
            "type": "string",
            "enum": [
                "overdue",
                "due_this_month",
                "expiring_this_month",
                "created_recently",
            ],
            "description": "Filter by date condition",
        },
        "has_related": {
            "type": "array",
            "items": {"type": "string"},
            "description": (
                "Only return objects that HAVE at least one related object for each listed relationship. "
                "Use the relationship field name as it exists on the model. Examples: "
                "'evidences' (controls with evidence), 'applied_controls' (risk scenarios with controls), "
                "'assets' (controls linked to assets), 'owner' (objects with an owner), "
                "'threats' (risk scenarios with threats), 'vulnerabilities' (risk scenarios with vulnerabilities). "
                "The field names are validated against the actual model — invalid names are ignored."
            ),
        },
        "has_no_related": {
            "type": "array",
            "items": {"type": "string"},
            "description": (
                "Only return objects that have NO related object for each listed relationship. "
                "Same field names as has_related. Examples: "
                "'evidences' (controls WITHOUT evidence), 'owner' (objects with no owner), "
                "'applied_controls' (risk scenarios with no controls)."
            ),
        },
        "related_filter": {
            "type": "object",
            "description": (
                "Filter objects based on properties of their related objects. "
                "Use this for compound queries like 'controls with expired evidences', "
                "'controls with evidences lacking files', 'requirements with overdue controls', "
                "'risk scenarios with deprecated controls'. "
                "Combine with has_related/has_no_related for multi-relation queries."
            ),
            "properties": {
                "relation": {
                    "type": "string",
                    "description": (
                        "The relation field name to filter on (e.g., 'evidences', "
                        "'applied_controls', 'threats', 'assets')"
                    ),
                },
                "condition": {
                    "type": "string",
                    "enum": [
                        "status_is",
                        "status_not",
                        "overdue",
                        "no_attachment",
                        "result_is",
                        "treatment_is",
                    ],
                    "description": (
                        "The condition to check on related objects: "
                        "status_is/status_not (filter by related status), "
                        "overdue (related objects past their ETA/expiry), "
                        "no_attachment (evidences without uploaded files), "
                        "result_is (requirement assessment result), "
                        "treatment_is (risk scenario treatment)"
                    ),
                },
                "value": {
                    "type": "string",
                    "description": "Value for status_is/status_not/result_is/treatment_is conditions",
                },
            },
            "required": ["relation", "condition"],
        },
        "search": {
            "type": "string",
            "description": "Search in name, description, or ref_id",
        },
        "page": {
            "type": "integer",
            "minimum": 1,
            "description": "Page number for paginated results (default: 1)",
        },
    }

    # Merge in model-derived filter properties
    properties.update(filter_properties)

    # --- propose_create tool ---
    propose_create_tool = {
        "type": "function",
        "function": {
            "name": "propose_create",
            "description": (
                "Propose creating one or more GRC objects. Use this when the user asks to "
                "create, add, or import objects like controls, assets, threats, risk scenarios, "
                "EBIOS RM studies, etc. "
                "The objects will NOT be created immediately — the user will review and confirm. "
                "You can propose multiple objects at once by providing an array of items. "
                "For EBIOS RM studies, a risk matrix from loaded libraries will be automatically assigned."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "model": {
                        "type": "string",
                        "enum": sorted(CREATABLE_MODELS),
                        "description": (
                            "The type of object to create. Same mapping as query_objects: "
                            "'controls' → applied_control, 'assets' → asset, "
                            "'risk scenarios' → risk_scenario, 'threats' → threat, "
                            "'findings'/'constats' → finding, "
                            "'evidences' → evidence, 'vulnerabilities' → vulnerability, "
                            "'exceptions' → security_exception, 'incidents' → incident, "
                            "'entities'/'third parties' → entity, 'solutions' → solution, "
                            "'EBIOS RM study'/'étude EBIOS' → ebios_rm_study, "
                            "'feared events' → feared_event, 'RoTo couples' → ro_to, "
                            "'stakeholders' → stakeholder, "
                            "'strategic scenarios' → strategic_scenario, "
                            "'attack paths' → attack_path, "
                            "'operational scenarios' → operational_scenario."
                        ),
                    },
                    "items": {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "properties": {
                                "name": {
                                    "type": "string",
                                    "description": "Name of the object to create (required)",
                                },
                                "description": {
                                    "type": "string",
                                    "description": "Optional description",
                                },
                                "type": {
                                    "type": "string",
                                    "description": (
                                        "Object type when applicable. "
                                        "For assets: 'PR' (primary/business) or 'SP' (supporting/technical). "
                                        "Always classify assets correctly."
                                    ),
                                },
                            },
                            "required": ["name"],
                        },
                        "description": (
                            "List of objects to create. Each must have at least a 'name'. "
                            "Parse user input intelligently: comma-separated lists, "
                            "line-by-line lists, or natural language descriptions."
                        ),
                    },
                    "domain": {
                        "type": "string",
                        "description": "Target domain/folder name for the new objects (e.g. 'DEMO', 'Production')",
                    },
                },
                "required": ["model", "items"],
            },
        },
    }

    # --- attach_existing tool ---
    attachable_model_keys = set()
    for relations in ATTACHABLE_RELATIONS.values():
        for related_key, _ in relations:
            attachable_model_keys.add(related_key)

    attach_existing_tool = {
        "type": "function",
        "function": {
            "name": "attach_existing",
            "description": (
                "Search for existing objects and propose attaching/linking them to the "
                "object on the user's current page. Use this tool when:\n"
                "- The user says 'attach', 'link', 'add existing', 'associate' controls, evidences, etc.\n"
                "- The user asks what controls to implement, what to add, or how to comply with a requirement.\n"
                "- The user asks for suggestions or recommendations for the current item.\n"
                "This only works when the user is on a detail/edit page. "
                "If no search term is provided, the system will automatically suggest relevant objects "
                "based on the current item's context. The user will confirm before anything is linked."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "related_model": {
                        "type": "string",
                        "enum": sorted(attachable_model_keys),
                        "description": (
                            "Type of object to search for and attach. "
                            "Same mapping as query_objects model names. "
                            "When the user asks about 'controls to implement' or 'measures', "
                            "use 'applied_control'."
                        ),
                    },
                    "search": {
                        "type": "string",
                        "description": (
                            "Optional search term to find objects to attach. "
                            "Searches in name, description, and ref_id. "
                            "If omitted, the system suggests objects based on the current item's context."
                        ),
                    },
                },
                "required": ["related_model"],
            },
        },
    }

    # --- search_library tool ---
    search_library_tool = {
        "type": "function",
        "function": {
            "name": "search_library",
            "description": (
                "Search the security frameworks knowledge base (150+ frameworks). "
                "Use this for questions ABOUT frameworks, standards, regulations, or their content. "
                "This tool knows the structure of each framework (sections, requirements, controls, threats) "
                "and can compare frameworks, find cross-framework mappings, and trace threat-control relationships.\n"
                "Use 'find_frameworks' to search/list frameworks by name or keyword.\n"
                "Use 'get_framework_detail' to get the structure and metadata of a specific framework.\n"
                "Use 'compare_frameworks' to compare two frameworks side by side.\n"
                "Use 'search_requirements' to find requirements by reference (ref_id, e.g. 'A.5.1') "
                "or by words, optionally within one framework.\n"
                "Use 'requirement_mappings' for what ONE requirement maps to: pass its framework as "
                "framework and its ref_id (or its urn as requirement), and the target framework as framework_b.\n"
                "Use 'find_mappings' to find how requirements map between two whole frameworks.\n"
                "Use 'find_controls_for_threat' to find what requirements/controls address a given threat.\n\n"
                "DO NOT use this tool for questions about the user's own data (their controls, risk scenarios, "
                "compliance assessments, etc.) — use query_objects for that."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "action": {
                        "type": "string",
                        "enum": [
                            "find_frameworks",
                            "get_framework_detail",
                            "compare_frameworks",
                            "search_requirements",
                            "requirement_mappings",
                            "find_mappings",
                            "find_controls_for_threat",
                        ],
                        "description": "The type of knowledge base query to perform.",
                    },
                    "query": {
                        "type": "string",
                        "description": (
                            "Search text (for find_frameworks, search_requirements, "
                            "find_controls_for_threat)."
                        ),
                    },
                    "framework": {
                        "type": "string",
                        "description": (
                            "Framework name, ref_id, or URN "
                            "(for get_framework_detail, search_requirements, find_mappings source)."
                        ),
                    },
                    "ref_id": {
                        "type": "string",
                        "description": "Exact requirement reference, e.g. 'A.5.1', 'GV.OC-01' (for search_requirements, requirement_mappings).",
                    },
                    "requirement": {
                        "type": "string",
                        "description": "Requirement urn (for requirement_mappings).",
                    },
                    "framework_b": {
                        "type": "string",
                        "description": "Second framework for compare_frameworks, or target framework for find_mappings and requirement_mappings.",
                    },
                    "provider": {
                        "type": "string",
                        "description": "Filter frameworks by provider/publisher (for find_frameworks).",
                    },
                    "locale": {
                        "type": "string",
                        "description": "Filter frameworks by locale, e.g. 'en', 'fr' (for find_frameworks).",
                    },
                },
                "required": ["action"],
            },
        },
    }

    tools = [
        {
            "type": "function",
            "function": {
                "name": "query_objects",
                "description": (
                    "Query, list, count, or get a summary of objects in the GRC system. "
                    "Use this for any question about the user's own assets, controls, risk scenarios, "
                    "compliance assessments, threats, incidents, evidences, vulnerabilities, "
                    "security exceptions, risk acceptances, frameworks, entities, solutions, "
                    "contracts, or any other GRC object."
                ),
                "parameters": {
                    "type": "object",
                    "properties": properties,
                    "required": ["model", "action"],
                },
            },
        },
        propose_create_tool,
        attach_existing_tool,
        search_library_tool,
        # Multi-query: combine multiple ORM queries in one call
        {
            "type": "function",
            "function": {
                "name": "multi_query",
                "description": (
                    "Run 2-3 queries at once for complex questions that need data from "
                    "different models. Use when a single query_objects call isn't enough. "
                    "Examples: 'What's our weakest compliance area?' needs compliance_assessment "
                    "summary + requirement_assessment gaps. 'Compare risk across domains' needs "
                    "risk_scenario summary per domain."
                ),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "queries": {
                            "type": "array",
                            "items": {
                                "type": "object",
                                "properties": {
                                    "model": {
                                        "type": "string",
                                        "enum": sorted(MODEL_MAP.keys()),
                                    },
                                    "action": {
                                        "type": "string",
                                        "enum": ["list", "count", "summary"],
                                    },
                                    "search": {"type": "string"},
                                    "status": {
                                        "type": "array",
                                        "items": {"type": "string"},
                                    },
                                    "domain": {"type": "string"},
                                    "severity": {
                                        "type": "array",
                                        "items": {"type": "string"},
                                    },
                                    "risk_level": {
                                        "type": "array",
                                        "items": {"type": "string"},
                                    },
                                    "result": {
                                        "type": "array",
                                        "items": {"type": "string"},
                                    },
                                    "risk_level_scope": {
                                        "type": "string",
                                        "enum": ["current", "residual", "inherent"],
                                    },
                                    "has_no_related": {
                                        "type": "array",
                                        "items": {"type": "string"},
                                    },
                                },
                                "required": ["model"],
                            },
                            "maxItems": 3,
                        },
                    },
                    "required": ["queries"],
                },
            },
        },
    ]

    return tools, valid_values


# Lazy-initialized at first use (needs Django apps to be ready)
_tools_cache: list[dict] | None = None
_valid_values_cache: dict | None = None


def get_tools() -> list[dict]:
    """Get tool definitions, building them on first call."""
    global _tools_cache, _valid_values_cache
    if _tools_cache is None:
        _tools_cache, _valid_values_cache = _build_tools()
    return _tools_cache


def _get_valid_values() -> dict:
    """Get valid values for sanitization, building them on first call."""
    global _tools_cache, _valid_values_cache
    if _valid_values_cache is None:
        _tools_cache, _valid_values_cache = _build_tools()
    return _valid_values_cache


def _sanitize_arguments(arguments: dict) -> dict:
    """
    Clean up LLM tool call arguments:
    - Remove null/None/empty values
    - Validate enum fields against model-derived allowed values
    """
    valid_values = _get_valid_values()
    cleaned = {}
    for k, v in arguments.items():
        # Skip junk values LLMs love to send
        if v is None or v == "":
            continue
        if isinstance(v, str) and v.lower() in (
            "null",
            "none",
            "nil",
            "n/a",
            "undefined",
        ):
            continue

        # Coerce array fields (LLM may send a single string instead of an array)
        if k in ("has_related", "has_no_related", "items"):
            if isinstance(v, str):
                v = [v]
            if not isinstance(v, list) or not v:
                continue

        if k in MULTI_VALUE_FILTERS:
            if isinstance(v, str):
                v = [p.strip() for p in v.split(",") if p.strip()]
            elif not isinstance(v, (list, tuple)):
                v = [v]
            if not v:
                continue
            v = list(v)

        # Validate enum fields against model-derived allowed values.
        # Multi-value filters keep whatever members are valid.
        if k in valid_values:
            if isinstance(v, (list, tuple)):
                kept = [x for x in v if x in valid_values[k]]
                if len(kept) != len(v):
                    logger.info("Dropping invalid values for %s: %r", k, v)
                if not kept:
                    continue
                v = kept
            elif v not in valid_values[k]:
                logger.info("Dropping invalid value for %s: %r", k, v)
                continue

        cleaned[k] = v

    return cleaned


def _build_create_proposal(arguments: dict, scope, parsed_context=None) -> dict | None:
    """
    Build a structured creation proposal from LLM tool call arguments.
    Does NOT create anything — returns a proposal for the frontend to confirm.

    If parsed_context is provided and the target model is a child of the context
    parent (via PARENT_CHILD_MAP), auto-injects the parent FK into each item.
    """
    model_key = arguments.get("model")
    if model_key not in CREATABLE_MODELS or model_key not in MODEL_MAP:
        return None

    app_label, model_name, display_name, url_slug = MODEL_MAP[model_key]

    items = arguments.get("items", [])
    if not items:
        return None

    # Resolve folder: from parent context, domain argument, or first accessible
    folder_id = None
    parent_fk_field = None
    parent_id = None

    # If the user is on a folder/domain page, use that folder directly — but
    # page_context is client-supplied, so only if they can actually reach it.
    if (
        parsed_context
        and parsed_context.object_id
        and parsed_context.model_key == "folder"
        and str(parsed_context.object_id) in scope.folder_ids
    ):
        folder_id = parsed_context.object_id

    # Check if creating a child of the current page's object
    if parsed_context and parsed_context.object_id:
        for child_key, fk_field in PARENT_CHILD_MAP.get(parsed_context.model_key, []):
            if child_key == model_key:
                parent_fk_field = fk_field
                parent_id = parsed_context.object_id
                # Inherit folder from parent object
                if not folder_id:
                    parent_obj = resolve_context_object(parsed_context, scope)
                    if parent_obj and hasattr(parent_obj, "folder_id"):
                        folder_id = str(parent_obj.folder_id)
                break

    if not folder_id:
        domain = arguments.get("domain")
        if domain:
            from .orm_query import _resolve_domain

            folder_ids = _resolve_domain(domain, scope.folder_ids)
            if folder_ids:
                folder_id = folder_ids[0]

    if not folder_id and scope.folder_ids:
        folder_id = scope.folder_ids[0]

    # Build proposal items — each gets name, description, folder, parent FK,
    # and any extra fields the LLM provided that match the model's actual fields.
    model_class = apps.get_model(app_label, model_name)
    model_field_names = {f.name for f in model_class._meta.get_fields()}
    # Fields that are managed internally — never accept from LLM
    _INTERNAL_FIELDS = {
        "id",
        "created_at",
        "updated_at",
        "folder",
        "urn",
        "ref_id",
        "locale",
        "default_locale",
        "provider",
        "workflow_state",
        "owner",
        "meta",
    }

    proposal_items = []
    for item in items:
        if isinstance(item, str):
            item = {"name": item}
        if not isinstance(item, dict) or not item.get("name"):
            continue
        entry = {"name": item["name"].strip()}
        if item.get("description"):
            entry["description"] = item["description"].strip()
        # Pass through extra fields that exist on the model (e.g., type, category)
        for key, value in item.items():
            if key in ("name", "description"):
                continue
            if key in _INTERNAL_FIELDS:
                continue
            if key in model_field_names and value is not None:
                entry[key] = value
        if folder_id:
            entry["folder"] = folder_id
        if parent_fk_field and parent_id:
            entry[parent_fk_field] = parent_id

        # EBIOS RM studies require a risk matrix — auto-inject if available
        if model_key == "ebios_rm_study" and "risk_matrix" not in entry:
            try:
                RiskMatrix = apps.get_model("core", "RiskMatrix")
                matrix = scope.queryset(RiskMatrix).filter(is_enabled=True).first()
                if matrix:
                    entry["risk_matrix"] = str(matrix.id)
            except LookupError as e:
                logger.warning("risk_matrix_lookup_failed", error=e)

        proposal_items.append(entry)

    if not proposal_items:
        return None

    # Resolve folder name and available folders for the UI
    from iam.models import Folder

    folder_name = ""
    if folder_id:
        f = Folder.objects.filter(id=folder_id).values("name").first()
        if f:
            folder_name = f["name"]

    # Build list of available domain folders so the user can change the target
    available_folders = list(
        Folder.objects.filter(
            id__in=scope.folder_ids,
            content_type=Folder.ContentType.DOMAIN,
        )
        .order_by("name")
        .values("id", "name")[:20]
    )

    return {
        "type": "propose_create",
        "model_key": model_key,
        "model_name": model_name,
        "display_name": display_name,
        "url_slug": url_slug,
        "folder_id": folder_id,
        "folder_name": folder_name,
        "available_folders": [
            {"id": str(f["id"]), "name": f["name"]} for f in available_folders
        ],
        "items": proposal_items,
    }


def _build_attach_proposal(arguments: dict, scope, parsed_context=None) -> dict | None:
    """
    Search for existing objects and propose attaching them to the current page's object.
    Returns a proposal dict with type="propose_attach".
    """
    if not parsed_context or not parsed_context.object_id:
        return None

    related_model_key = arguments.get("related_model")
    if not related_model_key or related_model_key not in MODEL_MAP:
        return None

    # Validate this attachment is allowed
    relations = ATTACHABLE_RELATIONS.get(parsed_context.model_key, [])
    m2m_field = None
    for rel_key, rel_field in relations:
        if rel_key == related_model_key:
            m2m_field = rel_field
            break

    if not m2m_field:
        return None

    # Get parent info
    parent_info = MODEL_MAP.get(parsed_context.model_key)
    if not parent_info:
        return None

    parent_url_slug = parent_info[3]
    parent_display = parent_info[2]
    related_info = MODEL_MAP[related_model_key]
    related_display = related_info[2]

    # Search for matching objects
    search = arguments.get("search", "")
    from .orm_query import execute_tool_query

    # Smart suggest mode: when on a requirement assessment page looking for controls,
    # and no explicit search term, use the requirement's name/description to search
    if (
        not search
        and parsed_context.model_key == "requirement_assessment"
        and related_model_key == "applied_control"
    ):
        try:
            ra_obj = resolve_context_object(parsed_context, scope)
            req = getattr(ra_obj, "requirement", None)
            if req:
                # Use the requirement's description or name as search context
                search = req.description[:200] if req.description else (req.name or "")
        except AttributeError as e:
            logger.warning("requirement_context_lookup_failed", error=e)

    query_args = {
        "model": related_model_key,
        "action": "list",
    }
    if search:
        query_args["search"] = search

    query_result = execute_tool_query(query_args, scope)
    if not query_result or not query_result.get("objects"):
        return None

    # Never offer to attach to a parent the user cannot read — the payload
    # names it, and the follow-up PATCH would be rejected anyway.
    parent_obj = resolve_context_object(parsed_context, scope)
    if parent_obj is None:
        return None
    try:
        existing_ids = set(
            str(pk)
            for pk in getattr(parent_obj, m2m_field).values_list("id", flat=True)
        )
    except (AttributeError, TypeError) as e:
        logger.warning("existing_ids_lookup_failed", error=e)
        existing_ids = set()

    # Filter out already-attached objects
    available = [
        obj for obj in query_result["objects"] if obj["id"] not in existing_ids
    ]
    if not available:
        return None

    return {
        "type": "propose_attach",
        "parent_model_key": parsed_context.model_key,
        "parent_id": parsed_context.object_id,
        "parent_url_slug": parent_url_slug,
        "parent_display": parent_display,
        "m2m_field": m2m_field,
        "related_model_key": related_model_key,
        "related_display": related_display,
        "items": [
            {"id": obj["id"], "name": obj["name"]}
            for obj in available[:20]  # Cap at 20 suggestions
        ],
        "total_available": len(available),
    }


# Read-only tools whose raw output is replayed for ~2 turns. propose_* and
# extract_entities stay out — their outputs become AgentActions, not replays.
REPLAYABLE_TOOLS: frozenset[str] = frozenset({"query_objects", "search_library"})


def dispatch_tool_call(
    tool_name: str,
    arguments: dict,
    scope,
    parsed_context=None,
    user_message: str = "",
) -> dict | None:
    """
    Execute a tool call from the LLM.
    Returns a result dict compatible with format_query_result(),
    or a proposal dict for propose_create / propose_attach.
    """
    # search_library has its own parameter space — skip query_objects sanitization
    if tool_name == "search_library":
        return _dispatch_search_library(
            arguments, user_message=user_message, user=scope.user
        )

    cleaned = _sanitize_arguments(arguments)

    if tool_name == "query_objects":
        from .orm_query import execute_tool_query

        return execute_tool_query(cleaned, scope, parsed_context)

    if tool_name == "propose_create":
        return _build_create_proposal(cleaned, scope, parsed_context)

    if tool_name == "attach_existing":
        return _build_attach_proposal(cleaned, scope, parsed_context)

    if tool_name == "multi_query":
        return _execute_multi_query(arguments, scope, parsed_context)

    logger.warning("Unknown tool: %s", tool_name)
    return None


def _execute_multi_query(arguments: dict, scope, parsed_context=None) -> dict | None:
    """Execute multiple ORM queries and return combined results."""
    from .orm_query import execute_tool_query, format_query_result

    queries = arguments.get("queries", [])
    if not queries:
        return None

    results = []
    for q in queries[:3]:  # Max 3 sub-queries
        cleaned = _sanitize_arguments(q)
        result = execute_tool_query(cleaned, scope, parsed_context)
        if result:
            results.append(result)

    if not results:
        return None

    return {
        "type": "multi_query",
        "results": results,
    }


def _dispatch_search_library(
    arguments: dict, user_message: str = "", user=None
) -> dict | None:
    """Dispatch a search_library tool call to the knowledge graph."""
    from .knowledge_graph import (
        find_frameworks,
        get_framework_detail,
        compare_frameworks,
        find_mappings,
        find_controls_for_threat,
        format_graph_result,
        mapping_coverage,
    )

    action = arguments.get("action", "")
    query = arguments.get("query", "")
    framework = arguments.get("framework", "")
    framework_b = arguments.get("framework_b", "")
    provider = arguments.get("provider", "")
    locale = arguments.get("locale", "")

    # small models keep picking an overview action for a question about one
    # requirement, with its ref_id in the arguments or only in the question;
    # the chat routes once and cannot retry
    explicit = arguments.get("ref_id") or arguments.get("requirement")
    if explicit or (
        framework
        and action in ("get_framework_detail", "find_mappings")
        and _ref_like(user_message)
    ):
        knowledge_action = action
        if action != "requirement_mappings":
            knowledge_action = (
                "requirement_mappings" if framework_b else "search_requirements"
            )
        out, found = _dispatch_requirement_knowledge(
            knowledge_action, arguments, user, user_message
        )
        if found or explicit:
            return out

    # Auto-upgrade to compare_frameworks when 2+ frameworks are detected
    # in the user message, regardless of what action the LLM picked.
    # The LLM is unreliable at choosing compare_frameworks vs get_framework_detail
    # vs find_frameworks — the graph detection is deterministic.
    # only for overview actions: a mapping or requirement question names two frameworks too
    if action in ("find_frameworks", "get_framework_detail"):
        detected = _detect_framework_names(user_message or query)
        if len(detected) >= 2:
            logger.info(
                "auto_upgrade_to_compare",
                original_action=action,
                detected_frameworks=detected,
            )
            action = "compare_frameworks"
            framework = detected[0]
            framework_b = detected[1]

    # The share of requirements mapped between two frameworks, drawn by the UI
    # (widgets.py). A loose name ("ISO 27001") is settled by the mapping sets,
    # and the text is then about that same pair.
    coverage = None
    if action in ("compare_frameworks", "find_mappings") and framework_b:
        coverage = mapping_coverage(framework or query, framework_b)
        if coverage:
            framework, framework_b = (side["urn"] for side in coverage["frameworks"])

    if action == "find_frameworks":
        data = find_frameworks(query=query, provider=provider, locale=locale)
    elif action == "get_framework_detail":
        identifier = framework or query
        data = get_framework_detail(identifier)
    elif action == "compare_frameworks":
        fw_a = framework or query
        fw_b = framework_b
        if not fw_b:
            return {
                "type": "search_library",
                "text": "Please specify two frameworks to compare.",
            }
        data = compare_frameworks(fw_a, fw_b)
    elif action in ("search_requirements", "requirement_mappings"):
        return _dispatch_requirement_knowledge(action, arguments, user, user_message)[0]
    elif action == "find_mappings":
        if not framework:
            return {
                "type": "search_library",
                "text": "Please specify a source framework.",
            }
        data = find_mappings(source_framework=framework, target_framework=framework_b)
    elif action == "find_controls_for_threat":
        data = find_controls_for_threat(query)
    else:
        return {"type": "search_library", "text": f"Unknown action: {action}"}

    result = {"type": "search_library", "text": format_graph_result(data)}
    if coverage:
        # drawn by the UI, kept out of the text: a small model swaps the two
        # directions when it retypes them
        result["coverage"] = coverage
        # what was asked: a comparison is answered by the card, a mapping
        # lookup by its data with the card beside it
        result["action"] = action
    return result


def _ref_like(text: str) -> list[str]:
    """Words of a question that could be requirement references: they hold a digit."""
    words = (w.strip("?!.,;:()'\"*") for w in (text or "").split())
    return [w for w in words if re.search(r"\d", w)]


def _requirement_knowledge(action: str, arguments: dict, user):
    from library.knowledge import find_requirements, requirement_mappings

    if action == "search_requirements":
        return find_requirements(
            user,
            framework=arguments.get("framework", ""),
            ref_id=arguments.get("ref_id"),
            search=arguments.get("query"),
        )
    return requirement_mappings(
        user,
        arguments.get("requirement"),
        arguments.get("framework_b", ""),
        source_framework=arguments.get("framework", ""),
        ref_id=arguments.get("ref_id"),
    )


def _in_named_frameworks(data, arguments: dict) -> bool:
    """The answer is about a framework the question named, not a ref_id that also exists elsewhere."""
    from library.knowledge import framework_matches

    if not data:
        return False
    rows = data.get("requirements") or data.get("ambiguous") or [data.get("source")]
    named = [arguments.get("framework"), arguments.get("framework_b")]
    return any(
        r and framework_matches(n, r["framework"], r["framework_ref_id"])
        for r in rows
        for n in named
        if n
    )


def _requirement_line(
    r: dict, relationship: bool = False, limit: int | None = 200
) -> str:
    text = r.get("name") or (r.get("description") or "")[:limit]
    line = (
        f"- {r.get('framework_ref_id') or r.get('framework')} {r.get('ref_id')}: {text}"
    )
    return line + (f" ({r['relationship']})" if relationship else "")


def _compact_knowledge(data: dict | None, arguments: dict) -> str:
    """One line per requirement: small models report a short list in full but
    drop rows or answer "none" from the generic key/value dump."""
    if data is None:
        return "Requirement not found in the knowledge base."
    lines = [f"Note: {data['note']}"] if data.get("note") else []
    if data.get("unknown_framework"):
        lines.append(
            f"No framework matches '{data['unknown_framework']}'. Known frameworks: "
            + ", ".join(data["frameworks"])
        )
    elif "requirements" in data:
        rows = data["requirements"]
        lines.append(f"{data.get('total', len(rows))} requirement(s) found:")
        for r in rows:
            lines.append(_requirement_line(r, limit=None))
            if r.get("name") and r.get("description"):
                lines.append(f"  {r['description']}")
    elif data.get("ambiguous"):
        lines.append("This reference exists in several frameworks:")
        lines += [_requirement_line(r) for r in data["ambiguous"]]
    else:
        src = data["source"]
        lines.append("Requirement:" + _requirement_line(src)[1:])
        target = arguments.get("framework_b")
        if data["mappings"]:
            lines.append(
                f"It maps to these {len(data['mappings'])} requirement(s); "
                "list every one of them in the answer:"
            )
            lines += [_requirement_line(r, True) for r in data["mappings"]]
        elif data["elsewhere"]:
            lines.append(
                f"None of its mappings are in '{target}'. It maps to: "
                + ", ".join(f"{fw} ({n})" for fw, n in data["elsewhere"].items())
            )
        else:
            lines.append("It has no mappings in the knowledge base.")
    return "\n".join(lines)


def _dispatch_requirement_knowledge(
    action: str, arguments: dict, user, user_message: str = ""
) -> tuple[dict, bool]:
    """Requirement lookup and per-requirement mappings, shared with the REST API (MCP).

    Returns (tool result, whether a requirement was found). When the model's
    ref_id finds nothing, references written in the question are tried instead:
    small models drop or garble them, and the chat cannot retry.
    """
    from django.core.exceptions import PermissionDenied

    try:
        data = _requirement_knowledge(action, arguments, user)
        found = _in_named_frameworks(data, arguments)
        if not found:
            for ref in _ref_like(user_message):
                if ref == arguments.get("ref_id"):
                    continue
                retry = _requirement_knowledge(
                    action, {**arguments, "ref_id": ref, "requirement": None}, user
                )
                if _in_named_frameworks(retry, arguments):
                    data, found = retry, True
                    break
    except PermissionDenied:
        data, found = "You do not have access to framework content.", False
    text = data if isinstance(data, str) else _compact_knowledge(data, arguments)
    return {"type": "search_library", "text": text}, found


def _detect_framework_names(text: str) -> list[str]:
    """
    Detect framework names in text by resolving tokens against the knowledge
    graph's actual framework nodes. No hardcoded keywords — the graph is the
    source of truth.
    Returns up to 2 matched framework URNs.
    """
    from .knowledge_graph import get_graph, _resolve_framework

    if not text:
        return []

    G = get_graph()
    # Tokenize: split on whitespace and punctuation boundaries
    tokens = text.replace("?", " ").replace("!", " ").replace(",", " ").split()
    tokens = [t.strip("'\".:;()") for t in tokens if len(t.strip("'\".:;()")) >= 3]

    found = []
    skip_until = 0
    for i, token in enumerate(tokens):
        if i < skip_until:
            continue
        # Try progressively longer phrases (up to 4 tokens) for multi-word names
        # e.g. "NIST CSF 2.0", "ISO 27001"
        for length in range(min(4, len(tokens) - i), 0, -1):
            phrase = " ".join(tokens[i : i + length])
            urn = _resolve_framework(G, phrase)
            if urn and urn not in found:
                found.append(urn)
                skip_until = i + length
                break
        if len(found) >= 2:
            break

    return found
