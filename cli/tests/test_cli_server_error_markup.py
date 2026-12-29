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
    body = '<html><body>500 Internal Server Error [/foo]</body></html>'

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
    assert "error text\\\n" in result.output or result.output.rstrip().endswith("error text\\")
    assert "error text\\\\" not in result.output
