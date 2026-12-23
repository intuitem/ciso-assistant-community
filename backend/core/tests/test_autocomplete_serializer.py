import pytest
from django.utils import translation

from core.models import Asset, Framework
from core.serializers import build_autocomplete_serializer
from iam.models import Folder


def test_autocomplete_carries_urn_when_the_model_has_one():
    """Workflow pickers store a framework by urn, the id is not portable."""
    assert "urn" in build_autocomplete_serializer(Framework).Meta.fields
    assert "urn" not in build_autocomplete_serializer(Asset).Meta.fields


@pytest.mark.django_db
def test_autocomplete_name_is_translated():
    framework = Framework.objects.create(
        name="Framework",
        folder=Folder.get_root_folder(),
        translations={"fr": {"name": "Référentiel"}},
    )
    serializer = build_autocomplete_serializer(Framework)
    with translation.override("fr"):
        assert serializer(framework).data["name"] == "Référentiel"
    with translation.override("en"):
        assert serializer(framework).data["name"] == "Framework"
