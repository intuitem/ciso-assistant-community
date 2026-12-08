import json

import pytest
from django.core.management import call_command

from chat.models import ChatSession
from chat.scoping import ReadScope
from chat.workflows.audit_rehearsal import AuditRehearsalWorkflow
from chat.workflows.base import WorkflowContext
from core.management.commands.populate_auditor_preread import CASES
from core.models import (
    AuditRehearsal,
    ComplianceAssessment,
    Framework,
    RequirementNode,
)
from iam.models import Folder, User

ISO = "urn:intuitem:risk:framework:iso27001-2022"


class ScriptedLLM:
    def __init__(self, replies):
        self.replies = list(replies)
        self.prompts = []

    def generate(self, prompt, context, **kwargs):
        self.prompts.append(prompt)
        return self.replies.pop(0)

    def stream(self, prompt, context, history=None, directives=""):
        self.prompts.append(prompt)
        yield "token", "Bring the Q3 review."


@pytest.fixture
def lab(tmp_path, settings):
    settings.MEDIA_ROOT = tmp_path
    root = Folder.get_root_folder()
    framework = Framework.objects.create(name="ISO", urn=ISO, folder=root)
    for case in CASES:
        RequirementNode.objects.create(
            framework=framework,
            urn=f"urn:intuitem:risk:req_node:iso27001-2022:{case.ref_id.lower()}",
            ref_id=case.ref_id,
            name=case.ref_id,
            assessable=True,
            folder=root,
        )
    admin = User.objects.create_superuser(email="seed@test.local", password="x")
    call_command("populate_auditor_preread", "--fresh")
    audit = ComplianceAssessment.objects.get(name="GRILL-ISO 27001 surveillance")
    ra = audit.requirement_assessments.get(requirement__ref_id="A.5.18")
    return admin, ra


def turn(user, session, llm, message, start=None):
    if start:
        session.workflow_state = {
            "workflow": "audit_rehearsal",
            "step": "start",
            "data": start,
        }
        session.save()
    ctx = WorkflowContext(
        user_message=message,
        parsed_context=None,
        scope=ReadScope(user),
        llm=llm,
        session=session,
    )
    return "".join(
        e.content for e in AuditRehearsalWorkflow().run(ctx) if e.type == "token"
    )


@pytest.mark.django_db
def test_auditor_asks_presses_and_records_a_verdict(lab):
    admin, ra = lab
    session = ChatSession.objects.create(owner=admin, folder=Folder.get_root_folder())
    start = {
        "persona": "auditor",
        "queue": [{"requirement_assessment": str(ra.id), "question": "q3"}],
    }
    llm = ScriptedLLM(
        [
            json.dumps({"follow_up": "Show me the disable dates for two of them."}),
            json.dumps({"follow_up": None}),
            json.dumps(
                {
                    "verdict": "shaky",
                    "why": "You said IT disables them; no log is on file.",
                    "fix": "File the disable log.",
                    "note": "No disable log",
                }
            ),
        ]
    )
    before = AuditRehearsal.objects.count()

    assert "review cycles" in turn(admin, session, llm, "Grill me", start)
    assert turn(admin, session, llm, "We review quarterly.") == (
        "Show me the disable dates for two of them."
    )
    out = turn(admin, session, llm, "IT handles it.")

    assert "Verdict: Shaky" in out and "File the disable log." in out
    assert "<data>" in llm.prompts[-1] and "IT handles it." in llm.prompts[-1]
    run = AuditRehearsal.objects.latest("created_at")
    assert AuditRehearsal.objects.count() == before + 1
    assert (run.question, run.persona, run.verdict, run.notes) == (
        "q3",
        "auditor",
        "shaky",
        "No disable log",
    )
    session.refresh_from_db()
    assert session.workflow_state == {}


@pytest.mark.django_db
def test_coach_records_a_note_and_unknown_questions_stop(lab):
    admin, ra = lab
    session = ChatSession.objects.create(owner=admin, folder=Folder.get_root_folder())
    llm = ScriptedLLM(["Q3 access review export"])
    start = {"requirement_assessment": str(ra.id), "persona": "coach"}

    assert turn(admin, session, llm, "Coach me", start) == "Bring the Q3 review."
    assert "review cycles" in llm.prompts[0]
    run = AuditRehearsal.objects.latest("created_at")
    assert (run.question, run.persona, run.verdict, run.notes) == (
        "",
        "coach",
        "",
        "Q3 access review export",
    )

    start = {
        "persona": "auditor",
        "queue": [{"requirement_assessment": str(ra.id), "question": "q99"}],
    }
    assert "no longer available" in turn(admin, session, llm, "Grill me", start)


@pytest.mark.django_db
def test_mock_interview_walks_the_queue_and_ends_with_a_scorecard(lab):
    admin, ra = lab
    session = ChatSession.objects.create(owner=admin, folder=Folder.get_root_folder())
    queue = [
        {"requirement_assessment": str(ra.id), "question": q}
        for q in ("q1", "q99", "q3")
    ]
    verdict = {"why": "w", "fix": "f", "note": "n"}
    llm = ScriptedLLM(
        [
            json.dumps({"follow_up": None}),
            json.dumps({**verdict, "verdict": "solid"}),
            json.dumps({"follow_up": None}),
            json.dumps({**verdict, "verdict": "nc_risk"}),
        ]
    )

    assert "· 1/3" in turn(
        admin, session, llm, "Grill me", {"persona": "auditor", "queue": queue}
    )
    out = turn(admin, session, llm, "We have a policy.")
    assert "Verdict: Solid" in out and "· 3/3" in out and "review cycles" in out
    out = turn(admin, session, llm, "We review them sometimes.")
    assert "1 of 2 answers would hold" in out
    assert "3. A.5.18: Would draw a nonconformity" in out
    runs = AuditRehearsal.objects.filter(persona="auditor").order_by("created_at")
    assert [(r.question, r.verdict) for r in runs][-2:] == [
        ("q1", "solid"),
        ("q3", "nc_risk"),
    ]
    session.refresh_from_db()
    assert session.workflow_state == {}
