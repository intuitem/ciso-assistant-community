import pytest
from django.urls import reverse
from rest_framework import status

from core.models import Team
from global_settings.models import GlobalSettings
from iam.models import Folder, User
from tprm.models import Entity


def _ids(response):
    assert response.status_code == status.HTTP_200_OK
    return {row["id"] for row in response.json()["results"]}


@pytest.fixture
def actors():
    active = User.objects.create_user(email="active@tests.com")
    inactive = User.objects.create_user(email="inactive@tests.com", is_active=False)
    # A team led by a deactivated user is still an assignable team.
    team = Team.objects.create(name="Team", leader=inactive)
    return {
        "active": str(active.actor.id),
        "inactive": str(inactive.actor.id),
        "team": str(team.actor.id),
    }


@pytest.mark.django_db
class TestDeactivatedActors:
    @pytest.mark.parametrize("route", ["actors-list", "actors-autocomplete"])
    def test_hidden_from_browsing(self, authenticated_client, actors, route):
        ids = _ids(authenticated_client.get(reverse(route)))

        assert actors["inactive"] not in ids
        assert actors["active"] in ids
        assert actors["team"] in ids

    @pytest.mark.parametrize("route", ["actors-list", "actors-autocomplete"])
    def test_include_inactive_lists_them(self, authenticated_client, actors, route):
        ids = _ids(
            authenticated_client.get(reverse(route), {"include_inactive": "true"})
        )

        assert {actors["inactive"], actors["active"], actors["team"]} <= ids

    @pytest.mark.parametrize("route", ["actors-list", "actors-autocomplete"])
    def test_selected_value_hydration(self, authenticated_client, actors, route):
        """Pickers resolve the value an object already holds by id; a deactivated
        owner must come back, or the next save would clear it."""
        ids = _ids(
            authenticated_client.get(
                reverse(route),
                {
                    "id": f"{actors['inactive']},{actors['active']}",
                    "include_inactive": "true",
                },
            )
        )

        assert ids == {actors["inactive"], actors["active"]}

    def test_search_with_include_inactive(self, authenticated_client, actors):
        """The MCP server resolves an owner named by email or name this way."""
        url = reverse("actors-list")

        assert _ids(authenticated_client.get(url, {"search": "inactive@"})) == set()
        assert _ids(
            authenticated_client.get(
                url, {"search": "inactive@", "include_inactive": "true"}
            )
        ) == {actors["inactive"]}

    def test_retrieve_by_id_unaffected(self, authenticated_client, actors):
        response = authenticated_client.get(
            reverse("actors-detail", args=[actors["inactive"]])
        )

        assert response.status_code == status.HTTP_200_OK
        assert response.json()["id"] == actors["inactive"]


@pytest.fixture
def typed_actors():
    """One actor of each type, with entities allowed as assignees. Names share
    one case: databases disagree on how upper and lower case sort."""
    settings, _ = GlobalSettings.objects.get_or_create(
        name=GlobalSettings.Names.GENERAL, defaults={"value": {}}
    )
    settings.value = {**(settings.value or {}), "allow_assignments_to_entities": True}
    settings.save()
    user = User.objects.create_user(email="bravo@tests.com")
    team = Team.objects.create(name="charlie", folder=Folder.get_root_folder())
    entity = Entity.objects.create(name="alpha", folder=Folder.get_root_folder())
    return {
        "user": str(user.actor.id),
        "team": str(team.actor.id),
        "entity": str(entity.actor.id),
    }


@pytest.mark.django_db
class TestActorTypeFilter:
    @pytest.mark.parametrize("route", ["actors-list", "actors-autocomplete"])
    @pytest.mark.parametrize("kind", ["user", "team", "entity"])
    def test_keeps_one_type(self, authenticated_client, typed_actors, route, kind):
        response = authenticated_client.get(reverse(route), {"type": kind})

        assert typed_actors[kind] in _ids(response)
        assert {row["type"] for row in response.json()["results"]} == {kind}

    def test_repeated_values_are_ored(self, authenticated_client, typed_actors):
        response = authenticated_client.get(
            reverse("actors-list"), {"type": ["team", "entity"]}
        )

        ids = _ids(response)
        assert {typed_actors["team"], typed_actors["entity"]} <= ids
        assert typed_actors["user"] not in ids
        assert {row["type"] for row in response.json()["results"]} == {
            "team",
            "entity",
        }

    def test_no_type_lists_every_type(self, authenticated_client, typed_actors):
        ids = _ids(authenticated_client.get(reverse("actors-list")))

        assert set(typed_actors.values()) <= ids

    def test_unknown_type_is_refused(self, authenticated_client, typed_actors):
        response = authenticated_client.get(reverse("actors-list"), {"type": "robot"})

        assert response.status_code == status.HTTP_400_BAD_REQUEST

    def test_entities_stay_hidden_when_not_assignable(
        self, authenticated_client, typed_actors
    ):
        """The type filter does not bypass the general setting."""
        GlobalSettings.objects.filter(name=GlobalSettings.Names.GENERAL).update(
            value={"allow_assignments_to_entities": False}
        )

        ids = _ids(authenticated_client.get(reverse("actors-list"), {"type": "entity"}))

        assert ids == set()

    def test_combines_with_selected_value_hydration(
        self, authenticated_client, typed_actors
    ):
        ids = _ids(
            authenticated_client.get(
                reverse("actors-list"),
                {
                    "id": f"{typed_actors['user']},{typed_actors['team']}",
                    "type": "team",
                },
            )
        )

        assert ids == {typed_actors["team"]}


@pytest.mark.django_db
class TestActorOrdering:
    """The two list columns are computed; the API sorts them all the same."""

    def _ordered(self, client, typed_actors, ordering):
        response = client.get(
            reverse("actors-list"),
            {"ordering": ordering, "id": ",".join(typed_actors.values())},
        )
        assert response.status_code == status.HTTP_200_OK
        return [row["id"] for row in response.json()["results"]]

    @pytest.mark.parametrize(
        ("ordering", "expected"),
        [
            ("specific", ["entity", "user", "team"]),  # alpha, bravo@, charlie
            ("-specific", ["team", "user", "entity"]),
            ("type", ["user", "team", "entity"]),
            ("-type", ["entity", "team", "user"]),
        ],
    )
    def test_by_name_and_type(
        self, authenticated_client, typed_actors, ordering, expected
    ):
        ids = self._ordered(authenticated_client, typed_actors, ordering)

        assert ids == [typed_actors[kind] for kind in expected]

    def test_by_the_name_shown_not_by_the_email(
        self, authenticated_client, typed_actors
    ):
        """A user with a full name is listed under it, and sorts under it too."""
        named = User.objects.create_user(
            email="aaa@tests.com", first_name="Zoe", last_name="Zimmer"
        )
        actors = {**typed_actors, "named": str(named.actor.id)}

        ids = self._ordered(authenticated_client, actors, "specific")

        # alpha, bravo@, charlie, Zoe Zimmer: by email it would come first.
        assert ids == [actors[kind] for kind in ("entity", "user", "team", "named")]
