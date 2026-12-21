from unittest.mock import patch

import pytest

from iam.models import Folder, RoleAssignment
from sec_intel.feeds import NVDFeed
from sec_intel.models import SecurityAdvisory


@pytest.mark.django_db
class TestEnrichPermission:
    def _advisory(self):
        return SecurityAdvisory.objects.create(
            ref_id="CVE-2021-44228",
            name="CVE-2021-44228",
            folder=Folder.get_root_folder(),
        )

    def _enrich(self, client, advisory, denied):
        real = RoleAssignment.is_access_allowed

        def deny(user, perm, folder=None):
            if perm.codename == denied:
                return False
            return real(user=user, perm=perm, folder=folder)

        with (
            patch.object(RoleAssignment, "is_access_allowed", side_effect=deny),
            patch.object(NVDFeed, "fetch_cve", return_value={}),
            patch.object(NVDFeed, "parse_cve", return_value={"description": "x"}),
        ):
            return client.post(f"/api/security-advisories/{advisory.id}/enrich/")

    def test_refused_without_change(self, authenticated_client):
        advisory = self._advisory()
        response = self._enrich(
            authenticated_client, advisory, "change_securityadvisory"
        )
        assert response.status_code == 403
        advisory.refresh_from_db()
        assert not advisory.description

    def test_allowed_without_add(self, authenticated_client):
        advisory = self._advisory()
        response = self._enrich(authenticated_client, advisory, "add_securityadvisory")
        assert response.status_code == 200, response.data
        advisory.refresh_from_db()
        assert advisory.description == "x"
