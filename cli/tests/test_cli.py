import os
import requests
import sys
import tempfile
from click.testing import CliRunner
from unittest.mock import MagicMock, call, patch

BASE_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, BASE_DIR)
from clica import cli, ensure_identifier, import_risk_assessment  # noqa: E402


def response(payload):
    mocked_response = MagicMock()
    mocked_response.status_code = 200
    mocked_response.json.return_value = payload
    return mocked_response


def test_ensure_identifier_resolves_framework_from_later_page():
    first_page = {
        "count": 3,
        "next": "/api/frameworks/?page=2",
        "results": [{"id": "first-id", "name": "First framework"}],
    }
    second_page = {
        "count": 3,
        "next": "https://example.test/api/frameworks/?page=3",
        "results": [{"id": "second-id", "name": "Second framework"}],
    }
    third_page = {
        "count": 3,
        "next": None,
        "results": [{"id": "third-id", "name": "Third framework"}],
    }

    with (
        patch("clica.API_URL", "https://example.test/api"),
        patch("clica.TOKEN", "test-token"),
        patch("clica.VERIFY_CERTIFICATE", True),
        patch(
            "clica.requests.get",
            side_effect=[
                response(first_page),
                response(second_page),
                response(third_page),
            ],
        ) as mock_get,
    ):
        assert (
            ensure_identifier("Third framework", "frameworks", "framework")
            == "third-id"
        )

    assert mock_get.call_args_list == [
        call(
            "https://example.test/api/frameworks",
            headers={"Authorization": "Token test-token"},
            verify=True,
        ),
        call(
            "https://example.test/api/frameworks/?page=2",
            headers={"Authorization": "Token test-token"},
            verify=True,
        ),
        call(
            "https://example.test/api/frameworks/?page=3",
            headers={"Authorization": "Token test-token"},
            verify=True,
        ),
    ]


def test_ensure_identifier_rejects_ambiguous_framework_name():
    frameworks = {
        "results": [
            {"id": "first-id", "name": "Duplicate framework"},
            {"id": "second-id", "name": "Duplicate framework"},
        ]
    }

    with (
        patch("clica.ids_map", return_value=frameworks),
        patch("clica.click.echo") as mock_echo,
    ):
        try:
            ensure_identifier("Duplicate framework", "frameworks", "framework")
        except SystemExit as exc:
            assert exc.code == 1
        else:
            raise AssertionError("Ambiguous framework name was not rejected")

    mock_echo.assert_called_once_with(
        "❌ Ambiguous framework name 'Duplicate framework', found 2", err=True
    )


class TestImportRiskAssessmentCommand:
    def test_import_risk_assessment_calls_backend(self):
        runner = CliRunner()
        with tempfile.NamedTemporaryFile(suffix=".xlsx", delete=False) as tmp:
            file_path = tmp.name

        try:
            with patch("clica.upload_data_wizard_file") as mock_upload:
                result = runner.invoke(
                    import_risk_assessment,
                    [
                        "--file",
                        file_path,
                        "--perimeter",
                        "Test Perimeter",
                        "--matrix",
                        "Test Matrix",
                        "--folder",
                        "Global",
                    ],
                )

                assert result.exit_code == 0
                mock_upload.assert_called_once_with(
                    model_type="RiskAssessment",
                    file_path=file_path,
                    folder="Global",
                    perimeter="Test Perimeter",
                    framework=None,
                    matrix="Test Matrix",
                    on_conflict="stop",
                    requires_folder=False,
                    requires_perimeter=False,
                    requires_framework=False,
                    requires_matrix=True,
                    name=None,
                )
        finally:
            os.unlink(file_path)

    def test_import_risk_assessment_perimeter_is_optional(self):
        runner = CliRunner()
        with tempfile.NamedTemporaryFile(suffix=".xlsx", delete=False) as tmp:
            file_path = tmp.name

        try:
            with patch("clica.upload_data_wizard_file") as mock_upload:
                result = runner.invoke(
                    import_risk_assessment,
                    ["--file", file_path, "--matrix", "Test Matrix"],
                )

                assert result.exit_code == 0
                assert mock_upload.call_args.kwargs["perimeter"] is None
        finally:
            os.unlink(file_path)

    def test_import_risk_assessment_requires_matrix(self):
        runner = CliRunner()
        with tempfile.NamedTemporaryFile(suffix=".xlsx", delete=False) as tmp:
            file_path = tmp.name

        try:
            result = runner.invoke(
                import_risk_assessment,
                [
                    "--file",
                    file_path,
                    "--perimeter",
                    "Test Perimeter",
                ],
            )
            assert result.exit_code != 0
            assert "Missing option '--matrix'" in result.output
        finally:
            os.unlink(file_path)


class _StreamingResponse:
    """Minimal stand-in for a streamed requests response."""

    def __init__(self, chunks, declared_size=None, error=None):
        self.status_code = 200
        self.reason = "OK"
        self.text = ""
        self.headers = (
            {} if declared_size is None else {"Content-Length": str(declared_size)}
        )
        self._chunks = chunks
        self._error = error

    def __enter__(self):
        return self

    def __exit__(self, *exc_info):
        return False

    def iter_content(self, chunk_size=1):
        yield from self._chunks
        if self._error is not None:
            raise self._error


def test_export_domain_writes_the_archive_only_after_it_arrives(tmp_path):
    target = tmp_path / "domain.zip"
    body = b"PK\x03\x04archive"

    with (
        patch("clica.API_URL", "https://example.test/api"),
        patch("clica.TOKEN", "test-token"),
        patch("clica.VERIFY_CERTIFICATE", True),
        patch(
            "clica.requests.get",
            return_value=_StreamingResponse([body], declared_size=len(body)),
        ),
    ):
        result = CliRunner().invoke(
            cli,
            [
                "export-domain",
                "--folder",
                "11111111-1111-1111-1111-111111111111",
                "--output",
                str(target),
            ],
        )

    assert result.exit_code == 0, result.output
    assert target.read_bytes() == body
    assert not list(tmp_path.glob("*.part"))


def test_export_domain_saves_nothing_when_the_download_breaks(tmp_path):
    target = tmp_path / "domain.zip"

    with (
        patch("clica.API_URL", "https://example.test/api"),
        patch("clica.TOKEN", "test-token"),
        patch("clica.VERIFY_CERTIFICATE", True),
        patch(
            "clica.requests.get",
            return_value=_StreamingResponse(
                [b"PK\x03\x04half"],
                declared_size=4096,
                error=requests.exceptions.ChunkedEncodingError("connection lost"),
            ),
        ),
    ):
        result = CliRunner().invoke(
            cli,
            [
                "export-domain",
                "--folder",
                "11111111-1111-1111-1111-111111111111",
                "--output",
                str(target),
            ],
        )

    assert result.exit_code == 1
    assert "did not finish" in result.output
    assert not target.exists()
    assert not list(tmp_path.glob("*.part"))


def test_export_domain_rejects_a_body_shorter_than_it_was_told(tmp_path):
    target = tmp_path / "domain.zip"

    with (
        patch("clica.API_URL", "https://example.test/api"),
        patch("clica.TOKEN", "test-token"),
        patch("clica.VERIFY_CERTIFICATE", True),
        patch(
            "clica.requests.get",
            return_value=_StreamingResponse([b"PK\x03\x04half"], declared_size=4096),
        ),
    ):
        result = CliRunner().invoke(
            cli,
            [
                "export-domain",
                "--folder",
                "11111111-1111-1111-1111-111111111111",
                "--output",
                str(target),
            ],
        )

    assert result.exit_code == 1
    assert "Nothing was saved" in result.output
    assert not target.exists()
    assert not list(tmp_path.glob("*.part"))


def test_export_domain_leaves_a_file_it_did_not_create_alone(tmp_path):
    target = tmp_path / "domain.zip"
    foreign = tmp_path / "domain.zip.part"
    foreign.write_bytes(b"someone else's download")
    body = b"PK\x03\x04archive"

    with (
        patch("clica.API_URL", "https://example.test/api"),
        patch("clica.TOKEN", "test-token"),
        patch("clica.VERIFY_CERTIFICATE", True),
        patch(
            "clica.requests.get",
            return_value=_StreamingResponse([body], declared_size=len(body)),
        ),
    ):
        result = CliRunner().invoke(
            cli,
            [
                "export-domain",
                "--folder",
                "11111111-1111-1111-1111-111111111111",
                "--output",
                str(target),
            ],
        )

    assert result.exit_code == 0, result.output
    assert target.read_bytes() == body
    assert foreign.read_bytes() == b"someone else's download"


def test_export_domain_keeps_the_permissions_the_archive_had(tmp_path):
    target = tmp_path / "domain.zip"
    target.write_bytes(b"old export")
    target.chmod(0o640)
    body = b"PK\x03\x04archive"

    with (
        patch("clica.API_URL", "https://example.test/api"),
        patch("clica.TOKEN", "test-token"),
        patch("clica.VERIFY_CERTIFICATE", True),
        patch(
            "clica.requests.get",
            return_value=_StreamingResponse([body], declared_size=len(body)),
        ),
    ):
        result = CliRunner().invoke(
            cli,
            [
                "export-domain",
                "--folder",
                "11111111-1111-1111-1111-111111111111",
                "--output",
                str(target),
            ],
        )

    assert result.exit_code == 0, result.output
    assert target.read_bytes() == body
    assert target.stat().st_mode & 0o777 == 0o640


def test_export_domain_keeps_the_owner_of_the_archive_it_replaces(tmp_path):
    target = tmp_path / "domain.zip"
    target.write_bytes(b"old export")
    before = target.stat()
    body = b"PK\x03\x04archive"
    calls = []

    with (
        patch("clica.API_URL", "https://example.test/api"),
        patch("clica.TOKEN", "test-token"),
        patch("clica.VERIFY_CERTIFICATE", True),
        patch(
            "clica.requests.get",
            return_value=_StreamingResponse([body], declared_size=len(body)),
        ),
        patch(
            "clica.os.chown",
            side_effect=lambda path, uid, gid: calls.append((str(path), uid, gid)),
        ),
    ):
        result = CliRunner().invoke(
            cli,
            [
                "export-domain",
                "--folder",
                "11111111-1111-1111-1111-111111111111",
                "--output",
                str(target),
            ],
        )

    assert result.exit_code == 0, result.output
    assert len(calls) == 1
    assert calls[0][1:] == (before.st_uid, before.st_gid)


def test_export_domain_warns_when_it_cannot_keep_the_owner(tmp_path):
    target = tmp_path / "domain.zip"
    target.write_bytes(b"old export")
    body = b"PK\x03\x04archive"

    with (
        patch("clica.API_URL", "https://example.test/api"),
        patch("clica.TOKEN", "test-token"),
        patch("clica.VERIFY_CERTIFICATE", True),
        patch(
            "clica.requests.get",
            return_value=_StreamingResponse([body], declared_size=len(body)),
        ),
        patch("clica.os.chown", side_effect=PermissionError("Operation not permitted")),
    ):
        result = CliRunner().invoke(
            cli,
            [
                "export-domain",
                "--folder",
                "11111111-1111-1111-1111-111111111111",
                "--output",
                str(target),
            ],
        )

    assert result.exit_code == 0, result.output
    assert "belongs to the invoking user" in result.output
    assert target.read_bytes() == body


def test_export_domain_writes_through_a_symlinked_output(tmp_path):
    real = tmp_path / "real.zip"
    real.write_bytes(b"old export")
    target = tmp_path / "domain.zip"
    target.symlink_to(real)
    body = b"PK\x03\x04archive"

    with (
        patch("clica.API_URL", "https://example.test/api"),
        patch("clica.TOKEN", "test-token"),
        patch("clica.VERIFY_CERTIFICATE", True),
        patch(
            "clica.requests.get",
            return_value=_StreamingResponse([body], declared_size=len(body)),
        ),
    ):
        result = CliRunner().invoke(
            cli,
            [
                "export-domain",
                "--folder",
                "11111111-1111-1111-1111-111111111111",
                "--output",
                str(target),
            ],
        )

    assert result.exit_code == 0, result.output
    # The archive is moved onto the path as given, so the link is replaced.
    assert not target.is_symlink()
    assert target.read_bytes() == body
    assert real.read_bytes() == b"old export"


def test_export_domain_reports_a_failed_save_and_keeps_the_old_archive(tmp_path):
    target = tmp_path / "domain.zip"
    target.write_bytes(b"old export")
    body = b"PK\x03\x04archive"

    with (
        patch("clica.API_URL", "https://example.test/api"),
        patch("clica.TOKEN", "test-token"),
        patch("clica.VERIFY_CERTIFICATE", True),
        patch(
            "clica.requests.get",
            return_value=_StreamingResponse([body], declared_size=len(body)),
        ),
        patch(
            "pathlib.Path.replace",
            side_effect=OSError("Read-only file system"),
        ),
    ):
        result = CliRunner().invoke(
            cli,
            [
                "export-domain",
                "--folder",
                "11111111-1111-1111-1111-111111111111",
                "--output",
                str(target),
            ],
        )

    assert result.exit_code == 1
    assert "could not be saved" in result.output
    assert target.read_bytes() == b"old export"
    assert not list(tmp_path.glob("*.part"))


def test_export_domain_still_saves_when_chmod_is_not_supported(tmp_path):
    target = tmp_path / "domain.zip"
    body = b"PK\x03\x04archive"

    with (
        patch("clica.API_URL", "https://example.test/api"),
        patch("clica.TOKEN", "test-token"),
        patch("clica.VERIFY_CERTIFICATE", True),
        patch(
            "clica.requests.get",
            return_value=_StreamingResponse([body], declared_size=len(body)),
        ),
        patch("clica.os.chmod", side_effect=OSError("Operation not supported")),
    ):
        result = CliRunner().invoke(
            cli,
            [
                "export-domain",
                "--folder",
                "11111111-1111-1111-1111-111111111111",
                "--output",
                str(target),
            ],
        )

    assert result.exit_code == 0, result.output
    assert target.read_bytes() == body
    assert not list(tmp_path.glob("*.part"))


def test_export_domain_accepts_an_output_name_near_the_filesystem_limit(tmp_path):
    target = tmp_path / ("d" * 250 + ".zip")
    body = b"PK\x03\x04archive"

    with (
        patch("clica.API_URL", "https://example.test/api"),
        patch("clica.TOKEN", "test-token"),
        patch("clica.VERIFY_CERTIFICATE", True),
        patch(
            "clica.requests.get",
            return_value=_StreamingResponse([body], declared_size=len(body)),
        ),
    ):
        result = CliRunner().invoke(
            cli,
            [
                "export-domain",
                "--folder",
                "11111111-1111-1111-1111-111111111111",
                "--output",
                str(target),
            ],
        )

    assert result.exit_code == 0, result.output
    assert target.read_bytes() == body
    assert not list(tmp_path.glob("*.part"))
