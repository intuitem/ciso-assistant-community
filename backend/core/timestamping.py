"""RFC 3161 trusted timestamps for evidence attachments.

A timestamp authority (TSA) signs the attachment's SHA-256 together with the
time, so anyone can later prove with `openssl ts -verify` that the file
existed unchanged at that moment, without trusting this instance's database.
"""

import secrets
import time
from datetime import datetime

from asn1crypto import core as asn1, tsp

from core.net_safety import PublicSession

TIMEOUT_SECONDS = 30  # per connect/read, and for the whole reply
MAX_RESPONSE_BYTES = 1024 * 1024


class TimestampError(Exception):
    pass


class _NoRedirectSession(PublicSession):
    def get_redirect_target(self, resp):
        # Requests reads a redirect's whole body, past the cap below, even
        # with allow_redirects=False (to fill Response.next). TSAs answer the
        # POST directly; the 3xx is rejected unread.
        return None


def get_tsa_url() -> str:
    from global_settings.models import GlobalSettings

    general = GlobalSettings.objects.filter(name="general").only("value").first()
    value = general.value if general and isinstance(general.value, dict) else {}
    return (value.get("tsa_url") or "").strip()


def build_request(sha256_hex: str) -> tuple[bytes, int]:
    """DER TimeStampReq for a digest we already have, so the file is not read again."""
    digest = bytes.fromhex(sha256_hex)
    if len(digest) != 32:
        raise ValueError("Expected a SHA-256 digest")
    nonce = secrets.randbits(64)
    request = tsp.TimeStampReq(
        {
            "version": "v1",
            "message_imprint": {
                "hash_algorithm": {"algorithm": "sha256"},
                "hashed_message": digest,
            },
            "nonce": nonce,
            "cert_req": True,
        }
    )
    return request.dump(), nonce


def request_timestamp(url: str, sha256_hex: str) -> tuple[bytes, datetime]:
    """Ask the TSA at `url` to timestamp the digest. Returns the DER
    TimeStampResp and the time the TSA put in it."""
    request, nonce = build_request(sha256_hex)
    with _NoRedirectSession() as session:
        response = session.post(
            url,
            data=request,
            headers={"Content-Type": "application/timestamp-query"},
            timeout=TIMEOUT_SECONDS,
            stream=True,
        )
    with response:
        if 300 <= response.status_code < 500 and response.status_code != 429:
            # A redirect, a wrong URL or a rejected request: retrying will not
            # help. 429 (rate limited) falls through to raise_for_status and is
            # retried.
            raise TimestampError(f"TSA answered HTTP {response.status_code}")
        response.raise_for_status()
        # Content-Type is not checked: some TSAs send non-standard values.
        raw = _read_bounded(response)
    return raw, check_response(raw, sha256_hex, nonce)


def _read_bounded(response) -> bytes:
    """The body, capped in size and in total time: `timeout` alone only
    bounds each read, so a trickling server could hold a worker for hours."""
    deadline = time.monotonic() + TIMEOUT_SECONDS
    raw = b""
    # read1 returns as soon as any bytes arrive, so the deadline is checked
    # while a small reply trickles in; read() would wait for 64 KiB or EOF.
    while chunk := response.raw.read1(64 * 1024, decode_content=True):
        raw += chunk
        if len(raw) > MAX_RESPONSE_BYTES:
            raise TimestampError("TSA response too large")
        if time.monotonic() > deadline:
            # Retried, like a connect or read timeout.
            raise TimeoutError("TSA response too slow")
    return raw


def check_response(raw: bytes, sha256_hex: str, nonce: int | None) -> datetime:
    """Check that the response is granted and covers our digest and nonce.

    The TSA signature itself is checked offline (`openssl ts -verify`) against
    whichever TSA root the verifier trusts; this instance holds no trust store.
    """
    try:
        # Status first, on its own: a refusal carries no token, which
        # asn1crypto's TimeStampResp wrongly treats as a required field.
        status_info = tsp.PKIStatusInfo.load(asn1.Sequence.load(raw)[0].dump())
        status = status_info["status"].native
        if status not in ("granted", "granted_with_mods"):
            texts = status_info["status_string"].native or []
            raise TimestampError(
                f"TSA refused the request ({status}): {'; '.join(texts)}"
            )
        token = tsp.TimeStampResp.load(raw, strict=True)["time_stamp_token"]
        info = token["content"]["encap_content_info"]["content"].parsed
        imprint = info["message_imprint"]
        algorithm = imprint["hash_algorithm"]["algorithm"].native
        digest = imprint["hashed_message"].native
        token_nonce = info["nonce"].native
        gen_time = info["gen_time"].native
    except TimestampError:
        raise
    except Exception as exc:
        raise TimestampError(f"Unreadable TSA response: {exc}") from exc
    if algorithm != "sha256" or digest.hex() != sha256_hex.lower():
        raise TimestampError("TSA response is for a different digest")
    if nonce is not None and token_nonce != nonce:
        raise TimestampError("TSA response nonce does not match the request")
    return gen_time
