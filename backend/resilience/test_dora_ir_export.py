"""Tests for the DORA incident report export/validation helpers."""

import pytest

from resilience.dora_ir_export import validate_dora_ir

SUBMISSION_TYPES = [
    "initial_notification",
    "intermediate_report",
    "final_report",
    "major_incident_reclassified_as_non-major",
]


def _complete_report(submission: str) -> dict:
    """Build a document that satisfies the bundled DORA IR schema for `submission`."""
    report = {
        "incidentSubmission": submission,
        "reportCurrency": "EUR",
        "submittingEntity": {
            "entityType": "SUBMITTING_ENTITY",
            "name": "Test Bank",
            "LEI": "12345678901234567890",
            "code": "TESTBANK",
        },
        "affectedEntity": [
            {
                "entityType": "AFFECTED_ENTITY",
                "name": "Affected Bank",
                "affectedEntityType": ["credit_institution"],
            }
        ],
        "primaryContact": {"name": "Jane Doe", "email": "jane@example.com"},
        "incident": {
            "incidentDescription": "Outage of core banking services",
            "classificationTypes": [
                {
                    "classificationCriterion": (
                        "clients_financial_counterparts_and_transactions_affected"
                    )
                }
            ],
            "incidentType": {"incidentClassification": ["cybersecurity-related"]},
            "incidentDiscovery": "it_security",
            "financialEntityCode": "FE-123",
            "detectionDateTime": "2026-12-30T10:05:00Z",
            "classificationDateTime": "2026-12-30T11:00:00Z",
            "incidentOccurrenceDateTime": "2026-12-30T10:00:00Z",
        },
    }
    if submission == "intermediate_report":
        report["impactAssessment"] = {
            "criticalServicesAffected": "Payments",
            "affectedAssets": {"numbersActualEstimate": ["no_impact_on_clients"]},
            "isAffectedInfrastructureComponents": "no",
            "serviceImpact": {"serviceDowntime": "01:00:00"},
        }
    if submission == "final_report":
        report["incident"].update(
            {
                "rootCauseHLClassification": ["system_failure_malfunction"],
                "incidentResolutionSummary": "Restored from backup",
                "incidentResolutionDateTime": "2026-12-30T18:00:00Z",
                "incidentResolutionVsPlannedImplementation": "fully",
                "financialRecoveriesAmount": 0,
            }
        )
    return report


@pytest.mark.parametrize("submission", SUBMISSION_TYPES)
def test_complete_report_is_valid_for_each_submission_type(submission):
    assert validate_dora_ir(_complete_report(submission)) == []


def test_final_report_reports_missing_mandatory_fields():
    report = _complete_report("final_report")
    missing = [
        "rootCauseHLClassification",
        "incidentResolutionSummary",
        "incidentResolutionDateTime",
        "incidentResolutionVsPlannedImplementation",
        "financialRecoveriesAmount",
    ]
    for field in missing:
        report["incident"].pop(field)

    errors = validate_dora_ir(report)

    for field in missing:
        assert f"incident: '{field}' is a required property" in errors
    # The report-type branch errors replace the unhelpful generic oneOf message.
    assert not any(
        "is not valid under any of the given schemas" in message for message in errors
    )


def test_intermediate_report_requires_an_impact_assessment():
    report = _complete_report("intermediate_report")
    del report["impactAssessment"]

    errors = validate_dora_ir(report)

    assert "(root): 'impactAssessment' is a required property" in errors


def test_intermediate_report_requires_impact_assessment_fields():
    report = _complete_report("intermediate_report")
    report["impactAssessment"] = {}

    errors = validate_dora_ir(report)

    for field in (
        "criticalServicesAffected",
        "affectedAssets",
        "isAffectedInfrastructureComponents",
        "serviceImpact",
    ):
        assert f"impactAssessment: '{field}' is a required property" in errors


def test_initial_notification_requires_the_root_fields():
    report = _complete_report("initial_notification")
    del report["submittingEntity"]

    assert "(root): 'submittingEntity' is a required property" in validate_dora_ir(
        report
    )


@pytest.mark.parametrize(
    "entity",
    [
        {"entityType": "SUBMITTING_ENTITY", "name": "Only Code", "code": "X"},
        {
            "entityType": "SUBMITTING_ENTITY",
            "name": "Only LEI",
            "LEI": "12345678901234567890",
        },
    ],
)
def test_submitting_entity_needs_an_lei_or_a_code(entity):
    report = _complete_report("initial_notification")
    report["submittingEntity"] = entity

    assert validate_dora_ir(report) == []


def test_submitting_entity_without_identifier_is_reported():
    report = _complete_report("initial_notification")
    report["submittingEntity"] = {"entityType": "SUBMITTING_ENTITY", "name": "No Id"}

    errors = validate_dora_ir(report)

    assert any("LEI" in message for message in errors)
    assert any("'code' is a required property" in message for message in errors)


def test_affected_entity_requires_an_affected_entity_type():
    report = _complete_report("initial_notification")
    report["affectedEntity"][0].pop("affectedEntityType")

    errors = validate_dora_ir(report)

    assert "affectedEntity.0: 'affectedEntityType' is a required property" in errors
