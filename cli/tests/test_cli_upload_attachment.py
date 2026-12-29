"""Tests for clica's upload_attachment command."""

import json
import os
import sys
import tempfile

import pytest
import requests
from click.testing import CliRunner
from unittest.mock import MagicMock, patch

BASE_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, BASE_DIR)
from clica import upload_attachment  # noqa: E402


def response(payload):
    mocked_response = MagicMock()
    mocked_response.status_code = 200
    mocked_response.json.return_value = payload
    return mocked_response


def test_upload_attachment_fails_when_the_server_refuses_the_file():
    with tempfile.NamedTemporaryFile(suffix=".pdf", delete=False) as handle:
        handle.write(b"evidence bytes")
        file_path = handle.name
    try:
        with (
            patch("clica.API_URL", "https://example.test/api"),
            patch("clica.TOKEN", "test-token"),
            patch("clica.VERIFY_CERTIFICATE", True),
            patch(
                "clica.requests.get",
                return_value=response(
                    {"results": [{"id": "ev-1", "name": "Access review policy"}]}
                ),
            ),
            patch(
                "clica.requests.post",
                return_value=failure(400, {"detail": "Unsupported file type"}),
            ),
        ):
            result = CliRunner().invoke(
                upload_attachment,
                ["--file", file_path, "--name", "Access review policy"],
            )
    finally:
        os.unlink(file_path)

    assert result.exit_code == 1
    assert "Error uploading" in result.output
    assert "Unsupported file type" in result.output


def test_upload_attachment_refuses_a_name_that_matches_several_evidences():
    with tempfile.NamedTemporaryFile(suffix=".pdf", delete=False) as handle:
        handle.write(b"evidence bytes")
        file_path = handle.name
    try:
        with (
            patch("clica.API_URL", "https://example.test/api"),
            patch("clica.TOKEN", "test-token"),
            patch("clica.VERIFY_CERTIFICATE", True),
            patch(
                "clica.requests.get",
                return_value=response(
                    {
                        "results": [
                            {"id": "ev-1", "name": "Access review policy"},
                            {"id": "ev-2", "name": "Access review policy"},
                        ]
                    }
                ),
            ),
            patch("clica.requests.post") as mock_post,
        ):
            result = CliRunner().invoke(
                upload_attachment,
                ["--file", file_path, "--name", "Access review policy"],
            )
    finally:
        os.unlink(file_path)

    assert result.exit_code == 1
    assert "evidences are named" in result.output.replace("\n", " ")
    assert "ev-1" in result.output
    assert "ev-2" in result.output
    mock_post.assert_not_called()


def test_upload_attachment_fails_when_no_evidence_matches():
    with tempfile.NamedTemporaryFile(suffix=".pdf", delete=False) as handle:
        handle.write(b"evidence bytes")
        file_path = handle.name
    try:
        with (
            patch("clica.API_URL", "https://example.test/api"),
            patch("clica.TOKEN", "test-token"),
            patch("clica.VERIFY_CERTIFICATE", True),
            patch("clica.requests.get", return_value=response({"results": []})),
            patch("clica.requests.post") as mock_post,
        ):
            result = CliRunner().invoke(
                upload_attachment, ["--file", file_path, "--name", "Missing policy"]
            )
    finally:
        os.unlink(file_path)

    assert result.exit_code == 1
    assert "No evidence found with name 'Missing policy'" in result.output
    mock_post.assert_not_called()


def test_upload_attachment_posts_the_file_to_the_matching_evidence():
    with tempfile.NamedTemporaryFile(suffix=".pdf", delete=False) as handle:
        handle.write(b"evidence bytes")
        file_path = handle.name
    try:
        with (
            patch("clica.API_URL", "https://example.test/api"),
            patch("clica.TOKEN", "test-token"),
            patch("clica.VERIFY_CERTIFICATE", True),
            patch(
                "clica.requests.get",
                return_value=response(
                    {"results": [{"id": "ev-1", "name": "Access review policy"}]}
                ),
            ),
            patch("clica.requests.post", return_value=response({})) as mock_post,
        ):
            result = CliRunner().invoke(
                upload_attachment,
                ["--file", file_path, "--name", "Access review policy"],
            )
    finally:
        os.unlink(file_path)

    assert result.exit_code == 0
    assert "attached to evidence 'Access review policy'" in result.output
    assert (
        mock_post.call_args.args[0] == "https://example.test/api/evidences/ev-1/upload/"
    )


def test_upload_attachment_takes_an_evidence_uuid():
    with tempfile.NamedTemporaryFile(suffix=".pdf", delete=False) as handle:
        handle.write(b"evidence bytes")
        file_path = handle.name
    evidence_uuid = "8d1b7f0c-3a4e-4d2b-9c1e-5f6a7b8c9d0e"
    try:
        with (
            patch("clica.API_URL", "https://example.test/api"),
            patch("clica.TOKEN", "test-token"),
            patch("clica.VERIFY_CERTIFICATE", True),
            patch(
                "clica.requests.get",
                return_value=response({"count": 0, "results": []}),
            ) as mock_get,
            patch("clica.requests.post", return_value=response({})) as mock_post,
        ):
            result = CliRunner().invoke(
                upload_attachment, ["--file", file_path, "--name", evidence_uuid]
            )
    finally:
        os.unlink(file_path)

    assert result.exit_code == 0
    # The lookup is there to catch a name that is also a UUID; nothing is named
    # after this id, so the upload goes straight to it.
    assert mock_get.call_args.kwargs["params"] == {"name": evidence_uuid}
    assert (
        mock_post.call_args.args[0]
        == f"https://example.test/api/evidences/{evidence_uuid}/upload/"
    )


def test_upload_attachment_refuses_a_name_that_is_not_unique_on_the_first_page():
    with tempfile.NamedTemporaryFile(suffix=".pdf", delete=False) as handle:
        handle.write(b"evidence bytes")
        file_path = handle.name
    try:
        with (
            patch("clica.API_URL", "https://example.test/api"),
            patch("clica.TOKEN", "test-token"),
            patch("clica.VERIFY_CERTIFICATE", True),
            patch(
                "clica.requests.get",
                return_value=response(
                    {
                        "count": 2,
                        "results": [{"id": "ev-1", "name": "Access review policy"}],
                    }
                ),
            ),
            patch("clica.requests.post") as mock_post,
        ):
            result = CliRunner().invoke(
                upload_attachment,
                ["--file", file_path, "--name", "Access review policy"],
            )
    finally:
        os.unlink(file_path)

    assert result.exit_code == 1
    assert "2 evidences are named" in result.output
    mock_post.assert_not_called()


def test_upload_attachment_prints_the_server_message_when_the_lookup_fails():
    with tempfile.NamedTemporaryFile(suffix=".pdf", delete=False) as handle:
        handle.write(b"evidence bytes")
        file_path = handle.name
    try:
        with (
            patch("clica.API_URL", "https://example.test/api"),
            patch("clica.TOKEN", "test-token"),
            patch("clica.VERIFY_CERTIFICATE", True),
            patch(
                "clica.requests.get",
                return_value=failure(403, {"detail": "Invalid token."}),
            ),
            patch("clica.requests.post") as mock_post,
        ):
            result = CliRunner().invoke(
                upload_attachment,
                ["--file", file_path, "--name", "Access review policy"],
            )
    finally:
        os.unlink(file_path)

    assert result.exit_code == 1
    assert "Error looking up evidence" in result.output
    assert "Invalid token." in result.output
    mock_post.assert_not_called()


def test_upload_attachment_reports_an_unknown_outcome_when_the_upload_times_out():
    with tempfile.NamedTemporaryFile(suffix=".pdf", delete=False) as handle:
        handle.write(b"evidence bytes")
        file_path = handle.name
    try:
        with (
            patch("clica.API_URL", "https://example.test/api"),
            patch("clica.TOKEN", "test-token"),
            patch("clica.VERIFY_CERTIFICATE", True),
            patch(
                "clica.requests.get",
                return_value=response(
                    {"count": 1, "results": [{"id": "ev-1", "name": "Policy"}]}
                ),
            ),
            patch(
                "clica.requests.post",
                side_effect=requests.exceptions.ReadTimeout("read timed out"),
            ),
        ):
            result = CliRunner().invoke(
                upload_attachment, ["--file", file_path, "--name", "Policy"]
            )
    finally:
        os.unlink(file_path)

    assert result.exit_code == 1
    assert "may have stored the attachment" in result.output


def test_upload_attachment_canonicalises_an_unhyphenated_evidence_uuid():
    with tempfile.NamedTemporaryFile(suffix=".pdf", delete=False) as handle:
        handle.write(b"evidence bytes")
        file_path = handle.name
    try:
        with (
            patch("clica.API_URL", "https://example.test/api"),
            patch("clica.TOKEN", "test-token"),
            patch("clica.VERIFY_CERTIFICATE", True),
            patch(
                "clica.requests.get",
                return_value=response({"count": 0, "results": []}),
            ) as mock_get,
            patch("clica.requests.post", return_value=response({})) as mock_post,
        ):
            result = CliRunner().invoke(
                upload_attachment,
                [
                    "--file",
                    file_path,
                    "--name",
                    "8d1b7f0c3a4e4d2b9c1e5f6a7b8c9d0e",
                ],
            )
    finally:
        os.unlink(file_path)

    assert result.exit_code == 0
    assert mock_get.call_args.kwargs["params"] == {
        "name": "8d1b7f0c3a4e4d2b9c1e5f6a7b8c9d0e"
    }
    assert (
        mock_post.call_args.args[0]
        == "https://example.test/api/evidences/8d1b7f0c-3a4e-4d2b-9c1e-5f6a7b8c9d0e/upload/"
    )


def test_upload_attachment_escapes_markup_in_the_evidence_name():
    with tempfile.NamedTemporaryFile(suffix=".pdf", delete=False) as handle:
        handle.write(b"evidence bytes")
        file_path = handle.name
    name = "Policy [/x]"
    try:
        with (
            patch("clica.API_URL", "https://example.test/api"),
            patch("clica.TOKEN", "test-token"),
            patch("clica.VERIFY_CERTIFICATE", True),
            patch(
                "clica.requests.get",
                return_value=response(
                    {"count": 1, "results": [{"id": "ev-1", "name": name}]}
                ),
            ),
            patch("clica.requests.post", return_value=response({})),
        ):
            result = CliRunner().invoke(
                upload_attachment, ["--file", file_path, "--name", name]
            )
    finally:
        os.unlink(file_path)

    assert result.exit_code == 0
    assert "attached to evidence" in result.output
    assert "[/x]" in result.output


def test_upload_attachment_says_nothing_was_sent_when_the_connection_fails():
    with tempfile.NamedTemporaryFile(suffix=".pdf", delete=False) as handle:
        handle.write(b"evidence bytes")
        file_path = handle.name
    try:
        with (
            patch("clica.API_URL", "https://example.test/api"),
            patch("clica.TOKEN", "test-token"),
            patch("clica.VERIFY_CERTIFICATE", True),
            patch(
                "clica.requests.get",
                return_value=response(
                    {"count": 1, "results": [{"id": "ev-1", "name": "Policy"}]}
                ),
            ),
            patch(
                "clica.requests.post",
                side_effect=requests.exceptions.ConnectTimeout("connect timed out"),
            ),
        ):
            result = CliRunner().invoke(
                upload_attachment, ["--file", file_path, "--name", "Policy"]
            )
    finally:
        os.unlink(file_path)

    assert result.exit_code == 1
    assert "The upload did not reach the server." in result.output


def test_upload_attachment_escapes_markup_in_the_missing_file_message():
    with tempfile.TemporaryDirectory() as folder:
        missing = os.path.join(folder, "[/x].pdf")
        with (
            patch("clica.API_URL", "https://example.test/api"),
            patch("clica.TOKEN", "test-token"),
            patch("clica.VERIFY_CERTIFICATE", True),
            patch("clica.requests.get") as mock_get,
        ):
            result = CliRunner().invoke(
                upload_attachment, ["--file", missing, "--name", "Policy"]
            )

    assert result.exit_code == 1
    assert "File not found" in result.output
    assert os.path.normpath(missing) in result.output
    mock_get.assert_not_called()


def failure(status_code, payload):
    mocked_response = MagicMock()
    mocked_response.status_code = status_code
    mocked_response.reason = "Bad Request"
    mocked_response.text = json.dumps(payload)
    mocked_response.json.return_value = payload
    return mocked_response


def test_upload_attachment_refuses_a_uuid_that_is_also_another_evidences_name():
    with tempfile.NamedTemporaryFile(suffix=".pdf", delete=False) as handle:
        handle.write(b"evidence bytes")
        file_path = handle.name
    evidence_uuid = "8d1b7f0c-3a4e-4d2b-9c1e-5f6a7b8c9d0e"
    other = "11111111-2222-3333-4444-555555555555"
    try:
        with (
            patch("clica.API_URL", "https://example.test/api"),
            patch("clica.TOKEN", "test-token"),
            patch("clica.VERIFY_CERTIFICATE", True),
            patch(
                "clica.requests.get",
                return_value=response({"count": 1, "results": [{"id": other}]}),
            ),
            patch("clica.requests.post", return_value=response({})) as mock_post,
        ):
            result = CliRunner().invoke(
                upload_attachment, ["--file", file_path, "--name", evidence_uuid]
            )
    finally:
        os.unlink(file_path)

    assert result.exit_code == 1
    assert "Refusing to guess" in result.output
    mock_post.assert_not_called()


def run_upload(file_path, name="Policy", lookup=None, upload=None):
    lookup = lookup or response({"count": 1, "results": [{"id": "ev-1"}]})
    with (
        patch("clica.API_URL", "https://example.test/api"),
        patch("clica.TOKEN", "test-token"),
        patch("clica.VERIFY_CERTIFICATE", True),
        patch("clica.requests.get", return_value=lookup),
        patch("clica.requests.post", return_value=upload or response({})) as mock_post,
    ):
        result = CliRunner().invoke(
            upload_attachment, ["--file", str(file_path), "--name", name]
        )
    return result, mock_post


@pytest.mark.parametrize("name", ["", "  "])
def test_upload_attachment_refuses_a_blank_name(tmp_path, name):
    file_path = tmp_path / "policy.pdf"
    file_path.write_bytes(b"evidence bytes")
    result, mock_post = run_upload(file_path, name=name)

    assert result.exit_code == 1
    assert "--name cannot be blank" in result.output
    mock_post.assert_not_called()


def test_upload_attachment_refuses_a_directory(tmp_path):
    result, mock_post = run_upload(tmp_path)

    assert result.exit_code == 1
    assert "File not found" in result.output
    mock_post.assert_not_called()


def test_upload_attachment_refuses_a_file_named_undefined(tmp_path):
    file_path = tmp_path / "undefined"
    file_path.write_bytes(b"evidence bytes")
    result, mock_post = run_upload(file_path)

    assert result.exit_code == 1
    assert "Rename the file" in result.output
    mock_post.assert_not_called()


def test_upload_attachment_encodes_the_filename(tmp_path):
    file_path = tmp_path / "Politique d\u2019accès.pdf"
    file_path.write_bytes(b"evidence bytes")
    result, mock_post = run_upload(file_path)

    assert result.exit_code == 0
    header = mock_post.call_args.kwargs["headers"]["Content-Disposition"]
    assert header.isascii()
    assert header.startswith("attachment;filename*=UTF-8''Politique%20d%E2%80%99acc")


def test_upload_attachment_reports_a_lookup_that_is_not_json(tmp_path):
    file_path = tmp_path / "policy.pdf"
    file_path.write_bytes(b"evidence bytes")
    html = response(None)
    html.json.side_effect = requests.exceptions.JSONDecodeError(
        "Expecting value", "", 0
    )
    result, mock_post = run_upload(file_path, lookup=html)

    assert result.exit_code == 1
    assert "did not return JSON" in result.output
    mock_post.assert_not_called()


def test_upload_attachment_prints_the_server_message_unaltered(tmp_path):
    file_path = tmp_path / "policy.pdf"
    file_path.write_bytes(b"evidence bytes")
    refused = failure(400, {})
    refused.text = "[/x] :smile: C:\\tmp\\"
    result, _ = run_upload(file_path, upload=refused)

    assert result.exit_code == 1
    assert refused.text + "\n" in result.output
