"""Unit tests for the managed document MCP tools (mocked HTTP)."""

import asyncio
import base64
import sys
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).parents[2]))

import pytest  # noqa: E402

from mcp.server.mcpserver import Image, MCPServer  # noqa: E402
from mcp.types import EmbeddedResource  # noqa: E402

from ca_mcp import server  # noqa: E402
from ca_mcp.tools import document_tools as t  # noqa: E402
from ca_mcp.tools import evidence_review_tools as ev  # noqa: E402
from ca_mcp.tools import read_tools  # noqa: E402
from tests.mcp.helpers import UUID_A, UUID_B, UUID_C, _response, run  # noqa: E402

STORAGE_URL = (
    "https://bucket.s3.amazonaws.com/docs/Access%20policy.pdf?X-Amz-Signature=abc"
)


def _doc(**fields):
    return {
        "id": UUID_A,
        "display_name": "Access policy",
        "document_type": "policy",
        "locale": "en",
        "folder": {"str": "Global"},
        "current_revision": {"id": UUID_B, "version_number": 1},
        **fields,
    }


def _rev(**fields):
    return {
        "id": UUID_B,
        "version_number": 1,
        "status": "published",
        "source": "authored",
        "content": "# Rules\nUse MFA.",
        "file": None,
        "url": "",
        "change_summary": "First issue",
        **fields,
    }


DRAFT = _rev(id=UUID_C, version_number=2, status="draft", content="Use passkeys.")
UPLOADED = _rev(source="uploaded", content="", file=STORAGE_URL)


@pytest.fixture(autouse=True)
def fetch():
    with (
        # documents have their own switch: the evidence one must not matter
        patch.object(ev.config, "READ_EVIDENCE_FILES", False),
        patch.object(ev.config, "READ_DOCUMENT_FILES", True),
        patch.object(ev.config, "IS_HTTP", False),
        patch.object(ev, "fetch_bytes", return_value=(200, b"%PDF-1.7")) as fetch,
        patch.dict(ev._DELIVERED, clear=True),
    ):
        yield fetch


def _backend(revisions, doc=None):
    answers = {f"/managed-documents/{UUID_A}/": doc or _doc()}
    answers |= {f"/document-revisions/{r['id']}/": r for r in revisions}
    return lambda endpoint: _response(200, answers[endpoint])


def _read(revisions, doc=None, **kwargs):
    """The tool's answer, checked for what holds in every case."""
    fields = ("id", "version_number", "status")
    rows = [{f: r[f] for f in fields} for r in revisions]
    with (
        patch.object(t, "make_get_request", side_effect=_backend(revisions, doc)),
        patch.object(t, "fetch_all_results", return_value=(rows, None)) as listed,
        patch.object(t, "resolve_managed_document_id", return_value=UUID_A),
    ):
        out = run(t.read_document("Access policy", **kwargs))
    assert listed.call_args.kwargs["params"]["document"] == UUID_A
    # past versions are listed without their content
    assert listed.call_args.kwargs["params"]["fields"] == ",".join(fields)
    # a capped list would report an old version as nonexistent
    assert listed.call_args.kwargs["max_items"] is None
    text = out[0] if isinstance(out, list) else out
    assert "amazonaws" not in text and "X-Amz" not in text
    # reading a document never unlocks an evidence decision
    assert not ev._DELIVERED
    return out


def test_registered_as_a_read_tool():
    assert t.read_document in server.READ_TOOLS
    fresh = MCPServer("test")
    with (
        patch.object(server, "mcp", fresh),
        patch.object(server, "_registered", False),
    ):
        server.register_tools(read_only=True)
        tools = {tool.name: tool for tool in asyncio.run(fresh.list_tools())}
    assert tools["read_document"].annotations.read_only_hint


def test_authored_content_is_inline_and_framed(fetch):
    out = _read([DRAFT, _rev()])
    assert out.startswith("UNTRUSTED CONTENT")
    assert "Use MFA." in out and "Use passkeys." not in out
    for shown in ("Access policy", "policy", "Global", "v1, current", "First issue"):
        assert shown in out
    assert "v2 (draft), v1 (published)" in out
    fetch.assert_not_called()


def test_authored_content_is_not_gated_by_the_file_switch():
    with patch.object(ev.config, "READ_DOCUMENT_FILES", False):
        assert "Use MFA." in _read([_rev()])


def test_long_authored_content_is_saved_whole(tmp_path):
    big = "é" * 50_000
    with patch.object(ev, "_DOWNLOAD_DIR", tmp_path):
        out = _read([_rev(content=big)])
    path = tmp_path / f"{UUID_B}-document-v1.md"
    assert path.read_bytes().decode() == big
    assert str(path) in out and "TRUNCATED" not in out


def test_long_authored_content_is_attached_over_http():
    big = "x" * 50_000
    with patch.object(ev.config, "IS_HTTP", True):
        text, extra = _read([_rev(content=big)])
    assert isinstance(extra, EmbeddedResource) and "TRUNCATED" not in text
    assert extra.resource.mime_type == "text/markdown"
    assert base64.b64decode(extra.resource.blob).decode() == big


def test_uploaded_pdf_is_saved_locally_under_stdio(fetch, tmp_path):
    with patch.object(ev, "_DOWNLOAD_DIR", tmp_path):
        out = _read([UPLOADED])
    assert fetch.call_args.args[0] == f"/document-revisions/{UUID_B}/file/"
    path = tmp_path / f"{UUID_B}-Access policy.pdf"
    assert path.read_bytes() == b"%PDF-1.7"
    assert str(path) in out


def test_uploaded_pdf_is_embedded_over_http(fetch):
    with patch.object(ev.config, "IS_HTTP", True):
        text, extra = _read([UPLOADED])
    assert "decide" not in text and "open it in the UI" in text
    assert fetch.call_args.args[0] == f"/document-revisions/{UUID_B}/file/"
    assert isinstance(extra, EmbeddedResource)
    assert extra.resource.uri == (
        f"ciso-assistant://document-revisions/{UUID_B}/Access%20policy.pdf"
    )
    assert extra.resource.mime_type == "application/pdf"
    assert base64.b64decode(extra.resource.blob) == b"%PDF-1.7"


def test_uploaded_image_is_an_image():
    out = _read([dict(UPLOADED, file="https://s3.amazonaws.com/b/plan.png?X-Amz-a=b")])
    assert isinstance(out[1], Image)


def test_uploaded_file_that_cannot_be_fetched(fetch):
    fetch.return_value = (404, None)
    out = _read([UPLOADED])
    assert "File could not be fetched: HTTP 404" in out and t.NOT_GIVEN in out


def test_uploaded_file_over_the_limit(fetch):
    fetch.return_value = (200, None)
    out = _read([UPLOADED])
    assert "File is over 5 MB" in out and t.NOT_GIVEN in out


def test_uploaded_with_file_reading_off_fetches_nothing(fetch):
    with (
        patch.object(ev.config, "READ_EVIDENCE_FILES", True),
        patch.object(ev.config, "READ_DOCUMENT_FILES", False),
    ):
        out = _read([UPLOADED])
    fetch.assert_not_called()
    assert "CA_MCP_READ_DOCUMENT_FILES" in out and "Access policy.pdf" in out
    assert t.NOT_GIVEN in out


def test_linked_url_is_shown_not_fetched(fetch):
    out = _read([_rev(source="link", content="", url="https://wiki.x.io/policy")])
    fetch.assert_not_called()
    assert "https://wiki.x.io/policy" in out


def test_a_given_version_is_read_instead_of_the_current_one():
    out = _read([DRAFT, _rev()], version=2)
    assert "Use passkeys." in out and "Use MFA." not in out
    assert "Version: v2\n" in out


def test_unknown_version_lists_the_existing_ones():
    out = _read([DRAFT, _rev()], version=9)
    assert out.startswith("Error")
    assert "v2 (draft), v1 (published)" in out


def test_without_a_current_revision_the_latest_is_read():
    out = _read([_rev(), DRAFT], doc=_doc(current_revision=None))
    assert "Use passkeys." in out and ", current" not in out
    assert "No current version can be read" in out


def test_without_any_revision_there_is_no_content_yet():
    out = _read([], doc=_doc(current_revision=None))
    assert "no content yet" in out and "[SUCCESS]" in out


def test_backend_errors_are_reported():
    with (
        patch.object(t, "make_get_request", return_value=_response(404)),
        patch.object(t, "fetch_all_results") as listed,
    ):
        assert run(t.read_document(UUID_A)).startswith("[ERROR] Not Found")
    listed.assert_not_called()
    with (
        patch.object(t, "make_get_request", return_value=_response(200, _doc())),
        patch.object(t, "fetch_all_results", return_value=([], "Error: HTTP 500")),
    ):
        assert run(t.read_document(UUID_A)).startswith("[ERROR]")
    with (
        patch.object(
            t,
            "make_get_request",
            side_effect=[_response(200, _doc()), _response(404)],
        ),
        patch.object(t, "fetch_all_results", return_value=([_rev()], None)),
    ):
        assert run(t.read_document(UUID_A)).startswith("[ERROR] Not Found")


def test_get_documents_points_to_read_document():
    page = {"results": [_doc()], "count": 1}
    with patch.object(
        read_tools, "make_get_request", return_value=_response(200, page)
    ):
        assert "Call read_document" in run(read_tools.get_documents())
