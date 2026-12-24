import hashlib
import json
import os
import requests
import struct
import sys
import tempfile
from click.testing import CliRunner
from unittest.mock import MagicMock, call, patch

BASE_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, BASE_DIR)
from clica import backup_full, ensure_identifier, import_risk_assessment  # noqa: E402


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


def _block(revision_id, evidence_id, version, filename, body, recorded_hash=None):
    header = {
        "id": revision_id,
        "evidence_id": evidence_id,
        "version": version,
        "filename": filename,
        "hash": recorded_hash or hashlib.sha256(body).hexdigest(),
        "size": len(body),
    }
    header_bytes = json.dumps(header).encode("utf-8")
    return struct.pack(">I", len(header_bytes) + len(body)) + header_bytes + body


def _stream(blocks):
    mocked_response = MagicMock()
    mocked_response.status_code = 200
    mocked_response.text = ""
    mocked_response.iter_content.return_value = iter([b"".join(blocks)])
    return mocked_response


def _dump():
    mocked_response = MagicMock()
    mocked_response.status_code = 200
    mocked_response.content = b"backup-gzip-bytes"
    return mocked_response


def _metadata(entries):
    return {
        "results": [
            {
                "id": revision_id,
                "evidence_id": evidence_id,
                "version": version,
                "filename": filename,
                "attachment_hash": recorded_hash,
            }
            for revision_id, evidence_id, version, filename, recorded_hash in entries
        ],
        "next": None,
    }


def test_backup_full_reports_success_when_every_attachment_matches():
    body = b"evidence bytes"
    metadata = _metadata(
        [("rev-1", "ev-1", 1, "report.pdf", hashlib.sha256(body).hexdigest())]
    )

    with tempfile.TemporaryDirectory() as dest:
        with (
            patch("clica.API_URL", "https://example.test/api"),
            patch("clica.TOKEN", "test-token"),
            patch("clica.VERIFY_CERTIFICATE", True),
            patch(
                "clica.requests.get",
                side_effect=[_dump(), response(metadata)],
            ),
            patch(
                "clica.requests.post",
                return_value=_stream([_block("rev-1", "ev-1", 1, "report.pdf", body)]),
            ),
        ):
            result = CliRunner().invoke(
                backup_full, ["--dest-dir", dest, "--no-resume"]
            )

        assert result.exit_code == 0, result.output
        assert "Full backup completed successfully" in result.output
        saved = os.path.join(
            dest, "attachments", "evidence-revisions", "ev-1_v1_report.pdf"
        )
        with open(saved, "rb") as f:
            assert f.read() == body
        with open(os.path.join(dest, "backup-manifest.jsonl")) as f:
            assert json.loads(f.readline())["id"] == "rev-1"


def test_backup_full_refuses_an_attachment_that_does_not_match_its_hash():
    body = b"evidence bytes"
    metadata = _metadata(
        [("rev-1", "ev-1", 1, "report.pdf", hashlib.sha256(body).hexdigest())]
    )
    tampered = _block(
        "rev-1",
        "ev-1",
        1,
        "report.pdf",
        b"tampered bytes",
        hashlib.sha256(body).hexdigest(),
    )

    with tempfile.TemporaryDirectory() as dest:
        with (
            patch("clica.API_URL", "https://example.test/api"),
            patch("clica.TOKEN", "test-token"),
            patch("clica.VERIFY_CERTIFICATE", True),
            patch(
                "clica.requests.get",
                side_effect=[_dump(), response(metadata)],
            ),
            patch("clica.requests.post", return_value=_stream([tampered])),
        ):
            result = CliRunner().invoke(
                backup_full, ["--dest-dir", dest, "--no-resume"]
            )

        assert result.exit_code == 1
        assert "does not match its recorded hash" in result.output
        summary = result.output.replace("\n", " ")
        assert "Backup incomplete: 0 missing, 1 failed hash verification" in summary
        assert "Full backup completed successfully" not in result.output
        assert not os.path.exists(
            os.path.join(
                dest, "attachments", "evidence-revisions", "ev-1_v1_report.pdf"
            )
        )
        manifest = os.path.join(dest, "backup-manifest.jsonl")
        assert not os.path.exists(manifest) or os.path.getsize(manifest) == 0


def test_backup_full_reports_attachments_the_server_did_not_send():
    body = b"evidence bytes"
    digest = hashlib.sha256(body).hexdigest()
    metadata = _metadata(
        [
            ("rev-1", "ev-1", 1, "kept.pdf", digest),
            ("rev-2", "ev-2", 1, "lost.pdf", digest),
        ]
    )

    with tempfile.TemporaryDirectory() as dest:
        with (
            patch("clica.API_URL", "https://example.test/api"),
            patch("clica.TOKEN", "test-token"),
            patch("clica.VERIFY_CERTIFICATE", True),
            patch(
                "clica.requests.get",
                side_effect=[_dump(), response(metadata)],
            ),
            patch(
                "clica.requests.post",
                return_value=_stream([_block("rev-1", "ev-1", 1, "kept.pdf", body)]),
            ),
        ):
            result = CliRunner().invoke(
                backup_full, ["--dest-dir", dest, "--no-resume"]
            )

        assert result.exit_code == 1
        assert "could not be read from the server's response" in result.output.replace(
            "\n", " "
        )
        assert "Backup incomplete: 1 missing" in result.output.replace("\n", " ")
        assert "Full backup completed successfully" not in result.output


def test_backup_full_drops_a_stale_manifest_entry_for_a_rejected_download():
    body = b"evidence bytes"
    digest = hashlib.sha256(body).hexdigest()
    metadata = _metadata([("rev-1", "ev-1", 1, "report.pdf", digest)])
    tampered = _block("rev-1", "ev-1", 1, "report.pdf", b"tampered bytes", digest)

    with tempfile.TemporaryDirectory() as dest:
        attachments = os.path.join(dest, "attachments", "evidence-revisions")
        os.makedirs(attachments)
        with open(os.path.join(attachments, "ev-1_v1_report.pdf"), "wb") as f:
            f.write(b"tampered bytes")
        manifest = os.path.join(dest, "backup-manifest.jsonl")
        with open(manifest, "w") as f:
            f.write(
                json.dumps(
                    {
                        "id": "rev-1",
                        "evidence_id": "ev-1",
                        "version": 1,
                        "filename": "report.pdf",
                        "hash": digest,
                        "downloaded": True,
                    }
                )
                + "\n"
            )

        with (
            patch("clica.API_URL", "https://example.test/api"),
            patch("clica.TOKEN", "test-token"),
            patch("clica.VERIFY_CERTIFICATE", True),
            patch(
                "clica.requests.get",
                side_effect=[_dump(), response(metadata)],
            ),
            patch("clica.requests.post", return_value=_stream([tampered])),
        ):
            result = CliRunner().invoke(
                backup_full, ["--dest-dir", dest, "--no-resume"]
            )

        assert result.exit_code == 1
        assert os.path.getsize(manifest) == 0


def test_backup_full_keeps_an_attachment_the_server_never_hashed():
    body = b"evidence bytes"
    metadata = _metadata([("rev-1", "ev-1", 1, "legacy.pdf", None)])
    header = {
        "id": "rev-1",
        "evidence_id": "ev-1",
        "version": 1,
        "filename": "legacy.pdf",
        "hash": None,
        "size": len(body),
    }
    header_bytes = json.dumps(header).encode("utf-8")
    block = struct.pack(">I", len(header_bytes) + len(body)) + header_bytes + body

    with tempfile.TemporaryDirectory() as dest:
        with (
            patch("clica.API_URL", "https://example.test/api"),
            patch("clica.TOKEN", "test-token"),
            patch("clica.VERIFY_CERTIFICATE", True),
            patch(
                "clica.requests.get",
                side_effect=[_dump(), response(metadata)],
            ),
            patch("clica.requests.post", return_value=_stream([block])),
        ):
            result = CliRunner().invoke(
                backup_full, ["--dest-dir", dest, "--no-resume"]
            )

        summary = result.output.replace("\n", " ")
        assert result.exit_code == 0
        assert "1 attachment(s) have no recorded hash on the server" in summary
        assert "Full backup completed successfully" in result.output
        saved = os.path.join(
            dest, "attachments", "evidence-revisions", "ev-1_v1_legacy.pdf"
        )
        with open(saved, "rb") as f:
            assert f.read() == body


def test_backup_full_survives_a_stream_that_breaks_mid_batch():
    body = b"evidence bytes"
    digest = hashlib.sha256(body).hexdigest()
    metadata = _metadata(
        [
            ("rev-1", "ev-1", 1, "kept.pdf", digest),
            ("rev-2", "ev-2", 1, "lost.pdf", digest),
        ]
    )

    def broken_stream():
        yield _block("rev-1", "ev-1", 1, "kept.pdf", body)
        raise requests.ConnectionError("connection reset by peer")

    stream = MagicMock()
    stream.status_code = 200
    stream.text = ""
    stream.iter_content.return_value = broken_stream()

    with tempfile.TemporaryDirectory() as dest:
        with (
            patch("clica.API_URL", "https://example.test/api"),
            patch("clica.TOKEN", "test-token"),
            patch("clica.VERIFY_CERTIFICATE", True),
            patch(
                "clica.requests.get",
                side_effect=[_dump(), response(metadata)],
            ),
            patch("clica.requests.post", return_value=stream),
        ):
            result = CliRunner().invoke(
                backup_full, ["--dest-dir", dest, "--no-resume"]
            )

        summary = result.output.replace("\n", " ")
        assert result.exit_code == 1
        assert "Error reading batch 1" in summary
        assert "Backup incomplete" in summary
        saved = os.path.join(
            dest, "attachments", "evidence-revisions", "ev-1_v1_kept.pdf"
        )
        with open(saved, "rb") as f:
            assert f.read() == body
        with open(os.path.join(dest, "backup-manifest.jsonl")) as f:
            assert [json.loads(line)["id"] for line in f] == ["rev-1"]
