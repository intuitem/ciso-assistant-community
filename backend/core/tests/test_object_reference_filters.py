from types import SimpleNamespace

import pytest
from iam.models import Folder

from core.models import Asset, FilteringLabel
from core.object_references import (
    ReferenceError_,
    labels_for,
    options_for,
    validate_ids,
)


@pytest.fixture
def reference_data(db):
    root = Folder.get_root_folder()
    domain = Folder.objects.create(
        name="Production",
        parent_folder=root,
        content_type=Folder.ContentType.DOMAIN,
    )
    sub = Folder.objects.create(
        name="Backoffice",
        parent_folder=domain,
        content_type=Folder.ContentType.DOMAIN,
    )
    prod_label = FilteringLabel.objects.create(label="Prod", folder=domain)
    dev_label = FilteringLabel.objects.create(label="Dev", folder=domain)

    def asset(name, folder, asset_type="PR", labels=()):
        obj = Asset.objects.create(name=name, folder=folder, type=asset_type)
        obj.filtering_labels.set(labels)
        return obj

    primary_prod = asset("Primary prod", domain, labels=[prod_label])
    support_prod = asset("Support prod", domain, "SP", [prod_label])
    primary_dev = asset("Primary dev", domain, labels=[dev_label])
    child_prod = asset("Child prod", sub, labels=[prod_label])
    root_prod = asset("Root prod", root, labels=[prod_label])
    return SimpleNamespace(
        root=root,
        domain=domain,
        sub=sub,
        primary_prod=primary_prod,
        support_prod=support_prod,
        primary_dev=primary_dev,
        child_prod=child_prod,
        root_prod=root_prod,
    )


def question(**filters):
    return SimpleNamespace(config={"model": "asset", "filters": filters})


@pytest.mark.django_db
def test_filters_narrow_by_asset_type_label_and_folder(reference_data):
    data = reference_data
    q = question(
        asset_type="PR",
        filtering_labels=["Prod"],
        folder=str(data.domain.id),
    )
    result = options_for(q, data.sub)["results"]
    assert {row["label"] for row in result} == {
        "Primary prod",
        "Child prod",
    }


@pytest.mark.django_db
def test_label_filter_accepts_a_label_id(reference_data):
    data = reference_data
    label = FilteringLabel.objects.get(label="Dev")
    q = question(filtering_labels=[str(label.id)])
    result = options_for(q, data.sub)["results"]
    assert {row["label"] for row in result} == {"Primary dev"}


@pytest.mark.django_db
def test_ids_outside_the_filters_are_rejected(reference_data):
    data = reference_data
    q = question(asset_type="PR", filtering_labels=["Prod"])
    with pytest.raises(ReferenceError_) as exc:
        validate_ids(q, data.sub, [str(data.support_prod.id)])
    assert exc.value.code == "unreachableObjectReference"
    assert validate_ids(q, data.sub, [str(data.primary_prod.id)]) == [
        str(data.primary_prod.id)
    ]


@pytest.mark.django_db
def test_labels_do_not_resolve_an_out_of_filter_object(reference_data):
    data = reference_data
    q = question(asset_type="PR")
    [row] = labels_for(q, data.sub, [str(data.support_prod.id)])
    assert row == {
        "id": str(data.support_prod.id),
        "label": str(data.support_prod.id),
        "folder": None,
    }


@pytest.mark.django_db
def test_an_unknown_filter_value_is_reported(reference_data):
    q = question(asset_type="XX")
    with pytest.raises(ReferenceError_) as exc:
        options_for(q, reference_data.sub)
    assert exc.value.code == "invalidReferenceFilter"


@pytest.mark.django_db
def test_a_folder_filter_does_not_widen_the_response_scope(reference_data):
    data = reference_data
    sibling = Folder.objects.create(
        name="Sibling",
        parent_folder=data.root,
        content_type=Folder.ContentType.DOMAIN,
    )
    outside = Asset.objects.create(name="Outside", folder=sibling, type="PR")
    q = question(folder=str(sibling.id))
    assert options_for(q, data.sub)["results"] == []
    with pytest.raises(ReferenceError_) as exc:
        validate_ids(q, data.sub, [str(outside.id)])
    assert exc.value.code == "unreachableObjectReference"


@pytest.mark.django_db
def test_multiple_labels_match_any_of_them(reference_data):
    data = reference_data
    unlabelled = Asset.objects.create(
        name="No label", folder=data.domain, type="PR"
    )
    q = question(filtering_labels=["Prod", "Dev"])
    result = options_for(q, data.sub)["results"]
    names = {row["label"] for row in result}
    assert "Primary prod" in names
    assert "Primary dev" in names
    assert unlabelled.name not in names


@pytest.mark.django_db
def test_a_folder_name_is_resolved(reference_data):
    data = reference_data
    q = question(asset_type="PR", filtering_labels=["Prod"], folder="Production")
    result = options_for(q, data.sub)["results"]
    assert {row["label"] for row in result} == {"Primary prod", "Child prod"}


@pytest.mark.django_db
def test_an_asset_type_filter_on_another_model_is_rejected(reference_data):
    q = SimpleNamespace(
        config={"model": "applied_control", "filters": {"asset_type": "PR"}}
    )
    with pytest.raises(ReferenceError_) as exc:
        options_for(q, reference_data.sub)
    assert exc.value.code == "invalidReferenceFilter"
