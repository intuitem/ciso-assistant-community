import pytest
from iam.models import Folder

from core.models import QuickForm
from core.serializers import QuickFormReadSerializer


@pytest.mark.django_db
def test_enabled_defaults_to_true_and_is_serialized():
    form = QuickForm.objects.create(
        urn="urn:test:risk:quick_form:enabled-default",
        ref_id="enabled-default",
        name="Enabled default",
        folder=Folder.get_root_folder(),
    )
    assert form.enabled is True
    assert QuickFormReadSerializer(form).data["enabled"] is True

    form.enabled = False
    form.save(update_fields=["enabled"])
    assert QuickFormReadSerializer(form).data["enabled"] is False
