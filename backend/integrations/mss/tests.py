"""MSS sync as a proposal, on payloads captured from an MSS sandbox
(test_data/, one service with advanced needs and an active homologation)."""

import copy
import json
from pathlib import Path
from unittest.mock import patch

import pytest
import requests
from rest_framework.test import APIClient

from core.apps import startup
from core.models import (
    Asset,
    ComplianceAssessment,
    RiskAssessment,
    StoredLibrary,
)
from core.quick_form_risk_targets import living_service
from iam.models import Folder, User, UserGroup
from integrations.models import IntegrationConfiguration, IntegrationProvider
from integrations.mss import sync
from integrations.mss.client import MSSClient
from pmbok.models import Accreditation

DATA = Path(__file__).parent / "test_data"
SERVICE_ID = "ed711857-6e16-4bdc-8e6c-d5570f30f698"
LIBRARY_URN = "urn:intuitem:risk:library:quick-form-anssi-mss-v2-framing"


def sample_bundle() -> dict:
    def load(name):
        return json.loads((DATA / f"ed711857_{name}.json").read_text())

    services = json.loads((DATA / "services.json").read_text())["donnees"]
    return {
        "service": next(s for s in services if s["id"] == SERVICE_ID),
        "mesures": load("mesures"),
        "risques": load("risques")["donnees"],
        "homologation": load("homologation")["enCours"],
        "indice_cyber": load("indice-cyber"),
    }


class FakeClient:
    def __init__(self, bundle):
        self.bundle = bundle

    def get_remote_object(self, remote_id):
        return copy.deepcopy(self.bundle)


@pytest.fixture(autouse=True)
def no_dns(monkeypatch):
    # Test URLs do not resolve; the SSRF guard has its own tests.
    monkeypatch.setattr(
        "integrations.mss.client.check_integration_url", lambda url, source: None
    )


@pytest.fixture
def setup(db):
    startup(sender=None)
    # The framing form's library brings the MSS framework, threats and matrix.
    assert StoredLibrary.objects.get(urn=LIBRARY_URN).load() is None
    domain = Folder.objects.create(
        name="mss-sync",
        content_type=Folder.ContentType.DOMAIN,
        parent_folder=Folder.get_root_folder(),
    )
    asset = Asset.objects.create(name="Portail", folder=domain, type="PR")
    admin = User.objects.create_user(email="mss-sync@test.local", is_published=True)
    group = UserGroup.objects.get(name="BI-UG-ADM")
    admin.folder = group.folder
    admin.save()
    group.user_set.add(admin)
    configuration = IntegrationConfiguration.objects.create(
        provider=IntegrationProvider.objects.get(name="mss"),
        credentials={"api_token": "mss_live_test_x", "api_url": "https://mss.test"},
        webhook_secret="unused",
        folder=Folder.get_root_folder(),
    )
    mapping = sync.link(configuration, SERVICE_ID, asset)
    return {"asset": asset, "admin": admin, "mapping": mapping}


def rows_by_key(result) -> dict:
    return {row["key"]: row for row in result["rows"]}


def test_first_sync_proposes_the_service_then_writes_what_is_kept(setup):
    asset, mapping = setup["asset"], setup["mapping"]
    client = FakeClient(sample_bundle())

    result = sync.preview(mapping, asset, client)
    rows = rows_by_key(result)
    assert rows["audit:groups"]["proposed"] == ["A-I", "A-R"]
    assert rows["mesure:RECENSEMENT.1:result"]["proposed"] == "compliant"
    # Unfilled measures match a fresh audit: nothing to propose for them.
    assert not any(k.startswith("mesure:RECENSEMENT.4:") for k in rows)
    assert rows["risque:R1:current_impact"]["proposed"] == 3  # critique
    assert rows["risque:R1:current_proba"]["proposed"] == 3  # quasiCertain
    assert "risque:R1:treatment" not in rows
    assert rows["homologation:duration_months"]["proposed"] == 36
    assert result["indice_cyber"]["noteMax"] == 5
    assert not RiskAssessment.objects.filter(folder=asset.folder).exists()

    assert sync.apply(mapping, asset, list(rows))["applied"] == len(rows)
    audit = ComplianceAssessment.objects.get(folder=asset.folder)
    assert audit.selected_implementation_groups == ["A-I", "A-R"]
    assert list(audit.assets.all()) == [asset]
    assert (
        audit.requirement_assessments.get(requirement__ref_id="RECENSEMENT.1").result
        == "compliant"
    )
    scenario = RiskAssessment.objects.get(folder=asset.folder).risk_scenarios.get(
        ref_id="R1"
    )
    assert (scenario.current_impact, scenario.current_proba) == (3, 3)
    assert [t.ref_id for t in scenario.threats.all()] == ["MSS-V1"]
    cycle = Accreditation.objects.get(asset=asset)
    assert (cycle.status.name, cycle.duration_months) == ("accredited", 36)
    assert cycle.category.name == "accreditation_advanced"

    # The asset page reads the synced objects as the asset's service.
    assert living_service(asset) == (
        RiskAssessment.objects.get(folder=asset.folder),
        audit,
    )

    # In step: nothing left to propose.
    assert sync.preview(mapping, asset, client)["rows"] == []


def test_local_edits_are_flagged_and_declined_rows_stay_quiet(setup):
    asset, mapping = setup["asset"], setup["mapping"]
    bundle = sample_bundle()
    client = FakeClient(bundle)
    sync.apply(mapping, asset, list(rows_by_key(sync.preview(mapping, asset, client))))

    audit = ComplianceAssessment.objects.get(folder=asset.folder)
    measure = audit.requirement_assessments.get(requirement__ref_id="RECENSEMENT.1")
    measure.result = "non_compliant"
    measure.save()
    # Blank in MSS: what is filled in here is left alone.
    unfilled = audit.requirement_assessments.get(requirement__ref_id="CONFORMITE.3")
    unfilled.result = "compliant"
    unfilled.save()

    rows = rows_by_key(sync.preview(mapping, asset, client))
    assert list(rows) == ["mesure:RECENSEMENT.1:result"]
    assert rows["mesure:RECENSEMENT.1:result"]["changed_here"] is True

    # Declined: kept here, and not proposed again while MSS keeps that value.
    sync.apply(mapping, asset, [])
    measure.refresh_from_db()
    assert measure.result == "non_compliant"
    assert sync.preview(mapping, asset, client)["rows"] == []

    # MSS moves on: proposed again, as an MSS change.
    next(m for m in bundle["mesures"]["donnees"] if m["id"] == "RECENSEMENT.1")[
        "statut"
    ] = "enCours"
    rows = rows_by_key(sync.preview(mapping, asset, client))
    assert rows["mesure:RECENSEMENT.1:result"]["proposed"] == "partially_compliant"
    assert rows["mesure:RECENSEMENT.1:status"]["proposed"] == "in_progress"


def test_a_risk_not_concerned_is_cancelled(setup):
    asset, mapping = setup["asset"], setup["mapping"]
    bundle = sample_bundle()
    bundle["risques"][0]["niveauGravite"] = "nonConcerne"
    rows = rows_by_key(sync.preview(mapping, asset, FakeClient(bundle)))
    assert rows["risque:R1:current_impact"]["proposed"] == -1
    assert rows["risque:R1:treatment"]["proposed"] == "cancelled"
    sync.apply(mapping, asset, list(rows))
    scenario = RiskAssessment.objects.get(folder=asset.folder).risk_scenarios.get(
        ref_id="R1"
    )
    assert (scenario.treatment, scenario.current_impact) == ("cancelled", -1)


def test_a_new_decision_in_mss_opens_a_new_cycle(setup):
    asset, mapping = setup["asset"], setup["mapping"]
    bundle = sample_bundle()
    client = FakeClient(bundle)
    sync.apply(mapping, asset, list(rows_by_key(sync.preview(mapping, asset, client))))

    bundle["homologation"].update(
        {"dateDecision": "2027-01-15", "dureeValidite": "unAn"}
    )
    rows = rows_by_key(sync.preview(mapping, asset, client))
    sync.apply(mapping, asset, [k for k in rows if k.startswith("homologation:")])
    cycles = Accreditation.objects.filter(asset=asset).order_by("created_at")
    assert [c.duration_months for c in cycles] == [36, 12]


def test_the_api_maps_mss_failures_to_codes(setup):
    asset, admin = setup["asset"], setup["admin"]
    api = APIClient()
    api.force_authenticate(admin)
    url = f"/api/integrations/mss/assets/{asset.pk}/"

    body = api.get(url).json()
    assert body["link"]["service_id"] == SERVICE_ID
    assert body["link"]["last_synced_at"] is None
    assert len(body["configurations"]) == 1
    # The key is a secret: never read back.
    (listed,) = api.get("/api/integrations/configs/", {"provider__name": "mss"}).json()[
        "results"
    ]
    assert "api_token" not in listed["credentials"] and listed["has_api_token"]

    refused = requests.HTTPError(response=requests.Response())
    refused.response.status_code = 401
    with patch.object(MSSClient, "get_remote_object", side_effect=refused):
        response = api.get(f"{url}preview/")
    assert (response.status_code, response.json()) == (
        502,
        {"error": "mssUnauthorized"},
    )

    with patch.object(MSSClient, "get_remote_object", return_value=sample_bundle()):
        rows = api.get(f"{url}preview/").json()["rows"]
    response = api.post(
        f"{url}apply/", {"keys": [r["key"] for r in rows]}, format="json"
    )
    assert response.status_code == 200
    assert response.json()["applied"] == len(rows)
    # Previewing is not syncing: the date is the last apply's.
    assert api.get(url).json()["link"]["last_synced_at"] is not None
