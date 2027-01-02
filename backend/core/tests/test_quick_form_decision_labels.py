"""Quick form decision labels: author-named wording for accept/reject buttons
and results, in the reader's language, with the stored decision values kept."""

from datetime import date

import pytest
import yaml
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.utils import translation
from knox.models import AuthToken
from rest_framework.test import APIClient

from core.apps import startup
from core.models import (
    Actor,
    LoadedLibrary,
    QuickForm,
    QuickFormResponse,
    StoredLibrary,
)
from iam.models import Folder, User, UserGroup
from library.quick_form_editor import (
    editor_doc_to_quick_form_object,
    quick_form_to_editor_doc,
    quick_form_to_framework_object,
)

FORM_URN = "urn:test:risk:quick_form:decision-labels"
PAGE_URN = "urn:test:risk:qf_page:decision-labels:page"
QUESTION_URN = f"{PAGE_URN}:question:reason"
LIBRARY_URN = "urn:test:risk:library:decision-labels"

ORIGINAL_LABELS = {
    "accept": "Admissible",
    "accepted": "Admissible",
    "reject": "Not admissible",
    "rejected": "Not admissible",
}
FRENCH_LABELS = {
    "accept": "Recevable",
    "accepted": "Recevable",
    "reject": "Irrecevable",
    "rejected": "Irrecevable",
}


@pytest.fixture
def app_config() -> None:
    startup(sender=None)


def _library_doc(version=1, decision_labels=None, translations=None):
    form = {
        "urn": FORM_URN,
        "ref_id": "decision-labels",
        "name": "Decision labels form",
        "pages": [
            {
                "urn": PAGE_URN,
                "ref_id": "page",
                "name": "Page",
                "questions": {
                    QUESTION_URN: {"type": "text", "text": "Why?"},
                },
            }
        ],
    }
    if decision_labels is not None:
        form["decision_labels"] = decision_labels
    if translations is not None:
        form["translations"] = translations
    library = {
        "urn": LIBRARY_URN,
        "locale": "en",
        "ref_id": "decision-labels",
        "name": "Decision labels",
        "description": "Decision labels test library",
        "copyright": "Test",
        "version": version,
        "publication_date": date(2026, 9, 7),
        "provider": "test-provider",
        "packager": "test",
        "objects": {"quick_forms": [form]},
    }
    return yaml.safe_dump(library, sort_keys=False)


def _load(yaml_text):
    stored, error = StoredLibrary.store_library_content(yaml_text.encode("utf-8"))
    assert error is None, error
    existing = LoadedLibrary.objects.filter(urn=stored.urn).first()
    if existing is not None:
        assert existing.update() is None
    else:
        assert stored.load() is None
    return QuickForm.objects.get(urn=FORM_URN)


def _load_error(yaml_text):
    stored, error = StoredLibrary.store_library_content(yaml_text.encode("utf-8"))
    assert error is None, error
    if LoadedLibrary.objects.filter(urn=stored.urn).exists():
        return LoadedLibrary.objects.get(urn=stored.urn).update()
    return stored.load()


def _admin_client(email="decision-admin@test.local"):
    user = User.objects.create_user(email=email, is_published=True)
    admin_group = UserGroup.objects.get(name="BI-UG-ADM")
    user.folder = admin_group.folder
    user.save()
    admin_group.user_set.add(user)
    client = APIClient()
    token = AuthToken.objects.create(user=user)
    client.credentials(HTTP_AUTHORIZATION=f"Token {token[1]}")
    return user, client


def _response(form, status=QuickFormResponse.Status.CLOSED, resolution="accepted"):
    return QuickFormResponse.objects.create(
        name="Request",
        quick_form=form,
        folder=Folder.get_root_folder(),
        status=status,
        resolution=resolution,
    )


@pytest.mark.django_db
def test_original_decision_labels_are_used(app_config):
    form = _load(_library_doc(decision_labels=ORIGINAL_LABELS))
    with translation.override("en"):
        assert form.get_decision_labels_translated == ORIGINAL_LABELS
        response = _response(form)
        from core.quick_form_report import quick_form_response_context

        assert quick_form_response_context(response)["resolution"] == "Admissible"


@pytest.mark.django_db
def test_translated_decision_labels_are_used(app_config):
    form = _load(
        _library_doc(
            decision_labels=ORIGINAL_LABELS,
            translations={"fr": {"decision_labels": FRENCH_LABELS}},
        )
    )
    with translation.override("fr"):
        assert form.get_decision_labels_translated == FRENCH_LABELS
        response = _response(form)
        from core.quick_form_report import quick_form_response_context

        assert quick_form_response_context(response)["resolution"] == "Recevable"
    with translation.override("en"):
        assert form.get_decision_labels_translated == ORIGINAL_LABELS


@pytest.mark.django_db
def test_missing_language_falls_back_to_original_labels(app_config):
    form = _load(
        _library_doc(
            decision_labels=ORIGINAL_LABELS,
            translations={"fr": {"decision_labels": FRENCH_LABELS}},
        )
    )
    with translation.override("de"):
        assert form.get_decision_labels_translated == ORIGINAL_LABELS
        response = _response(form)
        from core.quick_form_report import quick_form_response_context

        assert quick_form_response_context(response)["resolution"] == "Admissible"


@pytest.mark.django_db
def test_form_without_decision_labels_keeps_standard_behaviour(app_config):
    form = _load(_library_doc())
    _user, client = _admin_client()
    response = _response(form)
    with translation.override("en"):
        assert form.get_decision_labels_translated == {}
        content = client.get(f"/api/quick-form-responses/{response.id}/content/").json()
        assert content["quick_form"]["decision_labels"] == {}
        detail = client.get(f"/api/quick-form-responses/{response.id}/").json()
        assert detail["decision_labels"] == {}
        assert detail["resolution"] == "accepted"
        from core.quick_form_report import quick_form_response_context

        assert quick_form_response_context(response)["resolution"] == "Accepted"


@pytest.mark.django_db
def test_decision_label_pairs_are_independent(app_config):
    only_accept = {"accept": "Grant", "accepted": "Granted"}
    form = _load(_library_doc(decision_labels=only_accept))
    assert form.decision_labels == only_accept
    with translation.override("en"):
        assert form.get_decision_labels_translated == only_accept


@pytest.mark.django_db
def test_partial_translation_falls_back_label_by_label(app_config):
    form = _load(
        _library_doc(
            decision_labels=ORIGINAL_LABELS,
            translations={
                "fr": {
                    "decision_labels": {
                        "accept": FRENCH_LABELS["accept"],
                        "accepted": FRENCH_LABELS["accepted"],
                    }
                }
            },
        )
    )
    with translation.override("fr"):
        assert form.get_decision_labels_translated == {
            "accept": FRENCH_LABELS["accept"],
            "accepted": FRENCH_LABELS["accepted"],
            "reject": ORIGINAL_LABELS["reject"],
            "rejected": ORIGINAL_LABELS["rejected"],
        }


@pytest.mark.django_db
@pytest.mark.parametrize(
    "labels",
    [
        {"accept": "Admissible"},
        {"accepted": "Admissible"},
        {"reject": "Not admissible"},
        {"rejected": "Not admissible"},
    ],
)
def test_incomplete_decision_label_pair_in_form_is_rejected(app_config, labels):
    from library.utils import QuickFormImporter

    document = yaml.safe_load(_library_doc(decision_labels=labels))
    form_data = document["objects"]["quick_forms"][0]
    error = QuickFormImporter(form_data).init()
    assert error is not None
    assert "[QUICK_FORM_ERROR]" in error
    assert "must be declared together" in error
    load_error = _load_error(_library_doc(decision_labels=labels))
    assert load_error is not None
    assert "must be declared together" in load_error


@pytest.mark.django_db
@pytest.mark.parametrize(
    "labels",
    [
        {"accept": "Recevable"},
        {"accepted": "Recevable"},
        {"reject": "Irrecevable"},
        {"rejected": "Irrecevable"},
    ],
)
def test_incomplete_decision_label_pair_in_translation_is_rejected(app_config, labels):
    error = _load_error(
        _library_doc(
            decision_labels=ORIGINAL_LABELS,
            translations={"fr": {"decision_labels": labels}},
        )
    )
    assert error is not None
    assert "translations.fr.decision_labels" in error
    assert "must be declared together" in error


@pytest.mark.django_db
@pytest.mark.parametrize(
    "labels, expected",
    [
        ({"maybe": "Perhaps"}, "unknown key"),
        ({1: "Perhaps"}, "unknown key(s): 1"),
        ({1: "Perhaps", "maybe": "Perhaps"}, "unknown key(s): 1, maybe"),
        ({"accept": "", "accepted": ""}, "non-empty text"),
        ({"accept": "   ", "accepted": "   "}, "non-empty text"),
        ({"accept": 42, "accepted": "Admissible"}, "non-empty text"),
        ({"accept": None, "accepted": "Admissible"}, "non-empty text"),
        ({"accept": "x" * 41, "accepted": "Admissible"}, "40 characters"),
        ("Admissible", "must be an object"),
    ],
)
def test_invalid_decision_labels_are_rejected(app_config, labels, expected):
    error = _load_error(_library_doc(decision_labels=labels))
    assert error is not None
    assert expected in error


@pytest.mark.django_db
@pytest.mark.parametrize(
    "labels, expected",
    [
        ({"maybe": "Peut-être"}, "unknown key"),
        ({"accept": "", "accepted": ""}, "non-empty text"),
        ({"accept": "x" * 41, "accepted": "Recevable"}, "40 characters"),
    ],
)
def test_invalid_translated_decision_labels_are_rejected(app_config, labels, expected):
    error = _load_error(
        _library_doc(
            decision_labels=ORIGINAL_LABELS,
            translations={"fr": {"decision_labels": labels}},
        )
    )
    assert error is not None
    assert "translations.fr.decision_labels" in error
    assert expected in error


@pytest.mark.django_db
def test_update_changes_then_removes_decision_labels(app_config):
    form = _load(_library_doc(decision_labels=ORIGINAL_LABELS))
    assert form.decision_labels == ORIGINAL_LABELS

    changed = {
        "accept": "Grant",
        "accepted": "Granted",
        "reject": "Deny",
        "rejected": "Denied",
    }
    form = _load(
        _library_doc(
            version=2,
            decision_labels=changed,
            translations={"fr": {"decision_labels": FRENCH_LABELS}},
        )
    )
    assert form.decision_labels == changed
    with translation.override("fr"):
        assert form.get_decision_labels_translated == FRENCH_LABELS

    form = _load(_library_doc(version=3, translations={}))
    assert form.decision_labels == {}
    assert "decision_labels" not in (form.translations or {})
    assert form.get_decision_labels_translated == {}


@pytest.mark.django_db
def test_invalid_update_is_refused_and_keeps_existing_labels(app_config):
    form = _load(_library_doc(decision_labels=ORIGINAL_LABELS))
    error = _load_error(
        _library_doc(version=2, decision_labels={"accept": "Admissible"})
    )
    assert error is not None
    assert "must be declared together" in error
    form.refresh_from_db()
    assert form.decision_labels == ORIGINAL_LABELS


@pytest.mark.django_db
def test_screen_lists_and_report_use_form_labels(app_config):
    form = _load(
        _library_doc(
            decision_labels=ORIGINAL_LABELS,
            translations={"fr": {"decision_labels": FRENCH_LABELS}},
        )
    )
    user, client = _admin_client()
    response = _response(form, resolution="accepted")
    actor, _ = Actor.objects.get_or_create(user=user)
    response.respondents.add(actor)

    content = client.get(
        f"/api/quick-form-responses/{response.id}/content/",
        HTTP_ACCEPT_LANGUAGE="fr",
    ).json()
    assert content["quick_form"]["decision_labels"]["accept"] == "Recevable"
    assert content["quick_form"]["decision_labels"]["accepted"] == "Recevable"

    detail = client.get(
        f"/api/quick-form-responses/{response.id}/",
        HTTP_ACCEPT_LANGUAGE="fr",
    ).json()
    assert detail["decision_labels"]["reject"] == "Irrecevable"
    assert detail["resolution"] == "accepted"

    listed = client.get("/api/quick-form-responses/", HTTP_ACCEPT_LANGUAGE="fr").json()[
        "results"
    ]
    row = next(item for item in listed if item["id"] == str(response.id))
    assert row["decision_labels"]["accepted"] == "Recevable"
    assert row["resolution"] == "accepted"

    mine = client.get("/api/my-requests/", HTTP_ACCEPT_LANGUAGE="fr").json()["results"]
    own = next(item for item in mine if item["id"] == str(response.id))
    assert own["decision_labels"]["accepted"] == "Recevable"
    assert own["resolution"] == "accepted"

    with translation.override("fr"):
        from core.quick_form_report import quick_form_response_context

        assert quick_form_response_context(response)["resolution"] == "Recevable"


@pytest.mark.django_db
def test_decision_labels_are_plain_text(app_config):
    labels = {
        "accept": "<b>Admissible</b>",
        "accepted": "[Admissible]",
        "reject": "<script>x</script>",
        "rejected": "*Not admissible*",
    }
    form = _load(_library_doc(decision_labels=labels))
    _user, client = _admin_client()
    response = _response(form)
    content = client.get(f"/api/quick-form-responses/{response.id}/content/").json()
    assert content["quick_form"]["decision_labels"] == labels


@pytest.mark.django_db
def test_dpia_overview_query_count_does_not_grow_with_rows(app_config):
    from privacy.models import Processing

    form = _load(_library_doc(decision_labels=ORIGINAL_LABELS))
    _user, client = _admin_client()

    def make_processing(index):
        return Processing.objects.create(
            name=f"DPIA processing {index}",
            folder=Folder.get_root_folder(),
            role="privacy_controller",
            dpia_required=True,
            dpia=_response(form, resolution="accepted"),
        )

    url = "/api/privacy/processings/dpia-overview/?state=required_dpia_done"

    def count():
        with CaptureQueriesContext(connection) as queries:
            response = client.get(url)
            assert response.status_code == 200, response.content
        assert response.json()["rows_count"]
        return len(queries)

    make_processing(0)
    assert client.get(url).status_code == 200
    before = count()
    for index in range(1, 4):
        make_processing(index)
    assert count() == before


@pytest.mark.django_db
def test_api_values_are_unchanged_with_decision_labels(app_config):
    form = _load(_library_doc(decision_labels=ORIGINAL_LABELS))
    _user, client = _admin_client()
    accepted = _response(form, resolution="accepted")
    rejected = _response(form, resolution="rejected")

    listed = client.get("/api/quick-form-responses/").json()["results"]
    by_id = {row["id"]: row for row in listed}
    assert by_id[str(accepted.id)]["resolution"] == "accepted"
    assert by_id[str(rejected.id)]["resolution"] == "rejected"

    filtered = client.get("/api/quick-form-responses/?resolution=accepted").json()[
        "results"
    ]
    assert [row["id"] for row in filtered] == [str(accepted.id)]


@pytest.mark.django_db
def test_editor_and_preview_keep_decision_labels(app_config):
    translations = {"fr": {"decision_labels": FRENCH_LABELS}}
    form = _load(
        _library_doc(decision_labels=ORIGINAL_LABELS, translations=translations)
    )
    existing = {
        "urn": FORM_URN,
        "ref_id": form.ref_id,
        "name": form.name,
        "decision_labels": ORIGINAL_LABELS,
        "translations": translations,
        "pages": [],
    }
    doc = quick_form_to_editor_doc(existing)
    assert doc["framework_meta"]["decision_labels"] == ORIGINAL_LABELS
    round_tripped = editor_doc_to_quick_form_object(doc, existing=existing)
    assert round_tripped["decision_labels"] == ORIGINAL_LABELS
    assert round_tripped["translations"]["fr"]["decision_labels"] == FRENCH_LABELS

    framework, _dropped = quick_form_to_framework_object(
        existing, framework_urn="urn:test:risk:framework:decision-labels"
    )
    assert "decision_labels" not in framework
    assert "decision_labels" not in framework["translations"]["fr"]

    from core.quick_form_preview import loaded_form_document

    assert loaded_form_document(form)["decision_labels"] == ORIGINAL_LABELS
