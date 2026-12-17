"""
Builtin Metrics Registry

This module defines the available builtin metrics for each model type.
These metrics are computed from existing data and stored in BuiltinMetricSample.
"""

from django.utils.translation import gettext_lazy as _

METRIC_TYPE_NUMBER = "number"  # Single numeric value
METRIC_TYPE_PERCENTAGE = "percentage"  # 0-100 percentage
METRIC_TYPE_BREAKDOWN = "breakdown"  # Dict of category -> count
METRIC_TYPE_STATUS = "status"  # Single status string

# metric_type -> list of allowed chart_type values
METRIC_TYPE_CHART_TYPES = {
    METRIC_TYPE_NUMBER: ["kpi_card", "gauge", "sparkline", "line", "area"],
    METRIC_TYPE_PERCENTAGE: ["gauge", "kpi_card", "sparkline", "line", "area"],
    METRIC_TYPE_BREAKDOWN: ["donut", "pie", "bar", "area", "small_multiples", "table"],
    METRIC_TYPE_STATUS: ["kpi_card"],
}


# model_name -> {metric_key: {label, type, description}}
BUILTIN_METRICS = {
    "ComplianceAssessment": {
        "progress": {
            "label": _("Progress"),
            "type": METRIC_TYPE_PERCENTAGE,
            "description": _("Completion percentage of the assessment"),
        },
        "score": {
            "label": _("Score"),
            "type": METRIC_TYPE_NUMBER,
            "description": _("Global compliance score"),
        },
        "total_requirements": {
            "label": _("Total Requirements"),
            "type": METRIC_TYPE_NUMBER,
            "description": _("Total number of requirements"),
        },
        "status_breakdown": {
            "label": _("Status Breakdown"),
            "type": METRIC_TYPE_BREAKDOWN,
            "description": _("Requirements count per status"),
        },
        "result_breakdown": {
            "label": _("Result Breakdown"),
            "type": METRIC_TYPE_BREAKDOWN,
            "description": _("Requirements count per result"),
        },
    },
    "RiskAssessment": {
        "total_scenarios": {
            "label": _("Total Scenarios"),
            "type": METRIC_TYPE_NUMBER,
            "description": _("Total number of risk scenarios"),
        },
        "treatment_breakdown": {
            "label": _("Treatment Breakdown"),
            "type": METRIC_TYPE_BREAKDOWN,
            "description": _("Scenarios count per treatment option"),
        },
        "current_level_breakdown": {
            "label": _("Current Risk Level Breakdown"),
            "type": METRIC_TYPE_BREAKDOWN,
            "description": _("Scenarios count per current risk level"),
        },
        "residual_level_breakdown": {
            "label": _("Residual Risk Level Breakdown"),
            "type": METRIC_TYPE_BREAKDOWN,
            "description": _("Scenarios count per residual risk level"),
        },
        "qualifications_breakdown": {
            "label": _("Qualifications Breakdown"),
            "type": METRIC_TYPE_BREAKDOWN,
            "description": _("Scenarios count per qualification"),
        },
    },
    "FindingsAssessment": {
        "total_findings": {
            "label": _("Total Findings"),
            "type": METRIC_TYPE_NUMBER,
            "description": _("Total number of findings"),
        },
        "severity_breakdown": {
            "label": _("Severity Breakdown"),
            "type": METRIC_TYPE_BREAKDOWN,
            "description": _("Findings count per severity level"),
        },
        "status_breakdown": {
            "label": _("Status Breakdown"),
            "type": METRIC_TYPE_BREAKDOWN,
            "description": _("Findings count per status"),
        },
    },
    "Folder": {
        # Applied Controls metrics
        "controls_status_breakdown": {
            "label": _("Controls Status Breakdown"),
            "type": METRIC_TYPE_BREAKDOWN,
            "description": _(
                "Applied controls count per status (root folder = whole organization)"
            ),
        },
        "controls_category_breakdown": {
            "label": _("Controls Category Breakdown"),
            "type": METRIC_TYPE_BREAKDOWN,
            "description": _(
                "Applied controls count per category (root folder = whole organization)"
            ),
        },
        # Incidents metrics
        "incidents_severity_breakdown": {
            "label": _("Incidents Severity Breakdown"),
            "type": METRIC_TYPE_BREAKDOWN,
            "description": _(
                "Incidents count per severity (root folder = whole organization)"
            ),
        },
        "incidents_status_breakdown": {
            "label": _("Incidents Status Breakdown"),
            "type": METRIC_TYPE_BREAKDOWN,
            "description": _(
                "Incidents count per status (root folder = whole organization)"
            ),
        },
        "incidents_detection_breakdown": {
            "label": _("Incidents Detection Breakdown"),
            "type": METRIC_TYPE_BREAKDOWN,
            "description": _("Incidents count per detection method"),
        },
        "incidents_qualifications_breakdown": {
            "label": _("Incidents Qualifications Breakdown"),
            "type": METRIC_TYPE_BREAKDOWN,
            "description": _("Incidents count per qualification tag"),
        },
        "total_controls": {
            "label": _("Total Controls"),
            "type": METRIC_TYPE_NUMBER,
            "description": _(
                "Total applied controls (root folder = whole organization)"
            ),
        },
        "total_incidents": {
            "label": _("Total Incidents"),
            "type": METRIC_TYPE_NUMBER,
            "description": _("Total incidents (root folder = whole organization)"),
        },
        # Task templates
        "task_templates_status_breakdown": {
            "label": _("Task Templates Status Breakdown"),
            "type": METRIC_TYPE_BREAKDOWN,
            "description": _("Task templates count per status"),
        },
        # Security exceptions
        "security_exceptions_status_breakdown": {
            "label": _("Security Exceptions Status Breakdown"),
            "type": METRIC_TYPE_BREAKDOWN,
            "description": _("Security exceptions count per status"),
        },
        "security_exceptions_severity_breakdown": {
            "label": _("Security Exceptions Severity Breakdown"),
            "type": METRIC_TYPE_BREAKDOWN,
            "description": _("Security exceptions count per severity"),
        },
        "total_security_exceptions": {
            "label": _("Total Security Exceptions"),
            "type": METRIC_TYPE_NUMBER,
            "description": _(
                "Total security exceptions (root folder = whole organization)"
            ),
        },
        # Risk acceptances
        "total_risk_acceptances": {
            "label": _("Total Risk Acceptances"),
            "type": METRIC_TYPE_NUMBER,
            "description": _(
                "Total risk acceptances (root folder = whole organization)"
            ),
        },
        # Frameworks
        "total_frameworks_in_use": {
            "label": _("Total Frameworks In Use"),
            "type": METRIC_TYPE_NUMBER,
            "description": _(
                "Distinct frameworks referenced by accessible audits "
                "(root folder = whole organization)"
            ),
        },
        # Risk scenarios
        "risk_scenarios_qualifications_breakdown": {
            "label": _("Risk Scenarios Qualifications Breakdown"),
            "type": METRIC_TYPE_BREAKDOWN,
            "description": _("Risk scenarios count per qualification tag"),
        },
        # Assets
        "total_assets": {
            "label": _("Total Assets"),
            "type": METRIC_TYPE_NUMBER,
            "description": _("Total assets (root folder = whole organization)"),
        },
        "assets_type_breakdown": {
            "label": _("Assets Type Breakdown"),
            "type": METRIC_TYPE_BREAKDOWN,
            "description": _("Assets count per type (Primary / Support)"),
        },
        # Evidence
        "total_evidence": {
            "label": _("Total Evidence"),
            "type": METRIC_TYPE_NUMBER,
            "description": _("Total evidence (root folder = whole organization)"),
        },
        "evidence_status_breakdown": {
            "label": _("Evidence Status Breakdown"),
            "type": METRIC_TYPE_BREAKDOWN,
            "description": _("Evidence count per status"),
        },
        "evidence_expiring_30d": {
            "label": _("Evidence Expiring in 30 Days"),
            "type": METRIC_TYPE_NUMBER,
            "description": _(
                "Evidence whose expiry date falls within the next 30 days (and is not yet expired)"
            ),
        },
        # Vulnerabilities
        "total_vulnerabilities": {
            "label": _("Total Vulnerabilities"),
            "type": METRIC_TYPE_NUMBER,
            "description": _(
                "Total vulnerabilities (root folder = whole organization)"
            ),
        },
        "vulnerabilities_severity_breakdown": {
            "label": _("Vulnerabilities Severity Breakdown"),
            "type": METRIC_TYPE_BREAKDOWN,
            "description": _("Vulnerabilities count per severity"),
        },
        "vulnerabilities_status_breakdown": {
            "label": _("Vulnerabilities Status Breakdown"),
            "type": METRIC_TYPE_BREAKDOWN,
            "description": _("Vulnerabilities count per status"),
        },
        # Tasks
        "controls_no_status": {
            "label": _("Controls Without Status"),
            "type": METRIC_TYPE_NUMBER,
            "description": _("Applied controls with no status set"),
        },
        "controls_eta_missed": {
            "label": _("Controls Past ETA"),
            "type": METRIC_TYPE_NUMBER,
            "description": _("Applied controls not active after their ETA"),
        },
        "controls_p1_pending": {
            "label": _("Pending P1 Controls"),
            "type": METRIC_TYPE_NUMBER,
            "description": _("Priority 1 applied controls not yet active"),
        },
        "audits_avg_assessed": {
            "label": _("Audits Average Assessed"),
            "type": METRIC_TYPE_PERCENTAGE,
            "description": _(
                "Average share of assessed requirements across audits, as on the analytics summary"
            ),
        },
        "non_compliant_items": {
            "label": _("Non-compliant Items"),
            "type": METRIC_TYPE_NUMBER,
            "description": _("Requirement assessments with a non-compliant result"),
        },
        "partially_compliant_items": {
            "label": _("Partially Compliant Items"),
            "type": METRIC_TYPE_NUMBER,
            "description": _(
                "Requirement assessments with a partially compliant result"
            ),
        },
        "total_risk_scenarios": {
            "label": _("Total Risk Scenarios"),
            "type": METRIC_TYPE_NUMBER,
            "description": _("Risk scenarios (root folder = whole organization)"),
        },
        "risk_scenarios_high_current": {
            "label": _("High Current Risks"),
            "type": METRIC_TYPE_NUMBER,
            "description": _(
                "Risk scenarios whose current level is in the top levels of their own matrix"
            ),
        },
        "risk_scenarios_high_residual": {
            "label": _("High Residual Risks"),
            "type": METRIC_TYPE_NUMBER,
            "description": _(
                "Risk scenarios whose residual level is in the top levels of their own matrix"
            ),
        },
        "incidents_open": {
            "label": _("Open Incidents"),
            "type": METRIC_TYPE_NUMBER,
            "description": _("Incidents not closed or dismissed"),
        },
        "findings_open": {
            "label": _("Open Findings"),
            "type": METRIC_TYPE_NUMBER,
            "description": _(
                "Findings not dismissed, mitigated, resolved, closed or deprecated"
            ),
        },
        "evidence_expired": {
            "label": _("Expired Evidence"),
            "type": METRIC_TYPE_NUMBER,
            "description": _("Evidence marked as expired or past its expiry date"),
        },
        "tasks_overdue": {
            "label": _("Tasks Overdue"),
            "type": METRIC_TYPE_NUMBER,
            "description": _(
                "Task occurrences whose due date is in the past and that are not completed or cancelled"
            ),
        },
        "task_templates_overdue": {
            "label": _("Tasks With Overdue Occurrences"),
            "type": METRIC_TYPE_NUMBER,
            "description": _(
                "Enabled tasks with a past occurrence that is not completed or cancelled"
            ),
        },
        "tasks_due_7d": {
            "label": _("Tasks Due in 7 Days"),
            "type": METRIC_TYPE_NUMBER,
            "description": _(
                "Task occurrences due in the next 7 days that are not completed or cancelled"
            ),
        },
        # Applied controls extras
        "controls_eta_breakdown": {
            "label": _("Controls ETA Breakdown"),
            "type": METRIC_TYPE_BREAKDOWN,
            "description": _(
                "Applied controls grouped by ETA state (on track / late / no ETA)"
            ),
        },
        "controls_priority_breakdown": {
            "label": _("Controls Priority Breakdown"),
            "type": METRIC_TYPE_BREAKDOWN,
            "description": _("Applied controls count per priority level"),
        },
        # Audits rollup
        "total_audits": {
            "label": _("Total Audits"),
            "type": METRIC_TYPE_NUMBER,
            "description": _(
                "Total compliance assessments (root folder = whole organization)"
            ),
        },
        "audits_status_breakdown": {
            "label": _("Audits Status Breakdown"),
            "type": METRIC_TYPE_BREAKDOWN,
            "description": _("Compliance assessments count per status"),
        },
        "audits_avg_progress": {
            "label": _("Audits Average Progress"),
            "type": METRIC_TYPE_PERCENTAGE,
            "description": _(
                "Mean completion percentage across in-scope compliance assessments"
            ),
        },
        # Projects rollup
        "projects_total": {
            "label": _("Total Projects"),
            "type": METRIC_TYPE_NUMBER,
            "description": _("Total projects (root folder = whole organization)"),
        },
        "projects_status_breakdown": {
            "label": _("Projects Status Breakdown"),
            "type": METRIC_TYPE_BREAKDOWN,
            "description": _("Projects count per status"),
        },
        "projects_health_breakdown": {
            "label": _("Projects Health Breakdown"),
            "type": METRIC_TYPE_BREAKDOWN,
            "description": _("Projects count per health (RAG)"),
        },
        "projects_priority_breakdown": {
            "label": _("Projects Priority Breakdown"),
            "type": METRIC_TYPE_BREAKDOWN,
            "description": _("Projects count per priority level"),
        },
        "projects_avg_progress": {
            "label": _("Projects Average Progress"),
            "type": METRIC_TYPE_PERCENTAGE,
            "description": _("Mean completion percentage across in-scope projects"),
        },
        "projects_total_budget": {
            "label": _("Projects Total Budget"),
            "type": METRIC_TYPE_NUMBER,
            "description": _("Sum of expected budgets across in-scope projects"),
        },
        "projects_total_actual_cost": {
            "label": _("Projects Total Actual Cost"),
            "type": METRIC_TYPE_NUMBER,
            "description": _("Sum of actual costs across in-scope projects"),
        },
    },
    "Project": {
        "status": {
            "label": _("Status"),
            "type": METRIC_TYPE_STATUS,
            "description": _("Lifecycle status"),
        },
        "health": {
            "label": _("Health"),
            "type": METRIC_TYPE_STATUS,
            "description": _("RAG indicator"),
        },
        "priority": {
            "label": _("Priority"),
            "type": METRIC_TYPE_NUMBER,
            "description": _("Priority level (1-4)"),
        },
        "progress": {
            "label": _("Progress"),
            "type": METRIC_TYPE_PERCENTAGE,
            "description": _("Completion percentage"),
        },
        "start_date": {
            "label": _("Start Date"),
            "type": METRIC_TYPE_STATUS,
            "description": _("Planned start date"),
        },
        "end_date": {
            "label": _("End Date"),
            "type": METRIC_TYPE_STATUS,
            "description": _("Planned end date"),
        },
        "eta": {
            "label": _("ETA"),
            "type": METRIC_TYPE_STATUS,
            "description": _("Forecast end date"),
        },
        "budget": {
            "label": _("Budget"),
            "type": METRIC_TYPE_NUMBER,
            "description": _("Expected budget"),
        },
        "actual_cost": {
            "label": _("Actual Cost"),
            "type": METRIC_TYPE_NUMBER,
            "description": _("Consumed cost"),
        },
        "currency": {
            "label": _("Currency"),
            "type": METRIC_TYPE_STATUS,
            "description": _("ISO 4217 currency code"),
        },
    },
}


def get_available_metrics_for_model(model_name: str) -> dict:
    return BUILTIN_METRICS.get(model_name, {})


def get_supported_models() -> list[str]:
    return list(BUILTIN_METRICS.keys())


def get_metric_choices_for_model(model_name: str) -> list[tuple[str, str]]:
    metrics = get_available_metrics_for_model(model_name)
    return [(key, str(meta["label"])) for key, meta in metrics.items()]


def get_chart_types_for_metric(model_name: str, metric_key: str) -> list[str]:
    metrics = get_available_metrics_for_model(model_name)
    if metric_key not in metrics:
        return []
    metric_type = metrics[metric_key].get("type", METRIC_TYPE_NUMBER)
    return METRIC_TYPE_CHART_TYPES.get(metric_type, [])
