import json
import os
import requests
import sys
import tempfile
from click.testing import CliRunner
from unittest.mock import MagicMock, call, patch

BASE_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, BASE_DIR)
from clica import (  # noqa: E402
    ensure_identifier,
    import_risk_assessment,
    upload_attachment,
)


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


def failure(status_code, payload):
    mocked_response = MagicMock()
    mocked_response.status_code = status_code
    mocked_response.reason = "Bad Request"
    mocked_response.text = json.dumps(payload)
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


def test_upload_attachment_takes_an_evidence_uuid_without_a_lookup():
    with tempfile.NamedTemporaryFile(suffix=".pdf", delete=False) as handle:
        handle.write(b"evidence bytes")
        file_path = handle.name
    evidence_uuid = "8d1b7f0c-3a4e-4d2b-9c1e-5f6a7b8c9d0e"
    try:
        with (
            patch("clica.API_URL", "https://example.test/api"),
            patch("clica.TOKEN", "test-token"),
            patch("clica.VERIFY_CERTIFICATE", True),
            patch("clica.requests.get") as mock_get,
            patch("clica.requests.post", return_value=response({})) as mock_post,
        ):
            result = CliRunner().invoke(
                upload_attachment, ["--file", file_path, "--name", evidence_uuid]
            )
    finally:
        os.unlink(file_path)

    assert result.exit_code == 0
    mock_get.assert_not_called()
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
            patch("clica.requests.get") as mock_get,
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
    mock_get.assert_not_called()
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
