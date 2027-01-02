import uuid
from types import SimpleNamespace

import pytest
import yaml
from django.urls import reverse
from knox.models import AuthToken
from rest_framework.test import APIClient

from core.apps import startup
from core.models import (
    Answer,
    Asset,
    FilteringLabel,
    Framework,
    LibraryDraft,
    Question,
    QuickForm,
    QuickFormPage,
    QuickFormResponse,
    RequirementNode,
)
from core.object_references import (
    ReferenceError_,
    exportable_question_config,
    labels_for,
    options_for,
    validate_ids,
)
from core.quick_form_preview import loaded_form_document
from core.serializers import AnswerWriteSerializer
from core.utils import apply_answers_dict
from iam.models import Folder, User, UserGroup
from tprm.models import Entity


@pytest.fixture
def app_config():
    startup(sender=None)


@pytest.fixture
def admin_client(app_config, db):
    user = User.objects.create_user(
        email="reference-admin@test.local", is_published=True
    )
    group = UserGroup.objects.get(name="BI-UG-ADM")
    user.folder = group.folder
    user.save()
    group.user_set.add(user)
    client = APIClient()
    client.credentials(
        HTTP_AUTHORIZATION=f"Token {AuthToken.objects.create(user=user)[1]}"
    )
    return client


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
def test_label_name_that_looks_like_a_uuid_is_still_usable(reference_data):
    data = reference_data
    name = str(uuid.uuid4())
    label = FilteringLabel.objects.create(label=name, folder=data.domain)
    asset = Asset.objects.create(name="UUID label asset", folder=data.domain, type="PR")
    asset.filtering_labels.set([label])
    q = question(filtering_labels=[name])
    result = options_for(q, data.sub)["results"]
    assert {row["label"] for row in result} == {"UUID label asset"}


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
def test_existing_answer_ids_survive_a_filter_change(reference_data):
    data = reference_data
    q = SimpleNamespace(
        config={
            "model": "asset",
            "multiple": True,
            "filters": {"asset_type": "PR", "filtering_labels": ["Prod"]},
        }
    )
    data.primary_prod.filtering_labels.clear()
    saved = str(data.primary_prod.id)
    added = str(data.child_prod.id)
    assert validate_ids(q, data.sub, [saved, added], existing_ids=[saved]) == [
        saved,
        added,
    ]
    with pytest.raises(ReferenceError_) as exc:
        validate_ids(q, data.sub, [saved])
    assert exc.value.code == "unreachableObjectReference"


@pytest.mark.django_db
def test_existing_answer_ids_are_still_scope_checked(reference_data):
    data = reference_data
    sibling = Folder.objects.create(
        name="Sibling",
        parent_folder=data.root,
        content_type=Folder.ContentType.DOMAIN,
    )
    outside = Asset.objects.create(name="Outside", folder=sibling, type="PR")
    q = question(asset_type="PR")
    with pytest.raises(ReferenceError_) as exc:
        validate_ids(q, data.sub, [str(outside.id)], existing_ids=[str(outside.id)])
    assert exc.value.code == "unreachableObjectReference"


@pytest.mark.django_db
def test_labels_resolve_an_out_of_filter_object(reference_data):
    data = reference_data
    q = question(asset_type="PR")
    [row] = labels_for(q, data.sub, [str(data.support_prod.id)])
    assert row == {
        "id": str(data.support_prod.id),
        "label": "Support prod",
        "folder": "Production",
    }


@pytest.mark.django_db
def test_an_unknown_filter_value_is_reported(reference_data):
    q = question(asset_type="XX")
    with pytest.raises(ReferenceError_) as exc:
        options_for(q, reference_data.sub)
    assert exc.value.code == "invalidReferenceFilter"


@pytest.mark.django_db
@pytest.mark.parametrize(
    "config",
    [
        {"model": "asset", "filters": ["Prod"]},
        {"model": "asset", "filters": {"unknown": "Prod"}},
        {"model": "asset", "filters": {"filtering_labels": [" "]}},
        {"model": "asset", "filters": {"filtering_labels": ["Missing"]}},
        {"model": "asset", "filters": {"filtering_labels": [str(uuid.uuid4())]}},
        {"model": "asset", "filters": {"folder": "Production"}},
        {"model": "asset", "filters": {"folder": str(uuid.uuid4())}},
    ],
)
def test_invalid_filters_are_reported(reference_data, config):
    q = SimpleNamespace(config=config)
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
    user = User.objects.create_user(email="scope@test.local", is_published=True)
    user.folder = data.root
    user.save()
    q = question(folder=str(sibling.id))
    assert options_for(q, data.sub, user=user)["results"] == []
    with pytest.raises(ReferenceError_) as exc:
        validate_ids(q, data.sub, [str(outside.id)], user=user)
    assert exc.value.code == "unreachableObjectReference"


@pytest.mark.django_db
def test_multiple_labels_match_any_of_them(reference_data):
    data = reference_data
    unlabelled = Asset.objects.create(name="No label", folder=data.domain, type="PR")
    q = question(filtering_labels=["Prod", "Dev"])
    result = options_for(q, data.sub)["results"]
    names = {row["label"] for row in result}
    assert "Primary prod" in names
    assert "Primary dev" in names
    assert unlabelled.name not in names


@pytest.mark.django_db
def test_an_asset_type_filter_on_another_model_is_rejected(reference_data):
    q = SimpleNamespace(
        config={"model": "applied_control", "filters": {"asset_type": "PR"}}
    )
    with pytest.raises(ReferenceError_) as exc:
        options_for(q, reference_data.sub)
    assert exc.value.code == "invalidReferenceFilter"


@pytest.mark.django_db
def test_export_removes_the_local_folder_filter(admin_client):
    from library.builder import check_document_shape

    qf_urn = "urn:acme:risk:qf_page:form:page-1:question:ref"
    fw_urn = "urn:acme:risk:req_node:fw:node:question:ref"
    folder = str(uuid.uuid4())
    draft = LibraryDraft.objects.create(
        name="Form",
        ref_id="form",
        packager="acme",
        content={
            "quick_forms": [
                {
                    "urn": "urn:acme:risk:quick_form:form",
                    "ref_id": "form",
                    "name": "Form",
                    "pages": [
                        {
                            "urn": "urn:acme:risk:qf_page:form:page-1",
                            "ref_id": "page-1",
                            "questions": {
                                qf_urn: {
                                    "type": "object_reference",
                                    "text": "Which asset?",
                                    "config": {
                                        "model": "asset",
                                        "filters": {"folder": folder},
                                    },
                                }
                            },
                        }
                    ],
                }
            ],
            "frameworks": [
                {
                    "urn": "urn:acme:risk:framework:fw",
                    "ref_id": "fw",
                    "name": "Fw",
                    "requirement_nodes": [
                        {
                            "urn": "urn:acme:risk:req_node:fw:node",
                            "ref_id": "node",
                            "assessable": True,
                            "depth": 1,
                            "questions": {
                                fw_urn: {
                                    "type": "object_reference",
                                    "text": "Which asset?",
                                    "config": {
                                        "model": "asset",
                                        "filters": {
                                            "asset_type": "PR",
                                            "folder": folder,
                                        },
                                    },
                                }
                            },
                        }
                    ],
                }
            ],
        },
    )
    response = admin_client.get(reverse("library-drafts-export", args=[draft.id]))
    assert response.status_code == 200
    exported = yaml.safe_load(response.content)["objects"]
    qf_question = exported["quick_forms"][0]["pages"][0]["questions"][qf_urn]
    assert "filters" not in qf_question["config"]
    fw_question = exported["frameworks"][0]["requirement_nodes"][0]["questions"][fw_urn]
    assert fw_question["config"]["filters"] == {"asset_type": "PR"}
    assert check_document_shape(exported) == []
    draft.refresh_from_db()
    assert (
        draft.content["quick_forms"][0]["pages"][0]["questions"][qf_urn]["config"][
            "filters"
        ]["folder"]
        == folder
    )


QF_URN = "urn:acme:risk:quick_form:form"
QF_PAGE_URN = "urn:acme:risk:qf_page:form:page-1"
QF_QUESTION_URN = f"{QF_PAGE_URN}:question:ref"


def _publish_quick_form(client, filters):
    draft = LibraryDraft.objects.create(
        name="Form",
        ref_id="form",
        packager="acme",
        folder=Folder.get_root_folder(),
        content={
            "quick_forms": [
                {
                    "urn": QF_URN,
                    "ref_id": "form",
                    "name": "Form",
                    "pages": [
                        {
                            "urn": QF_PAGE_URN,
                            "ref_id": "page-1",
                            "name": "Page",
                            "questions": {
                                QF_QUESTION_URN: {
                                    "type": "object_reference",
                                    "text": "Which asset?",
                                    "config": {"model": "asset", "filters": filters},
                                }
                            },
                        }
                    ],
                }
            ]
        },
    )
    response = client.post(
        reverse("library-drafts-publish", args=[draft.id]), {}, format="json"
    )
    assert response.status_code == 200, response.content
    return QuickForm.objects.get(urn=QF_URN)


@pytest.mark.django_db
def test_publish_keeps_the_folder_filter(admin_client, reference_data):
    data = reference_data
    _publish_quick_form(admin_client, {"folder": str(data.domain.id)})
    live_question = Question.objects.get(urn=QF_QUESTION_URN)
    assert live_question.config["filters"]["folder"] == str(data.domain.id)
    names = {row["label"] for row in options_for(live_question, data.sub)["results"]}
    assert {"Primary prod", "Child prod"} <= names
    assert "Root prod" not in names


@pytest.mark.django_db
def test_adopt_live_framework_keeps_the_folder_filter(admin_client, reference_data):
    root = Folder.get_root_folder()
    framework = Framework.objects.create(name="Homegrown", folder=root, urn=None)
    node = RequirementNode.objects.create(
        framework=framework,
        folder=root,
        name="Requirement",
        ref_id="R",
        assessable=True,
        order_id=0,
    )
    Question.objects.create(
        requirement_node=node,
        folder=root,
        type="object_reference",
        text="Which asset?",
        order=0,
        config={
            "model": "asset",
            "filters": {"folder": str(reference_data.domain.id)},
        },
    )
    response = admin_client.post(
        reverse("library-drafts-adopt"), {"framework": str(framework.id)}, format="json"
    )
    assert response.status_code == 201, response.content
    questions = response.data["content"]["frameworks"][0]["requirement_nodes"][0][
        "questions"
    ]
    (question,) = questions.values()
    assert question["config"]["filters"]["folder"] == str(reference_data.domain.id)


@pytest.mark.django_db
def test_live_form_preview_keeps_the_folder_filter(admin_client, reference_data):
    form = _publish_quick_form(admin_client, {"folder": str(reference_data.domain.id)})
    folder = str(reference_data.domain.id)
    document = loaded_form_document(form)
    (page,) = document["pages"]
    assert page["questions"][QF_QUESTION_URN]["config"]["filters"]["folder"] == folder
    preview = admin_client.post(
        f"/api/quick-forms/{form.id}/preview/", {}, format="json"
    )
    assert preview.status_code == 200, preview.content
    preview_question = preview.json()["pages"][0]["questions"][QF_QUESTION_URN]
    assert preview_question["config"]["filters"]["folder"] == folder


@pytest.fixture
def answer_form(db):
    startup(sender=None)
    root = Folder.get_root_folder()
    domain = Folder.objects.create(
        name="Vendors",
        parent_folder=root,
        content_type=Folder.ContentType.DOMAIN,
    )
    form = QuickForm.objects.create(
        urn="urn:test:risk:quick_form:answer-filters",
        ref_id="answer-filters",
        name="Answer filters",
        folder=root,
    )
    page = QuickFormPage.objects.create(
        quick_form=form,
        urn="urn:test:risk:qf_page:answer-filters:page-1",
        ref_id="page-1",
        name="Page",
        folder=root,
        order=0,
    )
    question_ = Question.objects.create(
        page=page,
        folder=root,
        urn="urn:test:risk:qf_page:answer-filters:page-1:question:vendor",
        ref_id="vendor",
        type="object_reference",
        text="Which vendor?",
        order=0,
        config={
            "model": "entity",
            "multiple": True,
            "filters": {"filtering_labels": ["Prod"]},
        },
    )
    acme = Entity.objects.create(name="Acme", folder=domain)
    globex = Entity.objects.create(name="Globex", folder=domain)
    return SimpleNamespace(
        form=form, domain=domain, question=question_, acme=acme, globex=globex
    )


@pytest.mark.django_db
def test_existing_answers_survive_a_filter_on_apply_and_serializer(answer_form):
    form, domain = answer_form.form, answer_form.domain
    acme, globex = answer_form.acme, answer_form.globex
    question_ = answer_form.question
    label = FilteringLabel.objects.create(label="Prod", folder=domain)
    acme.filtering_labels.set([label])
    globex.filtering_labels.set([label])
    response = QuickFormResponse.objects.create(
        name="r", quick_form=form, folder=domain
    )
    apply_answers_dict(
        "response",
        response,
        {question_.urn: question_},
        {question_.urn: [str(acme.id)]},
    )
    answer = Answer.objects.get(response=response, question=question_)
    assert answer.value == [str(acme.id)]
    acme.filtering_labels.clear()
    apply_answers_dict(
        "response",
        response,
        {question_.urn: question_},
        {question_.urn: [str(acme.id), str(globex.id)]},
    )
    answer.refresh_from_db()
    assert answer.value == [str(acme.id), str(globex.id)]
    other = Entity.objects.create(name="Other", folder=domain)
    answer.value = [str(other.id)]
    answer.save(update_fields=["value"])
    ser = AnswerWriteSerializer(
        instance=answer,
        data={
            "value": [str(other.id), str(globex.id)],
            "question": str(question_.id),
            "response": str(response.id),
        },
    )
    assert ser.is_valid(), ser.errors
    ser.save()
    answer.refresh_from_db()
    assert answer.value == [str(other.id), str(globex.id)]


@pytest.mark.django_db
def test_a_refused_object_keeps_the_saved_answer(answer_form):
    question_ = answer_form.question
    acme, globex = answer_form.acme, answer_form.globex
    label = FilteringLabel.objects.create(label="Prod", folder=answer_form.domain)
    acme.filtering_labels.set([label])
    response = QuickFormResponse.objects.create(
        name="r", quick_form=answer_form.form, folder=answer_form.domain
    )
    questions = {question_.urn: question_}
    apply_answers_dict("response", response, questions, {question_.urn: [str(acme.id)]})
    apply_answers_dict(
        "response",
        response,
        questions,
        {question_.urn: [str(acme.id), str(globex.id)]},
    )
    answer = Answer.objects.get(response=response, question=question_)
    assert answer.value == [str(acme.id)]


@pytest.mark.django_db
def test_a_changed_question_applies_its_own_filters(answer_form):
    question_ = answer_form.question
    FilteringLabel.objects.create(label="Prod", folder=answer_form.domain)
    unfiltered = Question.objects.create(
        page=question_.page,
        folder=question_.folder,
        urn=f"{question_.urn}-any",
        ref_id="any",
        type="object_reference",
        text="Any vendor?",
        order=1,
        config={"model": "entity", "multiple": True},
    )
    response = QuickFormResponse.objects.create(
        name="r", quick_form=answer_form.form, folder=answer_form.domain
    )
    stored = [str(answer_form.acme.id)]
    answer = Answer.objects.create(
        response=response,
        question=unfiltered,
        folder=answer_form.domain,
        value=stored,
    )
    ser = AnswerWriteSerializer(
        instance=answer,
        data={
            "value": stored,
            "question": str(question_.id),
            "response": str(response.id),
        },
    )
    assert not ser.is_valid()
    assert "value" in ser.errors


@pytest.mark.django_db
def test_export_names_the_label_ids(reference_data):
    label = FilteringLabel.objects.create(
        label="Critical", folder=Folder.get_root_folder()
    )
    unknown = str(uuid.uuid4())
    config = {
        "model": "asset",
        "filters": {"filtering_labels": [str(label.id), "Prod", unknown]},
    }
    exported = exportable_question_config(config)
    assert exported["filters"]["filtering_labels"] == ["Critical", "Prod", unknown]
    assert config["filters"]["filtering_labels"][0] == str(label.id)


@pytest.mark.django_db
def test_existing_ids_tolerates_a_non_list_stored_value(reference_data):
    data = reference_data
    q = question()
    valid = str(data.primary_prod.id)
    assert validate_ids(q, data.sub, [valid], existing_ids=42) == [valid]
