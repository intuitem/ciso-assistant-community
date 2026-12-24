import pytest
from rest_framework.test import APIClient

from core.models import Asset, FilteringLabel, Threat
from iam.models import Folder, User, UserGroup, UserGroupCodename

ENDPOINTS = [(Asset, "/api/assets/"), (Threat, "/api/threats/")]


def _domain(name):
    domain = Folder.objects.create(
        name=name,
        content_type=Folder.ContentType.DOMAIN,
        parent_folder=Folder.get_root_folder(),
        create_iam_groups=True,
    )
    Folder.create_default_ug_and_ra(domain)
    return domain


def _client(email, group):
    user = User.objects.create_user(email=email, is_published=True)
    group.user_set.add(user)
    client = APIClient()
    client.force_authenticate(user=user)
    return client


def _search(client, url, term):
    response = client.get(url, {"search": term})
    assert response.status_code == 200, response.content
    return {row["id"] for row in response.json()["results"]}


@pytest.mark.django_db
@pytest.mark.parametrize("model, url", ENDPOINTS)
def test_search_matches_name_and_filtering_label_together(model, url):
    root = Folder.get_root_folder()
    red = FilteringLabel.objects.create(label="rouge", folder=root)
    blue = FilteringLabel.objects.create(label="bleu", folder=root)
    # Names are unique per domain, so the second wifi lives in another one.
    wifi_red = model.objects.create(name="wifi", folder=root)
    wifi_red.filtering_labels.add(red)
    wifi_blue = model.objects.create(name="wifi", folder=_domain("site-b"))
    wifi_blue.filtering_labels.add(blue)
    client = _client("admin@label-search.test", UserGroup.objects.get(name="BI-UG-ADM"))

    assert _search(client, url, "wifi rouge") == {str(wifi_red.id)}
    assert _search(client, url, "rouge wifi") == {str(wifi_red.id)}
    assert _search(client, url, "wifi") == {str(wifi_red.id), str(wifi_blue.id)}


@pytest.mark.django_db
@pytest.mark.parametrize("model, url", ENDPOINTS)
def test_search_ignores_labels_the_requester_cannot_see(model, url):
    mine, hidden_domain = _domain("mine"), _domain("hidden")
    seen = FilteringLabel.objects.create(label="visible", folder=mine)
    hidden = FilteringLabel.objects.create(label="secret", folder=hidden_domain)
    obj = model.objects.create(name="wifi", folder=mine)
    obj.filtering_labels.add(seen, hidden)
    reader = UserGroup.objects.get(name=str(UserGroupCodename.READER), folder=mine)
    client = _client("reader@label-search.test", reader)

    assert _search(client, url, "visible") == {str(obj.id)}
    # Matching only the hidden label must not reveal that the object carries it.
    assert _search(client, url, "secret") == set()
