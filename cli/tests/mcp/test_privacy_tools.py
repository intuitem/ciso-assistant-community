"""Unit tests for the MCP privacy write tools: processings, purposes, personal
data and data subjects. Network calls and resolvers are mocked."""

import sys
from pathlib import Path
from unittest.mock import patch

import pytest

sys.path.insert(0, str(Path(__file__).parents[2]))

from ca_mcp import resolvers, server  # noqa: E402
from ca_mcp.tools import privacy_tools  # noqa: E402
from tests.mcp.helpers import (  # noqa: E402
    UUID_A,
    UUID_B,
    UUID_C,
    UUID_F,
    _response,
    _router,
    run,
)

KINDS = ("processing", "purpose", "personal_data", "data_subject")


@pytest.fixture
def post():
    with patch.object(
        privacy_tools, "make_post_request", return_value=_response(201, {"id": UUID_B})
    ) as mocked:
        yield mocked


@pytest.fixture
def patch_request():
    with patch.object(
        privacy_tools, "make_patch_request", return_value=_response(200, {"id": UUID_B})
    ) as mocked:
        yield mocked


@pytest.fixture
def terms():
    rows = [{"id": UUID_C, "name": "privacy_email", "translated_name": "Email Address"}]
    fake = _router({"/terminologies/": rows})
    with patch.object(resolvers, "fetch_all_results", side_effect=fake):
        yield fake


def test_tools_are_registered_with_their_action():
    for kind in KINDS:
        assert server.TOOL_ACTIONS[f"create_{kind}"] == "create"
        assert server.TOOL_ACTIONS[f"update_{kind}"] == "update"


class TestResolveProcessing:
    ROWS = [
        {"id": UUID_A, "name": "Payroll", "ref_id": "PRC-1", "folder": {"str": "HR"}},
        {"id": UUID_B, "name": "Payroll archive", "ref_id": "PRC-10"},
    ]

    @pytest.mark.parametrize("ref", ["Payroll", "PRC-1"])
    def test_exact_match_among_search_hits(self, ref):
        fake = _router({"/privacy/processings/": self.ROWS})
        with patch.object(resolvers, "fetch_all_results", side_effect=fake):
            assert resolvers.resolve_processing_id(ref) == UUID_A
        assert fake.calls == [("/privacy/processings/", {"search": ref})]

    def test_a_single_near_match_is_not_used(self):
        fake = _router({"/privacy/processings/": self.ROWS[1:]})
        with (
            patch.object(resolvers, "fetch_all_results", side_effect=fake),
            pytest.raises(ValueError, match="not found"),
        ):
            resolvers.resolve_processing_id("Payroll")

    def test_ambiguous_is_refused_with_the_domains(self):
        rows = [self.ROWS[0], {**self.ROWS[0], "id": UUID_C, "folder": {"str": "FR"}}]
        fake = _router({"/privacy/processings/": rows})
        with (
            patch.object(resolvers, "fetch_all_results", side_effect=fake),
            pytest.raises(ValueError, match="Ambiguous.*HR.*FR"),
        ):
            resolvers.resolve_processing_id("Payroll")

    def test_empty_is_refused(self):
        with pytest.raises(ValueError, match="empty"):
            resolvers.resolve_processing_id(" ")


class TestCreate:
    def test_processing_sends_only_what_is_given(self, post):
        run(privacy_tools.create_processing("Payroll", UUID_F))
        post.assert_called_once_with(
            "/privacy/processings/", {"name": "Payroll", "folder": UUID_F}
        )

    def test_controllers_dropped_by_the_backend_are_reported(self, post):
        post.return_value = _response(201, {"id": UUID_B, "controllers": []})
        answer = run(
            privacy_tools.create_processing("Payroll", UUID_F, controllers=[UUID_A])
        )
        assert "Not saved: controllers" in answer

        post.return_value = _response(201, {"id": UUID_B, "controllers": [UUID_A]})
        answer = run(
            privacy_tools.create_processing(
                "Payroll", UUID_F, role="data_processor", controllers=[UUID_A]
            )
        )
        assert "Not saved" not in answer
        assert post.call_args.args[1]["role"] == "privacy_data_processor"

    def test_the_legal_basis_has_no_default(self, post):
        # the API would record "consent"
        with pytest.raises(TypeError):
            run(privacy_tools.create_purpose(UUID_A))
        post.assert_not_called()

    @pytest.mark.parametrize(
        "basis", ["legal_obligation", "Legal obligation", "privacy_legal_obligation"]
    )
    def test_purpose(self, post, basis):
        run(privacy_tools.create_purpose(UUID_A, basis, name="Pay salaries"))
        post.assert_called_once_with(
            "/privacy/purposes/",
            {
                "processing": UUID_A,
                "legal_basis": "privacy_legal_obligation",
                "name": "Pay salaries",
            },
        )

    def test_personal_data(self, post, terms):
        run(
            privacy_tools.create_personal_data(
                UUID_A, "email address", retention="1 year", is_sensitive=False
            )
        )
        post.assert_called_once_with(
            "/privacy/personal-data/",
            {
                "processing": UUID_A,
                "category": UUID_C,
                "retention": "1 year",
                "is_sensitive": False,
            },
        )

    def test_an_unknown_category_is_refused_with_the_valid_ones(self, post, terms):
        answer = run(privacy_tools.create_personal_data(UUID_A, "Shoe size"))
        assert "Shoe size" in answer and "Email Address" in answer
        post.assert_not_called()

    def test_data_subject(self, post):
        run(privacy_tools.create_data_subject(UUID_A, "job_applicant"))
        post.assert_called_once_with(
            "/privacy/data-subjects/",
            {"processing": UUID_A, "category": "privacy_job_applicant"},
        )

    def test_an_api_refusal_is_an_error(self, post):
        post.return_value = _response(400, text="not a valid choice")
        answer = run(privacy_tools.create_data_subject(UUID_A, "martian"))
        assert answer.startswith("[ERROR]") and "not a valid choice" in answer


class TestUpdate:
    def test_becoming_a_processor_reports_the_cleared_dpia_requirement(
        self, patch_request
    ):
        def update(**fields):
            return run(privacy_tools.update_processing(UUID_A, **fields))

        assert "DPIA requirement" in update(role="data_processor")
        assert "DPIA" not in update(role="controller")
        assert "DPIA" not in update(name="Payroll")

        patch_request.return_value = _response(403, {"detail": "no"})
        assert "was cleared" not in update(role="data_processor")

    @pytest.mark.parametrize("kind", KINDS)
    def test_nothing_to_update(self, patch_request, kind):
        answer = run(getattr(privacy_tools, f"update_{kind}")(UUID_A))
        assert answer.startswith("[ERROR]")
        patch_request.assert_not_called()

    @pytest.mark.parametrize("kind", KINDS[1:])
    def test_records_are_named_by_id_only(self, patch_request, kind):
        answer = run(getattr(privacy_tools, f"update_{kind}")("../x", name="n"))
        assert "is not an ID" in answer
        patch_request.assert_not_called()

    def test_processing(self, patch_request):
        run(privacy_tools.update_processing(UUID_A, status="in_review"))
        patch_request.assert_called_once_with(
            f"/privacy/processings/{UUID_A}/", {"status": "privacy_in_review"}
        )

    def test_an_empty_string_clears(self, patch_request):
        run(privacy_tools.update_purpose(UUID_A, article_9_condition=""))
        patch_request.assert_called_once_with(
            f"/privacy/purposes/{UUID_A}/", {"article_9_condition": ""}
        )
