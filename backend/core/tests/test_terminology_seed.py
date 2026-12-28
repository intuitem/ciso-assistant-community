import importlib

import pytest

from core.models import Terminology
from serdes.domain_io import import_terminologies

migration = importlib.import_module("core.migrations.0213_terminology_hexcolor_order")


def test_model_and_migration_colors_match():
    colors = {str(k): v for k, v in Terminology.DEFAULT_HEXCOLORS.items()}
    # Fields added since are seeded at startup.
    assert migration.SEED_HEXCOLORS.items() <= colors.items()


@pytest.mark.django_db
def test_new_builtin_is_ranked_after_existing_values():
    field_path = Terminology.FieldPath.PROJECT_STATUS
    Terminology.objects.filter(field_path=field_path).delete()
    Terminology.objects.create(name="custom", field_path=field_path, order=7)

    Terminology._seed_defaults([{"name": "closed", "field_path": field_path}])

    assert Terminology.objects.get(name="closed", field_path=field_path).order == 8


@pytest.mark.django_db
def test_import_gives_builtin_color():
    field_path = Terminology.FieldPath.PROJECT_STATUS
    Terminology.objects.filter(field_path=field_path).delete()

    term = import_terminologies("closed", field_path)

    assert term.hexcolor == Terminology.default_hexcolor(field_path, "closed")
