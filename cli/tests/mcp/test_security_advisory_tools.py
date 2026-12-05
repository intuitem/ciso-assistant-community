"""Unit tests for the MCP security advisory tools and the advisory link on the
vulnerability tools.

Network calls and resolvers are mocked at their import sites.
"""

import sys
from pathlib import Path
from unittest.mock import patch

import pytest

sys.path.insert(0, str(Path(__file__).parents[2]))

from ca_mcp import resolvers  # noqa: E402
from ca_mcp.tools import (  # noqa: E402
    generic_tools,
    read_tools,
    update_tools,
    write_tools,
)
from tests.mcp.helpers import (  # noqa: E402
    UUID_A,
    UUID_B,
    UUID_C,
    _response,
    run,
)

GLOBAL = "99999999-9999-9999-9999-999999999999"
ENRICH_PATH = f"/security-advisories/{UUID_A}/enrich/"


def _posts(*responses):
    """make_post_request returning each response in turn (or raising it)."""
    return patch.object(write_tools, "make_post_request", side_effect=list(responses))


def _created(ref_id="CVE-2026-1234"):
    return _response(201, {"id": UUID_A, "ref_id": ref_id, "name": ref_id})


def _assert_asks_the_user(result):
    assert "NVD/EUVD enrichment unavailable" in result
    assert "ask whether they want you" in result
    assert "update_security_advisory" in result
    assert "Do not fill them without the user's explicit consent" in result


# ---------------------------------------------------------------------------
# Resolver
# ---------------------------------------------------------------------------


class TestResolveSecurityAdvisoryId:
    def test_uuid_is_passed_through(self):
        with patch.object(resolvers, "fetch_all_results") as fetch:
            assert resolvers.resolve_security_advisory_id(UUID_A) == UUID_A
        fetch.assert_not_called()

    def test_matches_ref_id_exactly_case_insensitive(self):
        results = [
            {"id": UUID_B, "ref_id": "CVE-2021-44228X", "name": "other"},
            {"id": UUID_A, "ref_id": "CVE-2021-44228", "name": "Log4Shell"},
        ]
        with patch.object(
            resolvers, "fetch_all_results", return_value=(results, None)
        ) as fetch:
            resolved = resolvers.resolve_security_advisory_id("cve-2021-44228")
        assert resolved == UUID_A
        assert fetch.call_args.args[0] == "/security-advisories/"
        assert fetch.call_args.kwargs["params"] == {"search": "cve-2021-44228"}

    def test_falls_back_to_name(self):
        results = [{"id": UUID_C, "ref_id": "CVE-2021-44228", "name": "Log4Shell"}]
        with patch.object(resolvers, "fetch_all_results", return_value=(results, None)):
            assert resolvers.resolve_security_advisory_id("Log4Shell") == UUID_C

    @pytest.mark.parametrize("ref", ["INTERNAL-A", "log4shell", "CVE-INTERNAL-A"])
    def test_a_case_only_variant_of_a_custom_reference_is_not_matched(self, ref):
        results = [
            {"id": UUID_A, "ref_id": "INTERNAL-a", "name": "Log4Shell"},
            {"id": UUID_B, "ref_id": "CVE-INTERNAL-a", "name": "custom"},
        ]
        with (
            patch.object(resolvers, "fetch_all_results", return_value=(results, None)),
            pytest.raises(ValueError, match="not found"),
        ):
            resolvers.resolve_security_advisory_id(ref)

    @pytest.mark.parametrize(
        "ref,stored",
        [
            ("cve-2021-44228", "CVE-2021-44228"),
            ("euvd-2025-12345", "EUVD-2025-12345"),
            ("ghsa-JFH8-C2JP-5V3Q", "GHSA-jfh8-c2jp-5v3q"),
        ],
    )
    def test_a_public_identifier_ignores_case(self, ref, stored):
        results = [{"id": UUID_A, "ref_id": stored, "name": "x"}]
        with patch.object(resolvers, "fetch_all_results", return_value=(results, None)):
            assert resolvers.resolve_security_advisory_id(ref) == UUID_A

    def test_an_exact_match_wins_over_a_case_variant(self):
        results = [
            {"id": UUID_A, "ref_id": "cve-2021-44228", "name": "lower"},
            {"id": UUID_B, "ref_id": "CVE-2021-44228", "name": "upper"},
        ]
        with patch.object(resolvers, "fetch_all_results", return_value=(results, None)):
            assert resolvers.resolve_security_advisory_id("CVE-2021-44228") == UUID_B

    def test_not_found(self):
        results = [{"id": UUID_A, "ref_id": "CVE-2021-442", "name": "x"}]
        with (
            patch.object(resolvers, "fetch_all_results", return_value=(results, None)),
            pytest.raises(ValueError, match="not found"),
        ):
            resolvers.resolve_security_advisory_id("CVE-2021-44228")

    def test_ambiguous(self):
        results = [
            {"id": UUID_A, "ref_id": "CVE-1", "name": "dup"},
            {"id": UUID_B, "ref_id": "CVE-2", "name": "dup"},
        ]
        with (
            patch.object(resolvers, "fetch_all_results", return_value=(results, None)),
            pytest.raises(ValueError, match="Ambiguous"),
        ):
            resolvers.resolve_security_advisory_id("dup")


# ---------------------------------------------------------------------------
# Read
# ---------------------------------------------------------------------------


class TestGetSecurityAdvisories:
    def test_lists_with_filters(self):
        data = {
            "count": 1,
            "results": [
                {
                    "id": UUID_A,
                    "ref_id": "CVE-2021-44228",
                    "name": "Log4Shell",
                    "source": "CVE",
                    "cvss_base_score": "10.0",
                    "epss_score": "0.9446",
                    "is_actively_exploited": True,
                    "exploited_date_added": "2021-12-10",
                    "published_date": "2021-12-10",
                    "folder": {"str": "Global"},
                }
            ],
        }
        with patch.object(
            read_tools, "make_get_request", return_value=_response(200, data)
        ) as get:
            result = run(
                read_tools.get_security_advisories(source="CVE", search="log4j")
            )
        assert get.call_args.args[0] == "/security-advisories/"
        assert get.call_args.kwargs["params"] == {"source": "CVE", "search": "log4j"}
        assert "|Ref ID|Name|Source|CVSS|EPSS|Exploited|Published|Folder|" in result
        assert (
            f"|{UUID_A}|CVE-2021-44228|Log4Shell|CVE|10.0|0.9446"
            "|Yes (since 2021-12-10)|2021-12-10|Global|" in result
        )

    def test_source_is_canonicalised(self):
        with patch.object(
            read_tools, "make_get_request", return_value=_response(200, {"results": []})
        ) as get:
            run(read_tools.get_security_advisories(source="cve"))
        assert get.call_args.kwargs["params"] == {"source": "CVE"}

    def test_invalid_source_makes_no_call(self):
        with patch.object(read_tools, "make_get_request") as get:
            result = run(read_tools.get_security_advisories(source="nvd"))
        get.assert_not_called()
        assert result.startswith("Error: invalid source 'nvd'")


class TestGetSecurityAdvisory:
    def test_detail_with_linked_vulnerabilities(self):
        advisory = {
            "id": UUID_A,
            "ref_id": "CVE-2021-44228",
            "name": "Log4Shell",
            "source": "CVE",
            "cvss_base_score": "10.0",
            "aliases": [{"str": "GHSA: GHSA-jfh8-c2jp-5v3q"}],
            "references": [{"str": "https://nvd.nist.gov/x", "source": "NVD"}],
            "folder": {"str": "Global"},
            "filtering_labels": [{"id": UUID_C, "str": "internet-facing"}],
            "provider": "NVD",
            "annotation": "Patched upstream in 2.17",
        }
        vulns = {"count": 150, "results": [{"id": UUID_B, "name": "Log4j on web01"}]}

        def fake_get(endpoint, params=None):
            if endpoint == f"/security-advisories/{UUID_A}/":
                return _response(200, advisory)
            assert endpoint == "/vulnerabilities/"
            assert params == {"security_advisories": UUID_A}
            return _response(200, vulns)

        with (
            patch.object(
                resolvers, "resolve_security_advisory_id", return_value=UUID_A
            ),
            patch.object(read_tools, "make_get_request", side_effect=fake_get),
        ):
            result = run(read_tools.get_security_advisory("CVE-2021-44228"))

        assert "**CVSS base score:** 10.0" in result
        assert "GHSA: GHSA-jfh8-c2jp-5v3q" in result
        assert "https://nvd.nist.gov/x (NVD)" in result
        assert f"Log4j on web01 (ID: {UUID_B})" in result
        assert "**Labels:** internet-facing" in result
        assert "**Provider:** NVD" in result
        assert "**Annotation:** Patched upstream in 2.17" in result
        assert (
            "(showing 1 of 150; use get_vulnerabilities"
            f"(security_advisory='{UUID_A}', offset=...) to list the rest)" in result
        )

    @pytest.mark.parametrize(
        "linked,shown",
        [
            (ConnectionError("network down"), "could not be retrieved (network down)"),
            (_response(500, text="boom"), "could not be retrieved (HTTP 500)"),
        ],
        ids=["raises", "http-error"],
    )
    def test_a_failed_linked_lookup_keeps_the_details(self, linked, shown):
        advisory = {"id": UUID_A, "ref_id": "CVE-2021-44228", "cvss_base_score": "10.0"}

        def fake_get(endpoint, params=None):
            if endpoint == f"/security-advisories/{UUID_A}/":
                return _response(200, advisory)
            if isinstance(linked, Exception):
                raise linked
            return linked

        with (
            patch.object(
                resolvers, "resolve_security_advisory_id", return_value=UUID_A
            ),
            patch.object(read_tools, "make_get_request", side_effect=fake_get),
        ):
            result = run(read_tools.get_security_advisory("CVE-2021-44228"))

        assert "**CVSS base score:** 10.0" in result
        assert f"**Linked vulnerabilities:** {shown}" in result


# ---------------------------------------------------------------------------
# Create (+ enrich)
# ---------------------------------------------------------------------------


class TestCreateSecurityAdvisory:
    def test_creates_in_the_global_folder_without_enrich(self):
        with (
            _posts(_created()) as post,
            patch.object(write_tools, "GLOBAL_FOLDER_ID", GLOBAL),
            patch.object(write_tools, "resolve_folder_id", side_effect=lambda f: f),
        ):
            result = run(
                write_tools.create_security_advisory(
                    ref_id="CVE-2026-1234",
                    name="Test CVE",
                    cvss_base_score=9.8,
                    source="CVE",
                    enrich=False,
                )
            )
        assert result == f"Created security advisory: CVE-2026-1234 (ID: {UUID_A})"
        assert post.call_count == 1
        endpoint, payload = post.call_args.args
        assert endpoint == "/security-advisories/"
        assert payload == {
            "ref_id": "CVE-2026-1234",
            "name": "Test CVE",
            "source": "CVE",
            "cvss_base_score": 9.8,
            "folder": GLOBAL,
        }

    def test_invalid_source_makes_no_call(self):
        with patch.object(write_tools, "make_post_request") as post:
            result = run(
                write_tools.create_security_advisory(ref_id="CVE-1", source="NVD")
            )
        post.assert_not_called()
        assert result.startswith("Error: invalid source 'NVD'")
        for choice in ("CVE", "EUVD", "GHSA", "other"):
            assert choice in result

    def test_source_is_case_insensitive(self):
        with _posts(_created("GHSA-1")) as post:
            run(write_tools.create_security_advisory(ref_id="GHSA-1", source="ghsa"))
        assert post.call_args.args[1]["source"] == "GHSA"

    def test_enriches_a_cve_after_creation(self):
        enriched = _response(
            200,
            {
                "detail": "Enriched 2 fields",
                "updated": ["description", "cvss_base_score"],
            },
        )
        with _posts(_created("CVE-2021-44228"), enriched) as post:
            result = run(write_tools.create_security_advisory(ref_id="CVE-2021-44228"))
        assert [c.args[0] for c in post.call_args_list] == [
            "/security-advisories/",
            ENRICH_PATH,
        ]
        assert "Created security advisory: CVE-2021-44228" in result
        assert "Enriched from NVD/EUVD: description, cvss_base_score" in result

    def test_no_enrichment_without_the_update_action(self):
        with (
            _posts(_created()) as post,
            patch.object(write_tools.actions, "allows", return_value=False) as allows,
        ):
            result = run(write_tools.create_security_advisory(ref_id="CVE-2026-1234"))
        allows.assert_called_once_with(write_tools.actions.UPDATE)
        assert post.call_count == 1
        assert result.startswith(
            f"Created security advisory: CVE-2026-1234 (ID: {UUID_A})"
        )
        assert "enrichment skipped" in result

    def test_lower_case_cve_id_is_upper_cased(self):
        ok = _response(200, {"updated": ["description"]})
        with _posts(_created("CVE-2021-44228"), ok) as post:
            run(write_tools.create_security_advisory(ref_id=" cve-2021-44228"))
        payload = post.call_args_list[0].args[1]
        assert payload["ref_id"] == "CVE-2021-44228"
        assert payload["name"] == "CVE-2021-44228"
        assert post.call_args_list[1].args[0] == ENRICH_PATH

    def test_a_custom_reference_with_a_public_prefix_is_kept_as_is(self):
        with _posts(_created("cve-internal-a")) as post:
            run(write_tools.create_security_advisory(ref_id="cve-internal-a"))
        assert post.call_count == 1  # not an NVD id: no enrichment
        payload = post.call_args.args[1]
        assert payload["ref_id"] == "cve-internal-a"
        assert "source" not in payload

    def test_a_ghsa_id_defaults_to_the_ghsa_source(self):
        with _posts(_created("GHSA-jfh8-c2jp-5v3q")) as post:
            run(write_tools.create_security_advisory(ref_id="GHSA-jfh8-c2jp-5v3q"))
        assert post.call_count == 1
        assert post.call_args.args[1]["source"] == "GHSA"

    @pytest.mark.parametrize(
        "ref_id,source,expected",
        [("CVE-2021-44228", "EUVD", "CVE"), ("EUVD-2025-1", "CVE", "EUVD")],
    )
    def test_a_source_contradicting_the_id_is_refused_before_creation(
        self, ref_id, source, expected
    ):
        with patch.object(write_tools, "make_post_request") as post:
            result = run(
                write_tools.create_security_advisory(ref_id=ref_id, source=source)
            )
        post.assert_not_called()
        assert result.startswith(f"Error: source '{source}' does not match")
        assert f"source='{expected}'" in result

    def test_a_contradicting_source_is_kept_without_enrichment(self):
        with _posts(_created()) as post:
            run(
                write_tools.create_security_advisory(
                    ref_id="CVE-2026-1234", source="EUVD", enrich=False
                )
            )
        assert post.call_count == 1
        assert post.call_args.args[1]["source"] == "EUVD"

    @pytest.mark.parametrize(
        "kwargs,error",
        [
            ({"aliases": [{"str": "GHSA: GHSA-1"}]}, "invalid alias"),
            ({"aliases": [{"source": "GHSA"}]}, "invalid alias"),
            ({"references": [{"str": "https://x"}]}, "invalid reference"),
            ({"references": ["https://x"]}, "invalid reference"),
        ],
    )
    def test_read_back_alias_and_reference_shapes_are_refused(self, kwargs, error):
        with patch.object(write_tools, "make_post_request") as post:
            result = run(write_tools.create_security_advisory(ref_id="X-1", **kwargs))
        post.assert_not_called()
        assert result.startswith(f"Error: {error}")

    def test_euvd_ref_id_defaults_to_the_euvd_source(self):
        ok = _response(200, {"updated": ["description"]})
        with _posts(_created("EUVD-2025-1"), ok) as post:
            run(write_tools.create_security_advisory(ref_id="EUVD-2025-1"))
        assert post.call_args_list[0].args[1]["source"] == "EUVD"
        assert post.call_args_list[1].args[0] == ENRICH_PATH

    @pytest.mark.parametrize(
        "kwargs", [{"ref_id": "INTERNAL-1"}, {"ref_id": "CVE-1", "enrich": False}]
    )
    def test_no_enrich_call(self, kwargs):
        with _posts(_created(kwargs["ref_id"])) as post:
            result = run(write_tools.create_security_advisory(**kwargs))
        assert post.call_count == 1
        assert "enrichment" not in result

    @pytest.mark.parametrize(
        "enrich_response,reason",
        [
            (_response(502, text='{"error": "Failed to fetch data from NVD"}'), "502"),
            (_response(400, text='{"error": "CVE ref_id must start"}'), "400"),
            (
                _response(200, {"detail": "No enrichment data found", "updated": []}),
                "No enrichment data found",
            ),
            (ConnectionError("network down"), "network down"),
        ],
        ids=["502", "400", "no-data", "network"],
    )
    def test_enrichment_unavailable_keeps_the_advisory_and_asks(
        self, enrich_response, reason
    ):
        with _posts(_created(), enrich_response) as post:
            result = run(write_tools.create_security_advisory(ref_id="CVE-2026-1234"))
        assert [c.args[0] for c in post.call_args_list] == [
            "/security-advisories/",
            ENRICH_PATH,
        ]
        assert result.startswith(
            f"Created security advisory: CVE-2026-1234 (ID: {UUID_A})"
        )
        assert reason in result
        _assert_asks_the_user(result)

    def test_backend_error_is_returned_as_is(self):
        with _posts(_response(400, text='{"ref_id": ["already exists"]}')) as post:
            result = run(write_tools.create_security_advisory(ref_id="CVE-1"))
        assert post.call_count == 1
        assert result == (
            'Error creating security advisory: 400 - {"ref_id": ["already exists"]}'
        )


# ---------------------------------------------------------------------------
# Update / enrich / delete
# ---------------------------------------------------------------------------


class TestUpdateSecurityAdvisory:
    def test_sends_only_provided_fields(self):
        with (
            patch.object(
                resolvers, "resolve_security_advisory_id", return_value=UUID_A
            ),
            patch.object(
                update_tools,
                "make_patch_request",
                return_value=_response(200, {"id": UUID_A, "ref_id": "CVE-1"}),
            ) as patch_req,
        ):
            result = run(
                update_tools.update_security_advisory("CVE-1", cvss_base_score=7.5)
            )
        assert patch_req.call_args.args == (
            f"/security-advisories/{UUID_A}/",
            {"cvss_base_score": 7.5},
        )
        assert result == f"Updated security advisory: CVE-1 (ID: {UUID_A})"

    @pytest.mark.parametrize(
        "given,sent",
        [
            (" cve-2021-44228 ", "CVE-2021-44228"),
            ("euvd-2025-1", "EUVD-2025-1"),
            ("internal-a", "internal-a"),
            ("cve-internal-a", "cve-internal-a"),
            ("ghsa-JFH8-C2JP-5V3Q", "GHSA-jfh8-c2jp-5v3q"),
        ],
    )
    def test_a_public_ref_id_is_upper_cased(self, given, sent):
        with (
            patch.object(
                resolvers, "resolve_security_advisory_id", return_value=UUID_A
            ),
            patch.object(
                update_tools,
                "make_patch_request",
                return_value=_response(200, {"id": UUID_A, "ref_id": sent}),
            ) as patch_req,
        ):
            run(update_tools.update_security_advisory(UUID_A, ref_id=given))
        assert patch_req.call_args.args[1] == {"ref_id": sent}

    def test_a_read_back_alias_is_refused_on_update(self):
        with patch.object(update_tools, "make_patch_request") as patch_req:
            result = run(
                update_tools.update_security_advisory(
                    UUID_A, aliases=[{"str": "GHSA: GHSA-1"}]
                )
            )
        patch_req.assert_not_called()
        assert result.startswith("Error: invalid alias")

    def test_nothing_to_update_makes_no_call(self):
        with (
            patch.object(resolvers, "resolve_security_advisory_id") as resolve,
            patch.object(update_tools, "make_patch_request") as patch_req,
        ):
            result = run(update_tools.update_security_advisory("CVE-1"))
        assert result == "Error: No fields provided to update"
        resolve.assert_not_called()
        patch_req.assert_not_called()

    def test_invalid_source_makes_no_call(self):
        with patch.object(update_tools, "make_patch_request") as patch_req:
            result = run(update_tools.update_security_advisory("CVE-1", source="NVD"))
        patch_req.assert_not_called()
        assert result.startswith("Error: invalid source 'NVD'")

    def test_library_advisory_backend_refusal_is_returned(self):
        with (
            patch.object(
                resolvers, "resolve_security_advisory_id", return_value=UUID_A
            ),
            patch.object(
                update_tools,
                "make_patch_request",
                return_value=_response(403, text="library object"),
            ),
        ):
            result = run(update_tools.update_security_advisory("CVE-1", name="x"))
        assert result == "Error updating security advisory: 403 - library object"


class TestEnrichSecurityAdvisory:
    def test_lists_enriched_fields(self):
        with (
            patch.object(
                resolvers, "resolve_security_advisory_id", return_value=UUID_A
            ),
            _posts(_response(200, {"updated": ["cvss_vector", "epss_score"]})) as post,
        ):
            result = run(update_tools.enrich_security_advisory("CVE-2021-44228"))
        assert post.call_args.args[0] == ENRICH_PATH
        assert "Enriched from NVD/EUVD: cvss_vector, epss_score" in result
        assert "unavailable" not in result

    @pytest.mark.parametrize(
        "enrich_response,reason",
        [
            (_response(502, text="Failed to fetch data from NVD"), "502"),
            (
                _response(200, {"detail": "No enrichment data found", "updated": []}),
                "No enrichment data found",
            ),
            (TimeoutError("timed out"), "timed out"),
        ],
        ids=["502", "no-data", "exception"],
    )
    def test_unavailable_asks_the_user(self, enrich_response, reason):
        with (
            patch.object(
                resolvers, "resolve_security_advisory_id", return_value=UUID_A
            ),
            _posts(enrich_response),
        ):
            result = run(update_tools.enrich_security_advisory("CVE-2021-44228"))
        assert reason in result
        _assert_asks_the_user(result)

    def test_nothing_new_is_up_to_date(self):
        with (
            patch.object(
                resolvers, "resolve_security_advisory_id", return_value=UUID_A
            ),
            _posts(_response(200, {"detail": "Enriched 0 fields", "updated": []})),
        ):
            result = run(update_tools.enrich_security_advisory("CVE-2021-44228"))
        assert "Already up to date: NVD/EUVD had nothing new to fill" in result
        assert "unavailable" not in result
        assert "ACTION REQUIRED" not in result

    def test_resolver_error_is_returned(self):
        with patch.object(
            resolvers,
            "resolve_security_advisory_id",
            side_effect=ValueError("Security advisory 'x' not found"),
        ):
            result = run(update_tools.enrich_security_advisory("x"))
        assert result == (
            "Error in enrich_security_advisory: Security advisory 'x' not found"
        )


class TestDeleteSecurityAdvisory:
    def test_deletes(self):
        with (
            patch.object(
                resolvers, "resolve_security_advisory_id", return_value=UUID_A
            ),
            patch.object(
                update_tools, "make_delete_request", return_value=_response(204)
            ) as delete,
        ):
            result = run(update_tools.delete_security_advisory("CVE-1"))
        assert delete.call_args.args[0] == f"/security-advisories/{UUID_A}/"
        assert result == f"Deleted security advisory (ID: {UUID_A})"


# ---------------------------------------------------------------------------
# Vulnerability link, registry, actions
# ---------------------------------------------------------------------------


class TestVulnerabilityLink:
    def test_create_vulnerability_links_advisories(self):
        with (
            patch.object(
                write_tools,
                "make_post_request",
                return_value=_response(201, {"id": UUID_B, "name": "Log4j"}),
            ) as post,
            patch.object(write_tools, "GLOBAL_FOLDER_ID", None),
            patch.object(
                resolvers,
                "resolve_security_advisory_id",
                side_effect=lambda v: f"sa-{v}",
            ),
        ):
            run(
                write_tools.create_vulnerability(
                    name="Log4j", security_advisories=["CVE-2021-44228"]
                )
            )
        assert post.call_args.args[1]["security_advisories"] == ["sa-CVE-2021-44228"]

    def test_update_vulnerability_links_advisories(self):
        with (
            patch.object(resolvers, "resolve_vulnerability_id", return_value=UUID_B),
            patch.object(
                resolvers,
                "resolve_security_advisory_id",
                side_effect=lambda v: f"sa-{v}",
            ),
            patch.object(
                update_tools,
                "make_patch_request",
                return_value=_response(200, {"id": UUID_B, "name": "Log4j"}),
            ) as patch_req,
        ):
            run(
                update_tools.update_vulnerability(
                    UUID_B, security_advisories=["CVE-2021-44228"]
                )
            )
        assert patch_req.call_args.args[1] == {
            "security_advisories": ["sa-CVE-2021-44228"]
        }

    def test_resolver_error_is_returned(self):
        with (
            patch.object(write_tools, "make_post_request") as post,
            patch.object(write_tools, "GLOBAL_FOLDER_ID", None),
            patch.object(
                resolvers,
                "resolve_security_advisory_id",
                side_effect=ValueError("Security advisory 'CVE-0' not found"),
            ),
        ):
            result = run(
                write_tools.create_vulnerability(
                    name="x", security_advisories=["CVE-0"]
                )
            )
        post.assert_not_called()
        assert "Security advisory 'CVE-0' not found" in result


def test_generic_registry_lists_security_advisories():
    assert generic_tools.OBJECTS["security_advisories"] == "security-advisories"


def test_tool_actions():
    from ca_mcp import actions, server

    assert server.needed_actions("get_security_advisories") == {actions.READ}
    assert server.needed_actions("get_security_advisory") == {actions.READ}
    assert server.needed_actions("create_security_advisory") == {actions.CREATE}
    assert server.needed_actions("update_security_advisory") == {actions.UPDATE}
    assert server.needed_actions("enrich_security_advisory") == {
        actions.UPDATE,
        actions.CREATE,
    }
    assert server.needed_actions("delete_security_advisory") == {actions.DELETE}


@pytest.mark.parametrize(
    "name,read_only,destructive,idempotent",
    [
        ("get_security_advisories", True, False, True),
        ("get_security_advisory", True, False, True),
        ("create_security_advisory", False, False, False),
        ("update_security_advisory", False, True, True),
        ("enrich_security_advisory", False, True, True),
        ("delete_security_advisory", False, True, True),
    ],
)
def test_tool_annotations(name, read_only, destructive, idempotent):
    from ca_mcp import server

    tool = next(t for t in server.READ_TOOLS + server.WRITE_TOOLS if t.__name__ == name)
    hints = server._annotations(tool, tool in server.READ_TOOLS)
    assert hints.read_only_hint is read_only
    assert hints.destructive_hint is destructive
    assert hints.idempotent_hint is idempotent


@pytest.mark.parametrize(
    "token,allowed",
    [
        (None, True),
        (type("T", (), {"claims": {"actions": ["create", "update"]}})(), True),
        (type("T", (), {"claims": {"actions": ["create"]}})(), False),
    ],
    ids=["local", "granted", "not-granted"],
)
def test_allows_restricts_only_token_connections(token, allowed):
    from ca_mcp import actions

    with patch(
        "mcp.server.auth.middleware.auth_context.get_access_token", return_value=token
    ):
        assert actions.allows(actions.UPDATE) is allowed


def test_get_vulnerabilities_filters_by_advisory():
    with (
        patch.object(resolvers, "resolve_security_advisory_id", return_value=UUID_A),
        patch.object(
            read_tools, "make_get_request", return_value=_response(200, {"results": []})
        ) as get,
    ):
        run(read_tools.get_vulnerabilities(security_advisory="CVE-2021-44228"))
    assert get.call_args.kwargs["params"] == {"security_advisories": UUID_A}
