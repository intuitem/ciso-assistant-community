"""RFC 3161 timestamps on evidence attachments.

fixtures/timestamp/reply.tsr is a real TimeStampResp from a throwaway test TSA
(root in test-tsa-root.pem) for the 4 bytes b"test", nonce 0x6C74A77F3F4F9EBE.
`openssl ts -verify -data <(printf test) -in reply.tsr -CAfile test-tsa-root.pem`
prints "Verification: OK".
"""

import hashlib
from io import StringIO
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

import pytest
import requests
from asn1crypto import tsp
from django.core.files.base import ContentFile
from django.core.management import CommandError, call_command
from django.db.models import QuerySet
from huey import MemoryHuey
from knox.models import AuthToken
from rest_framework import serializers as drf_serializers
from rest_framework.test import APIClient

from core.apps import startup
from core.models import Evidence, EvidenceRevision
from core.tasks import queue_evidence_timestamp, timestamp_evidence_revision
from core.timestamping import (
    TimestampError,
    build_request,
    check_response,
    request_timestamp,
)
from global_settings.models import GlobalSettings
from global_settings.serializers import GeneralSettingsSerializer
from iam.models import Folder, User, UserGroup

FIXTURES = Path(__file__).parent / "fixtures" / "timestamp"
REPLY = (FIXTURES / "reply.tsr").read_bytes()
DATA = b"test"
DIGEST = hashlib.sha256(DATA).hexdigest()
NONCE = 0x6C74A77F3F4F9EBE
TSA_URL = "http://tsa.example.com/tsr"
# `openssl ts -reply -in reply.tsr -text`: "Time stamp: Nov 30 07:52:51 2026 GMT"
TSA_TIME = datetime(2026, 11, 30, 7, 52, 51, tzinfo=timezone.utc)


@pytest.fixture
def app_config():
    startup(sender=None)


@pytest.fixture
def general(app_config):
    general, _ = GlobalSettings.objects.get_or_create(name="general")
    return general


@pytest.fixture
def tsa_enabled(general):
    general.value = {**(general.value or {}), "tsa_url": TSA_URL}
    general.save()


@pytest.fixture
def evidence(app_config, settings, tmp_path):
    settings.MEDIA_ROOT = str(tmp_path)
    root = Folder.objects.get(content_type=Folder.ContentType.ROOT)
    folder = Folder.objects.create(name="folder-timestamp", parent_folder=root)
    return Evidence.objects.create(name="Timestamped evidence", folder=folder)


def _revision(evidence, content=DATA):
    return EvidenceRevision.objects.create(
        evidence=evidence, attachment=ContentFile(content, name="proof.txt")
    )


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


@pytest.mark.django_db
class TestScheduling:
    def test_no_tsa_url_queues_nothing(self, general, evidence):
        with mock.patch("core.tasks.queue_evidence_timestamp") as task:
            with mock.patch("django.db.transaction.on_commit", lambda f, **_: f()):
                _revision(evidence)
        task.assert_not_called()

    def test_new_file_queues_a_timestamp(self, tsa_enabled, evidence):
        with mock.patch("core.tasks.queue_evidence_timestamp") as task:
            with mock.patch("django.db.transaction.on_commit", lambda f, **_: f()):
                revision = _revision(evidence)
        task.assert_called_once_with(revision.pk)

    def test_new_row_with_preset_hash_queues_a_timestamp(self, tsa_enabled, evidence):
        """Answer promotion creates the revision with its hash already set."""
        with mock.patch("core.tasks.queue_evidence_timestamp") as task:
            with mock.patch("django.db.transaction.on_commit", lambda f, **_: f()):
                revision = EvidenceRevision.objects.create(
                    evidence=evidence,
                    attachment=ContentFile(DATA, name="proof.txt"),
                    attachment_hash=DIGEST,
                )
        task.assert_called_once_with(revision.pk)

    def test_new_file_clears_the_old_token(self, tsa_enabled, evidence):
        with mock.patch("core.tasks.queue_evidence_timestamp"):
            revision = _revision(evidence)
            EvidenceRevision.objects.filter(pk=revision.pk).update(
                timestamp_token=REPLY, timestamped_at="2026-01-01T00:00:00Z"
            )
            revision.refresh_from_db()
            revision.attachment = ContentFile(b"changed", name="proof.txt")
            revision.save()
        revision.refresh_from_db()
        assert revision.timestamp_token is None
        assert revision.timestamped_at is None

    def test_stale_copy_keeps_a_fresh_token(self, tsa_enabled, evidence):
        with mock.patch("core.tasks.queue_evidence_timestamp"):
            revision = _revision(evidence)
        stale = EvidenceRevision.objects.get(pk=revision.pk)
        EvidenceRevision.objects.filter(pk=revision.pk).update(
            timestamp_token=REPLY, timestamped_at="2026-01-01T00:00:00Z"
        )
        stale.observation = "edited"
        stale.save()
        stale.refresh_from_db()
        assert bytes(stale.timestamp_token) == REPLY

    def test_token_stored_during_a_save_survives(self, tsa_enabled, evidence):
        """The task may store its token between save()'s read and its write."""
        with mock.patch("core.tasks.queue_evidence_timestamp"):
            revision = _revision(evidence)
        revision.refresh_from_db()
        first = QuerySet.first

        def first_then_task(qs):
            row = first(qs)
            EvidenceRevision.objects.filter(pk=revision.pk).update(
                timestamp_token=REPLY, timestamped_at="2026-01-01T00:00:00Z"
            )
            return row

        revision.observation = "edited"
        with mock.patch.object(QuerySet, "first", first_then_task):
            revision.save()
        revision.refresh_from_db()
        assert revision.observation == "edited"
        assert bytes(revision.timestamp_token) == REPLY

    def test_same_bytes_uploaded_again_requeue(self, tsa_enabled, evidence):
        """A replacement saved meanwhile may have stored a token for other bytes."""
        with mock.patch("core.tasks.queue_evidence_timestamp"):
            revision = _revision(evidence)
        EvidenceRevision.objects.filter(pk=revision.pk).update(
            timestamp_token=REPLY, timestamped_at="2026-01-01T00:00:00Z"
        )
        revision.refresh_from_db()
        revision.attachment = ContentFile(DATA, name="proof.txt")
        with mock.patch("core.tasks.queue_evidence_timestamp") as task:
            with mock.patch("django.db.transaction.on_commit", lambda f, **_: f()):
                revision.save()
        revision.refresh_from_db()
        assert revision.attachment_hash == DIGEST
        assert revision.timestamp_token is None
        task.assert_called_once_with(revision.pk)

    def test_replacement_during_a_save_keeps_its_token(self, tsa_enabled, evidence):
        """An upload may land between save()'s read and its write."""
        with mock.patch("core.tasks.queue_evidence_timestamp"):
            revision = _revision(evidence)
        revision.refresh_from_db()
        first = QuerySet.first

        def first_then_upload(qs):
            row = first(qs)
            EvidenceRevision.objects.filter(pk=revision.pk).update(
                attachment="other.txt",
                attachment_hash="2" * 64,
                original_filename="other.txt",
                timestamp_token=REPLY,
                timestamped_at="2026-01-01T00:00:00Z",
            )
            return row

        revision.observation = "edited"
        with mock.patch.object(QuerySet, "first", first_then_upload):
            revision.save()
        revision.refresh_from_db()
        assert revision.observation == "edited"
        assert revision.attachment.name == "other.txt"
        assert revision.original_filename == "other.txt"
        assert revision.attachment_hash == "2" * 64
        assert bytes(revision.timestamp_token) == REPLY

    def test_restore_compares_the_stored_hash(self, tsa_enabled, evidence):
        """An upload saved after the restore loaded the row keeps no token."""
        with mock.patch("core.tasks.queue_evidence_timestamp"):
            revision = _revision(evidence)
        revision.refresh_from_db()
        EvidenceRevision.objects.filter(pk=revision.pk).update(
            attachment_hash="2" * 64,
            timestamp_token=REPLY,
            timestamped_at="2026-01-01T00:00:00Z",
        )
        with mock.patch("core.tasks.queue_evidence_timestamp") as task:
            with mock.patch("django.db.transaction.on_commit", lambda f, **_: f()):
                previous = revision.write_restored_attachment(
                    revision.attachment.name, DIGEST
                )
        assert previous == "2" * 64
        revision.refresh_from_db()
        assert revision.attachment_hash == DIGEST
        assert revision.timestamp_token is None
        task.assert_called_once_with(revision.pk)

    def test_failed_settings_read_keeps_the_restored_bytes(
        self, tsa_enabled, evidence, django_capture_on_commit_callbacks
    ):
        with mock.patch("core.tasks.queue_evidence_timestamp"):
            revision = _revision(evidence)
        with mock.patch(
            "core.timestamping.get_tsa_url", side_effect=ConnectionError
        ) as lookup:
            with django_capture_on_commit_callbacks(execute=True):
                revision.write_restored_attachment(revision.attachment.name, "1" * 64)
        lookup.assert_called_once()
        revision.refresh_from_db()
        assert revision.attachment_hash == "1" * 64

    def test_failed_enqueue_keeps_the_restored_bytes(
        self, tsa_enabled, evidence, django_capture_on_commit_callbacks
    ):
        """A queue outage must not raise out of the restore."""
        with mock.patch("core.tasks.queue_evidence_timestamp"):
            revision = _revision(evidence)
        with mock.patch(
            "core.tasks.queue_evidence_timestamp", side_effect=ConnectionError
        ) as task:
            with django_capture_on_commit_callbacks(execute=True):
                revision.write_restored_attachment(revision.attachment.name, "1" * 64)
        task.assert_called_once_with(revision.pk)
        revision.refresh_from_db()
        assert revision.attachment_hash == "1" * 64

    def test_restored_bytes_drop_the_token_and_requeue(self, tsa_enabled, evidence):
        with mock.patch("core.tasks.queue_evidence_timestamp"):
            revision = _revision(evidence)
        EvidenceRevision.objects.filter(pk=revision.pk).update(
            timestamp_token=REPLY, timestamped_at="2026-01-01T00:00:00Z"
        )
        revision.refresh_from_db()
        with mock.patch("core.tasks.queue_evidence_timestamp") as task:
            with mock.patch("django.db.transaction.on_commit", lambda f, **_: f()):
                revision.write_restored_attachment(revision.attachment.name, "1" * 64)
        revision.refresh_from_db()
        assert revision.timestamp_token is None
        assert revision.timestamped_at is None
        task.assert_called_once_with(revision.pk)

    def test_requests_are_spaced(self):
        with (
            mock.patch("core.tasks.HUEY", MemoryHuey()),
            mock.patch("core.tasks.time.time", return_value=1000),
            mock.patch.object(timestamp_evidence_revision, "schedule") as schedule,
        ):
            for pk in "abc":
                queue_evidence_timestamp(pk)
        assert [c.kwargs["delay"] for c in schedule.call_args_list] == [0, 15, 30]


@pytest.mark.django_db
class TestTask:
    def _run(self, revision, reply=REPLY):
        with (
            mock.patch(
                "core.timestamping._NoRedirectSession.post",
                return_value=_fake_tsa(reply),
            ),
            mock.patch("core.timestamping.secrets.randbits", return_value=NONCE),
        ):
            timestamp_evidence_revision.call_local(revision.pk)
        revision.refresh_from_db()

    def test_stores_token_and_time(self, tsa_enabled, evidence):
        with mock.patch("core.tasks.queue_evidence_timestamp"):
            revision = _revision(evidence)
        self._run(revision)
        assert bytes(revision.timestamp_token) == REPLY
        assert revision.timestamped_at == TSA_TIME

    def test_refusal_stores_nothing(self, tsa_enabled, evidence):
        with mock.patch("core.tasks.queue_evidence_timestamp"):
            revision = _revision(evidence)
        self._run(revision, reply=_rejection())
        assert revision.timestamp_token is None

    def test_second_task_keeps_the_first_token(self, tsa_enabled, evidence):
        with mock.patch("core.tasks.queue_evidence_timestamp"):
            revision = _revision(evidence)
        with mock.patch(
            "core.timestamping.request_timestamp",
            side_effect=lambda url, digest: (
                EvidenceRevision.objects.filter(pk=revision.pk).update(
                    timestamp_token=b"first", timestamped_at="2026-01-01T00:00:00Z"
                ),
                (REPLY, check_response(REPLY, DIGEST, NONCE)),
            )[1],
        ):
            timestamp_evidence_revision.call_local(revision.pk)
        revision.refresh_from_db()
        assert bytes(revision.timestamp_token) == b"first"

    def test_client_error_is_not_retried(self, tsa_enabled, evidence):
        with mock.patch("core.tasks.queue_evidence_timestamp"):
            revision = _revision(evidence)
        response = _fake_tsa(status_code=404)
        # A retryable path would raise here, as a real 404 does.
        response.raise_for_status.side_effect = requests.HTTPError("404")
        with mock.patch(
            "core.timestamping._NoRedirectSession.post", return_value=response
        ):
            timestamp_evidence_revision.call_local(revision.pk)  # no exception
        revision.refresh_from_db()
        assert revision.timestamp_token is None

    def test_slow_reply_is_retried(self, tsa_enabled, evidence):
        with mock.patch("core.tasks.queue_evidence_timestamp"):
            revision = _revision(evidence)
        with (
            mock.patch(
                "core.timestamping._NoRedirectSession.post", return_value=_fake_tsa()
            ),
            mock.patch("core.timestamping.time.monotonic", side_effect=[0, 31]),
        ):
            with pytest.raises(TimeoutError):  # huey retries on raise
                timestamp_evidence_revision.call_local(revision.pk)

    def test_padded_stored_url_is_not_checked_again(self, general, tsa_enabled):
        with mock.patch(
            "global_settings.serializers.assert_public_url_unless_dev"
        ) as check:
            GeneralSettingsSerializer().update(
                general, {"value": {"tsa_url": f"  {TSA_URL} "}}
            )
        check.assert_not_called()
        general.refresh_from_db()
        assert general.value["tsa_url"] == TSA_URL

    def test_rate_limit_is_retried(self, tsa_enabled, evidence):
        with mock.patch("core.tasks.queue_evidence_timestamp"):
            revision = _revision(evidence)
        response = _fake_tsa(status_code=429)
        response.raise_for_status.side_effect = requests.HTTPError("429")
        with mock.patch(
            "core.timestamping._NoRedirectSession.post", return_value=response
        ):
            with pytest.raises(requests.HTTPError):  # huey retries on raise
                timestamp_evidence_revision.call_local(revision.pk)

    def test_changed_file_drops_the_late_token(self, tsa_enabled, evidence):
        with mock.patch("core.tasks.queue_evidence_timestamp"):
            revision = _revision(evidence)
        with mock.patch(
            "core.timestamping.request_timestamp",
            side_effect=lambda url, digest: (
                EvidenceRevision.objects.filter(pk=revision.pk).update(
                    attachment_hash="0" * 64
                ),
                (REPLY, check_response(REPLY, DIGEST, NONCE)),
            )[1],
        ):
            timestamp_evidence_revision.call_local(revision.pk)
        revision.refresh_from_db()
        assert revision.timestamp_token is None


@pytest.mark.django_db
class TestDownload:
    @pytest.fixture
    def admin_client(self, app_config):
        admin = User.objects.create_superuser("admin@timestamp-tests.com")
        admin_group = UserGroup.objects.get(name="BI-UG-ADM")
        admin.folder = admin_group.folder
        admin.save()
        admin_group.user_set.add(admin)
        client = APIClient()
        client.credentials(
            HTTP_AUTHORIZATION=f"Token {AuthToken.objects.create(user=admin)[1]}"
        )
        return client

    def test_token_is_served_as_tsr(self, admin_client, evidence):
        revision = _revision(evidence)
        EvidenceRevision.objects.filter(pk=revision.pk).update(timestamp_token=REPLY)
        response = admin_client.get(
            f"/api/evidence-revisions/{revision.pk}/timestamp_token/"
        )
        assert response.status_code == 200
        assert response.content == REPLY
        assert response["Content-Type"] == "application/timestamp-reply"
        assert "proof.txt.tsr" in response["Content-Disposition"]

    def test_malformed_id_is_404(self, admin_client):
        response = admin_client.get(
            "/api/evidence-revisions/not-a-uuid/timestamp_token/"
        )
        assert response.status_code == 404

    def test_missing_token_is_404(self, admin_client, evidence):
        revision = _revision(evidence)
        response = admin_client.get(
            f"/api/evidence-revisions/{revision.pk}/timestamp_token/"
        )
        assert response.status_code == 404

    def test_token_stays_out_of_the_json(self, admin_client, evidence):
        revision = _revision(evidence)
        EvidenceRevision.objects.filter(pk=revision.pk).update(timestamp_token=REPLY)
        data = admin_client.get(f"/api/evidence-revisions/{revision.pk}/").json()
        assert "timestamp_token" not in data
        assert "timestamped_at" in data

    def test_hash_cannot_be_set_through_the_api(self, admin_client, evidence):
        revision = _revision(evidence)
        response = admin_client.patch(
            f"/api/evidence-revisions/{revision.pk}/",
            {"attachment_hash": "2" * 64, "observation": "edited"},
            format="json",
        )
        assert response.status_code == 200
        revision.refresh_from_db()
        assert revision.observation == "edited"
        assert revision.attachment_hash == DIGEST

    def test_without_view_rights_is_403(self, app_config, evidence):
        revision = _revision(evidence)
        EvidenceRevision.objects.filter(pk=revision.pk).update(timestamp_token=REPLY)
        outsider = User.objects.create_user(email="outsider@timestamp-tests.com")
        client = APIClient()
        client.credentials(
            HTTP_AUTHORIZATION=f"Token {AuthToken.objects.create(user=outsider)[1]}"
        )
        response = client.get(f"/api/evidence-revisions/{revision.pk}/timestamp_token/")
        assert response.status_code in (403, 404)
        assert response.content != REPLY


@pytest.mark.django_db
class TestBackfillCommand:
    def test_dry_run_counts_without_a_tsa_url(self, general, evidence):
        _revision(evidence)
        out = StringIO()
        call_command("timestamp_evidence", "--dry-run", stdout=out)
        assert "1 revision(s)" in out.getvalue()

    def test_queueing_needs_a_tsa_url(self, general, evidence):
        with pytest.raises(CommandError):
            call_command("timestamp_evidence")
