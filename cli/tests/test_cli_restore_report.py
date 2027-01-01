"""Tests for clica's restore_full command."""

import gzip
import hashlib
import json
import os
import sys
import tempfile

from click.testing import CliRunner
from unittest.mock import MagicMock, patch

BASE_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, BASE_DIR)
from clica import restore_full  # noqa: E402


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


def test_restore_full_says_when_the_reply_is_not_json():
    not_json = MagicMock()
    not_json.status_code = 200
    not_json.json.side_effect = ValueError("Expecting value")
    not_json.text = "<html>proxy login</html>"

    with tempfile.TemporaryDirectory() as dest:
        _restore_source(dest)
        with (
            patch("clica.API_URL", "https://example.test/api"),
            patch("clica.TOKEN", "test-token"),
            patch("clica.VERIFY_CERTIFICATE", True),
            patch("clica.requests.post", return_value=not_json),
        ):
            result = CliRunner().invoke(restore_full, ["--src-dir", dest])

    assert result.exit_code == 1
    assert "outcome is unknown" in result.output.replace("\n", " ")
    assert "restored successfully" not in result.output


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
        _restore_source(dest, revision_ids=["rev-1"])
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


def test_restore_full_fails_when_the_server_reports_attachment_errors():
    with tempfile.TemporaryDirectory() as dest:
        _restore_source(dest)
        with (
            patch("clica.API_URL", "https://example.test/api"),
            patch("clica.TOKEN", "test-token"),
            patch("clica.VERIFY_CERTIFICATE", True),
            patch(
                "clica.requests.post",
                return_value=_restore_response(
                    {"status": "partial_success", "attachment_errors_count": 2}
                ),
            ),
        ):
            result = CliRunner().invoke(restore_full, ["--src-dir", dest])

        summary = result.output.replace("\n", " ")
        assert result.exit_code == 1
        assert "Restore completed with warnings" in summary
        assert (
            "Restore incomplete: the server reported 2 attachment error(s)" in summary
        )


def _entry(revision_id, body=b"evidence bytes"):
    return {
        "id": revision_id,
        "evidence_id": f"ev-{revision_id}",
        "version": 1,
        "filename": "report.pdf",
        "hash": hashlib.sha256(body).hexdigest(),
        "body": body,
    }


def _run_restore(dest):
    with (
        patch("clica.API_URL", "https://example.test/api"),
        patch("clica.TOKEN", "test-token"),
        patch("clica.VERIFY_CERTIFICATE", True),
        patch("clica.requests.post", return_value=_restore_response()) as post,
    ):
        result = CliRunner().invoke(restore_full, ["--src-dir", dest])
    return result, result.output.replace("\n", " "), post


def test_restore_full_ignores_manifest_entries_the_dump_does_not_have():
    with tempfile.TemporaryDirectory() as dest:
        _restore_source(dest, [_entry("kept"), _entry("deleted")], ["kept"])
        result, summary, _ = _run_restore(dest)

    assert result.exit_code == 0, result.output
    assert "Found 1 attachments to restore" in summary
    assert "Full restore completed successfully" in summary


def test_restore_full_reports_attachments_the_backup_failed_to_download():
    with tempfile.TemporaryDirectory() as dest:
        _restore_source(dest, [_entry("kept")], ["kept", "never-downloaded"])
        result, summary, _ = _run_restore(dest)

    assert result.exit_code == 1
    assert "Restore incomplete: 1 attachment(s) missing" in summary


def test_restore_full_fails_when_attachment_files_have_no_manifest():
    with tempfile.TemporaryDirectory() as dest:
        _restore_source(dest, [_entry("kept")])
        os.remove(os.path.join(dest, "backup-manifest.jsonl"))
        result, summary, _ = _run_restore(dest)

    assert result.exit_code == 1
    assert "attachment files were found but not restored" in summary


def test_restore_full_stops_before_uploading_an_unreadable_dump():
    with tempfile.TemporaryDirectory() as dest:
        _restore_source(dest, [_entry("kept")])
        with open(os.path.join(dest, "backup.json.gz"), "wb") as f:
            f.write(b"not gzip")
        result, summary, post = _run_restore(dest)

    assert result.exit_code == 1
    assert "could not read backup.json.gz" in summary
    post.assert_not_called()


def _restore_source(dest, attachments=None, revision_ids=None):
    if revision_ids is None:
        revision_ids = [entry["id"] for entry in attachments or []]
    objects = [
        {
            "model": "core.evidencerevision",
            "pk": revision_id,
            "fields": {"attachment": f"evidence-revisions/{revision_id}"},
        }
        for revision_id in revision_ids
    ]
    objects.append(
        {"model": "core.evidencerevision", "pk": "link", "fields": {"attachment": ""}}
    )
    with gzip.open(os.path.join(dest, "backup.json.gz"), "wt") as f:
        json.dump([{"meta": []}, objects], f)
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


def test_restore_full_prints_markup_characters_in_a_mismatched_filename():
    entry = {**_entry("rev-1"), "filename": "report[bold].pdf", "hash": "0" * 64}
    with tempfile.TemporaryDirectory() as dest:
        _restore_source(dest, [entry])
        _, summary, _ = _run_restore(dest)

    assert "Hash mismatch for report[bold].pdf, skipping" in summary
