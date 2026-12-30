import os
import sys

from click.testing import CliRunner
from unittest.mock import MagicMock, patch

BASE_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, BASE_DIR)
from clica import cli  # noqa: E402


def _server_error(status, body):
    mocked = MagicMock()
    mocked.status_code = status
    mocked.reason = "Internal Server Error"
    mocked.text = body
    mocked.json.side_effect = ValueError("not json")
    return mocked


def test_import_domain_prints_a_server_body_with_markup_characters(tmp_path):
    """A body rich reads as markup must not crash the error path."""
    archive = tmp_path / "domain.zip"
    archive.write_bytes(b"PK\x03\x04archive")
    body = "<html><body>500 Internal Server Error [/foo]</body></html>"

    with (
        patch("clica.API_URL", "https://example.test/api"),
        patch("clica.TOKEN", "test-token"),
        patch("clica.VERIFY_CERTIFICATE", True),
        patch("clica.requests.post", return_value=_server_error(500, body)),
    ):
        result = CliRunner().invoke(
            cli, ["import-domain", "--file", str(archive), "--name", "Imported"]
        )

    assert result.exit_code == 1
    assert "[/foo]" in result.output
    assert "MarkupError" not in repr(result.exception)


def test_import_domain_prints_a_trailing_backslash_once(tmp_path):
    """Escaping the body doubled a trailing backslash; the text is printed as-is."""
    archive = tmp_path / "domain.zip"
    archive.write_bytes(b"PK\x03\x04archive")
    body = "error text\\"

    with (
        patch("clica.API_URL", "https://example.test/api"),
        patch("clica.TOKEN", "test-token"),
        patch("clica.VERIFY_CERTIFICATE", True),
        patch("clica.requests.post", return_value=_server_error(500, body)),
    ):
        result = CliRunner().invoke(
            cli, ["import-domain", "--file", str(archive), "--name", "Imported"]
        )

    assert result.exit_code == 1
    assert "error text\\\n" in result.output or result.output.rstrip().endswith(
        "error text\\"
    )
    assert "error text\\\\" not in result.output


def _import_domain(archive, name, reply):
    with (
        patch("clica.API_URL", "https://example.test/api"),
        patch("clica.TOKEN", "test-token"),
        patch("clica.VERIFY_CERTIFICATE", True),
        patch("clica.requests.post", return_value=reply) as mock_post,
    ):
        result = CliRunner().invoke(
            cli, ["import-domain", "--file", str(archive), "--name", name]
        )
    return result, mock_post


def test_import_domain_prints_markup_characters_in_the_domain_name(tmp_path):
    archive = tmp_path / "domain.zip"
    archive.write_bytes(b"PK\x03\x04archive")
    result, _ = _import_domain(archive, "X [/y]", MagicMock(status_code=200))

    assert result.exit_code == 0, result.exception
    assert "Domain 'X [/y]' imported successfully" in result.output


def test_import_domain_prints_markup_characters_in_the_reason(tmp_path):
    archive = tmp_path / "domain.zip"
    archive.write_bytes(b"PK\x03\x04archive")
    refused = _server_error(500, "body")
    refused.reason = "Oops [/y]"
    result, _ = _import_domain(archive, "Imported", refused)

    assert isinstance(result.exception, SystemExit)
    assert "Oops [/y]" in result.output


def test_import_domain_prints_markup_characters_in_a_missing_path():
    result, _ = _import_domain("[/x].zip", "Imported", None)

    assert isinstance(result.exception, SystemExit)
    assert "File not found: [/x].zip" in result.output


def test_import_domain_encodes_the_filename(tmp_path):
    archive = tmp_path / "Domaine d\u2019essai.zip"
    archive.write_bytes(b"PK\x03\x04archive")
    result, mock_post = _import_domain(archive, "Imported", MagicMock(status_code=200))

    assert result.exit_code == 0, result.exception
    assert (
        mock_post.call_args.kwargs["headers"]["Content-Disposition"]
        == "attachment;filename*=UTF-8''Domaine%20d%E2%80%99essai.zip"
    )


def test_import_assets_encodes_the_filename(tmp_path):
    source = tmp_path / "Actifs d\u2019essai.csv"
    source.write_text("name\nServer\n")
    reply = MagicMock(status_code=200, reason="OK", url="https://example.test")
    reply.json.return_value = {"results": {}}
    with (
        patch("clica.API_URL", "https://example.test/api"),
        patch("clica.TOKEN", "test-token"),
        patch("clica.resolve_folder_id", return_value="folder-id"),
        patch("clica.requests.post", return_value=reply) as mock_post,
    ):
        result = CliRunner().invoke(
            cli, ["import-assets", "--file", str(source), "--folder", "Default"]
        )

    assert result.exit_code == 0, result.exception
    assert (
        mock_post.call_args.kwargs["headers"]["Content-Disposition"]
        == "attachment;filename*=UTF-8''Actifs%20d%E2%80%99essai.csv"
    )
