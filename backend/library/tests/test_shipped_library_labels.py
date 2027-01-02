"""Every shipped library is findable by label: only approved labels, and none
lost when a library is regenerated from its Excel file or build script."""

from pathlib import Path

import pytest

from core.utils import yaml_safe_load

LIBRARIES = Path(__file__).resolve().parents[1] / "libraries"

# Meanings are in product-docs/configuration/libraries/library-labels.md.
APPROVED_LABELS = set(
    # Topics
    """
    AI APPSEC BASELINE CLASSIFIED-INFO CLOUD CRYPTOGRAPHY DORA ESG HARDENING IDENTITY
    INCIDENT-RESPONSE ISO NIS2 OT PHYSICAL-SECURITY PRIVACY PRODUCT-SECURITY RESILIENCE
    THIRD-PARTY
    """
    # Sectors
    """
    AUTOMOTIVE AVIATION CRITICAL-INFRASTRUCTURE DEFENCE FINANCE GOVERNMENT HEALTH SMB
    TELECOM
    """
    # Countries and regions
    """
    ALGERIA AUSTRALIA BELGIUM BENIN CANADA CEMAC CHILE CHINA COLOMBIA COSTA-RICA CZECHIA
    DENMARK DOMINICAN-REPUBLIC ESTONIA EU FRANCE GERMANY HUNGARY INDIA INDONESIA ITALY
    LITHUANIA MOROCCO NETHERLANDS NEW-ZEALAND SAUDI-ARABIA SOUTH-KOREA SPAIN SWITZERLAND
    TUNISIA TURKEY UK URUGUAY US
    """.split()
)

# Too generic for a label.
BLANK_ON_PURPOSE = {
    "Itil_v4",
    "critical_risk_matrix_3x3",
    "critical_risk_matrix_5x5",
    "dynamic-questionnaire",
    "ebios-rm-attack-sequence",
    "intuitem-common-catalog",
    "matrice-des-risques-critiques-3x3",
    "mitre-attack",
    "mitre-attack-mobile",
    "preset-first-risk-assessment",
    "quick-form-derogation-request",
    "risk-matrix-3x3-mult",
    "risk-matrix-4x4-ebios-rm",
    "risk-matrix-4x4-with-5-levels",
    "risk-matrix-5x5-sensitive",
    "risk-matrix-6x6-detailed",
}

# Not labelled as a kind: found through the frameworks they serve.
UNLABELLED_OBJECTS = {
    "requirement_mapping_set",
    "requirement_mapping_sets",
    "workflows",
}


@pytest.mark.parametrize(
    "path", sorted(LIBRARIES.glob("*.yaml")), ids=lambda path: path.stem
)
def test_shipped_library_labels(path):
    library = yaml_safe_load(path.read_bytes())
    labels = library.get("labels") or []
    assert len(labels) == len(set(labels)), "duplicate label"
    assert set(labels) <= APPROVED_LABELS, "label outside the approved list"
    expect_blank = path.stem in BLANK_ON_PURPOSE or bool(
        UNLABELLED_OBJECTS & library["objects"].keys()
    )
    assert bool(labels) != expect_blank, (
        "this library must have no label"
        if expect_blank
        else "no label: add one, or list the library in BLANK_ON_PURPOSE"
    )
