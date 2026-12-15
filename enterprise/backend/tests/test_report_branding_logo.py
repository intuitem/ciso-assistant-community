"""_branding_logo reads the Branding logo for Typst report inputs (CA-1967)."""

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile

from core.generators import _BLANK_PNG, _branding_logo
from enterprise_core.models import ClientSettings


@pytest.mark.django_db
def test_returns_none_when_no_logo_is_configured(app_config):
    ClientSettings.objects.all().delete()
    assert _branding_logo() is None


@pytest.mark.django_db
def test_returns_filename_and_bytes_keeping_the_uploaded_extension(app_config):
    ClientSettings.objects.all().delete()
    cs = ClientSettings.objects.create()
    cs.logo = SimpleUploadedFile("brand.webp", _BLANK_PNG, content_type="image/webp")
    cs.save()

    result = _branding_logo()
    assert result is not None
    filename, data = result
    assert filename == "logo.webp"
    assert data == _BLANK_PNG
