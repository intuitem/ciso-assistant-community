import re
from datetime import UTC, date, datetime
from string import Template
from types import SimpleNamespace

import pytest

from core.email_utils import (
    TEMPLATE_BASE_PATH,
    _is_rtl_language,
    format_assessment_list,
    format_control_list,
    format_email_date,
    format_evidence_list,
    format_security_exception_list,
    format_task_node_list,
    format_validation_list,
    get_email_preferences,
    load_email_template,
    localize_assignment_decision,
    localize_day_unit,
    render_email_template,
)
from core.utils import yaml_safe_load
from global_settings.models import GlobalSettings
from iam.models import User


def test_email_templates_link_to_the_same_targets_in_every_language():
    english_dir = TEMPLATE_BASE_PATH / "en"
    english_templates = {p.name: p for p in english_dir.glob("*.yaml")}
    assert "task_template_assignment.yaml" in english_templates

    link_pattern = re.compile(r"\]\(([^)]*)\)")

    def link_targets(path):
        body = yaml_safe_load(path.read_text(encoding="utf-8"))["body"]
        return set(link_pattern.findall(body))

    mismatches = {}
    for locale_dir in sorted(TEMPLATE_BASE_PATH.iterdir()):
        if not locale_dir.is_dir() or locale_dir == english_dir:
            continue
        for path in sorted(locale_dir.glob("*.yaml")):
            english = english_templates.get(path.name)
            if english is None:
                continue
            expected = link_targets(english)
            actual = link_targets(path)
            if actual != expected:
                mismatches[f"{locale_dir.name}/{path.name}"] = {
                    "expected": expected,
                    "actual": actual,
                }

    assert not mismatches, mismatches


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


def _recipient(email, lang, date_format):
    user = User.objects.create_user(email=email)
    user.preferences = {"lang": lang, "date_format": date_format}
    user.save(update_fields=["preferences"])
    return email


def _capture_email_sends(monkeypatch):
    from core import tasks as core_tasks

    sent_messages = {}
    monkeypatch.setattr(core_tasks, "check_email_configuration", lambda *_: True)
    monkeypatch.setattr(core_tasks, "notify", lambda *a, **k: None)

    def capture(subject, body, recipient, html_body=None):
        sent_messages[recipient] = body

    monkeypatch.setattr(core_tasks, "send_notification_email", capture)
    return sent_messages


_DATES = [
    ("fr", "long_dmy", date(2026, 9, 30), "30 septembre 2026"),
    ("fr", "long_dmy", None, "Non définie"),
    ("en", "long_mdy", date(2026, 9, 30), "September 30, 2026"),
    ("en", "long_mdy", None, "Not set"),
]


def _assessment_item(due):
    return SimpleNamespace(name="ISO audit", framework=None, due_date=due)


def _evidence_item(expiry):
    return SimpleNamespace(
        name="Logs",
        expiry_date=expiry,
        status="valid",
        get_status_display=lambda: "Valid",
    )


def _exception_item(expiration):
    return SimpleNamespace(
        name="Accepted risk",
        ref_id="SE-1",
        expiration_date=expiration,
        status="open",
        get_status_display=lambda: "Open",
    )


def _validation_item(deadline):
    return SimpleNamespace(
        ref_id="VF-1",
        validation_deadline=deadline,
        requester=SimpleNamespace(
            first_name="Ada", last_name="Lovelace", email="ada@tests.com"
        ),
    )


@pytest.mark.parametrize(
    ("formatter", "make_item", "label"),
    [
        (format_assessment_list, _assessment_item, "Due:"),
        (format_evidence_list, _evidence_item, "Expiry:"),
        (format_security_exception_list, _exception_item, "Expiration:"),
        (format_validation_list, _validation_item, "Deadline:"),
    ],
)
@pytest.mark.parametrize(("lang", "date_format", "value", "expected"), _DATES)
def test_list_formatters_localize_dates(
    formatter, make_item, label, lang, date_format, value, expected
):
    output = formatter([make_item(value)], locale=lang, date_format=date_format)

    assert f"{label} {expected}" in output
    if lang == "fr":
        assert "Not set" not in output


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("sender_name", "sender_kwargs", "make_item", "label"),
    [
        (
            "send_compliance_assessment_due_soon_notification",
            {"days": 7},
            _assessment_item,
            "Due:",
        ),
        (
            "send_notification_email_expired_evidence",
            {"days": 3},
            _evidence_item,
            "Expiry:",
        ),
        (
            "send_evidence_expiring_soon_notification",
            {"days": 7},
            _evidence_item,
            "Expiry:",
        ),
        (
            "send_security_exception_expiring_soon_notification",
            {"days": 7},
            _exception_item,
            "Expiration:",
        ),
        (
            "send_notification_email_expired_security_exception",
            {"days": 3},
            _exception_item,
            "Expiration:",
        ),
        (
            "send_validation_deadline_notification",
            {"days": 7},
            _validation_item,
            "Deadline:",
        ),
    ],
)
@pytest.mark.parametrize(("lang", "date_format", "value", "expected"), _DATES)
def test_list_email_senders_forward_recipient_preferences(
    monkeypatch,
    sender_name,
    sender_kwargs,
    make_item,
    label,
    lang,
    date_format,
    value,
    expected,
):
    from core import tasks as core_tasks

    email = _recipient("list-email@tests.com", lang, date_format)
    sent_messages = _capture_email_sends(monkeypatch)

    sender = getattr(core_tasks, sender_name)
    sender.call_local(email, [make_item(value)], **sender_kwargs)

    assert len(sent_messages) == 1
    body = sent_messages[email]
    assert f"{label} {expected}" in body
    if lang == "fr":
        assert "Not set" not in body


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("eta", "expected_dates"),
    [
        (
            date(2026, 9, 30),
            {"fr": "ETA : 30 septembre 2026", "en": "ETA: September 30, 2026"},
        ),
        (None, {"fr": "ETA : Non définie", "en": "ETA: Not set"}),
    ],
)
def test_applied_control_assignment_localizes_each_recipient(
    monkeypatch, eta, expected_dates
):
    from core import tasks as core_tasks
    from core.models import AppliedControl

    emails = {
        "fr": _recipient("fr-control@tests.com", "fr", "long_dmy"),
        "en": _recipient("en-control@tests.com", "en", "long_mdy"),
    }
    control = SimpleNamespace(
        name="Access control",
        description=None,
        ref_id=None,
        priority=None,
        eta=eta,
        folder=None,
        get_status_display=lambda: "Active",
        get_priority_display=lambda: "P1",
    )
    monkeypatch.setattr(AppliedControl.objects, "get", lambda **_: control)
    sent_messages = _capture_email_sends(monkeypatch)

    core_tasks.send_applied_control_assignment_notification.call_local(
        control.id if hasattr(control, "id") else "control-id",
        list(emails.values()),
    )

    for lang, email in emails.items():
        assert expected_dates[lang] in sent_messages[email]
    assert "Not set" not in sent_messages[emails["fr"]]
    assert "Non définie" in sent_messages[emails["fr"]]


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("task_date", "expected_dates"),
    [
        (
            date(2026, 9, 30),
            {
                "fr": "Date : 30 septembre 2026",
                "en": "Task Date: September 30, 2026",
            },
        ),
        (
            None,
            {"fr": "Date : Non définie", "en": "Task Date: Not set"},
        ),
    ],
)
def test_task_template_assignment_localizes_each_recipient(
    monkeypatch, task_date, expected_dates
):
    from core import tasks as core_tasks
    from core.models import TaskTemplate

    emails = {
        "fr": _recipient("fr-task@tests.com", "fr", "long_dmy"),
        "en": _recipient("en-task@tests.com", "en", "long_mdy"),
    }
    task_template = SimpleNamespace(
        id=1,
        name="Review access",
        description="",
        ref_id=None,
        task_date=task_date,
        is_recurrent=False,
        folder=None,
    )
    monkeypatch.setattr(TaskTemplate.objects, "get", lambda **_: task_template)
    sent_messages = _capture_email_sends(monkeypatch)

    core_tasks.send_task_template_assignment_notification.call_local(
        1, list(emails.values())
    )

    for lang, email in emails.items():
        assert expected_dates[lang] in sent_messages[email]
    assert "Not set" not in sent_messages[emails["fr"]]


@pytest.mark.django_db
@pytest.mark.parametrize(
    "sender_name",
    [
        "send_compliance_assessment_assignment_notification",
        "send_compliance_assessment_reviewer_assignment_notification",
    ],
)
@pytest.mark.parametrize(
    ("due_date", "expected_dates"),
    [
        (
            date(2026, 9, 30),
            {
                "fr": "Date d'échéance : 30 septembre 2026",
                "en": "Due Date: September 30, 2026",
            },
        ),
        (
            None,
            {"fr": "Date d'échéance : Non définie", "en": "Due Date: Not set"},
        ),
    ],
)
def test_compliance_assessment_assignment_localizes_each_recipient(
    monkeypatch, sender_name, due_date, expected_dates
):
    from core import tasks as core_tasks
    from core.models import ComplianceAssessment

    emails = {
        "fr": _recipient("fr-audit@tests.com", "fr", "long_dmy"),
        "en": _recipient("en-audit@tests.com", "en", "long_mdy"),
    }
    actors = [SimpleNamespace(get_emails=lambda e=e: [e]) for e in emails.values()]
    assessment = SimpleNamespace(
        id=1,
        name="ISO audit",
        description="",
        ref_id=None,
        framework=None,
        version="1.0",
        due_date=due_date,
        folder=None,
        reviewers=SimpleNamespace(filter=lambda **_: actors),
        get_status_display=lambda: "In review",
    )
    if sender_name.endswith("reviewer_assignment_notification"):
        monkeypatch.setattr(
            ComplianceAssessment.objects,
            "filter",
            lambda **_: SimpleNamespace(first=lambda: assessment),
        )
        args = (1, [1, 2])
    else:
        monkeypatch.setattr(ComplianceAssessment.objects, "get", lambda **_: assessment)
        args = (1, list(emails.values()))
    sent_messages = _capture_email_sends(monkeypatch)

    getattr(core_tasks, sender_name).call_local(*args)

    for lang, email in emails.items():
        assert expected_dates[lang] in sent_messages[email]
    assert "Not set" not in sent_messages[emails["fr"]]


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("expiration_date", "expected_dates"),
    [
        (
            date(2026, 9, 30),
            {
                "fr": "Date d'expiration : 30 septembre 2026",
                "en": "Expiration date: September 30, 2026",
            },
        ),
        (
            None,
            {
                "fr": "Date d'expiration : Non définie",
                "en": "Expiration date: Not set",
            },
        ),
    ],
)
def test_security_exception_assignment_localizes_each_recipient(
    monkeypatch, expiration_date, expected_dates
):
    from core import tasks as core_tasks
    from core.models import SecurityException

    emails = {
        "fr": _recipient("fr-exception@tests.com", "fr", "long_dmy"),
        "en": _recipient("en-exception@tests.com", "en", "long_mdy"),
    }
    exception = SimpleNamespace(
        name="Accepted risk",
        description="",
        ref_id=None,
        expiration_date=expiration_date,
        folder=None,
        observation="",
        pk="exception-id",
        _meta=SimpleNamespace(model_name="securityexception"),
        get_severity_display=lambda: "High",
        get_status_display=lambda: "Open",
    )
    monkeypatch.setattr(SecurityException.objects, "get", lambda **_: exception)
    sent_messages = _capture_email_sends(monkeypatch)

    core_tasks.send_security_exception_assignment_notification.call_local(
        1, list(emails.values())
    )

    for lang, email in emails.items():
        assert expected_dates[lang] in sent_messages[email]
    assert "Not set" not in sent_messages[emails["fr"]]


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("due_date", "expected_dates"),
    [
        (
            date(2026, 9, 30),
            {
                "fr": "Échéance : 30 septembre 2026",
                "en": "Due date: September 30, 2026",
            },
        ),
        (None, {"fr": "Échéance : Non définie", "en": "Due date: Not set"}),
    ],
)
def test_vulnerability_assignment_localizes_each_recipient(
    monkeypatch, due_date, expected_dates
):
    from core import tasks as core_tasks
    from core.models import Vulnerability

    emails = {
        "fr": _recipient("fr-vuln@tests.com", "fr", "long_dmy"),
        "en": _recipient("en-vuln@tests.com", "en", "long_mdy"),
    }
    vulnerability = SimpleNamespace(
        name="CVE-1",
        description="",
        ref_id=None,
        due_date=due_date,
        folder=None,
        get_severity_display=lambda: "High",
        get_status_display=lambda: "Open",
    )
    monkeypatch.setattr(Vulnerability.objects, "get", lambda **_: vulnerability)
    sent_messages = _capture_email_sends(monkeypatch)

    core_tasks.send_vulnerability_assignment_notification.call_local(
        1, list(emails.values())
    )

    for lang, email in emails.items():
        assert expected_dates[lang] in sent_messages[email]
    assert "Not set" not in sent_messages[emails["fr"]]


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("due_date", "expected_dates"),
    [
        (
            date(2026, 9, 30),
            {
                "fr": "Date d'échéance : 30 septembre 2026",
                "en": "Due Date: September 30, 2026",
            },
        ),
        (
            None,
            {"fr": "Date d'échéance : Non définie", "en": "Due Date: Not set"},
        ),
    ],
)
def test_assignment_activated_localizes_each_recipient(
    monkeypatch, due_date, expected_dates
):
    from core import tasks as core_tasks
    from core.models import RequirementAssignment

    emails = {
        "fr": _recipient("fr-activated@tests.com", "fr", "long_dmy"),
        "en": _recipient("en-activated@tests.com", "en", "long_mdy"),
    }
    actors = [SimpleNamespace(get_emails=lambda e=e: [e]) for e in emails.values()]
    ca = SimpleNamespace(name="ISO audit", framework=None, due_date=due_date)
    assignment = SimpleNamespace(
        compliance_assessment=ca,
        actor=SimpleNamespace(all=lambda: actors),
    )
    monkeypatch.setattr(
        RequirementAssignment.objects,
        "select_related",
        lambda *_: SimpleNamespace(get=lambda **_: assignment),
    )
    sent_messages = _capture_email_sends(monkeypatch)

    core_tasks.send_assignment_activated_notification.call_local(1)

    for lang, email in emails.items():
        assert expected_dates[lang] in sent_messages[email]
    assert "Not set" not in sent_messages[emails["fr"]]


@pytest.mark.django_db
@pytest.mark.parametrize(("lang", "date_format", "expiry", "expected"), _DATES)
def test_risk_acceptance_submitted_localizes_expiry_date(
    monkeypatch, lang, date_format, expiry, expected
):
    from core import tasks as core_tasks
    from core.models import RiskAcceptance

    email = _recipient("approver@tests.com", lang, date_format)
    acceptance = SimpleNamespace(
        name="Accept ransomware",
        risk_scenarios=SimpleNamespace(all=list),
        folder=None,
        state="submitted",
        approver=SimpleNamespace(email=email),
        expiry_date=expiry,
    )
    monkeypatch.setattr(
        RiskAcceptance.objects,
        "select_related",
        lambda *_: SimpleNamespace(
            filter=lambda **_: SimpleNamespace(first=lambda: acceptance)
        ),
    )
    sent_messages = _capture_email_sends(monkeypatch)

    core_tasks.send_risk_acceptance_submitted_notification.call_local(1, "Ada Lovelace")

    label = "Date d'expiration" if lang == "fr" else "Expiry date"
    separator = " : " if lang == "fr" else ": "
    assert f"{label}{separator}{expected}" in sent_messages[email]
    if lang == "fr":
        assert "Not set" not in sent_messages[email]


@pytest.mark.django_db
@pytest.mark.parametrize(("lang", "date_format", "deadline", "expected"), _DATES)
def test_validation_flow_created_localizes_deadline(
    monkeypatch, lang, date_format, deadline, expected
):
    from core import tasks as core_tasks

    email = _recipient("approver-flow@tests.com", lang, date_format)
    flow = SimpleNamespace(
        id="flow-id",
        ref_id="VF-1",
        requester=SimpleNamespace(
            first_name="Ada", last_name="Lovelace", email="ada@tests.com"
        ),
        validation_deadline=deadline,
        folder=None,
    )
    sent_messages = _capture_email_sends(monkeypatch)

    core_tasks._email_validation_request(flow, email)

    label = "Date limite de validation" if lang == "fr" else "Validation Deadline"
    separator = " : " if lang == "fr" else ": "
    assert f"{label}{separator}{expected}" in sent_messages[email]
    if lang == "fr":
        assert "Not set" not in sent_messages[email]


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("lang", "date_format", "expected"),
    [
        ("fr", "long_dmy", "30 septembre 2026"),
        ("fr", "ddmmyyyy", "30/09/2026"),
        ("en", "long_mdy", "September 30, 2026"),
        ("en", "iso", "2026-09-30"),
    ],
)
def test_regulatory_deadline_localizes_date_and_keeps_utc_hour(
    monkeypatch, lang, date_format, expected
):
    from core import tasks as core_tasks

    email = _recipient("dpo@tests.com", lang, date_format)
    deadlines = [
        {
            "deadline_key": "earlyWarning",
            "object_name": "Ransomware",
            "due": "2026-09-30 12:30 UTC",
            "due_datetime": datetime(2026, 9, 30, 12, 30, tzinfo=UTC),
        }
    ]
    sent_messages = _capture_email_sends(monkeypatch)

    core_tasks.send_regulatory_deadline_notification.call_local(email, deadlines)

    body = sent_messages[email]
    assert f"{expected} 12:30 UTC" in body
    if lang == "fr":
        assert "2026-09-30" not in body


@pytest.mark.django_db
def test_regulatory_deadline_queued_without_a_date_keeps_its_text(monkeypatch):
    from core import tasks as core_tasks

    email = _recipient("dpo@tests.com", "fr", "long_dmy")
    sent_messages = _capture_email_sends(monkeypatch)

    core_tasks.send_regulatory_deadline_notification.call_local(
        email,
        [
            {
                "deadline_key": "earlyWarning",
                "object_name": "Ransomware",
                "due": "2026-09-30 12:30 UTC",
            }
        ],
    )

    assert "2026-09-30 12:30 UTC" in sent_messages[email]
