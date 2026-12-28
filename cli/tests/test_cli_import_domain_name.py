"""Tests for clica's import_domain command."""

import hashlib
import json
import os
import struct
import sys
import tempfile

import requests
from click.testing import CliRunner
from unittest.mock import MagicMock, call, patch

BASE_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, BASE_DIR)
from clica import cli, import_domain, ascii_header_value, can_travel_in_a_header  # noqa: E402


def response(payload):
    mocked_response = MagicMock()
    mocked_response.status_code = 200
    mocked_response.json.return_value = payload
    return mocked_response


def test_import_domain_sends_a_non_latin_name_as_a_query_parameter(tmp_path):
    archive = tmp_path / "Отдел.zip"
    archive.write_bytes(b"PK\x05\x06" + b"\x00" * 18)

    with (
        patch("clica.API_URL", "https://example.test/api"),
        patch("clica.TOKEN", "test-token"),
        patch("clica.VERIFY_CERTIFICATE", True),
        patch(
            "clica.requests.post",
            return_value=response({"message": "Import successful"}),
        ) as mock_post,
    ):
        result = CliRunner().invoke(
            cli,
            ["import-domain", "--file", str(archive), "--name", "Отдел"],
        )

    assert result.exit_code == 0, result.output
    kwargs = mock_post.call_args.kwargs
    assert kwargs["params"]["domain_name"] == "Отдел"
    assert "X-CISOAssistantDomainName" not in kwargs["headers"]
    # requests encodes header values as latin-1, so each one has to survive that.
    for value in kwargs["headers"].values():
        value.encode("latin-1")
def test_import_domain_replaces_a_filename_headers_cannot_carry(tmp_path):
    archive = tmp_path / "Отдел.zip"
    archive.write_bytes(b"PK\x05\x06" + b"\x00" * 18)

    with (
        patch("clica.API_URL", "https://example.test/api"),
        patch("clica.TOKEN", "test-token"),
        patch("clica.VERIFY_CERTIFICATE", True),
        patch(
            "clica.requests.post",
            return_value=response({"message": "Import successful"}),
        ) as mock_post,
    ):
        result = CliRunner().invoke(cli, ["import-domain", "--file", str(archive)])

    assert result.exit_code == 0, result.output
    assert (
        mock_post.call_args.kwargs["headers"]["Content-Disposition"]
        == 'attachment; filename="domain-import.zip"'
    )
    assert ascii_header_value("acme.zip") == "acme.zip"
    assert ascii_header_value("Département.zip") == "Département.zip"
    # requests refuses a header value with a CR, an LF or surrounding whitespace.
    assert ascii_header_value("bad\nname.zip") == "domain-import.zip"
    assert ascii_header_value(" bad.zip") == "domain-import.zip"
def test_import_domain_keeps_the_header_for_servers_that_only_read_it(tmp_path):
    archive = tmp_path / "acme.zip"
    archive.write_bytes(b"PK\x05\x06" + b"\x00" * 18)

    with (
        patch("clica.API_URL", "https://example.test/api"),
        patch("clica.TOKEN", "test-token"),
        patch("clica.VERIFY_CERTIFICATE", True),
        patch(
            "clica.requests.post",
            return_value=response({"message": "Import successful"}),
        ) as mock_post,
    ):
        result = CliRunner().invoke(
            cli, ["import-domain", "--file", str(archive), "--name", "Département"]
        )

    assert result.exit_code == 0, result.output
    kwargs = mock_post.call_args.kwargs
    assert kwargs["params"]["domain_name"] == "Département"
    assert kwargs["headers"]["X-CISOAssistantDomainName"] == "Département"
def test_import_domain_keeps_the_header_for_a_name_with_quotes(tmp_path):
    archive = tmp_path / "acme.zip"
    archive.write_bytes(b"PK\x05\x06" + b"\x00" * 18)

    with (
        patch("clica.API_URL", "https://example.test/api"),
        patch("clica.TOKEN", "test-token"),
        patch("clica.VERIFY_CERTIFICATE", True),
        patch(
            "clica.requests.post",
            return_value=response({"message": "Import successful"}),
        ) as mock_post,
    ):
        result = CliRunner().invoke(
            cli, ["import-domain", "--file", str(archive), "--name", 'ACME "EU"']
        )

    assert result.exit_code == 0, result.output
    kwargs = mock_post.call_args.kwargs
    assert kwargs["headers"]["X-CISOAssistantDomainName"] == 'ACME "EU"'
    assert can_travel_in_a_header('ACME "EU"')
    assert not can_travel_in_a_header("bad\nname")
    assert not can_travel_in_a_header(" bad")

def response(payload):
    mocked_response = MagicMock()
    mocked_response.status_code = 200
    mocked_response.json.return_value = payload
    return mocked_response
