"""MonServiceSécurisé public API client (v1, read-only)."""

from typing import Any

import requests
from structlog import get_logger

from core.net_safety import check_integration_url
from integrations.base import BaseIntegrationClient

logger = get_logger(__name__)

DEFAULT_API_URL = "https://api.monservicesecurise.cyber.gouv.fr"
TIMEOUT = 30


class MSSClient(BaseIntegrationClient):
    """Reads the services the key's owner sees. The API has no write route."""

    def __init__(self, configuration, model_key: str = "asset"):
        super().__init__(configuration, model_key)
        self.base_url = (self.credentials.get("api_url") or DEFAULT_API_URL).rstrip("/")
        try:
            check_integration_url(self.base_url, "MonServiceSécurisé api_url")
        except ValueError:
            logger.exception("MSS api_url blocked by SSRF guard")
            raise
        self.headers = {
            "Authorization": f"Bearer {self.credentials.get('api_token', '')}",
            "Accept": "application/json",
        }

    def _get(self, path: str) -> Any:
        response = requests.get(
            f"{self.base_url}{path}", headers=self.headers, timeout=TIMEOUT
        )
        response.raise_for_status()
        return response.json()

    def test_connection(self) -> bool:
        try:
            self._get("/v1/services")
            return True
        except requests.RequestException:
            logger.warning("MSS connection test failed", exc_info=True)
            return False

    def list_remote_objects(
        self, query_params: dict[str, Any] | None = None
    ) -> list[dict[str, Any]]:
        """The services, shaped like the other providers' remote objects."""
        query_params = query_params or {}
        search = (query_params.get("search") or "").lower()
        wanted = query_params.get("id") or ""
        services = self._get("/v1/services").get("donnees", [])
        return [
            {"key": s["id"], "summary": s.get("nom", ""), "fields": s}
            for s in services
            if (not search or search in (s.get("nom") or "").lower())
            and (not wanted or s["id"] == wanted)
        ][: query_params.get("limit") or None]

    def get_remote_object(self, remote_id: str) -> dict[str, Any]:
        """One service with everything the API exposes about it."""
        base = f"/v1/services/{requests.utils.quote(remote_id, safe='')}"
        service = next(
            (
                s
                for s in self._get("/v1/services").get("donnees", [])
                if s["id"] == remote_id
            ),
            None,
        )
        if service is None:
            raise LookupError("serviceNotFound")
        return {
            "service": service,
            "mesures": self._get(f"{base}/mesures"),
            "risques": self._get(f"{base}/risques").get("donnees", []),
            "homologation": self._get(f"{base}/homologation").get("enCours"),
            "indice_cyber": self._get(f"{base}/indice-cyber"),
        }

    def create_remote_object(self, local_object) -> str:
        raise NotImplementedError("The MSS API is read-only.")

    def update_remote_object(self, remote_id: str, changes: dict[str, Any]) -> bool:
        raise NotImplementedError("The MSS API is read-only.")
