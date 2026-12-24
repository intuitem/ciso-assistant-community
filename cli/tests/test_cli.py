import hashlib
import json
import os
import sys
import tempfile
from click.testing import CliRunner
from unittest.mock import MagicMock, call, patch

BASE_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, BASE_DIR)
from clica import ensure_identifier, import_risk_assessment, restore_full  # noqa: E402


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


def _restore_source(dest, attachments=None):
    with open(os.path.join(dest, "backup.json.gz"), "wb") as f:
        f.write(b"backup-gzip-bytes")
    if attachments is None:
        return
    directory = os.path.join(dest, "attachments", "evidence-revisions")
    os.makedirs(directory, exist_ok=True)
    with open(os.path.join(dest, "backup-manifest.jsonl"), "w") as f:
        for entry in attachments:
            f.write(json.dumps({k: v for k, v in entry.items() if k != "body"}) + "\n")
    for entry in attachments:
        path = os.path.join(
            directory, f"{entry['evidence_id']}_v{entry['version']}_{entry['filename']}"
        )
        if entry.get("body") is not None:
            with open(path, "wb") as f:
                f.write(entry["body"])


def _restore_response(payload=None):
    mocked_response = MagicMock()
    mocked_response.status_code = 200
    mocked_response.json.return_value = payload or {"status": "success"}
    return mocked_response


def test_restore_full_says_when_only_the_database_will_be_restored():
    with tempfile.TemporaryDirectory() as dest:
        _restore_source(dest)
        with (
            patch("clica.API_URL", "https://example.test/api"),
            patch("clica.TOKEN", "test-token"),
            patch("clica.VERIFY_CERTIFICATE", True),
            patch("clica.requests.post", return_value=_restore_response()) as post,
        ):
            result = CliRunner().invoke(restore_full, ["--src-dir", dest])

        summary = result.output.replace("\n", " ")
        assert result.exit_code == 0, result.output
        assert "only the database will be restored" in summary
        assert "Database restored successfully" in summary
        assert "Full restore completed successfully" not in summary
        assert list(post.call_args.kwargs["files"]) == ["backup"]


def test_restore_full_reports_attachments_missing_from_the_backup_directory():
    entry = {
        "id": "rev-1",
        "evidence_id": "ev-1",
        "version": 1,
        "filename": "lost.pdf",
        "hash": hashlib.sha256(b"evidence bytes").hexdigest(),
        "body": None,
    }
    with tempfile.TemporaryDirectory() as dest:
        _restore_source(dest, [entry])
        with (
            patch("clica.API_URL", "https://example.test/api"),
            patch("clica.TOKEN", "test-token"),
            patch("clica.VERIFY_CERTIFICATE", True),
            patch("clica.requests.post", return_value=_restore_response()),
        ):
            result = CliRunner().invoke(restore_full, ["--src-dir", dest])

        summary = result.output.replace("\n", " ")
        assert result.exit_code == 1
        assert "1 attachment(s) are missing from the backup directory" in summary
        assert (
            "Restore incomplete: 1 attachment(s) missing from the backup directory"
            in summary
        )
        assert "Full restore completed successfully" not in summary


def test_restore_full_uploads_an_attachment_that_matches_its_hash():
    body = b"evidence bytes"
    entry = {
        "id": "rev-1",
        "evidence_id": "ev-1",
        "version": 1,
        "filename": "kept.pdf",
        "hash": hashlib.sha256(body).hexdigest(),
        "body": body,
    }
    with tempfile.TemporaryDirectory() as dest:
        _restore_source(dest, [entry])
        with (
            patch("clica.API_URL", "https://example.test/api"),
            patch("clica.TOKEN", "test-token"),
            patch("clica.VERIFY_CERTIFICATE", True),
            patch("clica.requests.post", return_value=_restore_response()) as post,
        ):
            result = CliRunner().invoke(restore_full, ["--src-dir", dest])

        summary = result.output.replace("\n", " ")
        assert result.exit_code == 0, result.output
        assert "Found 1 attachments to restore" in summary
        assert "Full restore completed successfully" in summary
        assert "attachments" in post.call_args.kwargs["files"]


def test_restore_full_counts_the_manifest_when_its_directory_is_gone():
    entry = {
        "id": "rev-1",
        "evidence_id": "ev-1",
        "version": 1,
        "filename": "lost.pdf",
        "hash": hashlib.sha256(b"evidence bytes").hexdigest(),
    }
    with tempfile.TemporaryDirectory() as dest:
        _restore_source(dest)
        with open(os.path.join(dest, "backup-manifest.jsonl"), "w") as f:
            f.write(json.dumps(entry) + "\n")
        with (
            patch("clica.API_URL", "https://example.test/api"),
            patch("clica.TOKEN", "test-token"),
            patch("clica.VERIFY_CERTIFICATE", True),
            patch("clica.requests.post", return_value=_restore_response()),
        ):
            result = CliRunner().invoke(restore_full, ["--src-dir", dest])

        summary = result.output.replace("\n", " ")
        assert result.exit_code == 1
        assert (
            "Restore incomplete: 1 attachment(s) missing from the backup directory"
            in summary
        )


def test_restore_full_fails_when_the_server_skips_attachments():
    with tempfile.TemporaryDirectory() as dest:
        _restore_source(dest)
        with (
            patch("clica.API_URL", "https://example.test/api"),
            patch("clica.TOKEN", "test-token"),
            patch("clica.VERIFY_CERTIFICATE", True),
            patch(
                "clica.requests.post",
                return_value=_restore_response({"status": "partial_success"}),
            ),
        ):
            result = CliRunner().invoke(restore_full, ["--src-dir", dest])

        summary = result.output.replace("\n", " ")
        assert result.exit_code == 1
        assert "Restore completed with warnings" in summary
        assert "Restore incomplete: the server skipped some attachments" in summary
