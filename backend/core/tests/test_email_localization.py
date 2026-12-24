from datetime import date
from string import Template
from types import SimpleNamespace

import pytest

from core.email_utils import (
    _is_rtl_language,
    format_control_list,
    format_email_date,
    format_task_node_list,
    get_email_preferences,
    load_email_template,
    localize_assignment_decision,
    localize_day_unit,
    render_email_template,
)
from global_settings.models import GlobalSettings
from iam.models import User


@pytest.mark.parametrize(
    ("days", "locale", "expected"),
    [
        (1, "de", "Tag"),
        (7, "de-DE", "Tagen"),
        (1, "en", "day"),
        (30, "en-US", "days"),
        (1, "fr", "jour"),
        (7, "fr-FR", "jours"),
        (1, "hu", "nap"),
        (7, "hu-HU", "nap"),
        (1, "nl", "dag"),
        (7, "nl-NL", "dagen"),
    ],
)
def test_localize_day_unit(days, locale, expected):
    assert localize_day_unit(days, locale) == expected


@pytest.mark.parametrize(
    ("language", "expected"),
    [
        ("ar", True),
        ("he", True),
        ("fa", True),
        ("ur", True),
        ("en", False),
        ("fr", False),
    ],
)
def test_is_rtl_language(language: str, expected: bool) -> None:
    assert _is_rtl_language(language) is expected


@pytest.mark.django_db
def test_render_wraps_html_body_in_rtl_div_for_rtl_locale():
    rendered_ar = render_email_template(
        "expired_controls", {"control_count": "3"}, locale="ar"
    )
    rendered_en = render_email_template(
        "expired_controls", {"control_count": "3"}, locale="en"
    )
    assert rendered_ar["html_body"].startswith('<div dir="rtl">')
    assert rendered_ar["html_body"].endswith("</div>")
    assert "dir=" not in rendered_en["html_body"]


@pytest.mark.django_db
@pytest.mark.parametrize("locale", ["ur", "he", "fa"])
def test_render_does_not_wrap_rtl_div_when_falling_back_to_english(locale: str) -> None:
    # These RTL locales have no template, so the body is served in English and
    # must not be flipped right-to-left.
    rendered = render_email_template(
        "expired_controls", {"control_count": "3"}, locale=locale
    )
    assert "dir=" not in rendered["html_body"]


@pytest.mark.parametrize(
    ("decision", "locale", "expected"),
    [
        ("closed", "de", "geschlossen"),
        ("reopened", "de-DE", "erneut geöffnet"),
        ("changes_requested", "de", "zur Überarbeitung zurückgegeben"),
        ("closed", "en", "closed"),
        ("reopened", "en-US", "reopened"),
        ("changes_requested", "en", "returned with changes requested"),
        ("closed", "fr", "clôturée"),
        ("reopened", "fr-FR", "rouverte"),
        (
            "changes_requested",
            "fr",
            "renvoyée avec des modifications demandées",
        ),
        ("closed", "hu", "Lezárva"),
        ("reopened", "hu-HU", "Újranyitva"),
        ("changes_requested", "hu", "Módosításra visszaküldve"),
        ("changes_requested", "nl", "teruggestuurd met gevraagde wijzigingen"),
    ],
)
def test_localize_assignment_decision(decision, locale, expected):
    assert localize_assignment_decision(decision, locale) == expected


@pytest.mark.parametrize(
    ("template_name", "days_key", "unit_key"),
    [
        ("applied_control_expiring_soon", "days_remaining", "days_remaining_unit"),
        (
            "compliance_assessment_due_soon",
            "days_remaining",
            "days_remaining_unit",
        ),
        ("evidence_expiring_soon", "days_remaining", "days_remaining_unit"),
        ("expired_evidences", "expired_since", "expired_since_unit"),
        (
            "expired_security_exceptions",
            "expired_since",
            "expired_since_unit",
        ),
        (
            "security_exception_expiring_soon",
            "days_remaining",
            "days_remaining_unit",
        ),
        ("task_node_due_soon", "days_remaining", "days_remaining_unit"),
        ("validation_deadline", "days", "days_unit"),
    ],
)
def test_german_day_subjects_use_singular_day(template_name, days_key, unit_key):
    template = load_email_template(template_name, "de", builtin_only=True)

    subject = Template(template["subject"]).substitute(
        {days_key: 1, unit_key: localize_day_unit(1, "de")}
    )

    assert "1 Tag" in subject


def test_german_assignment_reviewed_subject_localizes_decision():
    template = load_email_template("assignment_reviewed", "de", builtin_only=True)

    subject = Template(template["subject"]).substitute(
        assessment_name="ISO 27001",
        decision=localize_assignment_decision("changes_requested", "de"),
    )

    assert subject == (
        "CISO Assistant: Ihre Aufgabe für 'ISO 27001' wurde zur Überarbeitung "
        "zurückgegeben"
    )


@pytest.mark.parametrize(
    ("locale", "expected_due", "expected_status"),
    [
        ("de", "Fällig: 30.09.2026", "Status: Ausstehend"),
        ("en", "Due: 09/30/2026", "Status: Pending"),
        ("fr", "Échéance: 30/09/2026", "Statut: En attente"),
        ("hu", "Határidő: 2026.09.30.", "Állapot: Függőben"),
        ("nl", "Vervaldatum: 30-9-2026", "Status: In behandeling"),
    ],
)
def test_task_list_localizes_dynamic_details(locale, expected_due, expected_status):
    task_template = SimpleNamespace(
        id="template-id",
        name="Review access",
        is_recurrent=False,
    )
    task_node = SimpleNamespace(
        id="node-id",
        task_template=task_template,
        due_date=date(2026, 9, 30),
        status="pending",
    )

    task_list = format_task_node_list([task_node], locale=locale)

    assert expected_due in task_list
    assert expected_status in task_list


@pytest.mark.parametrize(
    ("preference", "expected"),
    [
        ("iso", "2026-09-30"),
        ("ddmmyyyy", "30/09/2026"),
        ("mmddyyyy", "09/30/2026"),
        ("long_dmy", "30 September 2026"),
        ("long_mdy", "September 30, 2026"),
    ],
)
def test_email_date_honors_recipient_preference(preference, expected):
    assert format_email_date(date(2026, 9, 30), "de", preference) == expected


@pytest.mark.parametrize(
    ("locale", "expected"),
    [
        ("cs", "5 prosince 2026"),
        ("pl", "5 grudnia 2026"),
        ("uk", "5 грудня 2026"),
        ("hr", "5 prosinca 2026"),
        ("lt", "5 gruodžio 2026"),
        ("el", "5 Δεκεμβρίου 2026"),
    ],
)
def test_long_dmy_date_uses_genitive_month(locale: str, expected: str) -> None:
    assert format_email_date(date(2026, 12, 5), locale, "long_dmy") == expected


@pytest.mark.parametrize(
    ("locale", "expected"),
    [
        ("fr", "5 décembre 2026"),
        ("nb", "5 desember 2026"),
    ],
)
def test_long_dmy_date_keeps_nominative_month_elsewhere(
    locale: str, expected: str
) -> None:
    # The genitive form (Django "E") capitalizes the month wrongly here, so these
    # locales must keep the nominative "F".
    assert format_email_date(date(2026, 12, 5), locale, "long_dmy") == expected


def test_task_list_falls_back_to_english_for_unsupported_locale():
    task_template = SimpleNamespace(
        id="template-id",
        name="Review access",
        is_recurrent=False,
    )
    task_node = SimpleNamespace(
        id="node-id",
        task_template=task_template,
        due_date=date(2026, 9, 30),
        status="pending",
    )

    task_list = format_task_node_list([task_node], locale="xx", date_format="long_dmy")

    assert "Due: 30 September 2026" in task_list
    assert "Status: Pending" in task_list


def test_email_date_falls_back_to_english_for_unknown_locale():
    assert (
        format_email_date(date(2026, 9, 30), "unknown", "long_dmy")
        == "30 September 2026"
    )


def test_control_list_uses_german_short_date_for_auto_format():
    control = SimpleNamespace(name="Zugangssteuerung", eta=date(2026, 9, 30))

    control_list = format_control_list([control], locale="de")

    assert control_list == "- Zugangssteuerung (ETA: 30.09.2026)"


@pytest.mark.django_db
def test_email_preferences_use_user_values_before_instance_defaults():
    GlobalSettings.objects.update_or_create(
        name="general",
        defaults={"value": {"default_language": "en", "default_date_format": "iso"}},
    )
    user = User.objects.create_user(email="localized-email@tests.com")
    user.preferences = {"lang": "de", "date_format": "long_dmy"}
    user.save(update_fields=["preferences"])

    assert get_email_preferences(user.email) == ("de", "long_dmy")


@pytest.mark.django_db
def test_email_preferences_use_instance_defaults_for_missing_user():
    GlobalSettings.objects.update_or_create(
        name="general",
        defaults={
            "value": {"default_language": "fr", "default_date_format": "mmddyyyy"}
        },
    )

    assert get_email_preferences("external@tests.com") == ("fr", "mmddyyyy")


def test_email_preferences_fall_back_when_settings_are_unavailable(monkeypatch):
    no_result = SimpleNamespace(first=lambda: None)
    monkeypatch.setattr(User.objects, "filter", lambda **_: no_result)
    monkeypatch.setattr(GlobalSettings.objects, "filter", lambda **_: no_result)

    assert get_email_preferences("external@tests.com") == ("en", "auto")


@pytest.mark.django_db
def test_email_preferences_fall_back_for_invalid_instance_defaults():
    GlobalSettings.objects.update_or_create(
        name="general",
        defaults={
            "value": {
                "default_language": "invalid",
                "default_date_format": ["invalid"],
            }
        },
    )

    assert get_email_preferences("external@tests.com") == ("en", "auto")


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("sender_name", "sender_kwargs", "expected_subject"),
    [
        (
            "send_task_node_due_soon_notification",
            {"days": 7},
            "Tâche à échéance",
        ),
        ("send_task_node_overdue_notification", {}, "tâche(s) en retard"),
    ],
)
def test_task_email_senders_forward_recipient_preferences(
    monkeypatch, sender_name, sender_kwargs, expected_subject
):
    from core import tasks as core_tasks

    GlobalSettings.objects.update_or_create(
        name="general",
        defaults={"value": {"default_language": "en", "default_date_format": "iso"}},
    )
    user = User.objects.create_user(email=f"{sender_name}@tests.com")
    user.preferences = {"lang": "fr", "date_format": "long_dmy"}
    user.save(update_fields=["preferences"])

    task_template = SimpleNamespace(
        id="template-id",
        name="Review access",
        description="",
        is_recurrent=False,
    )
    task_node = SimpleNamespace(
        id="node-id",
        task_template=task_template,
        due_date=date(2026, 9, 30),
        status="pending",
    )
    sent_messages = []

    monkeypatch.setattr(core_tasks, "check_email_configuration", lambda *_: True)
    monkeypatch.setattr(
        core_tasks,
        "send_notification_email",
        lambda subject, body, recipient, html_body=None: sent_messages.append(
            (subject, body, recipient, html_body)
        ),
    )

    sender = getattr(core_tasks, sender_name)
    sender.call_local(user.email, [task_node], **sender_kwargs)

    assert len(sent_messages) == 1
    subject, body, recipient, html_body = sent_messages[0]
    assert expected_subject in subject
    assert recipient == user.email
    assert "Échéance: 30 septembre 2026" in body
    assert "Statut: En attente" in body
    assert "Échéance: 30 septembre 2026" in html_body


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("sender_name", "sender_kwargs", "expected_subject"),
    [
        ("send_notification_email_expired_eta", {}, "Überfällige Maßnahmen"),
        (
            "send_applied_control_expiring_soon_notification",
            {"days": 7},
            "Maßnahmen in 7 Tagen fällig",
        ),
    ],
)
def test_control_email_senders_forward_recipient_preferences(
    monkeypatch, sender_name, sender_kwargs, expected_subject
):
    from core import tasks as core_tasks

    GlobalSettings.objects.update_or_create(
        name="general",
        defaults={"value": {"default_language": "en", "default_date_format": "iso"}},
    )
    user = User.objects.create_user(email=f"{sender_name}@tests.com")
    user.preferences = {"lang": "de", "date_format": "long_dmy"}
    user.save(update_fields=["preferences"])

    control = SimpleNamespace(name="Zugangssteuerung", eta=date(2026, 10, 5))
    sent_messages = []

    monkeypatch.setattr(core_tasks, "check_email_configuration", lambda *_: True)
    monkeypatch.setattr(
        core_tasks,
        "send_notification_email",
        lambda subject, body, recipient, html_body=None: sent_messages.append(
            (subject, body, recipient, html_body)
        ),
    )

    sender = getattr(core_tasks, sender_name)
    sender.call_local(user.email, [control], **sender_kwargs)

    assert len(sent_messages) == 1
    subject, body, recipient, html_body = sent_messages[0]
    assert expected_subject in subject
    assert recipient == user.email
    assert "Zugangssteuerung (ETA: 5 Oktober 2026)" in body
    assert "Zugangssteuerung (ETA: 5 Oktober 2026)" in html_body


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("due_date", "expected_due"),
    [
        (date(2026, 9, 30), "Date d'échéance : 30 septembre 2026"),
        (None, "Date d'échéance : Non définie"),
    ],
)
def test_quick_form_started_email_uses_recipient_preferences(
    monkeypatch, due_date, expected_due
):
    import uuid

    from core import tasks as core_tasks

    email = "respondent@tests.com"
    user = User.objects.create_user(email=email)
    user.preferences = {"lang": "fr", "date_format": "long_dmy"}
    user.save(update_fields=["preferences"])
    actor = SimpleNamespace(get_emails=lambda: [email])
    response = SimpleNamespace(
        id=uuid.uuid4(),
        name="Vendor screening",
        quick_form=SimpleNamespace(name="Vendor form"),
        due_date=due_date,
        observation="",
        respondents=SimpleNamespace(all=lambda: [actor]),
    )
    sent_messages = []

    monkeypatch.setattr(core_tasks, "_load_quick_form_response", lambda *_: response)
    monkeypatch.setattr(core_tasks, "notify", lambda *a, **k: None)
    monkeypatch.setattr(core_tasks, "check_email_configuration", lambda *_: True)
    monkeypatch.setattr(
        core_tasks,
        "send_notification_email",
        lambda subject, body, recipient, html_body=None: sent_messages.append(
            (subject, body, recipient, html_body)
        ),
    )

    core_tasks.send_quick_form_started_notification.call_local(response.id)

    assert len(sent_messages) == 1
    subject, body, recipient, html_body = sent_messages[0]
    assert "attend votre contribution" in subject
    assert recipient == email
    assert expected_due in body
    assert expected_due in html_body
    assert "Not set" not in body


@pytest.mark.django_db
def test_quick_form_started_localizes_each_recipient(monkeypatch):
    import uuid

    from core import tasks as core_tasks

    preferences = {
        "french@tests.com": ("fr", "long_dmy", "Date d'échéance : 30 septembre 2026"),
        "english@tests.com": ("en", "iso", "Due Date: 2026-09-30"),
    }
    for email, (lang, date_format, _) in preferences.items():
        user = User.objects.create_user(email=email)
        user.preferences = {"lang": lang, "date_format": date_format}
        user.save(update_fields=["preferences"])
    actors = [
        SimpleNamespace(get_emails=lambda email=email: [email]) for email in preferences
    ]
    response = SimpleNamespace(
        id=uuid.uuid4(),
        name="Vendor screening",
        quick_form=SimpleNamespace(name="Vendor form"),
        due_date=date(2026, 9, 30),
        observation="",
        respondents=SimpleNamespace(all=lambda: actors),
    )
    sent_messages = {}

    monkeypatch.setattr(core_tasks, "_load_quick_form_response", lambda *_: response)
    monkeypatch.setattr(core_tasks, "notify", lambda *a, **k: None)
    monkeypatch.setattr(core_tasks, "check_email_configuration", lambda *_: True)

    def capture(subject, body, recipient, html_body=None):
        sent_messages[recipient] = body

    monkeypatch.setattr(core_tasks, "send_notification_email", capture)

    core_tasks.send_quick_form_started_notification.call_local(response.id)

    assert set(sent_messages) == set(preferences)
    for email, (_, _, expected_due) in preferences.items():
        assert expected_due in sent_messages[email]


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("lang", "date_format", "due_date", "expected_due"),
    [
        ("fr", "ddmmyyyy", date(2026, 9, 30), "Date d'échéance : 30/09/2026"),
        ("fr", "long_dmy", None, "Date d'échéance : Non définie"),
        ("en", "long_mdy", date(2026, 9, 30), "Due Date: September 30, 2026"),
        ("en", "iso", date(2026, 9, 30), "Due Date: 2026-09-30"),
        ("en", "long_mdy", None, "Due Date: Not set"),
    ],
)
def test_quick_form_started_formats_dates_in_french_and_english(
    monkeypatch, lang, date_format, due_date, expected_due
):
    import uuid

    from core import tasks as core_tasks

    email = "respondent@tests.com"
    user = User.objects.create_user(email=email)
    user.preferences = {"lang": lang, "date_format": date_format}
    user.save(update_fields=["preferences"])
    actor = SimpleNamespace(get_emails=lambda: [email])
    response = SimpleNamespace(
        id=uuid.uuid4(),
        name="Vendor screening",
        quick_form=SimpleNamespace(name="Vendor form"),
        due_date=due_date,
        observation="",
        respondents=SimpleNamespace(all=lambda: [actor]),
    )
    sent_messages = []

    monkeypatch.setattr(core_tasks, "_load_quick_form_response", lambda *_: response)
    monkeypatch.setattr(core_tasks, "notify", lambda *a, **k: None)
    monkeypatch.setattr(core_tasks, "check_email_configuration", lambda *_: True)
    monkeypatch.setattr(
        core_tasks,
        "send_notification_email",
        lambda subject, body, recipient, html_body=None: sent_messages.append(
            (subject, body, recipient, html_body)
        ),
    )

    core_tasks.send_quick_form_started_notification.call_local(response.id)

    assert len(sent_messages) == 1
    _, body, recipient, html_body = sent_messages[0]
    assert recipient == email
    assert expected_due in body
    assert expected_due in html_body
    if lang == "fr":
        assert "Due Date:" not in body
    else:
        assert "Date d'échéance" not in body
