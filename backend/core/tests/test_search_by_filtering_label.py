import pytest
from rest_framework.filters import SearchFilter
from rest_framework.request import Request
from rest_framework.test import APIRequestFactory

from core.models import Asset, FilteringLabel, Threat
from core.views import AssetViewSet, ThreatViewSet
from iam.models import Folder


@pytest.mark.django_db
@pytest.mark.parametrize(
    "model, viewset", [(Asset, AssetViewSet), (Threat, ThreatViewSet)]
)
def test_search_matches_name_and_filtering_label_together(model, viewset):
    root = Folder.get_root_folder()
    red = FilteringLabel.objects.create(label="rouge", folder=root)
    blue = FilteringLabel.objects.create(label="bleu", folder=root)
    # Names are unique per domain, so the second wifi lives in another one.
    other = Folder.objects.create(
        name="site-b", content_type=Folder.ContentType.DOMAIN, parent_folder=root
    )
    wifi_red = model.objects.create(name="wifi", folder=root)
    wifi_red.filtering_labels.add(red)
    wifi_blue = model.objects.create(name="wifi", folder=other)
    wifi_blue.filtering_labels.add(blue)

    def search(term):
        request = Request(APIRequestFactory().get("/", {"search": term}))
        qs = SearchFilter().filter_queryset(request, model.objects.all(), viewset())
        return set(qs.values_list("id", flat=True))

    assert search("wifi rouge") == {wifi_red.id}
    assert search("rouge wifi") == {wifi_red.id}
    assert search("wifi") == {wifi_red.id, wifi_blue.id}
