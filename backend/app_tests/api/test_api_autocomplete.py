import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from rest_framework import status

from core.models import (
    AppliedControl,
    FilteringLabel,
    ReferenceControl,
    RiskAssessment,
    RiskMatrix,
    RiskScenario,
    Threat,
    Vulnerability,
)
from iam.models import Folder, UserGroup
from tprm.models import Entity, Solution


def _rows(response):
    return (
        response.data["results"] if isinstance(response.data, dict) else response.data
    )


@pytest.mark.django_db
class TestGenericAutocomplete:
    """Every BaseModelViewSet exposes the lightweight autocomplete action used
    by lazy selects and entity pickers (threats has no custom autocomplete nor
    an id filterset entry, so it exercises the generic mixin path)."""

    def test_autocomplete_available_on_plain_viewsets(self, authenticated_client):
        Threat.objects.create(name="Phishing", folder=Folder.get_root_folder())

        response = authenticated_client.get(reverse("threats-autocomplete"))

        assert response.status_code == status.HTTP_200_OK
        rows = _rows(response)
        phishing = next(r for r in rows if r["str"] == "Phishing")
        assert "id" in phishing

    def test_id_filter_hydrates_selection(self, authenticated_client):
        root = Folder.get_root_folder()
        target = Threat.objects.create(name="Target", folder=root)
        Threat.objects.create(name="Other", folder=root)

        response = authenticated_client.get(
            reverse("threats-autocomplete"), {"id": str(target.id)}
        )

        assert response.status_code == status.HTTP_200_OK
        assert [r["id"] for r in _rows(response)] == [str(target.id)]

    def test_payload_carries_label_fields(self, authenticated_client):
        # Option labels compose ref_id/name and the folder scope client-side;
        # the lightweight payload must carry them so lazily searched options
        # render exactly like eagerly fetched ones.
        root = Folder.get_root_folder()
        Threat.objects.create(name="Phishing", ref_id="T-1", folder=root)

        response = authenticated_client.get(reverse("threats-autocomplete"))

        row = next(r for r in _rows(response) if r.get("name") == "Phishing")
        assert row["ref_id"] == "T-1"
        assert str(row["folder"]["id"]) == str(root.id)
        assert row["folder"]["str"] == str(root)

    def test_invalid_id_list_is_rejected(self, authenticated_client):
        response = authenticated_client.get(
            reverse("threats-autocomplete"), {"id": "not-a-uuid"}
        )

        assert response.status_code == status.HTTP_400_BAD_REQUEST

    def test_folder_masking_matches_list_endpoint(self, authenticated_client):
        # Autocomplete must apply the same related-field IAM masking as the
        # list endpoint: the nested folder representation must be identical
        # for the same user + object (masked to {} when unviewable, populated
        # otherwise) — never richer via autocomplete.
        from test_utils import EndpointTestsUtils

        Threat.objects.create(
            name="Published threat",
            folder=Folder.get_root_folder(),
        )
        scoped_client, _, _ = EndpointTestsUtils.get_test_client_and_folder(
            authenticated_client, "BI-UG-AUD", "test"
        )

        list_resp = scoped_client.get(reverse("threats-list"))
        auto_resp = scoped_client.get(reverse("threats-autocomplete"))
        assert list_resp.status_code == status.HTTP_200_OK
        assert auto_resp.status_code == status.HTTP_200_OK

        def folder_of(resp):
            row = next(r for r in _rows(resp) if r.get("name") == "Published threat")
            return row["folder"]

        assert folder_of(auto_resp) == folder_of(list_resp)

    def test_user_group_autocomplete_honors_search(self, authenticated_client):
        # UserGroupViewSet has no SearchFilter: search is implemented by the
        # in-memory UserGroupFilter, which must apply to autocomplete exactly
        # like list — otherwise lazy pickers ignore the typed term.
        root = Folder.get_root_folder()
        UserGroup.objects.create(name="Blue Team", folder=root)
        UserGroup.objects.create(name="Red Team", folder=root)

        response = authenticated_client.get(
            reverse("user-groups-autocomplete"), {"search": "blue"}
        )

        assert response.status_code == status.HTTP_200_OK
        labels = [r["str"] for r in _rows(response)]
        assert any("Blue Team" in label for label in labels)
        assert not any("Red Team" in label for label in labels)

    def test_user_group_autocomplete_id_hydration(self, authenticated_client):
        # ?id= hydration must keep working now that the in-memory filter runs
        # on the autocomplete action (it turns the queryset into a list).
        root = Folder.get_root_folder()
        target = UserGroup.objects.create(name="Hydrate Me", folder=root)
        UserGroup.objects.create(name="Not Me", folder=root)

        response = authenticated_client.get(
            reverse("user-groups-autocomplete"), {"id": str(target.id)}
        )

        assert response.status_code == status.HTTP_200_OK
        assert [r["id"] for r in _rows(response)] == [str(target.id)]


def _query_count(client, url, params):
    with CaptureQueriesContext(connection) as ctx:
        response = client.get(url, params)
    assert response.status_code == status.HTTP_200_OK
    return len(ctx.captured_queries)


@pytest.mark.django_db
class TestLightweightAutocompletePayloads:
    """Pickers badge and prefix options from these payloads, and lazy pages of
    up to lazyLimit rows must not cost a query per row."""

    def test_applied_control_payload_carries_category_label(self, authenticated_client):
        AppliedControl.objects.create(
            name="Firewall", category="technical", folder=Folder.get_root_folder()
        )

        response = authenticated_client.get(reverse("applied-controls-autocomplete"))

        row = next(r for r in _rows(response) if r["name"] == "Firewall")
        assert row["category"] == "Technical"

    def test_reference_control_payload_carries_category(self, authenticated_client):
        ReferenceControl.objects.create(
            name="MFA", category="technical", folder=Folder.get_root_folder()
        )

        response = authenticated_client.get(reverse("reference-controls-autocomplete"))

        row = next(r for r in _rows(response) if r["name"] == "MFA")
        assert row["category"] == "technical"

    def test_solution_folder_is_the_provider_entity_folder(self, authenticated_client):
        domain = Folder.objects.create(
            name="Vendors", content_type=Folder.ContentType.DOMAIN
        )
        provider = Entity.objects.create(name="Acme", folder=domain)
        Solution.objects.create(name="Acme SaaS", provider_entity=provider)

        response = authenticated_client.get(reverse("solutions-autocomplete"))

        row = next(r for r in _rows(response) if r["name"] == "Acme SaaS")
        assert str(row["folder"]["id"]) == str(domain.id)

    def test_filtering_label_payload_carries_label(self, authenticated_client):
        FilteringLabel.objects.create(label="pci", folder=Folder.get_root_folder())

        response = authenticated_client.get(
            reverse("filtering-labels-autocomplete"), {"search": "pci"}
        )

        assert response.status_code == status.HTTP_200_OK
        assert [r["label"] for r in _rows(response)] == ["pci"]

    def test_actor_payload_carries_type(self, authenticated_client):
        response = authenticated_client.get(reverse("actors-autocomplete"))

        rows = _rows(response)
        assert rows
        assert {r["type"] for r in rows} <= {"user", "team", "entity"}

    def test_folder_paths_computed_only_for_payloads_with_a_path(
        self, authenticated_client, monkeypatch
    ):
        """Precomputing paths reads the whole Folder table: pickers whose rows
        show no path, such as actors, must not pay it on every keystroke."""
        from core.views import base as views

        computed = []
        compute = views.get_optimized_object_data

        def counted(objects):
            computed.append(1)
            return compute(objects)

        monkeypatch.setattr(views, "get_optimized_object_data", counted)

        authenticated_client.get(reverse("actors-autocomplete"))
        assert computed == []

        authenticated_client.get(reverse("user-groups-autocomplete"))
        assert computed == [1]

    def test_vulnerability_payload_is_label_only(self, authenticated_client):
        root = Folder.get_root_folder()
        Vulnerability.objects.create(name="Log4Shell", ref_id="V-1", folder=root)

        response = authenticated_client.get(reverse("vulnerabilities-autocomplete"))

        row = next(r for r in _rows(response) if r["name"] == "Log4Shell")
        assert set(row) == {"id", "name", "ref_id", "folder", "str"}
        assert row["ref_id"] == "V-1"
        assert row["folder"]["str"] == str(root)

    def test_risk_scenario_payload_carries_risk_assessment(self, authenticated_client):
        root = Folder.get_root_folder()
        ra = RiskAssessment.objects.create(
            name="RA",
            folder=root,
            risk_matrix=RiskMatrix.objects.create(
                name="m", folder=root, json_definition="{}"
            ),
        )
        RiskScenario.objects.create(name="Outage", folder=root, risk_assessment=ra)

        response = authenticated_client.get(reverse("risk-scenarios-autocomplete"))

        row = next(r for r in _rows(response) if r["name"] == "Outage")
        assert str(row["risk_assessment"]["id"]) == str(ra.id)
        assert row["risk_assessment"]["str"] == str(ra)

    @pytest.mark.parametrize("url_name", ["vulnerabilities", "risk-scenarios"])
    def test_query_count_does_not_grow_with_page_size(
        self, authenticated_client, url_name
    ):
        root = Folder.get_root_folder()
        if url_name == "vulnerabilities":
            for i in range(12):
                Vulnerability.objects.create(name=f"v{i}", folder=root)
        else:
            ra = RiskAssessment.objects.create(
                name="RA",
                folder=root,
                risk_matrix=RiskMatrix.objects.create(
                    name="m", folder=root, json_definition="{}"
                ),
            )
            for i in range(12):
                RiskScenario.objects.create(
                    name=f"s{i}", folder=root, risk_assessment=ra
                )
        url = reverse(f"{url_name}-autocomplete")
        # Warm per-process caches (root folder, content types) off the count.
        _query_count(authenticated_client, url, {"limit": 1})

        small = _query_count(authenticated_client, url, {"limit": 2})
        large = _query_count(authenticated_client, url, {"limit": 12})

        assert large == small


@pytest.mark.django_db
class TestOptimizedObjectData:
    def test_paths_read_only_the_needed_folders(self):
        """Folder paths come from the objects' folders and their ancestors,
        not from the whole Folder table."""
        from core.views import get_optimized_object_data
        from django.db.models.signals import post_init

        root = Folder.get_root_folder()
        domain = Folder.objects.create(
            name="Paths A", parent_folder=root, content_type=Folder.ContentType.DOMAIN
        )
        subdomain = Folder.objects.create(
            name="Paths B",
            parent_folder=domain,
            content_type=Folder.ContentType.DOMAIN,
        )
        for i in range(3):
            Folder.objects.create(
                name=f"Unrelated {i}",
                parent_folder=root,
                content_type=Folder.ContentType.DOMAIN,
            )
        threat = Threat.objects.create(name="Nested", folder=subdomain)
        loaded = []

        def record(sender, instance, **kwargs):
            loaded.append(instance.id)

        post_init.connect(record, sender=Folder)
        try:
            data = get_optimized_object_data([threat])
        finally:
            post_init.disconnect(record, sender=Folder)

        assert [p["id"] for p in data["paths"][threat.id]] == [domain.id, subdomain.id]
        assert set(loaded) == {root.id, domain.id, subdomain.id}
