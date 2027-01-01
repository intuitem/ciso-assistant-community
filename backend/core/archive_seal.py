"""Integrity files for an exported archive: SHA256SUMS covers every other entry,
and SHA256SUMS.tsr, when a timestamp authority is set, proves when it existed.
Both can be checked without this instance; VERIFY.txt says how."""

import hashlib
import zipfile
from urllib.parse import urlparse

import structlog

from core.timestamping import get_tsa_url, request_timestamp

logger = structlog.get_logger(__name__)

VERIFY = """\
SHA256SUMS lists the SHA-256 hash of every file in this archive.
To check that no file changed, run this in the extracted folder:

    sha256sum -c SHA256SUMS        (Linux)
    shasum -a 256 -c SHA256SUMS    (macOS)

Anyone who can edit this archive can also rewrite SHA256SUMS. Compare the hash of
SHA256SUMS itself with the one in the audit log entry of this export, or with a
copy you kept.
"""
VERIFY_TIMESTAMP = """
A timestamp was requested from {host}.
SHA256SUMS.tsr is its signed reply: it proves that SHA256SUMS existed at that time.
If that file is missing, no valid reply was received during the export.
To check it with the root certificate of the service:

    openssl ts -verify -data SHA256SUMS -in SHA256SUMS.tsr -CAfile <root.pem>
"""


def seal_archive(
    zipf: zipfile.ZipFile, digests: dict[str, str], issues: list[str]
) -> str:
    """Write the integrity files for the entries in `digests` (name to SHA-256).
    Returns the SHA-256 of SHA256SUMS, which stands for the whole archive."""
    url = get_tsa_url()
    verify = VERIFY
    if url:
        # Host only: the URL may hold a key, and the archive goes to outsiders.
        verify += VERIFY_TIMESTAMP.format(host=urlparse(url).hostname)
    if issues:
        verify += "\nIssues found during the export:\n"
        verify += "".join(f"- {issue}\n" for issue in issues)
    zipf.writestr("VERIFY.txt", verify)
    digests = {**digests, "VERIFY.txt": hashlib.sha256(verify.encode()).hexdigest()}

    sums = "".join(f"{digests[name]}  {name}\n" for name in sorted(digests)).encode()
    zipf.writestr("SHA256SUMS", sums)
    seal = hashlib.sha256(sums).hexdigest()
    if url:
        try:
            token, _ = request_timestamp(url, seal)
        except Exception as e:
            # The export is still worth having without its timestamp.
            logger.warning("Archive timestamp failed", error=e)
        else:
            zipf.writestr("SHA256SUMS.tsr", token)
    return seal
