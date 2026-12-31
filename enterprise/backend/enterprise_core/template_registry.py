"""
Registry of overridable templates with their metadata.
Used by the API to document available templates and validate overrides.
"""

# Payload of `core.generators.audit_context_for_typst`, read as `d` in the template.
TYPST_AUDIT_VARIABLES = [
    {
        "name": "audit",
        "type": "object",
        "description": "The compliance assessment (name, description, framework, version, status, ...)",
    },
    {
        "name": "date",
        "type": "string",
        "description": "Export date in the report time zone, formatted as DD/MM/YYYY",
    },
    {
        "name": "generated_at",
        "type": "string",
        "description": "Generation timestamp in the report time zone, with its UTC offset (2026-10-23 09:58:11 (UTC+02:00))",
    },
    {
        "name": "timezone",
        "type": "string",
        "description": "Report time zone, an IANA name such as Europe/Paris",
    },
    {
        "name": "contributors",
        "type": "string",
        "description": "Authors and reviewers",
    },
    {
        "name": "requirement_assessments",
        "type": "list",
        "description": "Requirement rows: {ref_id, name, description, result, result_key, status, score, max_score, observation, answers, evidences, task_templates, applied_controls}; fields hidden from the reader are absent",
    },
    {
        "name": "hidden_fields",
        "type": "list",
        "description": "Requirement fields withheld from this reader; test with `key not in d.hidden_fields`",
    },
    {
        "name": "sections",
        "type": "list",
        "description": "Sections this profile includes (summary, charts, scope, requirements, commitments, tasks, signatures, ...)",
    },
    {
        "name": "charts",
        "type": "list",
        "description": "Chart image filenames available to `image()` (compliance_donut.png, completion_bar.png, ...)",
    },
    {
        "name": "logo",
        "type": "string",
        "description": 'Filename of the organisation logo from Branding for `image(d.logo)`; empty string when none is set, so guard with `if d.logo != ""`',
    },
    {
        "name": "commitments",
        "type": "list",
        "description": "Commitments linked to the requirements, when the profile includes them",
    },
    {
        "name": "tasks",
        "type": "list",
        "description": "Tasks linked to the requirements, when the profile includes them",
    },
    {
        "name": "counterparty",
        "type": "object",
        "description": "Third-party entity and representatives, or none for an internal audit",
    },
    {
        "name": "req",
        "type": "object",
        "description": "Aggregated result counts (as in the Word report), when visibility allows them",
    },
    {
        "name": "category_scores",
        "type": "object",
        "description": "Per-category score details, when the profile includes categories",
    },
    {
        "name": "drifts_per_domain",
        "type": "list",
        "description": "List of {name, drift_count} per top-level domain",
    },
    {
        "name": "p1_controls",
        "type": "list",
        "description": "P1 priority controls: {name, description, status, category, coverage}",
    },
    {
        "name": "full_controls",
        "type": "list",
        "description": "All applied controls: {name, description, prio, status, eta, category, coverage}",
    },
]


WORD_TEMPLATE_REGISTRY = {
    "audit_report": {
        "description": "Compliance assessment Word report",
        "default_languages": ["en", "fr"],
        "variables": [
            {
                "name": "audit",
                "type": "object",
                "description": "The compliance assessment object (audit.name, audit.description, audit.framework, etc.)",
            },
            {
                "name": "date",
                "type": "string",
                "description": "Current date in the report time zone, formatted as DD/MM/YYYY",
            },
            {
                "name": "generated_at",
                "type": "string",
                "description": "Generation timestamp in the report time zone, with its UTC offset (2026-10-23 09:58:11 (UTC+02:00))",
            },
            {
                "name": "timezone",
                "type": "string",
                "description": "Report time zone, an IANA name such as Europe/Paris",
            },
            {
                "name": "contributors",
                "type": "string",
                "description": "Authors and reviewers email addresses",
            },
            {
                "name": "req",
                "type": "object",
                "description": "Aggregated result counts: req.compliant, req.non_compliant, req.partially_compliant, req.not_applicable, req.not_assessed, req.total",
            },
            {
                "name": "compliance_donut",
                "type": "image",
                "description": "Donut chart of compliance results distribution",
            },
            {
                "name": "completion_bar",
                "type": "image",
                "description": "Bar chart of completion percentage per category",
            },
            {
                "name": "compliance_radar",
                "type": "image",
                "description": "Spider/radar chart of compliance percentage per category",
            },
            {
                "name": "category_radar",
                "type": "image",
                "description": "Radar chart of average scores per category",
            },
            {
                "name": "chart_controls",
                "type": "image",
                "description": "Horizontal bar chart of applied control status distribution",
            },
            {
                "name": "drifts_per_domain",
                "type": "list",
                "description": "List of {name, drift_count} per top-level domain",
            },
            {
                "name": "p1_controls",
                "type": "list",
                "description": "P1 priority controls: {name, description, status, category, coverage}",
            },
            {
                "name": "full_controls",
                "type": "list",
                "description": "All applied controls: {name, description, prio, status, eta, category, coverage}",
            },
            {
                "name": "ac_count",
                "type": "number",
                "description": "Total number of applied controls",
            },
            {
                "name": "igs",
                "type": "string",
                "description": "Selected implementation groups (comma-separated)",
            },
            {
                "name": "category_scores",
                "type": "object",
                "description": "Per-category score details: {name, total_score, item_count, scored_count, average_score}",
            },
            {
                "name": "requirement_assessments",
                "type": "list",
                "description": "All assessable requirement assessments: {ref_id, name, description, status, result, extended_result, score, max_score, observation, applied_controls}",
            },
            {
                "name": "ra_count",
                "type": "number",
                "description": "Total number of assessable requirement assessments",
            },
        ],
    },
    "audit_posture": {
        "description": "Compliance assessment posture PDF",
        "format": "typst",
        "default_template": "audit_report",
        "default_languages": ["en", "fr"],
        "variables": TYPST_AUDIT_VARIABLES,
    },
    "audit_attestation": {
        "description": "Compliance assessment attestation PDF",
        "format": "typst",
        "default_template": "attestation",
        "default_languages": ["en", "fr"],
        "variables": TYPST_AUDIT_VARIABLES,
    },
    "risk_deck": {
        "description": "Risk assessment PowerPoint deck",
        "format": "pptx",
        "default_languages": ["en", "fr"],
        "variables": [
            {
                "name": "assessment",
                "type": "object",
                "description": "The risk assessment: name, version, perimeter, folder, matrix, status_key, description, authors, reviewers, eta, due_date",
            },
            {
                "name": "id",
                "type": "string",
                "description": "Identifier of the risk assessment",
            },
            {
                "name": "date",
                "type": "string",
                "description": "Export date in the report time zone, formatted as DD/MM/YYYY",
            },
            {
                "name": "generated_at",
                "type": "string",
                "description": "Generation timestamp in the report time zone, with its UTC offset",
            },
            {
                "name": "timezone",
                "type": "string",
                "description": "Report time zone, an IANA name such as Europe/Paris",
            },
            {
                "name": "selection",
                "type": "object",
                "description": "The active scenario filters {count, total, filters}, empty when the whole assessment is exported",
            },
            {
                "name": "figures",
                "type": "object",
                "description": "Counts: scenarios, untreated, controls, controls_left",
            },
            {
                "name": "scenarios",
                "type": "list",
                "description": "Every scenario: {ref_id, name, description, treatment, treatment_key, justification, strength_of_knowledge, assets, threats, owners, qualifications, controls, existing_controls, current, residual, inherent}; current, residual and inherent are levels {name, hexcolor, value}, for badge(); inherent is not rated (--) when inherent risk is off",
            },
            {
                "name": "top_scenarios",
                "type": "list",
                "description": "The 10 scenarios with the highest current risk, same fields",
            },
            {
                "name": "controls",
                "type": "list",
                "description": "Treatment controls, what is left to do first: {ref_id, name, owner, status, status_key, eta, category, category_key, priority, effort, risks}; risks are the ref_ids of the scenarios they treat",
            },
            {
                "name": "top_controls",
                "type": "list",
                "description": "The first 10 controls, same fields",
            },
            {
                "name": "matrices",
                "type": "list",
                "description": "One matrix per view (inherent when enabled, current, residual): {key, title, x_title, y_title, x_axis, y_axis, cells}; draw one with matrix(view)",
            },
            {
                "name": "charts",
                "type": "object",
                "description": "Data for chart(): charts.levels (scenarios by level), charts.treatments (scenarios by treatment)",
            },
            {
                "name": "risk_levels",
                "type": "list",
                "description": "Levels of the risk matrix: {name, hexcolor}",
            },
            {
                "name": "include_inherent",
                "type": "boolean",
                "description": "Whether inherent risk is enabled",
            },
            {
                "name": "label_standard",
                "type": "string",
                "description": "Axis wording of the matrix: ISO or EBIOS",
            },
            {
                "name": "use_risk_category_label",
                "type": "boolean",
                "description": "Whether qualifications are called risk categories",
            },
        ],
    },
    "audit_deck": {
        "description": "Audit PowerPoint deck",
        "format": "pptx",
        "default_languages": ["en", "fr"],
        "variables": [
            {
                "name": "audit",
                "type": "object",
                "description": "The audit: name, version, ref_id, description, observation, project (perimeter), framework {name, ref_id, description, min_score, max_score}, selected_implementation_groups",
            },
            {
                "name": "date",
                "type": "string",
                "description": "Export date in the report time zone, formatted as DD/MM/YYYY",
            },
            {
                "name": "generated_at",
                "type": "string",
                "description": "Generation timestamp in the report time zone, with its UTC offset",
            },
            {
                "name": "timezone",
                "type": "string",
                "description": "Report time zone, an IANA name such as Europe/Paris",
            },
            {
                "name": "logo",
                "type": "string",
                "description": "File name of the organisation logo from Branding, empty when none is set; slides cannot show it",
            },
            {
                "name": "contributors",
                "type": "string",
                "description": "Email addresses of authors and reviewers, one per line",
            },
            {
                "name": "igs",
                "type": "string",
                "description": "Selected implementation groups, comma-separated",
            },
            {
                "name": "figures",
                "type": "object",
                "description": "requirements, progress (%), compliance (% of the applicable requirements, or none), gaps, controls, controls_left",
            },
            {
                "name": "req",
                "type": "object",
                "description": "Requirements by result: compliant, partially_compliant, non_compliant, not_applicable, not_assessed, total; none when results are hidden",
            },
            {
                "name": "charts",
                "type": "object",
                "description": "Data for chart(): charts.results, charts.categories, charts.scores; each is none when there is nothing to show, test with {%slide if charts.scores %}",
            },
            {
                "name": "categories",
                "type": "list",
                "description": "Top-level categories: {name, counts}",
            },
            {
                "name": "shown_categories",
                "type": "list",
                "description": "The categories in charts.categories, at most 12",
            },
            {
                "name": "gaps",
                "type": "list",
                "description": "Non-compliant then partially compliant requirement rows, with level {name, hexcolor} for badge()",
            },
            {
                "name": "top_gaps",
                "type": "list",
                "description": "The first 10 gaps, same fields",
            },
            {
                "name": "requirement_assessments",
                "type": "list",
                "description": "Every requirement: {ref_id, name, description, status, result, result_key, extended_result, score, max_score, observation, answers, evidences, task_templates, applied_controls}; fields hidden from the reader are none",
            },
            {
                "name": "ra_count",
                "type": "number",
                "description": "Number of requirements",
            },
            {
                "name": "hidden_fields",
                "type": "list",
                "description": "Requirement fields hidden from the reader",
            },
            {
                "name": "category_scores",
                "type": "object",
                "description": "Scores by category URN; empty when scores are hidden",
            },
            {
                "name": "overall_scores",
                "type": "object",
                "description": "Scores of the whole audit; none when scores are hidden",
            },
            {
                "name": "score_layers",
                "type": "list",
                "description": "Scores shown: implementation_score, documentation_score, maturity_score",
            },
            {
                "name": "controls",
                "type": "list",
                "description": "Applied controls, what is left to do first: {ref_id, name, owner, status, status_key, eta, category, category_key, priority, effort}",
            },
            {
                "name": "controls_to_do",
                "type": "list",
                "description": "The controls left to implement, same fields",
            },
            {
                "name": "top_controls",
                "type": "list",
                "description": "The first 10 of controls_to_do",
            },
            {
                "name": "commitments",
                "type": "list",
                "description": "Commitments on controls: {kind, name, state, committed_eta, current_date, has_slipped, notes}",
            },
            {
                "name": "tasks",
                "type": "list",
                "description": "Commitments on tasks, same fields",
            },
        ],
    },
    "findings_deck": {
        "description": "Findings PowerPoint deck",
        "format": "pptx",
        "default_languages": ["en", "fr"],
        "variables": [
            {
                "name": "assessment",
                "type": "object",
                "description": "The findings assessment: name, ref_id, description, observation, category_key, status_key, folder, authors, reviewers",
            },
            {
                "name": "id",
                "type": "string",
                "description": "Identifier of the findings assessment",
            },
            {
                "name": "date",
                "type": "string",
                "description": "Export date in the report time zone, formatted as DD/MM/YYYY",
            },
            {
                "name": "generated_at",
                "type": "string",
                "description": "Generation timestamp in the report time zone, with its UTC offset",
            },
            {
                "name": "timezone",
                "type": "string",
                "description": "Report time zone, an IANA name such as Europe/Paris",
            },
            {
                "name": "figures",
                "type": "object",
                "description": "Counts: total, open, closed, open_important (open and critical or high), unresolved_important",
            },
            {
                "name": "charts",
                "type": "object",
                "description": "Data for chart(): charts.severities, charts.statuses",
            },
            {
                "name": "findings",
                "type": "list",
                "description": "Every finding, most severe first: {ref_id, name, severity, severity_key, status, status_key, description, observation, recommendation, priority, owners, eta, due_date, controls, evidences, labels}; severity is a level {name, hexcolor}, for badge()",
            },
            {
                "name": "open_findings",
                "type": "list",
                "description": "Open findings, most severe then soonest due first",
            },
            {
                "name": "top_findings",
                "type": "list",
                "description": "The first 10 open findings",
            },
            {
                "name": "critical_findings",
                "type": "list",
                "description": "Open critical findings",
            },
            {
                "name": "top_critical",
                "type": "list",
                "description": "The first 5 open critical findings",
            },
        ],
    },
    "ebios_deck": {
        "description": "EBIOS RM study PowerPoint deck",
        "format": "pptx",
        "default_languages": ["en", "fr"],
        "variables": [
            {
                "name": "id",
                "type": "string",
                "description": "Identifier of the study",
            },
            {
                "name": "date",
                "type": "string",
                "description": "Export date in the report time zone, formatted as DD/MM/YYYY",
            },
            {
                "name": "generated_at",
                "type": "string",
                "description": "Generation timestamp in the report time zone, with its UTC offset",
            },
            {
                "name": "timezone",
                "type": "string",
                "description": "Report time zone, an IANA name such as Europe/Paris",
            },
            {
                "name": "study",
                "type": "object",
                "description": "The study: name, ref_id, version, description, objectives, constraints_hypotheses, observation, folder, reference_entity, matrix, status_key, authors, reviewers",
            },
            {
                "name": "figures",
                "type": "object",
                "description": "Counts: feared_events, ro_to_couples, stakeholders, strategic_scenarios, operational_scenarios, risks, controls, controls_left",
            },
            {
                "name": "primary_assets",
                "type": "list",
                "description": "Names of the primary assets",
            },
            {
                "name": "supporting_assets",
                "type": "list",
                "description": "Names of the supporting assets",
            },
            {
                "name": "audits",
                "type": "list",
                "description": "Audits of the security baseline: {name, framework, progress (%)}",
            },
            {
                "name": "feared_events",
                "type": "list",
                "description": "Selected feared events, most severe first: {ref_id, name, description, gravity, assets, qualifications}; gravity is a level {name, hexcolor, value}, for badge()",
            },
            {
                "name": "top_feared_events",
                "type": "list",
                "description": "The first 10 feared events",
            },
            {
                "name": "ro_to_couples",
                "type": "list",
                "description": "Selected risk origin and target objective couples, most relevant first: {risk_origin, target_objective, motivation, resources, activity, pertinence, pertinence_level, feared_events, justification}",
            },
            {
                "name": "top_ro_to_couples",
                "type": "list",
                "description": "The first 10 couples",
            },
            {
                "name": "stakeholders",
                "type": "list",
                "description": "Selected stakeholders, most critical first: {number, name, category, controls, current_criticality, residual_criticality}, and dependency, penetration, maturity and trust, each as current_ and residual_",
            },
            {
                "name": "top_stakeholders",
                "type": "list",
                "description": "The first 12 stakeholders, those numbered on the radars",
            },
            {
                "name": "radars",
                "type": "list",
                "description": "The ecosystem, current then residual: {key, title}; draw one with radar(radars[0])",
            },
            {
                "name": "strategic_scenarios",
                "type": "list",
                "description": "Strategic scenarios of the selected couples, most severe first: {ref_id, name, description, risk_origin, target_objective, gravity, feared_events: [{ref_id, name}], attack_paths: [{ref_id, name, stakeholders, likelihood}]}; gravity and likelihood are levels, for badge()",
            },
            {
                "name": "top_strategic_scenarios",
                "type": "list",
                "description": "The first 10 strategic scenarios",
            },
            {
                "name": "operational_scenarios",
                "type": "list",
                "description": "Selected operational scenarios, highest risk first: {ref_id, name, strategic_scenario, gravity, likelihood, risk, threats, operating_modes}; gravity, likelihood and risk are levels, for badge()",
            },
            {
                "name": "top_operational_scenarios",
                "type": "list",
                "description": "The first 10 operational scenarios",
            },
            {
                "name": "operating_modes",
                "type": "list",
                "description": "Operating modes that have a kill chain: {ref_id, name, description, likelihood, scenario, scenario_ref_id, kill_chain}; draw one with killchain(mode.kill_chain)",
            },
            {
                "name": "top_operating_modes",
                "type": "list",
                "description": "The first 10 operating modes",
            },
            {
                "name": "risk",
                "type": "object",
                "description": "Last risk assessment of the study, or none: assessment, scenarios, top_scenarios, matrices, charts, risk_levels, as in the risk assessment deck; test with {%slide if risk %}",
            },
            {
                "name": "controls",
                "type": "list",
                "description": "Controls on the ecosystem and the risks, what is left to do first: {ref_id, name, owner, status, status_key, eta, category, category_key, priority, effort, risks}; risks are the ref_ids of the scenarios they treat",
            },
            {
                "name": "top_controls",
                "type": "list",
                "description": "The first 10 controls",
            },
        ],
    },
}


EMAIL_TEMPLATE_REGISTRY = {
    "welcome": {
        "description": "Welcome email sent to new internal users",
        "category": "core",
        "variables": [
            "set_password_url",
            "ciso_assistant_url",
        ],
    },
    "welcome_sso": {
        "description": "Welcome email sent to new SSO users",
        "category": "core",
        "variables": [
            "ciso_assistant_url",
        ],
    },
    "password_reset": {
        "description": "Password reset email",
        "category": "core",
        "variables": [
            "reset_password_url",
            "ciso_assistant_url",
        ],
    },
    "questionnaire_assignment": {
        "description": "Sent when a third-party questionnaire is assigned",
        "category": "core",
        "variables": [
            "questionnaire_url",
            "ciso_assistant_url",
        ],
    },
    "applied_control_assignment": {
        "description": "Sent when a control is assigned to a user",
        "category": "notification",
        "variables": [
            "control_name",
            "control_description",
            "control_ref_id",
            "control_status",
            "control_priority",
            "control_eta",
            "folder_name",
            "ciso_assistant_url",
        ],
    },
    "applied_control_expiring_soon": {
        "description": "Sent when controls are about to expire",
        "category": "notification",
        "variables": [
            "control_count",
            "control_list",
            "days_remaining",
            "ciso_assistant_url",
        ],
    },
    "assignment_activated": {
        "description": "Sent when an audit assignment starts",
        "category": "notification",
        "variables": [
            "assessment_name",
            "framework_name",
            "due_date",
            "ciso_assistant_url",
        ],
    },
    "assignment_reviewed": {
        "description": "Sent when an assignment is reviewed",
        "category": "notification",
        "variables": [
            "assessment_name",
            "decision",
            "reviewer_observation",
            "ciso_assistant_url",
        ],
    },
    "assignment_submitted": {
        "description": "Sent when an assignment is submitted",
        "category": "notification",
        "variables": [
            "assessment_name",
            "actor_names",
            "requirement_count",
            "ciso_assistant_url",
        ],
    },
    "compliance_assessment_assignment": {
        "description": "Sent when a compliance assessment is assigned",
        "category": "notification",
        "variables": [
            "assessment_name",
            "assessment_description",
            "framework_name",
            "assessment_status",
            "assessment_due_date",
            "folder_name",
            "ciso_assistant_url",
        ],
    },
    "compliance_assessment_reviewer_assignment": {
        "description": "Sent when a user is added as a reviewer of an audit",
        "category": "notification",
        "variables": [
            "assessment_name",
            "assessment_description",
            "framework_name",
            "assessment_status",
            "assessment_due_date",
            "folder_name",
            "ciso_assistant_url",
        ],
    },
    "regulatory_deadline": {
        "description": "Sent when a NIS2 notification stage or a GDPR breach notification is due or overdue",
        "category": "notification",
        "variables": ["deadline_count", "deadline_list", "ciso_assistant_url"],
    },
    "right_request_due_soon": {
        "description": "Sent when data subject requests are due soon",
        "category": "notification",
        "variables": [
            "request_count",
            "request_list",
            "days_remaining",
            "ciso_assistant_url",
        ],
    },
    "contract_expiring_soon": {
        "description": "Sent when contracts are about to expire",
        "category": "notification",
        "variables": [
            "contract_count",
            "contract_list",
            "days_remaining",
            "ciso_assistant_url",
        ],
    },
    "processing_obligation_gap": {
        "description": "Weekly digest of gaps in the record of processing activities",
        "category": "notification",
        "variables": ["processing_count", "gap_list", "ciso_assistant_url"],
    },
    "compliance_assessment_due_soon": {
        "description": "Sent when compliance assessments are due soon",
        "category": "notification",
        "variables": [
            "assessment_count",
            "assessment_list",
            "days_remaining",
            "ciso_assistant_url",
        ],
    },
    "evidence_expiring_soon": {
        "description": "Sent when evidences are about to expire",
        "category": "notification",
        "variables": [
            "evidence_count",
            "evidence_list",
            "days_remaining",
            "ciso_assistant_url",
        ],
    },
    "expired_controls": {
        "description": "Sent when controls have expired",
        "category": "notification",
        "variables": [
            "control_count",
            "control_list",
            "ciso_assistant_url",
        ],
    },
    "expired_evidences": {
        "description": "Sent when evidences have expired",
        "category": "notification",
        "variables": [
            "evidence_count",
            "evidence_list",
            "expired_since",
            "ciso_assistant_url",
        ],
    },
    "incident_assignment": {
        "description": "Sent when an incident is assigned",
        "category": "notification",
        "variables": [
            "incident_name",
            "incident_ref_id",
            "incident_severity",
            "incident_status",
            "folder_name",
            "ciso_assistant_url",
        ],
    },
    "document_review_requested": {
        "description": "Sent to a document's reviewers when a revision is submitted for review",
        "category": "notification",
        "variables": [
            "document_name",
            "version_number",
            "actor_name",
            "change_summary",
            "folder_name",
            "ciso_assistant_url",
        ],
    },
    "document_revision_reviewed": {
        "description": "Sent to a revision's author when it is validated, sent back for changes, or published",
        "category": "notification",
        "variables": [
            "document_name",
            "version_number",
            "decision",
            "actor_name",
            "reviewer_comments",
            "folder_name",
            "ciso_assistant_url",
        ],
    },
    "evidence_reviewed": {
        "description": "Sent to evidence owners when an evidence is approved or rejected",
        "category": "notification",
        "variables": [
            "evidence_name",
            "decision",
            "actor_name",
            "folder_name",
            "ciso_assistant_url",
        ],
    },
    "object_assignment": {
        "description": "Sent when a user is added as owner, assignee or author of an object without a dedicated assignment template",
        "category": "notification",
        "variables": [
            "object_type",
            "object_name",
            "folder_name",
            "object_url",
            "ciso_assistant_url",
        ],
    },
    "object_assignment_team": {
        "description": "Sent when a team is added as owner, assignee or author of an object without a dedicated assignment template",
        "category": "notification",
        "variables": [
            "team_name",
            "object_type",
            "object_name",
            "folder_name",
            "object_url",
            "ciso_assistant_url",
        ],
    },
    "object_review_assignment": {
        "description": "Sent when a user is added as reviewer of an assessment without a dedicated template",
        "category": "notification",
        "variables": [
            "object_type",
            "object_name",
            "folder_name",
            "object_url",
            "ciso_assistant_url",
        ],
    },
    "risk_acceptance_submitted": {
        "description": "Sent to the approver when a risk acceptance is submitted",
        "category": "notification",
        "variables": [
            "acceptance_name",
            "actor_name",
            "expiry_date",
            "risk_scenarios",
            "folder_name",
            "ciso_assistant_url",
        ],
    },
    "risk_acceptance_decided": {
        "description": "Sent to risk scenario owners when a risk acceptance is accepted, rejected or revoked",
        "category": "notification",
        "variables": [
            "acceptance_name",
            "decision",
            "actor_name",
            "justification",
            "risk_scenarios",
            "folder_name",
            "ciso_assistant_url",
        ],
    },
    "risk_scenario_assignment": {
        "description": "Sent when a risk scenario is assigned",
        "category": "notification",
        "variables": [
            "scenario_name",
            "scenario_description",
            "scenario_ref_id",
            "risk_assessment_name",
            "scenario_treatment",
            "folder_name",
            "ciso_assistant_url",
        ],
    },
    "security_exception_expiring_soon": {
        "description": "Sent when security exceptions are about to expire",
        "category": "notification",
        "variables": [
            "exception_count",
            "exception_list",
            "days_remaining",
            "ciso_assistant_url",
        ],
    },
    "expired_security_exceptions": {
        "description": "Sent when security exceptions have expired",
        "category": "notification",
        "variables": [
            "exception_count",
            "exception_list",
            "expired_since",
            "ciso_assistant_url",
        ],
    },
    "security_exception_assignment": {
        "description": "Sent when a security exception is assigned",
        "category": "notification",
        "variables": [
            "exception_name",
            "exception_description",
            "exception_ref_id",
            "exception_severity",
            "exception_status",
            "expiration_date",
            "folder_name",
            "exception_url",
            "exception_observation",
            "ciso_assistant_url",
        ],
    },
    "vulnerability_assignment": {
        "description": "Sent when a vulnerability is assigned",
        "category": "notification",
        "variables": [
            "vulnerability_name",
            "vulnerability_description",
            "vulnerability_ref_id",
            "vulnerability_severity",
            "vulnerability_status",
            "due_date",
            "folder_name",
            "ciso_assistant_url",
        ],
    },
    "security_exception_status_changed": {
        "description": "Sent when a security exception status changes",
        "category": "notification",
        "variables": [
            "exception_name",
            "exception_ref_id",
            "new_status",
            "actor_name",
            "folder_name",
            "exception_url",
            "exception_observation",
            "ciso_assistant_url",
        ],
    },
    "task_node_due_soon": {
        "description": "Sent when tasks are due soon",
        "category": "notification",
        "variables": [
            "task_count",
            "task_list",
            "task_list_detailed",
            "days_remaining",
            "ciso_assistant_url",
        ],
    },
    "task_node_overdue": {
        "description": "Sent when tasks are overdue",
        "category": "notification",
        "variables": [
            "task_count",
            "task_list",
            "task_list_detailed",
            "ciso_assistant_url",
        ],
    },
    "task_template_assignment": {
        "description": "Sent when a task is assigned",
        "category": "notification",
        "variables": [
            "task_id",
            "task_name",
            "task_description",
            "task_ref_id",
            "task_date",
            "is_recurrent",
            "folder_name",
            "ciso_assistant_url",
        ],
    },
    "validation_deadline": {
        "description": "Sent when validation deadlines are approaching",
        "category": "notification",
        "variables": [
            "days",
            "validation_list",
            "validation_count",
            "s",
            "are",
            "their",
            "ciso_assistant_url",
        ],
    },
    "validation_flow_created": {
        "description": "Sent when a validation flow is created",
        "category": "notification",
        "variables": [
            "validation_ref_id",
            "requester_name",
            "validation_deadline",
            "folder_name",
            "validation_url",
            "ciso_assistant_url",
        ],
    },
    "validation_flow_updated": {
        "description": "Sent when a validation flow status changes",
        "category": "notification",
        "variables": [
            "validation_ref_id",
            "new_status",
            "actor_name",
            "folder_name",
            "event_notes",
            "validation_url",
            "ciso_assistant_url",
        ],
    },
    "assignment_reopened": {
        "description": "Sent to a respondent when their audit assignment is reopened for editing",
        "category": "notification",
        "variables": [
            "assessment_name",
            "reviewer_observation",
            "ciso_assistant_url",
        ],
    },
    "quick_form_started": {
        "description": "Sent to a respondent when a quick form is ready for their input",
        "category": "notification",
        "variables": [
            "ciso_assistant_url",
            "due_date",
            "quick_form_name",
            "response_id",
            "response_name",
        ],
    },
    "quick_form_reopened": {
        "description": "Sent to a respondent when their quick form response is sent back for changes",
        "category": "notification",
        "variables": [
            "ciso_assistant_url",
            "observation",
            "quick_form_name",
            "response_id",
            "response_name",
        ],
    },
    "quick_form_submitted": {
        "description": "Sent to a reviewer when a quick form response is submitted",
        "category": "notification",
        "variables": [
            "ciso_assistant_url",
            "quick_form_name",
            "response_id",
            "response_name",
        ],
    },
    "document_access_requested": {
        "description": "Sent to the people who can approve document access when a trust center visitor is waiting",
        "category": "notification",
        "variables": ["ciso_assistant_url", "portal_name"],
    },
    "document_access_granted": {
        "description": "Sent to a trust center visitor with their personal links to documents",
        "category": "notification",
        "variables": [
            "ciso_assistant_url",
            "document_links",
            "expiry_date",
            "portal_name",
        ],
    },
}


# Registry of overridable HTML render templates (WeasyPrint PDF layouts, ...).
DOC_HTML_TEMPLATE_REGISTRY = {
    "document_pdf": {
        "description": "Managed document PDF layout",
        "default_languages": ["en", "fr"],
        "variables": [
            {
                "name": "title",
                "type": "string",
                "description": "Document title",
            },
            {
                "name": "content",
                "type": "string",
                "description": "Rendered HTML body of the document (safe)",
            },
            {
                "name": "version",
                "type": "string",
                "description": "Version number of the published revision",
            },
            {
                "name": "document_type",
                "type": "string",
                "description": "Human-readable document type label",
            },
            {
                "name": "date",
                "type": "string",
                "description": "Publication date formatted as DD/MM/YYYY",
            },
            {
                "name": "logo_base64",
                "type": "string",
                "description": "Organisation logo as base64 (empty if unset)",
            },
            {
                "name": "logo_mime_type",
                "type": "string",
                "description": "MIME type of the organisation logo",
            },
        ],
    },
}
