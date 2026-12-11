"""Unit tests for the audit preparation MCP tools (mocked HTTP)."""

import sys
from pathlib import Path
from unittest.mock import patch

import pytest

sys.path.insert(0, str(Path(__file__).parents[2]))

from ca_mcp import actions, server  # noqa: E402
from ca_mcp.tools import audit_prep_tools as t  # noqa: E402
from tests.mcp.helpers import UUID_A, UUID_B, UUID_C, _response, run  # noqa: E402

ITEM = {
    "id": UUID_B,
    "ref_id": "A.5.18",
    "guide_key": "a.5.18",
    "name": "Access rights",
    "readiness": "weak",
    "reasons": ["stale_evidence"],
    "result": "partially_compliant",
    "guidance": {
        "questions": [
            {
                "id": "q1",
                "stage": 1,
                "who": ["iam"],
                "text": "How are rights approved?",
            },
            {"id": "q3", "stage": 2, "who": ["iam"], "text": "Show two review cycles."},
        ],
        "requests": [
            {"id": "r1", "kind": "record", "label": "Approvals"},
            {"id": "r2", "kind": "record", "label": "Reviews", "fresh_days": 200},
        ],
        "pitfalls": [{"id": "p1", "text": "No revocation trail"}],
    },
    "evidences": [
        {"id": UUID_C, "name": "ERP review Q3", "issue": None, "stale": True},
        {"id": UUID_A, "name": "Reset procedure", "issue": None, "stale": True},
    ],
    "filed": {"r2": [{"id": UUID_C, "name": "ERP review Q3"}]},
    "set_aside": {},
    "prior_findings": [],
}
PREREAD = {
    "supported": True,
    "guide": {"urn": "g1", "name": "ISO/IEC 27001:2022 auditor guide"},
    "items": [{"ref_id": "A.99", "guide_key": None, "readiness": "no_guidance"}, ITEM],
    "sessions": [{"id": "access", "label": "Access control", "members": ["a.5.18"]}],
    "preparation": {
        "stage": "surveillance",
        "rehearsals": [
            {"guide": "g0", "entry": "a.5.18", "question": "q3", "persona": "auditor", "verdict": "solid", "notes": "", "created_at": "2026-12-06T10:00:00Z"},
            {"guide": "g1", "entry": "a.5.18", "question": "q3", "persona": "auditor", "verdict": "nc_risk", "notes": "No disable dates", "created_at": "2026-12-05T10:00:00Z"},
            {"guide": "g1", "entry": "a.5.18", "question": "q1", "persona": "auditor", "verdict": "solid", "notes": "", "created_at": "2026-12-04T10:00:00Z"},
        ],
    },
}  # fmt: skip


def _get(*_args, **_kwargs):
    return _response(200, PREREAD)


def test_tools_are_registered_with_the_right_actions():
    assert t.get_auditor_preread in server.READ_TOOLS
    for tool in (t.record_rehearsal, t.pair_evidence_request):
        assert tool in server.CREATE_TOOLS
        assert actions.UPDATE in server.needed_actions(tool.__name__)


def test_overview_counts_and_gate():
    with patch.object(t, "make_get_request", _get):
        out = run(t.get_auditor_preread(UUID_A))
    assert "|access|Access control|1|0|1|0|0/1|" in out


def test_requirement_detail_shows_runs_and_files():
    with patch.object(t, "make_get_request", _get):
        out = run(t.get_auditor_preread(UUID_A, requirement="a.5.18"))
    assert "gate: 1/2 solid" in out
    assert "auditor: nc_risk (No disable dates), 2026-12-05" in out
    assert "r2 (record, within 200 days) Reviews · filed: ERP review Q3" in out
    assert "r1 (record) Approvals · not on file" in out
    assert f"ERP review Q3 · {UUID_C} · stale" in out
    assert f"Reset procedure · {UUID_A} · not paired" in out


def test_record_rehearsal_posts_to_the_preparation():
    with (
        patch.object(t, "make_get_request", _get),
        patch.object(t, "make_post_request", return_value=_response(204)) as post,
    ):
        out = run(t.record_rehearsal(UUID_A, "A.5.18", "q3", "auditor", "solid"))
    endpoint, body = post.call_args.args
    assert endpoint == f"/compliance-assessments/{UUID_A}/auditor_preread/preparation/"
    assert body["rehearsal"] == {
        "requirement_assessment": UUID_B,
        "question": "q3",
        "persona": "auditor",
        "verdict": "solid",
        "notes": "",
    }
    assert "[SUCCESS]" in out


def test_auditor_needs_a_verdict():
    with patch.object(t, "make_post_request") as post:
        out = run(t.record_rehearsal(UUID_A, "A.5.18", "q3", "auditor"))
    post.assert_not_called()
    assert out.startswith("Error")


def test_pair_can_attach_the_evidence():
    with (
        patch.object(t, "make_get_request", _get),
        patch.object(t, "resolve_evidence_id", return_value=UUID_C),
        patch.object(t, "make_post_request", return_value=_response(204)) as post,
    ):
        run(t.pair_evidence_request(UUID_A, "A.5.18", "r3", UUID_C, attach=True))
    assert post.call_args.args[1]["attach"] is True


def test_add_evidences_keeps_existing_links():
    from ca_mcp.tools import update_tools as u

    current = _response(200, {"evidences": [{"id": UUID_B, "str": "Old"}]})
    with (
        patch.object(u, "resolve_applied_control_id", return_value=UUID_A),
        patch.object(u, "resolve_evidence_id", side_effect=lambda x: x),
        patch.object(u, "make_get_request", return_value=current),
        patch.object(
            u, "make_patch_request", return_value=_response(200, {"id": UUID_A})
        ) as patch_,
    ):
        run(u.update_applied_control(UUID_A, add_evidences=[UUID_C, UUID_B]))
    assert patch_.call_args.args[1] == {"evidences": [UUID_B, UUID_C]}


@pytest.mark.parametrize("body", [{"evidences": [{"id": UUID_B}, {}]}, {}])
def test_add_evidences_refuses_when_links_are_hidden(body):
    from ca_mcp.tools import update_tools as u

    with (
        patch.object(u, "resolve_requirement_assessment_id", return_value=UUID_A),
        patch.object(u, "make_get_request", return_value=_response(200, body)),
        patch.object(u, "make_patch_request") as patch_,
    ):
        out = run(u.update_requirement_assessment(UUID_A, add_evidences=[UUID_C]))
    patch_.assert_not_called()
    assert out.startswith("Error")
