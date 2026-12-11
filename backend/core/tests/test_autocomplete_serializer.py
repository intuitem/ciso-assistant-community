from core.models import Asset, Framework
from core.serializers import build_autocomplete_serializer


def test_autocomplete_carries_urn_when_the_model_has_one():
    """Workflow pickers store a framework by urn, the id is not portable."""
    assert "urn" in build_autocomplete_serializer(Framework).Meta.fields
    assert "urn" not in build_autocomplete_serializer(Asset).Meta.fields
