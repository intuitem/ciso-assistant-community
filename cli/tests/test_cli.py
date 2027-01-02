import io
import os
import pytest
import requests
import sys
import tempfile
import zipfile
from click.testing import CliRunner
from unittest.mock import MagicMock, call, patch

BASE_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, BASE_DIR)
import clica  # noqa: E402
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


def test_import_assets_fails_when_the_server_error_is_not_json(tmp_path):
    source = tmp_path / "assets.csv"
    source.write_text("name\nServer\n")

    refused = MagicMock()
    refused.status_code = 500
    refused.reason = "Internal Server Error"
    refused.url = "https://example.test/api/data-wizard/load-file/"
    refused.text = "<html><body>500 Internal Server Error [/foo]</body></html>"
    refused.json.side_effect = ValueError("not json")

    with (
        patch("clica.API_URL", "https://example.test/api"),
        patch("clica.TOKEN", "test-token"),
        patch("clica.VERIFY_CERTIFICATE", True),
        patch(
            "clica.resolve_folder_id",
            return_value="11111111-1111-1111-1111-111111111111",
        ),
        patch("clica.requests.post", return_value=refused),
    ):
        result = CliRunner().invoke(
            cli,
            ["import-assets", "--file", str(source), "--folder", "Default"],
        )

    assert result.exit_code == 1, result.output
    # Exit 1 on its own would also be an uncaught exception; the command is
    # meant to report the failure and exit.
    assert isinstance(result.exception, SystemExit)
    assert "Internal Server Error" in result.output


def test_import_assets_succeeds_when_the_server_accepts_the_file(tmp_path):
    source = tmp_path / "assets.csv"
    source.write_text("name\nServer\n")

    accepted = MagicMock()
    accepted.status_code = 200
    accepted.reason = "OK"
    accepted.url = "https://example.test/api/data-wizard/load-file/"
    accepted.json.return_value = {"results": []}
    accepted.text = '{"results": []}'

    with (
        patch("clica.API_URL", "https://example.test/api"),
        patch("clica.TOKEN", "test-token"),
        patch("clica.VERIFY_CERTIFICATE", True),
        patch(
            "clica.resolve_folder_id",
            return_value="11111111-1111-1111-1111-111111111111",
        ),
        patch("clica.requests.post", return_value=accepted),
    ):
        result = CliRunner().invoke(
            cli,
            ["import-assets", "--file", str(source), "--folder", "Default"],
        )

    assert result.exit_code == 0, result.output


def _zip_body():
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("dump.json", "{}")
    return buffer.getvalue()


ZIP_BODY = _zip_body()


def _export(target, chunks, *options, get=None, headers=None):
    res = MagicMock(status_code=200)
    res.__enter__.return_value = res
    res.__exit__.return_value = False
    res.iter_content.return_value = chunks
    res.headers = headers or {}
    get = get or MagicMock()
    get.return_value = res
    with (
        patch("clica.API_URL", "https://example.test/api"),
        patch("clica.TOKEN", "test-token"),
        patch("clica.requests.get", get),
    ):
        return CliRunner().invoke(
            cli,
            [
                "export-domain",
                "--folder",
                "11111111-1111-1111-1111-111111111111",
                "--output",
                str(target),
                *options,
            ],
        )


def _dropped_connection():
    yield ZIP_BODY[:20]
    raise requests.exceptions.ChunkedEncodingError("connection lost")


@pytest.mark.parametrize(
    "options, params",
    [([], {}), (["--include-assignments"], {"include_assignments": "true"})],
    ids=["default", "opted-in"],
)
def test_export_domain_sends_assignments_only_on_request(tmp_path, options, params):
    get = MagicMock()

    result = _export(tmp_path / "domain.zip", [ZIP_BODY], *options, get=get)

    assert result.exit_code == 0, result.output
    assert get.call_args.kwargs["params"] == params


@pytest.mark.parametrize("hidden", [0, 7])
def test_import_domain_warns_about_left_out_objects(tmp_path, hidden):
    archive = tmp_path / "domain.zip"
    archive.write_bytes(ZIP_BODY)
    response = MagicMock(status_code=200)
    response.json.return_value = {"hidden_objects": hidden}
    with (
        patch.object(clica, "TOKEN", "test-token"),
        patch.object(clica.requests, "post", return_value=response),
    ):
        result = CliRunner().invoke(
            clica.cli, ["import-domain", "--file", str(archive)]
        )

    assert result.exit_code == 0, result.output
    assert ("depend on: 7" in " ".join(result.output.split())) == bool(hidden)


def test_export_domain_warns_about_left_out_objects(tmp_path):
    result = _export(
        tmp_path / "domain.zip", [ZIP_BODY], headers={"X-Hidden-Objects": "7"}
    )

    assert result.exit_code == 0, result.output
    assert "depend on: 7" in result.output.replace("\n", " ")


def test_export_domain_writes_into_the_existing_file(tmp_path):
    real = tmp_path / "real.zip"
    real.write_bytes(b"old export")
    real.chmod(0o640)
    before = real.stat()
    target = tmp_path / "latest.zip"
    target.symlink_to(real)

    result = _export(target, [ZIP_BODY])

    assert result.exit_code == 0, result.output
    assert target.is_symlink()
    assert real.read_bytes() == ZIP_BODY
    assert (real.stat().st_ino, real.stat().st_mode) == (before.st_ino, before.st_mode)


@pytest.mark.parametrize(
    "chunks",
    [_dropped_connection(), [ZIP_BODY[:20]], [], [b"<html>login</html>"]],
    ids=["dropped", "truncated", "empty", "not-a-zip"],
)
def test_export_domain_keeps_the_old_archive_when_the_download_is_bad(tmp_path, chunks):
    target = tmp_path / "domain.zip"
    target.write_bytes(b"old export")

    result = _export(target, chunks)

    assert result.exit_code == 1
    assert "Export failed" in result.output
    assert target.read_bytes() == b"old export"


def test_export_domain_reports_a_failed_save(tmp_path):
    result = _export(tmp_path / "missing" / "[prod].zip", [ZIP_BODY])

    assert result.exit_code == 1
    assert "Export failed" in result.output
    assert "[prod].zip" in result.output.replace("\n", "")


def test_get_global_folder_id_reports_a_reply_that_is_not_json(capsys, monkeypatch):
    monkeypatch.setattr(clica, "GLOBAL_FOLDER_ID", None)
    not_json = MagicMock()
    not_json.status_code = 200
    not_json.json.side_effect = ValueError("Expecting value")
    not_json.text = "<html>proxy login</html>"

    with patch("clica.requests.get", return_value=not_json):
        assert clica.get_global_folder_id() is None

    assert "didn't reply with a JSON object" in capsys.readouterr().err


def test_get_global_folder_id_reports_a_reply_without_a_global_folder(
    capsys, monkeypatch
):
    monkeypatch.setattr(clica, "GLOBAL_FOLDER_ID", None)

    with patch("clica.requests.get", return_value=response({"count": 0})):
        assert clica.get_global_folder_id() is None

    assert "without a global folder" in capsys.readouterr().err


def test_get_global_folder_id_keeps_the_id_it_resolved(capsys, monkeypatch):
    monkeypatch.setattr(clica, "GLOBAL_FOLDER_ID", None)
    payload = {
        "results": [
            {"id": "other", "content_type": "CL"},
            {"id": "root-id", "content_type": "GLOBAL"},
        ]
    }

    with patch("clica.requests.get", return_value=response(payload)):
        assert clica.get_global_folder_id() == "root-id"

    assert capsys.readouterr().err == ""


@pytest.mark.parametrize("payload", [None, [], "ok"])
def test_get_global_folder_id_reports_a_reply_that_is_not_an_object(
    capsys, monkeypatch, payload
):
    monkeypatch.setattr(clica, "GLOBAL_FOLDER_ID", None)
    not_an_object = response(payload)
    not_an_object.text = "not an object"

    with patch("clica.requests.get", return_value=not_an_object):
        assert clica.get_global_folder_id() is None

    assert "didn't reply with a JSON object" in capsys.readouterr().err


def test_ids_map_reports_a_reply_that_is_not_json(capsys):
    not_json = MagicMock()
    not_json.status_code = 200
    not_json.json.side_effect = ValueError("Expecting value")
    not_json.text = "<html>proxy login</html>"

    with (
        patch("clica.TOKEN", "test-token"),
        patch("clica.requests.get", return_value=not_json),
    ):
        with pytest.raises(SystemExit) as exit_info:
            clica.ids_map("folders")

    assert exit_info.value.code == 1
    assert "didn't reply with a JSON object" in capsys.readouterr().err


def test_ids_map_reports_a_failed_lookup_on_stderr(capsys):
    bad_gateway = MagicMock()
    bad_gateway.status_code = 502
    bad_gateway.reason = "Bad Gateway"
    bad_gateway.text = "upstream down"

    with (
        patch("clica.TOKEN", "test-token"),
        patch("clica.requests.get", return_value=bad_gateway),
    ):
        with pytest.raises(SystemExit) as exit_info:
            clica.ids_map("folders")

    captured = capsys.readouterr()
    assert exit_info.value.code == 1
    assert captured.out == ""
    assert "502 Bad Gateway" in captured.err


def test_get_folders_exits_non_zero_when_the_reply_is_not_json():
    not_json = MagicMock()
    not_json.status_code = 200
    not_json.json.side_effect = ValueError("Expecting value")
    not_json.text = "<html>proxy login</html>"

    with (
        patch("clica.TOKEN", "test-token"),
        patch("clica.requests.get", return_value=not_json),
    ):
        result = CliRunner().invoke(cli, ["get-folders"])

    assert result.exit_code == 1
    assert "didn't reply with a JSON object" in result.output
def _accepted_import(payload):
    accepted = MagicMock()
    accepted.status_code = 200
    accepted.reason = "OK"
    accepted.url = "https://example.test/api/data-wizard/load-file/"
    accepted.json.return_value = payload
    accepted.text = str(payload)
    return accepted


def _run_import_assets(tmp_path, payload=None, response=None):
    source = tmp_path / "assets.csv"
    source.write_text("name\nServer\n")

    with (
        patch("clica.API_URL", "https://example.test/api"),
        patch("clica.TOKEN", "test-token"),
        patch("clica.VERIFY_CERTIFICATE", True),
        patch(
            "clica.resolve_folder_id",
            return_value="11111111-1111-1111-1111-111111111111",
        ),
        patch(
            "clica.requests.post",
            return_value=response
            if response is not None
            else _accepted_import(payload),
        ),
    ):
        return CliRunner().invoke(
            cli,
            ["import-assets", "--file", str(source), "--folder", "Default"],
        )


def test_import_assets_fails_when_rows_were_rejected(tmp_path):
    # The endpoint answers 200 with the per-row report inside, so the status
    # code alone says nothing about whether the rows went in.
    result = _run_import_assets(
        tmp_path,
        {
            "message": "File loaded successfully",
            "results": {
                "successful": 0,
                "created": 0,
                "updated": 0,
                "skipped": 0,
                "failed": 2,
                "stopped": False,
                "errors": [{"record": 1, "error": "name: required"}],
            },
        },
    )

    assert result.exit_code == 1, result.output
    assert "Import incomplete" in result.output
    assert "2 failed" in result.output


def test_import_assets_fails_when_a_sheet_in_a_multi_sheet_import_failed(tmp_path):
    report = {
        "successful": 1,
        "created": 1,
        "updated": 0,
        "skipped": 0,
        "failed": 0,
        "stopped": False,
        "errors": [],
    }
    failed_sheet = dict(report, successful=0, created=0, failed=3)

    result = _run_import_assets(
        tmp_path,
        {
            "message": "File loaded successfully",
            "results": {"processing": report, "personal_data": failed_sheet},
        },
    )

    assert result.exit_code == 1, result.output
    assert "3 failed" in result.output


def test_import_assets_fails_when_the_workbook_could_not_be_read(tmp_path):
    result = _run_import_assets(
        tmp_path,
        {
            "message": "File loaded successfully",
            "results": {
                "error": "Invalid processing workbook: expected a 'Processing' sheet"
            },
        },
    )

    assert result.exit_code == 1, result.output
    assert "Import failed" in result.output


def test_import_assets_fails_when_the_reply_has_no_report(tmp_path):
    # A 200 without a results object says nothing about the rows: an HTML page
    # from a proxy and an empty body both look like this.
    result = _run_import_assets(tmp_path, {"message": "File loaded successfully"})

    assert result.exit_code == 1, result.output
    assert "no way to tell whether the import worked" in result.output


def test_import_assets_fails_when_the_reply_is_not_json(tmp_path):
    page = MagicMock()
    page.status_code = 200
    page.reason = "OK"
    page.url = "https://example.test/api/data-wizard/load-file/"
    page.json.side_effect = ValueError("Expecting value")
    page.text = "<html>proxy</html>"

    result = _run_import_assets(tmp_path, response=page)

    assert result.exit_code == 1, result.output
    assert "no way to tell whether the import worked" in result.output


def test_import_assets_fails_when_the_import_stopped_on_a_conflict(tmp_path):
    result = _run_import_assets(
        tmp_path,
        {
            "message": "File loaded successfully",
            "results": {
                "successful": 0,
                "created": 0,
                "updated": 0,
                "skipped": 0,
                "failed": 1,
                "stopped": True,
                "errors": [{"record": 1, "error": "name: already exists"}],
            },
        },
    )

    assert result.exit_code == 1, result.output
    assert "stopped on the first conflict" in result.output


def test_import_assets_fails_when_a_report_lists_errors_without_a_failed_count(
    tmp_path,
):
    # The EBIOS ARM path records a rejected row in errors without counting it
    # as failed, so a report with errors and failed 0 is still an incomplete import.
    result = _run_import_assets(
        tmp_path,
        {
            "message": "File loaded successfully",
            "results": {
                "successful": 2,
                "failed": 0,
                "errors": [{"asset": "Server", "error": "name: already exists"}],
                "details": {},
            },
        },
    )

    assert result.exit_code == 1, result.output
    assert "1 error(s)" in result.output


def test_import_assets_reports_the_successful_count_of_a_compliance_assessment(
    tmp_path,
):
    # A compliance assessment report counts applied rows in `successful` only,
    # so a summary built from created/updated/skipped/failed reads as if
    # nothing had gone in.
    result = _run_import_assets(
        tmp_path,
        {
            "message": "File loaded successfully",
            "results": {
                "successful": 100,
                "created": 0,
                "updated": 0,
                "skipped": 0,
                "failed": 2,
                "errors": [{"record": 1, "error": "name: required"}],
            },
        },
    )

    assert result.exit_code == 1, result.output
    assert "100 successful" in result.output


def test_import_assets_ignores_row_payloads_that_hold_a_failed_column(tmp_path):
    # Rows ride along inside warnings; a column called "failed" is data, not
    # another report.
    result = _run_import_assets(
        tmp_path,
        {
            "message": "File loaded successfully",
            "results": {
                "successful": 1,
                "created": 1,
                "updated": 0,
                "skipped": 0,
                "failed": 0,
                "stopped": False,
                "errors": [],
                "warnings": [
                    {
                        "record": {"name": "Server", "failed": 7},
                        "error": "lifecycle_stage: unknown, using default",
                    }
                ],
            },
        },
    )

    assert result.exit_code == 0, result.output
