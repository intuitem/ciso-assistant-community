"""Integrity files of the audit ZIP export, and the RFC 3161 client they use.

fixtures/timestamp/reply.tsr is a real TimeStampResp from a throwaway test TSA
(root in test-tsa-root.pem) for the 4 bytes b"test", nonce 0x6C74A77F3F4F9EBE.
"""

# ruff: noqa: F811  (fixtures imported from another test module)
import hashlib
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock
from urllib.parse import urlparse

import pytest
import requests
from asn1crypto import tsp
from auditlog.models import LogEntry
from django.core.files.storage import default_storage
from rest_framework import serializers as drf_serializers

from core.models import RequirementAssessment
from core.tests.test_audit_archive_export import (  # noqa: F401  (fixtures)
    _archive,
    _attach,
    admin_client,
    app_config,
    audit,
)
from core.timestamping import (
    TimestampError,
    build_request,
    check_response,
    request_timestamp,
)
from global_settings.models import GlobalSettings
from global_settings.serializers import GeneralSettingsSerializer
from iam.signals import EXPORT_ACTION

FIXTURES = Path(__file__).parent / "fixtures" / "timestamp"
REPLY = (FIXTURES / "reply.tsr").read_bytes()
DATA = b"test"
DIGEST = hashlib.sha256(DATA).hexdigest()
NONCE = 0x6C74A77F3F4F9EBE
TSA_URL = "http://tsa.example.com/tsr"
# `openssl ts -reply -in reply.tsr -text`: "Time stamp: Nov 30 07:52:51 2026 GMT"
TSA_TIME = datetime(2026, 11, 30, 7, 52, 51, tzinfo=timezone.utc)


@pytest.fixture
def general(app_config):
    general, _ = GlobalSettings.objects.get_or_create(name="general")
    return general


@pytest.fixture
def tsa_enabled(general):
    general.value = {**(general.value or {}), "tsa_url": TSA_URL}
    general.save()


def _fake_tsa(reply=REPLY, status_code=200):
    response = mock.MagicMock(status_code=status_code)
    response.__enter__.return_value = response
    response.raw.read1.side_effect = [reply, b""]
    return response


def _rejection():
    """A TimeStampResp without token. asn1crypto refuses to build one (it
    marks the token required), so wrap the status in a SEQUENCE by hand."""
    status = tsp.PKIStatusInfo(
        {"status": "rejection", "status_string": ["bad request"]}
    ).dump()
    return bytes([0x30, len(status)]) + status


class TestRequestAndResponse:
    def test_request_carries_digest_and_nonce(self):
        raw, nonce = build_request(DIGEST)
        request = tsp.TimeStampReq.load(raw)
        imprint = request["message_imprint"]
        assert imprint["hash_algorithm"]["algorithm"].native == "sha256"
        assert imprint["hashed_message"].native.hex() == DIGEST
        assert request["nonce"].native == nonce
        assert request["cert_req"].native is True

    def test_request_rejects_a_non_sha256_digest(self):
        with pytest.raises(ValueError):
            build_request("abcd")

    def test_valid_reply_gives_the_tsa_time(self):
        assert check_response(REPLY, DIGEST, NONCE) == TSA_TIME

    def test_reply_for_another_digest_is_refused(self):
        with pytest.raises(TimestampError, match="different digest"):
            check_response(REPLY, hashlib.sha256(b"other").hexdigest(), NONCE)

    def test_reply_with_another_nonce_is_refused(self):
        with pytest.raises(TimestampError, match="nonce"):
            check_response(REPLY, DIGEST, NONCE + 1)

    def test_rejection_is_refused(self):
        with pytest.raises(TimestampError, match="rejection"):
            check_response(_rejection(), DIGEST, None)

    def test_redirect_body_is_not_read(self):
        """Requests reads a 3xx body unbounded to follow it, and even with
        allow_redirects=False to fill Response.next."""
        raw = mock.MagicMock(_original_response=None)

        def send(adapter, request, **kwargs):
            response = requests.Response()
            response.status_code = 302
            response.headers["Location"] = "http://tsa.example.com/elsewhere"
            response.raw = raw
            response.request = request
            response.url = request.url
            return response

        with mock.patch("requests.adapters.HTTPAdapter.send", send):
            with pytest.raises(TimestampError, match="302"):
                request_timestamp(TSA_URL, DIGEST)
        raw.read.assert_not_called()
        raw.read1.assert_not_called()
        raw.stream.assert_not_called()

    def test_garbage_is_refused(self):
        with pytest.raises(TimestampError, match="Unreadable"):
            check_response(b"<html>not a timestamp</html>", DIGEST, None)


@pytest.mark.django_db
class TestTsaUrlSetting:
    @pytest.fixture(autouse=True)
    def public_network_only(self, settings):
        settings.ALLOW_PRIVATE_NETWORK_REQUESTS = False

    def _update(self, general, url):
        GeneralSettingsSerializer().update(general, {"value": {"tsa_url": url}})

    def test_empty_disables(self, general, tsa_enabled):
        self._update(general, "")
        general.refresh_from_db()
        assert general.value["tsa_url"] == ""

    def test_plain_http_is_accepted(self, general):
        with mock.patch("global_settings.serializers.assert_public_url_unless_dev"):
            self._update(general, f"  {TSA_URL} ")
        general.refresh_from_db()
        assert general.value["tsa_url"] == TSA_URL

    @pytest.mark.parametrize(
        "url",
        [
            "ftp://tsa.example.com/",
            "tsa.example.com",
            "http://tsa.example.com/#x",
            "https://user:secret@tsa.example.com/",
            "http://tsa.example.com:abc/",
            "http://tsa.example.com:70000/",
            "http://[",
            "http://" + "a" * 64 + ".example/tsr",
            "   ",
        ],
    )
    def test_malformed_url_is_rejected(self, general, url):
        with pytest.raises(drf_serializers.ValidationError):
            self._update(general, url)

    @pytest.mark.parametrize("url", [False, 0, [], {}, None])
    def test_non_string_is_rejected(self, general, url):
        with pytest.raises(drf_serializers.ValidationError, match="string"):
            self._update(general, url)

    def test_null_is_rejected_without_a_stored_url(self, general):
        general.value = {k: v for k, v in general.value.items() if k != "tsa_url"}
        general.save()
        with pytest.raises(drf_serializers.ValidationError, match="string"):
            self._update(general, None)

    def test_private_address_is_rejected(self, general):
        with pytest.raises(drf_serializers.ValidationError, match="public"):
            self._update(general, "http://127.0.0.1/tsr")


@pytest.fixture
def evidence(audit):
    evidence = _attach(audit.folder, "Proof", "proof file.pdf")
    RequirementAssessment.objects.filter(
        compliance_assessment=audit, requirement__assessable=True
    ).first().evidences.add(evidence)
    return evidence


def _sums(archive):
    lines = archive.read("SHA256SUMS").decode().splitlines()
    return {name: digest for digest, name in (line.split("  ", 1) for line in lines)}


@pytest.mark.django_db
class TestArchiveSeal:
    def test_every_file_is_listed_with_its_hash(self, admin_client, audit, evidence):
        with _archive(admin_client, audit) as archive:
            names = set(archive.namelist())
            sums = _sums(archive)
            assert "evidences/proof file.pdf" in sums
            assert set(sums) == names - {"SHA256SUMS"}
            for name, digest in sums.items():
                assert hashlib.sha256(archive.read(name)).hexdigest() == digest
            assert "Issues found" not in archive.read("VERIFY.txt").decode()

    def test_export_log_records_the_hash_of_the_list(
        self, admin_client, audit, evidence
    ):
        with _archive(admin_client, audit) as archive:
            expected = hashlib.sha256(archive.read("SHA256SUMS")).hexdigest()
        entry = LogEntry.objects.filter(action=EXPORT_ACTION).latest("timestamp")
        assert entry.additional_data["sha256sums_hash"] == expected

    def test_file_changed_in_storage_is_reported(self, admin_client, audit, evidence):
        revision = evidence.last_revision
        with default_storage.open(revision.attachment.name, "wb") as stored:
            stored.write(b"tampered")
        with _archive(admin_client, audit) as archive:
            notes = archive.read("VERIFY.txt").decode()
        assert "File changed since its upload: evidences/proof file.pdf" in notes
        assert revision.attachment_hash in notes

    def test_missing_file_is_reported(self, admin_client, audit, evidence):
        default_storage.delete(evidence.last_revision.attachment.name)
        with _archive(admin_client, audit) as archive:
            assert "File missing from storage: Proof" in (
                archive.read("VERIFY.txt").decode()
            )

    def test_no_request_without_a_tsa_url(self, admin_client, audit, evidence):
        with mock.patch("core.archive_seal.request_timestamp") as ask:
            with _archive(admin_client, audit) as archive:
                assert "SHA256SUMS.tsr" not in archive.namelist()
        ask.assert_not_called()

    def test_one_timestamp_covers_the_list(
        self, admin_client, audit, evidence, tsa_enabled
    ):
        with mock.patch(
            "core.archive_seal.request_timestamp", return_value=(REPLY, TSA_TIME)
        ) as ask:
            with _archive(admin_client, audit) as archive:
                assert archive.read("SHA256SUMS.tsr") == REPLY
                notes = archive.read("VERIFY.txt").decode()
                assert urlparse(TSA_URL).hostname in notes
                assert TSA_URL not in notes
                digest = hashlib.sha256(archive.read("SHA256SUMS")).hexdigest()
        ask.assert_called_once_with(TSA_URL, digest)

    @pytest.mark.parametrize(
        "error", [TimestampError("refused"), requests.ConnectionError("down")]
    )
    def test_tsa_failure_keeps_the_export(
        self, admin_client, audit, evidence, tsa_enabled, error
    ):
        with mock.patch("core.archive_seal.request_timestamp", side_effect=error):
            with _archive(admin_client, audit) as archive:
                names = archive.namelist()
        assert "SHA256SUMS" in names
        assert "SHA256SUMS.tsr" not in names
