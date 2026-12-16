import json
from unittest.mock import patch

import pytest

from chat.models import ChatMessage
from core.models import Incident
from iam.models import Folder


class FakeLLM:
    """Routes with one scripted tool call and records whether it was asked to write."""

    system_prompt = ""

    def __init__(self, call):
        self.call = call
        self.directives = None

    def tool_call(self, prompt, tools, history=None):
        return self.call

    def stream(self, prompt, context, history=None, directives=""):
        self.directives = directives
        yield "token", "ok"

    def generate(self, *args, **kwargs):
        return ""


def ask(client, llm, content):
    """Send one message and return the SSE events of the answer."""
    session = client.post("/api/chat/sessions/", {}, format="json").json()
    with patch("chat.views.get_llm", return_value=llm):
        res = client.post(
            f"/api/chat/sessions/{session['id']}/message/",
            {"content": content},
            format="json",
        )
        body = b"".join(res.streaming_content).decode()
    events = [
        json.loads(line[6:]) for line in body.splitlines() if line.startswith("data: ")
    ]
    return session["id"], events


def incidents(action="list", **filters):
    return {
        "name": "query_objects",
        "arguments": {"model": "incident", "action": action, **filters},
    }


def make_incidents(count, **fields):
    root = Folder.get_root_folder()
    fields.setdefault("status", "new")
    return [
        Incident.objects.create(name=f"incident {i:02}", folder=root, **fields)
        for i in range(count)
    ]


def widgets_of(events):
    return [event for event in events if event["type"] == "widget"]


@pytest.mark.django_db
def test_list_query_is_answered_by_a_table_without_the_model(authenticated_client):
    (incident,) = make_incidents(1)
    llm = FakeLLM(incidents())
    _, events = ask(authenticated_client, llm, "List the incidents")

    assert [event["type"] for event in events] == ["widget", "done"]
    (table,) = widgets_of(events)
    assert table["kind"] == "object_table"
    assert table["total_count"] == 1
    assert table["rows"][0]["name"] == "incident 00"
    assert table["rows"][0]["url"] == f"/incidents/{incident.id}"
    status_cell = table["rows"][0]["cells"][table["columns"].index("status")]
    assert status_cell == "New"
    # the table is the answer: nothing for a model to retype or miscount
    assert llm.directives is None


@pytest.mark.django_db
def test_platform_answer_is_stored_for_reload_and_history(authenticated_client):
    make_incidents(1)
    session_id, events = ask(
        authenticated_client, FakeLLM(incidents()), "List the incidents"
    )
    (table,) = widgets_of(events)
    table.pop("type")

    message = ChatMessage.objects.get(session_id=session_id, role="assistant")
    # the next turns read what was shown; the UI renders the widgets instead
    assert message.content == (
        "Here are the Incidents: 1 in total. "
        "1 listed, page 1 of 1, in this order: 1. incident 00."
    )
    assert message.tool_observation["tool"] == "query_objects"
    assert {"source": "platform_answer"} in message.context_refs
    session = authenticated_client.get(f"/api/chat/sessions/{session_id}/").json()
    reloaded = session["messages"][-1]["context_refs"]
    assert {"source": "widget", **table} in reloaded
    assert {"source": "platform_answer"} in reloaded


@pytest.mark.django_db
def test_count_query_gets_its_number_and_breakdown(authenticated_client):
    make_incidents(22)
    make_incidents(3, status="closed")
    _, events = ask(
        authenticated_client, FakeLLM(incidents("count")), "How many incidents?"
    )

    stat, breakdown = widgets_of(events)
    assert (stat["kind"], stat["total_count"]) == ("stat", 25)
    assert breakdown["kind"] == "breakdown"
    status = next(s for s in breakdown["series"] if s["field"] == "status")
    # each bar carries the filter that selects it, as stored values
    assert status["items"] == [
        {"label": "New", "count": 22, "filter": {"status": ["new"]}},
        {"label": "Closed", "count": 3, "filter": {"status": ["closed"]}},
    ]
    assert breakdown["query"] == {"model": "incident"}
    assert "token" not in [event["type"] for event in events]


@pytest.mark.django_db
def test_short_summary_gets_breakdown_and_table(authenticated_client):
    make_incidents(2)
    _, events = ask(
        authenticated_client, FakeLLM(incidents("summary")), "Summarise the incidents"
    )
    assert [w["kind"] for w in widgets_of(events)] == ["breakdown", "object_table"]


@pytest.mark.django_db
def test_empty_result_is_explained_by_the_model(authenticated_client):
    make_incidents(1)
    llm = FakeLLM(incidents(status=["closed"]))
    _, events = ask(authenticated_client, llm, "Which incidents are closed?")

    kinds = [event["type"] for event in events]
    assert "widget" not in kinds and "token" in kinds
    assert "preserve these links" in llm.directives


@pytest.mark.django_db
def test_multi_query_keeps_the_model_and_shows_the_widgets(authenticated_client):
    make_incidents(1)
    call = {
        "name": "multi_query",
        "arguments": {
            "queries": [
                {"model": "incident", "action": "list"},
                {"model": "incident", "action": "list", "status": ["new"]},
            ]
        },
    }
    llm = FakeLLM(call)
    session_id, events = ask(authenticated_client, llm, "Compare incidents")

    kinds = [event["type"] for event in events]
    assert kinds == ["widget", "widget", "token", "done"]
    assert "already displayed" in llm.directives
    message = ChatMessage.objects.get(session_id=session_id, role="assistant")
    assert message.content == "ok"
    assert {"source": "platform_answer"} not in message.context_refs


# --- A widget running its own query again (bar of a breakdown, another page) ---


class NoModel(FakeLLM):
    """A widget query is answered by the platform: the model must stay out of it."""

    def __init__(self):
        super().__init__(None)

    def tool_call(self, prompt, tools, history=None):
        raise AssertionError("a widget query must not ask the model for a tool")


def ask_widget(client, content, widget_query):
    session = client.post("/api/chat/sessions/", {}, format="json").json()
    with patch("chat.views.get_llm", return_value=NoModel()):
        res = client.post(
            f"/api/chat/sessions/{session['id']}/message/",
            {"content": content, "widget_query": widget_query},
            format="json",
        )
        if res.status_code != 200:
            return session["id"], res
        body = b"".join(res.streaming_content).decode()
    events = [
        json.loads(line[6:]) for line in body.splitlines() if line.startswith("data: ")
    ]
    return session["id"], events


@pytest.mark.django_db
def test_widget_query_narrows_to_a_bar_without_the_model(authenticated_client):
    make_incidents(22)
    make_incidents(3, status="closed")
    session_id, events = ask_widget(
        authenticated_client,
        "Incidents (Status: Closed)",
        {"model": "incident", "status": ["closed"]},
    )

    assert [event["type"] for event in events] == ["widget", "done"]
    (table,) = widgets_of(events)
    # exactly the rows the bar counted
    assert (table["kind"], table["total_count"]) == ("object_table", 3)
    assert table["filters"] == ["status = Closed"]
    assert table["query"] == {"model": "incident", "status": ["closed"]}
    user, assistant = ChatMessage.objects.filter(session_id=session_id).order_by(
        "created_at"
    )
    assert user.content == "Incidents (Status: Closed)"
    # kept with the label: a reopened session retries the query, not the words
    stored = [
        {"source": "widget_query", "query": {"model": "incident", "status": ["closed"]}}
    ]
    assert user.context_refs == stored
    session = authenticated_client.get(f"/api/chat/sessions/{session_id}/").json()
    assert session["messages"][0]["context_refs"] == stored
    assert {"source": "platform_answer"} in assistant.context_refs
    assert assistant.tool_observation["tool"] == "query_objects"


@pytest.mark.django_db
def test_widget_query_moves_to_another_page(authenticated_client):
    make_incidents(25)
    _, events = ask_widget(
        authenticated_client,
        "Incidents (Page 2 of 2)",
        {"model": "incident", "page": 2},
    )
    (table,) = widgets_of(events)
    assert (table["page"], table["total_pages"], len(table["rows"])) == (2, 2, 5)


@pytest.mark.django_db
def test_pages_are_cut_from_one_fixed_order(authenticated_client):
    created = [incident.name for incident in make_incidents(25)]
    pages = []
    for page in (1, 2):
        _, events = ask_widget(
            authenticated_client, "Incidents", {"model": "incident", "page": page}
        )
        (table,) = widgets_of(events)
        pages.append([row["name"] for row in table["rows"]])
    # every row once, in creation order, whatever the database
    assert pages[0] + pages[1] == created


@pytest.mark.django_db
def test_another_page_does_not_show_the_cards_again(authenticated_client):
    from datetime import date

    from core.models import AppliedControl

    root = Folder.get_root_folder()
    for index in range(22):
        AppliedControl.objects.create(
            name=f"control {index:02}", folder=root, status="to_do", eta=date.today()
        )
    due = {"model": "applied_control", "date_filter": "due_this_month"}

    call = {"name": "query_objects", "arguments": {**due, "action": "list"}}
    _, events = ask(authenticated_client, FakeLLM(call), "What is due this month?")
    assert [w["kind"] for w in widgets_of(events)] == ["timeline", "object_table"]

    # a page button, forward or back to the first page
    for page in (2, 1):
        _, events = ask_widget(authenticated_client, "Page", {**due, "page": page})
        (table,) = widgets_of(events)
        assert (table["kind"], table["page"]) == ("object_table", page)
    # and "next page" asked in words, routed by the model
    call["arguments"]["page"] = 2
    _, events = ask(authenticated_client, FakeLLM(call), "Next page")
    assert [w["kind"] for w in widgets_of(events)] == ["object_table"]


@pytest.mark.django_db
def test_widget_query_that_matches_nothing_says_so(authenticated_client):
    make_incidents(1)
    _, events = ask_widget(
        authenticated_client, "Incidents", {"model": "incident", "status": ["closed"]}
    )
    (widget,) = widgets_of(events)
    assert (widget["kind"], widget["total_count"]) == ("empty", 0)


@pytest.mark.django_db
@pytest.mark.parametrize(
    "widget_query",
    [
        {"model": "incident", "action": "summary"},
        {"model": "incident", "unknown": 1},
        {"model": "not_a_model"},
        {"status": ["closed"]},
        {"model": "incident", "search": "x" * 3000},
        # values are checked too: these reached the ORM as they came
        {"model": ["incident"]},
        {"model": "incident", "search": {"a": 1}},
        {"model": "incident", "status": [{"a": 1}]},
        {"model": "incident", "has_related": "evidences"},
        {"model": "incident", "date_filter": ["overdue"]},
        {"model": "incident", "related_filter": {"relation": 1, "condition": 2}},
        {"model": "incident", "risk_level_exact": "yes"},
        {"model": "incident", "page": "abc"},
        {"model": "incident", "page": 0},
        {"model": "risk_scenario", "_parent": ["risk_assessment", "not-a-uuid"]},
        {"model": "risk_scenario", "_parent": ["not_a_model", "x"]},
    ],
)
def test_widget_query_only_takes_what_a_widget_carries(
    authenticated_client, widget_query
):
    _, res = ask_widget(authenticated_client, "Incidents", widget_query)
    assert res.status_code == 400


@pytest.mark.django_db
def test_widget_query_keeps_the_page_it_was_built_on(authenticated_client):
    """A bar of a breakdown scoped to an audit stays scoped, wherever it is clicked."""
    audit, _ = make_audit("first audit")
    make_audit("second audit")
    _, events = ask_widget(
        authenticated_client,
        "Requirement assessments",
        {
            "model": "requirement_assessment",
            "_parent": ["compliance_assessment", str(audit.id)],
        },
    )
    table = next(w for w in widgets_of(events) if w["kind"] == "object_table")
    assert table["total_count"] == 2
    assert table["query"]["_parent"] == ["compliance_assessment", str(audit.id)]


# --- Risk matrix, audit card, due timeline, framework coverage ---


def make_risk_scenarios():
    from core.models import RiskAssessment, RiskMatrix, RiskScenario

    root = Folder.get_root_folder()
    matrix = RiskMatrix.objects.create(
        name="widget 2x2",
        folder=root,
        json_definition={
            "probability": [{"name": "Unlikely"}, {"name": "Likely"}],
            "impact": [{"name": "Minor"}, {"name": "Critical"}],
            "risk": [
                {"name": "Low", "hexcolor": "#00FF00"},
                {"name": "High", "hexcolor": "#FF0000"},
            ],
            "grid": [[0, 0], [0, 1]],
        },
    )
    assessment = RiskAssessment.objects.create(
        name="widget assessment", folder=root, risk_matrix=matrix
    )
    rated = [
        RiskScenario.objects.create(name=name, risk_assessment=assessment, folder=root)
        for name in ("b scenario", "a scenario")
    ]
    RiskScenario.objects.filter(pk__in=[s.pk for s in rated]).update(
        current_proba=1, current_impact=1, current_level=1
    )
    RiskScenario.objects.create(
        name="unrated scenario", risk_assessment=assessment, folder=root
    )
    return rated


@pytest.mark.django_db
def test_risk_scenarios_are_placed_on_their_matrix(authenticated_client):
    b_scenario, a_scenario = make_risk_scenarios()
    call = {
        "name": "query_objects",
        "arguments": {"model": "risk_scenario", "action": "list"},
    }
    _, events = ask(authenticated_client, FakeLLM(call), "Show me my risks")

    widgets = widgets_of(events)
    assert [w["kind"] for w in widgets] == ["risk_matrix", "object_table"]
    matrix = widgets[0]
    assert (matrix["name"], matrix["scenario_count"]) == ("widget 2x2", 3)
    assert matrix["probability"] == ["Unlikely", "Likely"]
    assert matrix["impact"] == ["Minor", "Critical"]
    assert matrix["grid"] == [[0, 0], [0, 1]]
    assert matrix["levels"][1] == {"name": "High", "hexcolor": "#FF0000"}
    # only the rated scope is offered, with what is left unrated
    (scope,) = matrix["scopes"]
    assert (scope["scope"], scope["rated"], scope["unrated"]) == ("current", 2, 1)
    (cell,) = scope["cells"]
    assert (cell["probability"], cell["impact"], cell["count"]) == (1, 1, 2)
    # by name: the order must not depend on the database
    assert [item["name"] for item in cell["items"]] == ["a scenario", "b scenario"]
    assert cell["items"][0]["url"] == f"/risk-scenarios/{a_scenario.id}"


def make_rated_scenarios(matrix_name, high_label, count):
    """`count` scenarios rated at the top level of a matrix that calls it `high_label`."""
    from core.models import RiskAssessment, RiskMatrix, RiskScenario

    root = Folder.get_root_folder()
    matrix = RiskMatrix.objects.create(
        name=matrix_name,
        folder=root,
        json_definition={
            "probability": [{"name": "Unlikely"}, {"name": "Likely"}],
            "impact": [{"name": "Minor"}, {"name": "Critical"}],
            "risk": [
                {"name": "Low", "hexcolor": "#00FF00"},
                {"name": high_label, "hexcolor": "#FF0000"},
            ],
            "grid": [[0, 0], [0, 1]],
        },
    )
    assessment = RiskAssessment.objects.create(
        name=f"{matrix_name} assessment", folder=root, risk_matrix=matrix
    )
    scenarios = [
        RiskScenario.objects.create(
            name=f"{matrix_name} scenario {index}",
            risk_assessment=assessment,
            folder=root,
        )
        for index in range(count)
    ]
    RiskScenario.objects.filter(pk__in=[s.pk for s in scenarios]).update(
        current_proba=1, current_impact=1, current_level=1
    )


@pytest.mark.django_db
def test_a_risk_level_bar_lists_what_it_counted_across_matrices(authenticated_client):
    """Two matrices word their top level differently: each bar keeps to its own."""
    make_rated_scenarios("ranked matrix", "4 - high", 2)
    make_rated_scenarios("plain matrix", "High", 1)
    call = {
        "name": "query_objects",
        "arguments": {"model": "risk_scenario", "action": "count"},
    }
    _, events = ask(authenticated_client, FakeLLM(call), "How many risks?")
    breakdown = next(w for w in widgets_of(events) if w["kind"] == "breakdown")
    levels = next(s for s in breakdown["series"] if s["field"] == "current_risk_level")
    bars = {item["label"]: item for item in levels["items"]}
    assert {label: bar["count"] for label, bar in bars.items()} == {
        "4 - high": 2,
        "High": 1,
    }

    for label, bar in bars.items():
        assert bar["filter"] == {
            "risk_level": [label],
            "risk_level_scope": "current",
            "risk_level_exact": True,
        }
        _, events = ask_widget(
            authenticated_client, label, {"model": "risk_scenario", **bar["filter"]}
        )
        table = next(w for w in widgets_of(events) if w["kind"] == "object_table")
        assert table["total_count"] == bar["count"]

    # a level named by the user is still matched across matrices
    call["arguments"]["risk_level"] = "high"
    _, events = ask(authenticated_client, FakeLLM(call), "How many high risks?")
    table = next(w for w in widgets_of(events) if w["kind"] == "object_table")
    assert table["total_count"] == 3


def make_audit(name):
    from core.models import (
        ComplianceAssessment,
        Framework,
        RequirementAssessment,
        RequirementNode,
    )

    root = Folder.get_root_folder()
    slug = name.replace(" ", "-")
    framework = Framework.objects.create(
        name=f"{name} framework", folder=root, urn=f"urn:test:framework:{slug}"
    )
    nodes = [
        RequirementNode.objects.create(
            framework=framework,
            folder=root,
            assessable=True,
            urn=f"urn:test:req:{slug}:{index}",
            ref_id=f"A.{index}",
            name=f"requirement {index}",
        )
        for index in (1, 2)
    ]
    audit = ComplianceAssessment.objects.create(
        name=name, folder=root, framework=framework
    )
    RequirementAssessment.objects.filter(compliance_assessment=audit).delete()
    for node, result in zip(nodes, ("compliant", "not_assessed")):
        RequirementAssessment.objects.create(
            compliance_assessment=audit, requirement=node, folder=root, result=result
        )
    return audit, framework


@pytest.mark.django_db
def test_a_short_list_of_audits_gets_their_progress(authenticated_client):
    audit, framework = make_audit("widget audit")
    call = {
        "name": "query_objects",
        "arguments": {"model": "compliance_assessment", "action": "list"},
    }
    _, events = ask(authenticated_client, FakeLLM(call), "How is my audit going?")

    widgets = widgets_of(events)
    assert [w["kind"] for w in widgets] == ["audit_card", "object_table"]
    (card,) = widgets[0]["audits"]
    assert card["name"] == "widget audit"
    assert card["url"] == f"/compliance-assessments/{audit.id}"
    assert card["framework"] == str(framework)
    assert 0 <= card["progress"] <= 100
    counts = {entry["result"]: entry["count"] for entry in card["results"]}
    assert (counts["compliant"], counts["not_assessed"]) == (1, 1)
    assert sum(counts.values()) == 2


@pytest.mark.django_db
def test_the_audit_of_the_page_heads_a_query_on_its_requirements(authenticated_client):
    audit, _ = make_audit("page audit")
    call = {
        "name": "query_objects",
        "arguments": {"model": "requirement_assessment", "action": "summary"},
    }
    session = authenticated_client.post("/api/chat/sessions/", {}, format="json").json()
    with patch("chat.views.get_llm", return_value=FakeLLM(call)):
        res = authenticated_client.post(
            f"/api/chat/sessions/{session['id']}/message/",
            {
                "content": "Summarise this audit",
                "page_context": {"path": f"/compliance-assessments/{audit.id}"},
            },
            format="json",
        )
        body = b"".join(res.streaming_content).decode()
    events = [
        json.loads(line[6:]) for line in body.splitlines() if line.startswith("data: ")
    ]
    card = widgets_of(events)[0]
    assert card["kind"] == "audit_card"
    assert [a["name"] for a in card["audits"]] == ["page audit"]
    # a bar of the breakdown stays on this audit when it is clicked
    breakdown = next(w for w in widgets_of(events) if w["kind"] == "breakdown")
    assert breakdown["query"]["_parent"] == ["compliance_assessment", str(audit.id)]


@pytest.mark.django_db
def test_due_this_month_shows_what_is_already_late(authenticated_client):
    from datetime import date, timedelta

    from core.models import AppliedControl

    root = Folder.get_root_folder()
    today = date.today()
    late = AppliedControl.objects.create(
        name="late control", folder=root, status="to_do", eta=today - timedelta(days=10)
    )
    due = AppliedControl.objects.create(
        name="due control", folder=root, status="to_do", eta=today
    )
    # done on time: its date has passed, it is not late
    AppliedControl.objects.create(
        name="active control",
        folder=root,
        status="active",
        eta=today - timedelta(days=10),
    )
    AppliedControl.objects.create(name="undated control", folder=root)
    call = {
        "name": "query_objects",
        "arguments": {
            "model": "applied_control",
            "action": "list",
            "date_filter": "due_this_month",
        },
    }
    _, events = ask(authenticated_client, FakeLLM(call), "What is due this month?")

    widgets = widgets_of(events)
    assert [w["kind"] for w in widgets] == ["timeline", "object_table"]
    timeline, table = widgets
    assert timeline["today"] == today.isoformat()
    assert timeline["date_field"] == "eta"
    # the late figure is a link: the "overdue" filter lists exactly these
    assert timeline["overdue_drill"] is True
    assert timeline["overdue"] == {
        "count": 1,
        "items": [
            {
                "id": str(late.id),
                "name": "late control",
                "date": (today - timedelta(days=10)).isoformat(),
                "url": f"/applied-controls/{late.id}",
            }
        ],
    }
    assert [item["id"] for item in timeline["upcoming"]["items"]] == [str(due.id)]
    # the table still answers the question asked
    assert [row["name"] for row in table["rows"]] == ["due control"]


@pytest.mark.django_db
def test_expiring_this_month_reads_the_expiry_date(authenticated_client):
    """A control has an ETA and an expiry date: what expires is read on the second."""
    from datetime import date, timedelta

    from core.models import AppliedControl

    root = Folder.get_root_folder()
    today = date.today()
    AppliedControl.objects.create(
        name="due control", folder=root, status="to_do", eta=today
    )
    AppliedControl.objects.create(
        name="expiring control",
        folder=root,
        status="active",
        eta=today - timedelta(days=200),
        expiry_date=today,
    )
    expired = AppliedControl.objects.create(
        name="expired control",
        folder=root,
        status="active",
        expiry_date=today - timedelta(days=5),
    )
    call = {
        "name": "query_objects",
        "arguments": {
            "model": "applied_control",
            "action": "list",
            "date_filter": "expiring_this_month",
        },
    }
    _, events = ask(authenticated_client, FakeLLM(call), "What expires this month?")

    timeline, table = widgets_of(events)
    assert table["filters"] == ["expiring this month"]
    assert [row["name"] for row in table["rows"]] == ["expiring control"]
    # the picture is on the same date as the rows
    assert (timeline["kind"], timeline["date_field"]) == ("timeline", "expiry_date")
    assert [item["name"] for item in timeline["upcoming"]["items"]] == [
        "expiring control"
    ]
    assert [item["id"] for item in timeline["overdue"]["items"]] == [str(expired.id)]
    # no filter lists the expired: the figure is not a link
    assert timeline["overdue_drill"] is False


@pytest.mark.django_db
def test_a_mapping_lookup_keeps_its_answer_next_to_the_coverage(authenticated_client):
    coverage = {
        "frameworks": [
            {"urn": "urn:a", "name": "A", "ref_id": "a", "total": 10, "mapped": 4},
            {"urn": "urn:b", "name": "B", "ref_id": "b", "total": 20, "mapped": 5},
        ]
    }
    call = {
        "name": "search_library",
        "arguments": {"action": "find_mappings", "framework": "A", "framework_b": "B"},
    }
    llm = FakeLLM(call)
    with (
        patch("chat.knowledge_graph.mapping_coverage", return_value=coverage),
        patch("chat.knowledge_graph.find_mappings", return_value={}) as mappings,
    ):
        _, events = ask(authenticated_client, llm, "Which mappings link A and B?")

    mappings.assert_called_once_with(source_framework="urn:a", target_framework="urn:b")
    assert [w["kind"] for w in widgets_of(events)] == ["framework_coverage"]
    # the mappings are still the answer; only the figures are left to the card
    assert "always include the framework name and reference ID" in llm.directives
    assert "Do NOT state, estimate or compute coverage figures" in llm.directives
    assert "2 sentences at most" not in llm.directives


@pytest.mark.django_db
def test_framework_comparison_shows_coverage_and_keeps_the_model(authenticated_client):
    coverage = {
        "frameworks": [
            {"urn": "urn:a", "name": "A", "ref_id": "a", "total": 10, "mapped": 4},
            {"urn": "urn:b", "name": "B", "ref_id": "b", "total": 20, "mapped": 5},
        ]
    }
    call = {
        "name": "search_library",
        "arguments": {
            "action": "compare_frameworks",
            "framework": "A",
            "framework_b": "B",
        },
    }
    llm = FakeLLM(call)
    with (
        patch("chat.knowledge_graph.mapping_coverage", return_value=coverage) as cover,
        patch("chat.knowledge_graph.compare_frameworks", return_value={}) as compare,
    ):
        session_id, events = ask(authenticated_client, llm, "Compare A and B")

    cover.assert_called_once_with("A", "B")
    # the text is about the pair the figures are about
    compare.assert_called_once_with("urn:a", "urn:b")
    assert [event["type"] for event in events] == ["widget", "token", "done"]
    (widget,) = widgets_of(events)
    assert widget["kind"] == "framework_coverage"
    assert [(f["ref_id"], f["mapped"], f["total"]) for f in widget["frameworks"]] == [
        ("a", 4, 10),
        ("b", 5, 20),
    ]
    # the card carries the figures: the model neither states them nor denies them
    assert "Do NOT state, estimate or compute coverage figures" in llm.directives
    assert "cannot be determined" in llm.directives
    assert "2 sentences at most" in llm.directives
    message = ChatMessage.objects.get(session_id=session_id, role="assistant")
    assert {"source": "platform_answer"} not in message.context_refs


# --- Review follow-ups: empty month, SLA due dates, a model that fails ---


@pytest.mark.django_db
def test_nothing_due_this_month_still_shows_what_is_late(authenticated_client):
    from datetime import date, timedelta

    from core.models import AppliedControl

    today = date.today()
    late = AppliedControl.objects.create(
        name="late control",
        folder=Folder.get_root_folder(),
        status="to_do",
        eta=today - timedelta(days=10),
    )
    call = {
        "name": "query_objects",
        "arguments": {
            "model": "applied_control",
            "action": "list",
            "date_filter": "due_this_month",
        },
    }
    _, events = ask(authenticated_client, FakeLLM(call), "What is due this month?")

    (timeline,) = widgets_of(events)
    assert timeline["kind"] == "timeline"
    assert timeline["total_count"] == 0
    assert [item["id"] for item in timeline["overdue"]["items"]] == [str(late.id)]
    assert timeline["upcoming"] == {"count": 0, "items": []}


@pytest.mark.django_db
def test_nothing_due_and_nothing_late_is_explained_by_the_model(authenticated_client):
    call = {
        "name": "query_objects",
        "arguments": {
            "model": "applied_control",
            "action": "list",
            "date_filter": "due_this_month",
        },
    }
    _, events = ask(authenticated_client, FakeLLM(call), "What is due this month?")

    kinds = [event["type"] for event in events]
    assert "widget" not in kinds and "token" in kinds


@pytest.mark.django_db
@pytest.mark.parametrize("date_filter", ["overdue", "due_this_month"])
def test_no_timeline_when_overdue_reads_another_date_than_the_axis(
    authenticated_client, date_filter
):
    """A vulnerability is overdue on its SLA due date, whatever its ETA: late and
    upcoming counted on the ETA would contradict the rows of the same answer."""
    from datetime import date, timedelta

    from core.models import Vulnerability

    root = Folder.get_root_folder()
    today = date.today()
    past_sla = today - timedelta(days=5)
    for name, eta in (
        ("past eta", today - timedelta(days=2)),
        ("coming eta", today),
        ("no eta", None),
    ):
        Vulnerability.objects.create(name=name, folder=root, eta=eta, due_date=past_sla)
    call = {
        "name": "query_objects",
        "arguments": {
            "model": "vulnerability",
            "action": "list",
            "date_filter": date_filter,
        },
    }
    _, events = ask(authenticated_client, FakeLLM(call), "Fixes?")

    widgets = widgets_of(events)
    assert "timeline" not in [w["kind"] for w in widgets]
    table = next(w for w in widgets if w["kind"] == "object_table")
    assert table["total_count"] == (3 if date_filter == "overdue" else 1)


@pytest.mark.django_db
def test_breakdown_counts_each_object_once_under_a_relation_filter(
    authenticated_client,
):
    """A filter through a many-to-many joins one row per related object."""
    from core.models import AppliedControl, Asset, Evidence

    root = Folder.get_root_folder()
    for i in range(2):
        control = AppliedControl.objects.create(
            name=f"control {i}", folder=root, status="active"
        )
        for j in range(3):
            control.evidences.add(
                Evidence.objects.create(name=f"evidence {i}{j}", folder=root)
            )
    AppliedControl.objects.create(name="bare control", folder=root, status="active")
    call = {
        "name": "query_objects",
        "arguments": {
            "model": "applied_control",
            "action": "summary",
            "has_related": ["evidences"],
        },
    }
    _, events = ask(authenticated_client, FakeLLM(call), "Controls with evidence?")

    breakdown = next(w for w in widgets_of(events) if w["kind"] == "breakdown")
    assert breakdown["total_count"] == 2
    status = next(s for s in breakdown["series"] if s["field"] == "status")
    assert [(i["label"], i["count"]) for i in status["items"]] == [("Active", 2)]

    # a search that reaches an asset through each of its parents
    child = Asset.objects.create(name="billing database", folder=root)
    for name in ("payments platform one", "payments platform two"):
        child.parent_assets.add(Asset.objects.create(name=name, folder=root))
    call = {
        "name": "query_objects",
        "arguments": {"model": "asset", "action": "summary", "search": "platform"},
    }
    _, events = ask(authenticated_client, FakeLLM(call), "Platform assets?")

    breakdown = next(w for w in widgets_of(events) if w["kind"] == "breakdown")
    assert breakdown["total_count"] == 3
    for series in breakdown["series"]:
        assert sum(item["count"] for item in series["items"]) == 3, series["field"]


class FailingLLM(FakeLLM):
    def stream(self, prompt, context, history=None, directives=""):
        raise RuntimeError("model down")
        yield


@pytest.mark.django_db
def test_widgets_shown_before_a_model_failure_survive_a_reload(authenticated_client):
    make_incidents(1)
    call = {
        "name": "multi_query",
        "arguments": {
            "queries": [
                {"model": "incident", "action": "list"},
                {"model": "incident", "action": "list", "status": ["new"]},
            ]
        },
    }
    session_id, events = ask(authenticated_client, FailingLLM(call), "Compare")

    assert [event["type"] for event in events] == ["widget", "widget", "error"]
    message = ChatMessage.objects.get(session_id=session_id, role="assistant")
    stored = [ref for ref in message.context_refs if ref["source"] == "widget"]
    assert [ref["kind"] for ref in stored] == ["object_table", "object_table"]


@pytest.mark.django_db
def test_a_bar_keeps_a_filter_the_model_put_under_another_name(authenticated_client):
    """`category: "active"` filters on the status: the widget's query has to say
    so, or a click on a category bar replaces it and lists every status."""
    from core.models import AppliedControl

    root = Folder.get_root_folder()
    for i, status in enumerate(["active"] * 3 + ["to_do"] * 2):
        AppliedControl.objects.create(
            name=f"control {i}", folder=root, status=status, category="policy"
        )
    call = {
        "name": "query_objects",
        "arguments": {
            "model": "applied_control",
            "action": "summary",
            "category": "active",
        },
    }
    _, events = ask(authenticated_client, FakeLLM(call), "Active controls?")

    breakdown = next(w for w in widgets_of(events) if w["kind"] == "breakdown")
    assert breakdown["total_count"] == 3
    # the filters as applied, under the name of the field they filter
    assert breakdown["query"] == {"model": "applied_control", "status": ["active"]}
    category = next(s for s in breakdown["series"] if s["field"] == "category")
    (bar,) = category["items"]
    assert (bar["label"], bar["count"]) == ("policy", 3)

    _, events = ask_widget(
        authenticated_client, "Policy", {**breakdown["query"], **bar["filter"]}
    )
    table = next(w for w in widgets_of(events) if w["kind"] == "object_table")
    assert table["total_count"] == 3
    assert table["query"] == {
        "model": "applied_control",
        "status": ["active"],
        "category": ["policy"],
    }
