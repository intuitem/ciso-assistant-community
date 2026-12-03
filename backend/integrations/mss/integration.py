from typing import Any

from integrations.base import BaseFieldMapper, BaseSyncOrchestrator
from integrations.registry import IntegrationRegistry

from .client import MSSClient

MSS_CONFIG_SCHEMA = {
    "required": ["credentials"],
    "credentials": {
        "required": ["api_token"],
        "properties": {
            "api_token": {"type": "string", "description": "mss_live_…"},
            "api_url": {
                "type": "string",
                "default": "https://api.monservicesecurise.cyber.gouv.fr",
            },
        },
    },
}


class MSSFieldMapper(BaseFieldMapper):
    """Unused: MSS values are mapped per object by `integrations.mss.sync`."""

    def _transform_value_to_remote(self, field: str, value: Any) -> Any:
        return None

    def _transform_value_to_local(self, field: str, value: Any) -> Any:
        return value


class MSSOrchestrator(BaseSyncOrchestrator):
    DEFAULT_MODEL_KEY = "asset"

    def _get_client(self, model_key: str = "asset") -> MSSClient:
        return MSSClient(self.configuration, model_key)

    def _get_mapper(self, model_key: str = "asset") -> MSSFieldMapper:
        return MSSFieldMapper(self.configuration, model_key)

    # No webhooks: MSS is pulled on demand.
    def _extract_remote_id(self, payload: dict[str, Any]) -> str:
        return payload.get("id", "")

    def _extract_remote_data(self, payload: dict[str, Any]) -> dict[str, Any]:
        return payload


IntegrationRegistry.register(
    name="mss",
    provider_type="grc",
    client_class=MSSClient,
    mapper_class=MSSFieldMapper,
    orchestrator_class=MSSOrchestrator,
    display_name="MonServiceSécurisé",
    description="ANSSI MonServiceSécurisé: services, measures, risks and homologation (read-only).",
    config_schema=MSS_CONFIG_SCHEMA,
)
