"""CMMC 2.0 has no blank question, and updating the library keeps saved answers."""

import copy
from pathlib import Path

import pytest
import yaml

from core.models import (
    Answer,
    ComplianceAssessment,
    Framework,
    LoadedLibrary,
    Perimeter,
    Question,
    RequirementAssessment,
    StoredLibrary,
)
from iam.models import Folder

LIBRARY = Path(__file__).resolve().parents[1] / "libraries" / "cmmc-2.0.yaml"
URN = "urn:intuitem:risk:library:cmmc-2.0"
NODE = "urn:intuitem:risk:req_node:cmmc-2.0:cm.l2-3.4.9"


def _load_yaml():
    return yaml.safe_load(LIBRARY.read_text(encoding="utf-8"))


def _nodes(library):
    return library["objects"]["framework"]["requirement_nodes"]


def test_no_question_is_blank():
    blank = [
        urn
        for node in _nodes(_load_yaml())
        for urn, question in (node.get("questions") or {}).items()
        if not question["text"].strip()
    ]
    assert blank == []


@pytest.mark.django_db
def test_update_removes_the_blank_question_and_keeps_answers():
    current = _load_yaml()

    # The previous version: the same questions, with a blank one in front.
    previous = copy.deepcopy(current)
    previous["version"] = current["version"] - 1
    node = next(n for n in _nodes(previous) if n["urn"] == NODE)
    blank = copy.deepcopy(node["questions"][f"{NODE}:question:2"])
    blank["text"] = ""
    for choice in blank["choices"]:
        choice["urn"] = choice["urn"].replace(":question:2:", ":question:1:")
    node["questions"] = {f"{NODE}:question:1": blank, **node["questions"]}

    StoredLibrary.objects.filter(urn=URN).delete()
    stored, error = StoredLibrary.store_library_content(
        yaml.safe_dump(previous, sort_keys=False).encode()
    )
    assert error is None
    assert stored.load() is None

    folder = Folder.get_root_folder()
    audit = ComplianceAssessment.objects.create(
        name="CMMC audit",
        framework=Framework.objects.get(urn="urn:intuitem:risk:framework:cmmc-2.0"),
        folder=folder,
        perimeter=Perimeter.objects.create(name="CMMC perimeter", folder=folder),
    )
    audit.create_requirement_assessments()
    requirement_assessment = RequirementAssessment.objects.get(
        compliance_assessment=audit, requirement__urn=NODE
    )
    saved = {
        f"{NODE}:question:2": f"{NODE}:question:2:choice:1",
        f"{NODE}:question:3": f"{NODE}:question:3:choice:2",
        f"{NODE}:question:4": f"{NODE}:question:4:choice:3",
    }
    for question_urn, choice_urn in saved.items():
        question = Question.objects.get(urn=question_urn)
        answer = Answer.objects.get(
            requirement_assessment=requirement_assessment, question=question
        )
        answer.selected_choices.set([question.choices.get(urn=choice_urn)])

    # Dumped again, because the store skips a file whose checksum it already knows.
    stored, error = StoredLibrary.store_library_content(
        yaml.safe_dump(current, sort_keys=False).encode()
    )
    assert error is None
    loaded = LoadedLibrary.objects.get(urn=URN)
    assert loaded.update() is None

    assert LoadedLibrary.objects.get(urn=URN).version == current["version"]
    assert not Question.objects.filter(urn=f"{NODE}:question:1").exists()
    kept = {
        answer.question.urn: [c.urn for c in answer.selected_choices.all()]
        for answer in Answer.objects.filter(
            requirement_assessment=requirement_assessment
        )
    }
    assert kept == {question: [choice] for question, choice in saved.items()}
