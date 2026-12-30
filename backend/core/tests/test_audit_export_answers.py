"""Tests for the `answers` column shared by the audit CSV and XLSX exports,
exercised through the same model access the export views use."""

import io
import re
import zipfile

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext
from openpyxl import load_workbook

from core.generators import answer_rows
from core.models import (
    Answer,
    AnswerAttachment,
    ComplianceAssessment,
    Framework,
    Perimeter,
    Question,
    QuestionChoice,
    RequirementAssessment,
    RequirementNode,
)
from core.tests.test_audit_word_export import (  # noqa: F401  (fixtures)
    admin_client,
    app_config,
)
from core.utils import build_answers_dict, parse_answers_cell, render_answers_cell
from core.views import AUDIT_QUESTIONS_COLUMNS
from data_wizard.mapping import analyze
from iam.models import Folder, User


def build_audit(name, requirement_count):
    """Framework with `requirement_count` requirements, each carrying a text and
    a single-choice question, plus an audit with one empty answer per question."""
    folder = Folder.get_root_folder()
    framework = Framework.objects.create(
        name=name, folder=folder, urn=f"urn:test:fw:{name}"
    )
    perimeter = Perimeter.objects.create(name=f"{name} perimeter", folder=folder)
    audit = ComplianceAssessment.objects.create(
        name=f"{name} audit",
        framework=framework,
        folder=folder,
        perimeter=perimeter,
    )

    for index in range(requirement_count):
        node = RequirementNode.objects.create(
            framework=framework,
            urn=f"urn:test:{name}:req:{index}",
            ref_id=f"REQ-{index}",
            assessable=True,
            order_id=index,
            folder=folder,
        )
        q_text = Question.objects.create(
            requirement_node=node,
            urn=f"urn:test:{name}:q:text:{index}",
            ref_id=f"QT-{index}",
            text="Describe the control",
            type=Question.Type.TEXT,
            order=0,
            folder=folder,
        )
        q_choice = Question.objects.create(
            requirement_node=node,
            urn=f"urn:test:{name}:q:choice:{index}",
            ref_id=f"QC-{index}",
            text="Is it in place",
            type=Question.Type.UNIQUE_CHOICE,
            order=1,
            folder=folder,
        )
        for order, value in enumerate(("Yes", "No")):
            QuestionChoice.objects.create(
                question=q_choice,
                urn=f"urn:test:{name}:choice:{index}:{value}",
                ref_id=f"{value}-{index}",
                value=value,
                order=order,
                folder=folder,
            )
        assessment = RequirementAssessment.objects.create(
            compliance_assessment=audit,
            requirement=node,
            folder=folder,
        )
        for question in (q_text, q_choice):
            Answer.objects.create(
                requirement_assessment=assessment,
                question=question,
                folder=folder,
            )

    return audit


def render_all(audit):
    """The exact access pattern compliance_assessment_csv() uses per row."""
    return [
        render_answers_cell(
            req.requirement.get_questions_translated,
            build_answers_dict(req.answers.all()),
        )
        for req in audit.get_requirement_assessments(include_non_assessable=True)
    ]


@pytest.mark.django_db
class TestExportAnswersColumn:
    def test_unanswered_audit_renders_hints(self):
        audit = build_audit("hints", 1)
        (cell,) = render_all(audit)
        assert "Describe the control >> [free text]" in cell
        assert "Is it in place >> [Yes / No]" in cell
        assert cell.startswith("[urn:test:hints:q:text:0]")

    def test_answers_round_trip_through_the_cell(self):
        audit = build_audit("roundtrip", 1)
        assessment = audit.requirement_assessments.get()
        text_answer = assessment.answers.get(question__type=Question.Type.TEXT)
        text_answer.value = "Encrypted at rest\nand in transit"
        text_answer.save()
        choice_answer = assessment.answers.get(
            question__type=Question.Type.UNIQUE_CHOICE
        )
        choice_answer.selected_choices.set(
            [QuestionChoice.objects.get(urn="urn:test:roundtrip:choice:0:Yes")]
        )

        (cell,) = render_all(audit)
        questions = assessment.requirement.get_questions_translated
        parsed, warnings = parse_answers_cell(cell, questions)

        assert warnings == []
        assert parsed == {
            "urn:test:roundtrip:q:text:0": "Encrypted at rest\nand in transit",
            "urn:test:roundtrip:q:choice:0": "urn:test:roundtrip:choice:0:Yes",
        }

    def test_rendering_does_not_scale_with_requirement_count(self):
        """Guards the N+1 that would otherwise make a large audit's CSV export
        issue a query per requirement."""
        small = build_audit("small", 1)
        large = build_audit("large", 5)

        with CaptureQueriesContext(connection) as small_queries:
            render_all(small)
        with CaptureQueriesContext(connection) as large_queries:
            render_all(large)

        assert len(large_queries) == len(small_queries), (
            f"{len(small_queries)} queries for 1 requirement vs "
            f"{len(large_queries)} for 5: the per-requirement work is not prefetched"
        )


def export_workbook(client, audit):
    response = client.get(f"/api/compliance-assessments/{audit.id}/xlsx/")
    assert response.status_code == 200
    return load_workbook(io.BytesIO(response.content))


def sheet_rows(sheet):
    header, *rows = sheet.iter_rows(values_only=True)
    return [dict(zip(header, row)) for row in rows]


def attach_files(audit, ref_id, *filenames):
    """Turn the requirement's text question into a file one answered by `filenames`."""
    answer = Answer.objects.get(
        requirement_assessment__compliance_assessment=audit,
        requirement_assessment__requirement__ref_id=ref_id,
        question__ref_id__startswith="QT-",
    )
    Question.objects.filter(id=answer.question_id).update(type=Question.Type.FILE)
    for filename in filenames:
        AnswerAttachment.objects.create(
            answer=answer, file=f"answer_attachments/{filename}", filename=filename
        )


@pytest.mark.django_db
class TestExportQuestionsSheet:
    def test_one_row_per_question_with_its_answer(self, admin_client):  # noqa: F811
        audit = build_audit("sheet", 2)
        assessment = audit.requirement_assessments.get(requirement__ref_id="REQ-0")
        assessment.result = "compliant"
        assessment.save()
        assessment.answers.filter(question__type=Question.Type.TEXT).update(
            value="=1+1\x0b"
        )
        assessment.answers.get(
            question__type=Question.Type.UNIQUE_CHOICE
        ).selected_choices.set(
            [QuestionChoice.objects.get(urn="urn:test:sheet:choice:0:Yes")]
        )

        workbook = export_workbook(admin_client, audit)

        assert workbook.sheetnames == ["Sheet1", "Questions"]
        assert [
            cell.value for cell in workbook["Questions"][1]
        ] == AUDIT_QUESTIONS_COLUMNS
        assert len(sheet_rows(workbook["Sheet1"])) == 2
        assert [
            (r["ref_id"], r["question"], r["answer"], r["compliance_result"])
            for r in sheet_rows(workbook["Questions"])
        ] == [
            ("REQ-0", "Describe the control", "'=1+1", "compliant"),
            ("REQ-0", "Is it in place", "Yes", "compliant"),
            ("REQ-1", "Describe the control", None, "not_assessed"),
            ("REQ-1", "Is it in place", None, "not_assessed"),
        ]

    def test_question_hidden_by_depends_on_is_left_out(self, admin_client):  # noqa: F811
        audit = build_audit("depends", 1)
        Question.objects.filter(urn="urn:test:depends:q:text:0").update(
            depends_on={
                "question": "urn:test:depends:q:choice:0",
                "answers": ["urn:test:depends:choice:0:Yes"],
                "condition": "any",
            }
        )

        rows = sheet_rows(export_workbook(admin_client, audit)["Questions"])

        assert [r["question"] for r in rows] == ["Is it in place"]

    def test_no_sheet_without_questions(self, admin_client):  # noqa: F811
        audit = build_audit("noquestions", 1)
        Question.objects.all().delete()

        assert export_workbook(admin_client, audit).sheetnames == ["Sheet1"]

    def test_no_sheet_when_answers_are_hidden(self, admin_client):  # noqa: F811
        audit = build_audit("hidden", 1)
        audit.field_visibility = {
            "answers": {"auditor": "hidden", "respondent": "edit"}
        }
        audit.save()

        assert export_workbook(admin_client, audit).sheetnames == ["Sheet1"]

    def test_import_wizard_does_not_take_the_sheet_for_an_audit(self, admin_client):  # noqa: F811
        audit = build_audit("wizard", 1)
        content = admin_client.get(
            f"/api/compliance-assessments/{audit.id}/xlsx/"
        ).content

        main, questions = analyze(io.BytesIO(content), set())["sheets"]

        assert main["target"]["model_type"] == "ComplianceAssessment"
        assert questions["name"] == "Questions"
        assert questions["companion"] == "notes"
        assert "target" not in questions

    def test_zero_and_false_survive_export_and_import(self, admin_client):  # noqa: F811
        audit = build_audit("typed", 1)
        answers = audit.requirement_assessments.get().answers
        expected = {}
        for question_type, answer, value in (
            (Question.Type.NUMBER, answers.first(), 0),
            (Question.Type.BOOLEAN, answers.last(), False),
        ):
            Question.objects.filter(id=answer.question_id).update(type=question_type)
            answer.question.choices.all().delete()
            answers.filter(id=answer.id).update(value=value)
            expected[answer.id] = value
        content = admin_client.get(
            f"/api/compliance-assessments/{audit.id}/xlsx/"
        ).content
        answers.update(value=None)

        response = admin_client.post(
            "/api/data-wizard/load-file/",
            content,
            content_type="application/octet-stream",
            HTTP_CONTENT_DISPOSITION="attachment; filename=audit.xlsx",
            HTTP_X_MODEL_TYPE="ComplianceAssessment",
            HTTP_X_TARGET_ID=str(audit.id),
        )

        assert response.status_code == 200, response.content
        assert response.json()["results"]["warnings"] == []
        restored = dict(answers.values_list("id", "value"))
        assert restored == expected
        assert {type(v) for v in restored.values()} == {int, bool}

    @pytest.mark.parametrize(
        "question_type, value, shown",
        [
            (Question.Type.TEXT, "urn:example:asset:123", "urn:example:asset:123"),
            (Question.Type.TEXT, "-5", "'-5"),
            (Question.Type.NUMBER, -5, "-5"),
            (Question.Type.NUMBER, -1e-7, "-1e-07"),
            (Question.Type.NUMBER, "-1+1", "'-1+1"),
            (Question.Type.NUMBER, "=1+1", "'=1+1"),
        ],
    )
    def test_answer_as_shown(self, admin_client, question_type, value, shown):  # noqa: F811
        audit = build_audit("shown", 1)
        answer = Answer.objects.get(question__type=Question.Type.TEXT)
        Question.objects.filter(id=answer.question_id).update(type=question_type)
        Answer.objects.filter(id=answer.id).update(value=value)

        rows = sheet_rows(export_workbook(admin_client, audit)["Questions"])

        assert rows[0]["answer"] == shown

    def test_file_question_lists_its_files(self, admin_client):  # noqa: F811
        audit = build_audit("files", 2)
        attach_files(audit, "REQ-0", "policy.pdf", "proof.png")

        rows = sheet_rows(export_workbook(admin_client, audit)["Questions"])

        assert [
            r["answer"] for r in rows if r["question"] == "Describe the control"
        ] == ["policy.pdf, proof.png", None]
        # Shared with the PDF report, which marks a missing answer with a dash.
        first, second = audit.requirement_assessments.order_by("requirement__order_id")
        assert answer_rows(first)[0]["answer"] == "policy.pdf, proof.png"
        assert answer_rows(second)[0]["answer"] == "-"

    @pytest.mark.parametrize("condition", ["answered", "unanswered"])
    def test_both_sheets_show_the_same_follow_up_to_a_file_question(
        self,
        admin_client,  # noqa: F811
        condition,
    ):
        audit = build_audit("followup", 1)
        attach_files(audit, "REQ-0", "policy.pdf")
        Question.objects.filter(type=Question.Type.UNIQUE_CHOICE).update(
            depends_on={
                "question": "urn:test:followup:q:text:0",
                "condition": condition,
            }
        )

        workbook = export_workbook(admin_client, audit)

        (requirement,) = sheet_rows(workbook["Sheet1"])
        shown = [r["question"] for r in sheet_rows(workbook["Questions"])]
        assert ("Is it in place" in shown) == (
            "Is it in place" in requirement["answers"]
        )

    def test_files_do_not_add_a_query_per_question(self, admin_client):  # noqa: F811
        counts = []
        for name, size in (("fewfiles", 1), ("manyfiles", 5)):
            audit = build_audit(name, size)
            for index in range(size):
                attach_files(audit, f"REQ-{index}", "policy.pdf")
            export_workbook(admin_client, audit)  # warm the caches
            with CaptureQueriesContext(connection) as queries:
                export_workbook(admin_client, audit)
            counts.append(len(queries))

        assert counts[0] == counts[1]


def archive_answers(client, audit):
    """The (question, answer) pairs of the zip's index.html, as raw HTML."""
    response = client.get(f"/api/compliance-assessments/{audit.id}/export/")
    assert response.status_code == 200
    archive = zipfile.ZipFile(io.BytesIO(b"".join(response.streaming_content)))
    return re.findall(
        r'<p class="label">([^<]*)</p>\s*<span class="(?:answer|muted)">([^<]*)</span>',
        archive.read("index.html").decode(),
    )


@pytest.mark.django_db
class TestArchiveAnswers:
    @pytest.mark.parametrize(
        "question_type, value, shown",
        [
            (Question.Type.TEXT, "a < b", "a &lt; b"),
            (Question.Type.TEXT, "urn:example:asset:123", "urn:example:asset:123"),
            (Question.Type.TEXT, None, "No answer"),
            (Question.Type.NUMBER, 5, "5"),
            (Question.Type.NUMBER, 0, "0"),
            (Question.Type.BOOLEAN, True, "True"),
            (Question.Type.BOOLEAN, False, "False"),
        ],
    )
    def test_answer_as_shown(self, admin_client, question_type, value, shown):  # noqa: F811
        audit = build_audit("archive", 1)
        answer = Answer.objects.get(question__type=Question.Type.TEXT)
        Question.objects.filter(id=answer.question_id).update(type=question_type)
        Answer.objects.filter(id=answer.id).update(value=value)

        assert archive_answers(admin_client, audit) == [
            ("Describe the control", shown),
            ("Is it in place", "No answer"),
        ]

    def test_choices_show_their_labels(self, admin_client):  # noqa: F811
        audit = build_audit("labels", 1)
        choices = QuestionChoice.objects.order_by("order")
        answer = Answer.objects.get(question__type=Question.Type.UNIQUE_CHOICE)
        answer.selected_choices.set(choices[:1])
        assert archive_answers(admin_client, audit)[1] == ("Is it in place", "Yes")

        Question.objects.filter(id=answer.question_id).update(
            type=Question.Type.MULTIPLE_CHOICE
        )
        answer.selected_choices.set(choices)
        _, (_, shown) = archive_answers(admin_client, audit)
        assert sorted(shown.split(", ")) == ["No", "Yes"]

    def test_file_question_lists_its_files(self, admin_client):  # noqa: F811
        audit = build_audit("archivefiles", 1)
        attach_files(audit, "REQ-0", "policy.pdf", "proof.png")

        assert archive_answers(admin_client, audit)[0] == (
            "Describe the control",
            "policy.pdf, proof.png",
        )

    def test_question_hidden_by_depends_on_is_left_out(self, admin_client):  # noqa: F811
        audit = build_audit("archivedepends", 1)
        Question.objects.filter(type=Question.Type.TEXT).update(
            depends_on={
                "question": "urn:test:archivedepends:q:choice:0",
                "answers": ["urn:test:archivedepends:choice:0:Yes"],
                "condition": "any",
            }
        )

        assert archive_answers(admin_client, audit) == [("Is it in place", "No answer")]

    def test_answers_do_not_add_a_query_per_requirement(self, admin_client):  # noqa: F811
        from core.views import generate_html

        user = User.objects.get(is_superuser=True)
        counts = []
        for name, size in (("fewzip", 1), ("manyzip", 5)):
            audit = build_audit(name, size)
            for index in range(size):
                attach_files(audit, f"REQ-{index}", "policy.pdf")
            with CaptureQueriesContext(connection) as queries:
                generate_html(audit, user)
            counts.append(
                sum(
                    f'FROM "core_{table}"' in q["sql"]
                    for q in queries
                    for table in ("answerattachment", "question", "questionchoice")
                )
            )

        assert counts[0] == counts[1]
