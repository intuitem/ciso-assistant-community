"""
Generic assignment notifications (AssignmentNotificationMixin): actors newly added to
an owner / assignee / author field get `object_assignment`, to a reviewers field
`object_review_assignment`. The model name is a paraglide key, localized in the
inbox by the frontend and in email by `_MODEL_LABELS`.

Tasks are queued with `transaction.on_commit`, and HUEY runs with
`immediate: False`, so they are swapped for in-process `.call_local()` runs.
"""

import json
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch

import pytest
from django.conf import settings

import automation.serializers  # noqa: F401  (imported so the mixin's subclasses load)
import crq.serializers  # noqa: F401
import doc_management.serializers  # noqa: F401
import ebios_rm.serializers  # noqa: F401
import metrology.serializers  # noqa: F401
import privacy.serializers  # noqa: F401
import resilience.serializers  # noqa: F401
import tprm.serializers  # noqa: F401
from core.email_utils import (
    _MODEL_LABELS,
    MODEL_NAME_TO_FRONTEND_ROUTE,
    _STATE_LABELS,
    paraglide_model_key,
)
from core.models import FindingsAssessment, Team
from core.serializers import (
    AssetWriteSerializer,
    AssignmentNotificationMixin,
    FindingsAssessmentWriteSerializer,
)
from iam.models import Folder, User
from notifications.registry import NOTIFICATION_REGISTRY
from notifications.tests.test_registry import EMAIL_LOCALES

pytestmark = pytest.mark.django_db


def _wired_serializers():
    found, todo = [], list(AssignmentNotificationMixin.__subclasses__())
    while todo:
        cls = todo.pop()
        todo.extend(cls.__subclasses__())
        if cls.assignment_notifications:
            found.append(cls)
    return found


def test_every_wired_model_has_a_label_and_m2m_fields():
    wired = _wired_serializers()
    assert len(wired) >= 19
    for cls in wired:
        model = cls.Meta.model
        assert paraglide_model_key(model) in _MODEL_LABELS["en"], model
        assert model._meta.model_name in MODEL_NAME_TO_FRONTEND_ROUTE, model
        for field, notification_type in cls.assignment_notifications.items():
            assert model._meta.get_field(field).many_to_many, (model, field)
            assert notification_type in NOTIFICATION_REGISTRY, notification_type


@pytest.mark.parametrize("locale", EMAIL_LOCALES)
def test_email_labels_match_the_paraglide_catalog(locale):
    path = Path(settings.BASE_DIR).parent / "frontend" / "messages" / f"{locale}.json"
    if not path.exists():
        pytest.skip("frontend messages not present in this checkout")
    catalog = json.loads(path.read_text())
    for labels in (_MODEL_LABELS, _STATE_LABELS):
        assert {k: catalog.get(k) for k in labels[locale]} == labels[locale]


@pytest.fixture
def folder(db):
    return Folder.objects.create(
        name="Assignment test domain", content_type=Folder.ContentType.DOMAIN
    )


@pytest.fixture
def alice(db):
    return User.objects.create(email="alice@test.local")


@pytest.fixture
def bob(db):
    return User.objects.create(email="bob@test.local")


@contextmanager
def _producer(django_capture_on_commit_callbacks):
    from core import tasks

    task = tasks.send_object_assignment_notification
    with (
        patch(
            "core.tasks.send_object_assignment_notification",
            side_effect=lambda *a: task.call_local(*a),
        ),
        patch("core.tasks.check_email_configuration", return_value=True),
        patch("core.tasks.notify") as notify,
        patch("core.tasks.send_notification_email") as send_email,
        django_capture_on_commit_callbacks(execute=True),
    ):
        yield notify, send_email


def _save(serializer_class, data, instance=None):
    serializer = serializer_class(instance, data=data, partial=bool(instance))
    assert serializer.is_valid(), serializer.errors
    return serializer.save()


def _actors(*users):
    return [str(u.actor.id) for u in users]


def _asset(folder, owners):
    return _save(
        AssetWriteSerializer,
        {"name": "Payroll DB", "folder": str(folder.id), "owner": _actors(*owners)},
    )


def test_create_notifies_the_owners(folder, alice, django_capture_on_commit_callbacks):
    with _producer(django_capture_on_commit_callbacks) as (notify, send_email):
        asset = _asset(folder, [alice])

    notification_type, recipients, target, context = notify.call_args.args
    assert notification_type == "object_assignment"
    assert recipients == [alice.email]
    assert target == asset
    assert context == {"object_name": "Payroll DB", "object_type_key": "asset"}
    assert send_email.call_args.args[2] == alice.email


def test_update_notifies_only_the_new_owner(
    folder, alice, bob, django_capture_on_commit_callbacks
):
    asset = _asset(folder, [alice])
    with _producer(django_capture_on_commit_callbacks) as (notify, _send_email):
        _save(AssetWriteSerializer, {"owner": _actors(alice, bob)}, asset)

    notify.assert_called_once()
    assert notify.call_args.args[1] == [bob.email]


def test_unchanged_owners_send_nothing(
    folder, alice, django_capture_on_commit_callbacks
):
    asset = _asset(folder, [alice])
    with _producer(django_capture_on_commit_callbacks) as (notify, _send_email):
        _save(AssetWriteSerializer, {"name": "Payroll DB v2"}, asset)

    notify.assert_not_called()


def test_an_owner_removed_before_the_task_runs_is_skipped(
    folder, alice, bob, django_capture_on_commit_callbacks
):
    from core import tasks

    task = tasks.send_object_assignment_notification
    with (
        patch(
            "core.tasks.send_object_assignment_notification",
            side_effect=lambda *a: task.call_local(*a),
        ),
        patch("core.tasks.check_email_configuration", return_value=True),
        patch("core.tasks.notify") as notify,
        patch("core.tasks.send_notification_email"),
    ):
        # Queue the task, change the owners, and only then let it run.
        with django_capture_on_commit_callbacks() as callbacks:
            asset = _asset(folder, [alice, bob])
        asset.owner.remove(bob.actor)
        for callback in callbacks:
            callback()

    assert notify.call_args.args[1] == [alice.email]


def test_reviewers_get_the_review_type(
    folder, alice, bob, django_capture_on_commit_callbacks
):
    with _producer(django_capture_on_commit_callbacks) as (notify, _send_email):
        binder = _save(
            FindingsAssessmentWriteSerializer,
            {
                "name": "Pentest Q3",
                "folder": str(folder.id),
                "authors": _actors(alice),
                "reviewers": _actors(bob),
            },
        )

    calls = {c.args[0]: c.args for c in notify.call_args_list}
    assert calls["object_assignment"][1] == [alice.email]
    assert calls["object_review_assignment"][1] == [bob.email]
    assert calls["object_review_assignment"][2] == binder
    assert isinstance(binder, FindingsAssessment)


@pytest.mark.parametrize(
    "locale,expected",
    [
        ("fr", "Actif 'Payroll DB'"),
        ("hu", "Önhöz rendelve: Eszköz „Payroll DB”"),
        ("nl", "Aan u toegewezen: Middel 'Payroll DB'"),
    ],
)
def test_email_names_the_model_in_the_recipient_language(
    folder, alice, locale, expected, django_capture_on_commit_callbacks
):
    with (
        patch("core.email_utils.get_email_preferences", return_value=(locale, "auto")),
        _producer(django_capture_on_commit_callbacks) as (_notify, send_email),
    ):
        _asset(folder, [alice])

    assert expected in send_email.call_args.args[0]


def test_email_links_to_the_object(folder, alice, django_capture_on_commit_callbacks):
    with _producer(django_capture_on_commit_callbacks) as (_notify, send_email):
        asset = _asset(folder, [alice])

    expected = f"{settings.CISO_ASSISTANT_URL}/assets/{asset.pk}"
    assert expected in send_email.call_args.args[1]


def test_team_assignment_email_names_the_team(
    folder, alice, django_capture_on_commit_callbacks
):
    team = Team.objects.create(name="SecOps", folder=folder)
    team.deputies.add(alice)
    with _producer(django_capture_on_commit_callbacks) as (notify, send_email):
        asset = _save(
            AssetWriteSerializer,
            {
                "name": "Payroll DB",
                "folder": str(folder.id),
                "owner": [str(team.actor.id)],
            },
        )

    assert notify.call_args.args[1] == [alice.email]
    subject, body, recipient, _html = send_email.call_args.args
    assert recipient == alice.email
    assert "Assigned to team SecOps" in subject
    assert "Your team has been assigned" in body
    assert "Assigned team: SecOps" in body
    assert f"{settings.CISO_ASSISTANT_URL}/assets/{asset.pk}" in body


def test_direct_and_team_assignment_sends_single_direct_email(
    folder, alice, django_capture_on_commit_callbacks
):
    team = Team.objects.create(name="SecOps", folder=folder, leader=alice)
    with _producer(django_capture_on_commit_callbacks) as (_notify, send_email):
        _save(
            AssetWriteSerializer,
            {
                "name": "Payroll DB",
                "folder": str(folder.id),
                "owner": [str(alice.actor.id), str(team.actor.id)],
            },
        )

    send_email.assert_called_once()
    subject, body, recipient, _html = send_email.call_args.args
    assert recipient == alice.email
    assert "Assigned to you:" in subject
    assert "You have been assigned to the following item:" in body


def test_multiple_teams_assignment_lists_all_team_names(
    folder, alice, django_capture_on_commit_callbacks
):
    alpha = Team.objects.create(name="Alpha", folder=folder)
    alpha.members.add(alice)
    beta = Team.objects.create(name="Beta", folder=folder)
    beta.members.add(alice)
    with _producer(django_capture_on_commit_callbacks) as (_notify, send_email):
        _save(
            AssetWriteSerializer,
            {
                "name": "Payroll DB",
                "folder": str(folder.id),
                "owner": [str(beta.actor.id), str(alpha.actor.id)],
            },
        )

    send_email.assert_called_once()
    assert "Assigned team: Alpha, Beta" in send_email.call_args.args[1]


def test_disabled_object_assignment_skips_team_email(
    folder, alice, django_capture_on_commit_callbacks
):
    team = Team.objects.create(name="SecOps", folder=folder, leader=alice)
    with (
        patch("core.email_utils.is_email_template_enabled", return_value=False),
        _producer(django_capture_on_commit_callbacks) as (notify, send_email),
    ):
        _save(
            AssetWriteSerializer,
            {
                "name": "Payroll DB",
                "folder": str(folder.id),
                "owner": [str(team.actor.id)],
            },
        )

    notify.assert_called_once()
    send_email.assert_not_called()


def test_team_name_markdown_link_is_escaped_in_html_email(
    folder, alice, django_capture_on_commit_callbacks
):
    team = Team.objects.create(
        name="[Review item](https://evil.example)", folder=folder, leader=alice
    )
    with _producer(django_capture_on_commit_callbacks) as (_notify, send_email):
        _save(
            AssetWriteSerializer,
            {
                "name": "Payroll DB",
                "folder": str(folder.id),
                "owner": [str(team.actor.id)],
            },
        )

    _subject, body, _recipient, html_body = send_email.call_args.args
    assert "[Review item](https://evil.example)" in body
    assert 'href="https://evil.example"' not in html_body
    assert "&#91;Review item&#93;&#40;https://evil.example&#41;" in html_body


def test_team_name_newline_is_stripped_from_subject(
    folder, alice, django_capture_on_commit_callbacks
):
    team = Team.objects.create(name="ISMS\r\nTeam", folder=folder, leader=alice)
    with _producer(django_capture_on_commit_callbacks) as (_notify, send_email):
        _save(
            AssetWriteSerializer,
            {
                "name": "Payroll DB",
                "folder": str(folder.id),
                "owner": [str(team.actor.id)],
            },
        )

    subject, body, _recipient, _html = send_email.call_args.args
    assert "\r" not in subject and "\n" not in subject
    assert "Assigned to team ISMS Team" in subject
    assert "Assigned team: ISMS Team" in body


def test_direct_and_team_deduplicates_case_insensitively(
    folder, django_capture_on_commit_callbacks
):
    direct_bob = User.objects.create(email="Bob@test.local")
    team = Team.objects.create(name="ISMS", folder=folder, team_email="bob@test.local")
    with _producer(django_capture_on_commit_callbacks) as (notify, send_email):
        _save(
            AssetWriteSerializer,
            {
                "name": "Payroll DB",
                "folder": str(folder.id),
                "owner": [str(direct_bob.actor.id), str(team.actor.id)],
            },
        )

    assert notify.call_args.args[1] == ["Bob@test.local"]
    send_email.assert_called_once()
    subject, _body, recipient, _html = send_email.call_args.args
    assert recipient == "Bob@test.local"
    assert "Assigned to you:" in subject


def test_team_falls_back_to_custom_direct_template(
    folder, alice, django_capture_on_commit_callbacks
):
    from core.models import CustomEmailTemplate

    CustomEmailTemplate.objects.create(
        template_key="object_assignment",
        language="en",
        subject="Custom: ${object_name}",
        body="Custom body",
    )
    team = Team.objects.create(name="SecOps", folder=folder, leader=alice)
    with _producer(django_capture_on_commit_callbacks) as (_notify, send_email):
        _save(
            AssetWriteSerializer,
            {
                "name": "Payroll DB",
                "folder": str(folder.id),
                "owner": [str(team.actor.id)],
            },
        )

    subject, body, _recipient, _html = send_email.call_args.args
    assert subject == "Custom: Payroll DB"
    assert body == "Custom body"


def test_object_name_markdown_link_is_escaped_in_html_email(
    folder, alice, django_capture_on_commit_callbacks
):
    with _producer(django_capture_on_commit_callbacks) as (_notify, send_email):
        _save(
            AssetWriteSerializer,
            {
                "name": "[Reset](https://evil.example)",
                "folder": str(folder.id),
                "owner": _actors(alice),
            },
        )

    _subject, body, _recipient, html_body = send_email.call_args.args
    assert "[Reset](https://evil.example)" in body
    assert 'href="https://evil.example"' not in html_body
