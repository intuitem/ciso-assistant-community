"""ai_extract / ai_generate.

Three properties are load-bearing: output is schema-checked, an unreachable
provider fails the node instead of degrading to StubLLM, and an AI answer
cannot set a fenced field.

Huey is not immediate in tests: the `dispatch` fixture captures the enqueue and
`dispatch.run()` executes the task body synchronously.
"""

import json
import uuid

import pytest

from chat.providers import NoLLMAvailable, StubLLM
from iam.models import Folder
from automation.workflows import actions as workflow_actions
from automation.workflows import tasks as workflow_tasks
from automation.workflows.engine import start_instance
from automation.workflows.graph import save_graph
from automation.workflows.import_export import export_workflow, import_workflow
from automation.workflows.models import (
    Workflow,
    WorkflowInstance,
    WorkflowNode,
    WorkflowToken,
    WorkflowVersion,
)
from automation.workflows.tests.helpers import publisher_user
from automation.workflows.validation import validate_graph

SEVERITY_SCHEMA = {
    "type": "object",
    "properties": {"severity": {"type": "string", "enum": ["low", "high"]}},
    "required": ["severity"],
}


def node(type_, **kwargs):
    return {
        "id": str(uuid.uuid4()),
        "type": type_,
        "position": {"x": 0, "y": 0},
        **kwargs,
    }


def edge(source, target, **kwargs):
    return {
        "id": str(uuid.uuid4()),
        "source": source["id"],
        "target": target["id"],
        **kwargs,
    }


def ai_flow(config, ref="classify", output_mapping=None, variables=None):
    workflow = Workflow.objects.create(name="AI flow", folder=Folder.get_root_folder())
    version = WorkflowVersion.objects.create(workflow=workflow, run_as=publisher_user())
    start = node("trigger", trigger_config={"type": "manual"})
    action = node(
        "action",
        ref=ref,
        action_config=config,
        output_mapping=output_mapping or {},
    )
    end = node("end")
    save_graph(
        version,
        {
            "nodes": [start, action, end],
            "edges": [edge(start, action), edge(action, end)],
            "variables": [
                {"id": str(uuid.uuid4()), **variable} for variable in (variables or [])
            ],
        },
    )
    return version


def error_messages(instance):
    return [log.message or "" for log in instance.logs.filter(event_type="error")]


class FakeLLM:
    """Records the call and replays queued completions."""

    def __init__(self, *completions):
        self.completions = list(completions)
        self.calls = []

    def generate(self, prompt, context, history=None, directives="", **kwargs):  # noqa: ARG002
        self.calls.append({"prompt": prompt, "context": context, **kwargs})
        return self.completions.pop(0) if self.completions else ""


@pytest.fixture
def dispatch(monkeypatch):
    """Capture ai_call_task enqueues; run(i) executes the task body."""
    captured = []
    call = workflow_tasks.ai_call_task.call_local
    # DeferredAiTask binds ai_call_task from the actions module, so that
    # binding is the one to patch.
    monkeypatch.setattr(
        workflow_actions, "ai_call_task", lambda **kwargs: captured.append(kwargs)
    )

    class Dispatch:
        calls = captured

        @staticmethod
        def run(index=0):
            call(**captured[index])

    return Dispatch


@pytest.fixture
def llm(monkeypatch):
    """Install a FakeLLM in place of the real provider. install(*completions)
    patches get_llm_strict where the task imports it."""

    def install(*completions):
        fake = FakeLLM(*completions)
        monkeypatch.setattr("chat.providers.get_llm_strict", lambda: fake, raising=True)
        return fake

    return install


@pytest.mark.django_db
class TestAiExtract:
    def test_inference_runs_outside_the_engine_transaction(
        self, dispatch, django_capture_on_commit_callbacks
    ):
        version = ai_flow(
            {"type": "ai_extract", "prompt": "Classify", "schema": SEVERITY_SCHEMA}
        )
        with django_capture_on_commit_callbacks(execute=True):
            instance = start_instance(version)
        # Parked, no call made: that happens in the task, after commit.
        assert instance.status == WorkflowInstance.Status.ACTIVE
        token = instance.tokens.get(current_node__type=WorkflowNode.Type.ACTION)
        assert token.status == WorkflowToken.Status.WAITING
        assert dispatch.calls[0]["token_id"] == str(token.id)

    def test_validated_object_becomes_the_node_output(
        self, dispatch, llm, django_capture_on_commit_callbacks
    ):
        llm('{"severity": "high"}')
        version = ai_flow(
            {
                "type": "ai_extract",
                "prompt": "Classify this finding",
                "input": "The database is exposed to the internet",
                "schema": SEVERITY_SCHEMA,
            },
            output_mapping={"verdict": "severity"},
            variables=[{"key": "verdict", "type": "string", "default_value": ""}],
        )
        with django_capture_on_commit_callbacks(execute=True):
            instance = start_instance(version)
        dispatch.run()
        instance.refresh_from_db()
        assert instance.status == WorkflowInstance.Status.COMPLETED
        assert instance.node_outputs["classify"] == {"severity": "high"}
        # output_mapping ran, so a condition node could branch on it.
        assert instance.variables["verdict"] == "high"
        assert instance.logs.get(event_type="action_executed").data == {
            "severity": "high"
        }

    def test_schema_and_own_system_prompt_reach_the_provider(
        self, dispatch, llm, django_capture_on_commit_callbacks
    ):
        fake = llm('{"severity": "low"}')
        version = ai_flow(
            {
                "type": "ai_extract",
                "prompt": "Classify",
                "input": "quiet",
                "schema": SEVERITY_SCHEMA,
            }
        )
        with django_capture_on_commit_callbacks(execute=True):
            start_instance(version)
        dispatch.run()
        call = fake.calls[0]
        assert call["schema"] == SEVERITY_SCHEMA
        # Not the chat persona, which operators can rewrite.
        assert call["system_prompt"] == workflow_actions.AI_SYSTEM_PROMPT
        assert call["context"] == "quiet"

    def test_templated_prompt_and_input_are_rendered(
        self, dispatch, llm, django_capture_on_commit_callbacks
    ):
        fake = llm('{"severity": "low"}')
        version = ai_flow(
            {
                "type": "ai_extract",
                "prompt": "Classify for {{customer}}",
                "input": "{{detail}}",
                "schema": SEVERITY_SCHEMA,
            },
            variables=[
                {"key": "customer", "type": "string", "default_value": "Acme"},
                {"key": "detail", "type": "string", "default_value": "port 5432 open"},
            ],
        )
        with django_capture_on_commit_callbacks(execute=True):
            start_instance(version)
        dispatch.run()
        assert fake.calls[0]["prompt"] == "Classify for Acme"
        assert fake.calls[0]["context"] == "port 5432 open"

    def test_output_off_schema_retries_then_fails_the_node(
        self, dispatch, llm, django_capture_on_commit_callbacks
    ):
        # Both draws are off-schema: 'critical' is not in the enum.
        fake = llm('{"severity": "critical"}', '{"severity": "critical"}')
        version = ai_flow(
            {
                "type": "ai_extract",
                "prompt": "Classify",
                "schema": SEVERITY_SCHEMA,
                "max_attempts": 2,
            }
        )
        with django_capture_on_commit_callbacks(execute=True):
            instance = start_instance(version)
        dispatch.run()
        instance.refresh_from_db()
        # Re-draws before spending a node retry.
        assert len(fake.calls) == 2
        assert not instance.logs.filter(event_type="action_executed").exists()
        assert any("does not match the schema" in m for m in error_messages(instance))

    def test_a_later_draw_that_validates_is_accepted(
        self, dispatch, llm, django_capture_on_commit_callbacks
    ):
        llm("not json at all", '{"severity": "high"}')
        version = ai_flow(
            {
                "type": "ai_extract",
                "prompt": "Classify",
                "schema": SEVERITY_SCHEMA,
                "max_attempts": 2,
            }
        )
        with django_capture_on_commit_callbacks(execute=True):
            instance = start_instance(version)
        dispatch.run()
        instance.refresh_from_db()
        assert instance.status == WorkflowInstance.Status.COMPLETED
        assert instance.node_outputs["classify"] == {"severity": "high"}

    def test_unreachable_provider_fails_the_node(
        self, dispatch, monkeypatch, django_capture_on_commit_callbacks
    ):
        def unavailable():
            raise NoLLMAvailable("no LLM provider reachable (provider: ollama)")

        monkeypatch.setattr("chat.providers.get_llm_strict", unavailable)
        version = ai_flow(
            {"type": "ai_extract", "prompt": "Classify", "schema": SEVERITY_SCHEMA}
        )
        with django_capture_on_commit_callbacks(execute=True):
            instance = start_instance(version)
        dispatch.run()
        instance.refresh_from_db()
        # Never an ACTION_EXECUTED row carrying stub text.
        assert not instance.logs.filter(event_type="action_executed").exists()
        assert any("no AI provider is reachable" in m for m in error_messages(instance))

    def test_get_llm_strict_refuses_the_stub(self, monkeypatch):
        monkeypatch.setattr("chat.providers.get_llm", StubLLM)
        from chat import providers

        with pytest.raises(NoLLMAvailable):
            providers.get_llm_strict()

    def test_provider_error_message_stays_out_of_the_run_log(
        self, dispatch, monkeypatch, django_capture_on_commit_callbacks
    ):
        class Exploding:
            def generate(self, *args, **kwargs):
                # A real httpx error carries the endpoint URL.
                raise RuntimeError("POST http://secret-host:1234/v1 failed")

        monkeypatch.setattr("chat.providers.get_llm_strict", lambda: Exploding())
        version = ai_flow(
            {"type": "ai_extract", "prompt": "Classify", "schema": SEVERITY_SCHEMA}
        )
        with django_capture_on_commit_callbacks(execute=True):
            instance = start_instance(version)
        dispatch.run()
        instance.refresh_from_db()
        messages = " ".join(error_messages(instance))
        assert "secret-host" not in messages
        assert "the AI provider call failed" in messages

    def test_duplicate_task_delivery_is_ignored(
        self, dispatch, llm, django_capture_on_commit_callbacks
    ):
        fake = llm('{"severity": "high"}', '{"severity": "low"}')
        version = ai_flow(
            {"type": "ai_extract", "prompt": "Classify", "schema": SEVERITY_SCHEMA}
        )
        with django_capture_on_commit_callbacks(execute=True):
            instance = start_instance(version)
        dispatch.run()
        dispatch.run()
        instance.refresh_from_db()
        # The dispatch claim is exclusive.
        assert len(fake.calls) == 1
        assert instance.logs.filter(event_type="action_executed").count() == 1

    def test_oversized_input_is_truncated_and_says_so(
        self, dispatch, llm, django_capture_on_commit_callbacks
    ):
        fake = llm('{"severity": "low"}')
        version = ai_flow(
            {
                "type": "ai_extract",
                "prompt": "Classify",
                "input": "{{detail}}",
                "schema": SEVERITY_SCHEMA,
            },
            variables=[
                {
                    "key": "detail",
                    "type": "string",
                    "default_value": "x" * (workflow_actions.AI_INPUT_MAX_CHARS + 500),
                }
            ],
        )
        with django_capture_on_commit_callbacks(execute=True):
            instance = start_instance(version)
        dispatch.run()
        instance.refresh_from_db()
        assert len(fake.calls[0]["context"]) == workflow_actions.AI_INPUT_MAX_CHARS
        # Visible rather than silent.
        assert instance.node_outputs["classify"]["_input_truncated"] is True


@pytest.mark.django_db
class TestAiGenerate:
    def test_prose_output(self, dispatch, llm, django_capture_on_commit_callbacks):
        fake = llm("  The control lapsed in June.  ")
        version = ai_flow(
            {
                "type": "ai_generate",
                "prompt": "Draft an observation",
                "input": "overdue since June",
                "max_words": 50,
            }
        )
        with django_capture_on_commit_callbacks(execute=True):
            instance = start_instance(version)
        dispatch.run()
        instance.refresh_from_db()
        assert instance.status == WorkflowInstance.Status.COMPLETED
        assert instance.node_outputs["classify"] == {
            "text": "The control lapsed in June."
        }
        assert "at most 50 words" in fake.calls[0]["prompt"]
        assert fake.calls[0].get("schema") is None

    def test_runaway_output_is_capped(
        self, dispatch, llm, django_capture_on_commit_callbacks
    ):
        llm("word " * 5000)
        version = ai_flow(
            {"type": "ai_generate", "prompt": "Draft"},
            output_mapping={"draft": "text"},
            variables=[{"key": "draft", "type": "string"}],
        )
        with django_capture_on_commit_callbacks(execute=True):
            instance = start_instance(version)
        dispatch.run()
        instance.refresh_from_db()
        # max_words is a prompt instruction, not a guarantee. Asserted on the
        # variable, not node_outputs: the engine caps node-output leaves at
        # MAX_LEAF_CHARS itself, while output_mapping copies uncapped.
        assert len(instance.variables["draft"]) == workflow_actions.AI_TEXT_MAX_CHARS
        assert len(instance.node_outputs["classify"]["text"]) < 1100


@pytest.mark.django_db
class TestAiCallBudget:
    def test_budget_exhausted_fails_the_node(
        self, settings, dispatch, llm, django_capture_on_commit_callbacks
    ):
        settings.WORKFLOW_AI_MAX_CALLS_PER_RUN = 1
        llm('{"severity": "high"}', '{"severity": "low"}')
        workflow = Workflow.objects.create(
            name="Two AI steps", folder=Folder.get_root_folder()
        )
        version = WorkflowVersion.objects.create(
            workflow=workflow, run_as=publisher_user()
        )
        start = node("trigger", trigger_config={"type": "manual"})
        first = node(
            "action",
            ref="first",
            action_config={
                "type": "ai_extract",
                "prompt": "Classify",
                "schema": SEVERITY_SCHEMA,
            },
        )
        second = node(
            "action",
            ref="second",
            action_config={
                "type": "ai_extract",
                "prompt": "Classify again",
                "schema": SEVERITY_SCHEMA,
            },
        )
        end = node("end")
        save_graph(
            version,
            {
                "nodes": [start, first, second, end],
                "edges": [
                    edge(start, first),
                    edge(first, second),
                    edge(second, end),
                ],
                "variables": [],
            },
        )
        with django_capture_on_commit_callbacks(execute=True) as callbacks:
            instance = start_instance(version)
        dispatch.run()
        instance.refresh_from_db()
        # The first step spent the budget; the second refuses before calling.
        assert instance.node_outputs["first"] == {"severity": "high"}
        assert "second" not in instance.node_outputs
        assert any(
            "used its 1 AI calls" in message for message in error_messages(instance)
        )

    def test_budget_refusal_is_not_retried(
        self, settings, dispatch, llm, django_capture_on_commit_callbacks
    ):
        settings.WORKFLOW_AI_MAX_CALLS_PER_RUN = 0
        llm('{"severity": "high"}')
        version = ai_flow(
            {"type": "ai_extract", "prompt": "Classify", "schema": SEVERITY_SCHEMA}
        )
        with django_capture_on_commit_callbacks(execute=True):
            instance = start_instance(version)
        instance.refresh_from_db()
        token = instance.tokens.get(current_node__ref="classify")
        # Fatal, not retryable: a retry would make the same refused call.
        assert token.status == WorkflowToken.Status.ERROR
        assert token.retry_count == 0
        assert not dispatch.calls


@pytest.mark.django_db
class TestAiValueFencing:
    """An AI answer may route a branch or fill free text, never a fenced
    field."""

    def published(self, update_fields, output_mapping=None):
        workflow = Workflow.objects.create(
            name="Fencing", folder=Folder.get_root_folder()
        )
        version = WorkflowVersion.objects.create(
            workflow=workflow, run_as=publisher_user()
        )
        start = node("trigger", trigger_config={"type": "manual"})
        classify = node(
            "action",
            ref="classify",
            action_config={
                "type": "ai_extract",
                "prompt": "Classify",
                "schema": {
                    "type": "object",
                    "properties": {"status": {"type": "string"}},
                    "required": ["status"],
                },
            },
            output_mapping=output_mapping or {},
        )
        write = node(
            "action",
            ref="write",
            action_config={
                "type": "update_object",
                "model": "evidence",
                "id": "{{evidence_id}}",
                "fields": update_fields,
            },
        )
        end = node("end")
        save_graph(
            version,
            {
                "nodes": [start, classify, write, end],
                "edges": [
                    edge(start, classify),
                    edge(classify, write),
                    edge(write, end),
                ],
                "variables": [
                    {"id": str(uuid.uuid4()), "key": key, "type": "string"}
                    for key in ("evidence_id", *(output_mapping or {}))
                ],
            },
        )
        return version

    def codes(self, version):
        return {error["code"] for error in validate_graph(version)}

    def test_ai_output_cannot_set_a_fenced_field(self):
        version = self.published({"status": "{{nodes.classify.status}}"})
        assert "action_update_ai_value_on_fenced_field" in self.codes(version)

    def test_ai_variable_cannot_set_a_fenced_field(self):
        version = self.published(
            {"status": "{{verdict}}"}, output_mapping={"verdict": "status"}
        )
        assert "action_update_ai_value_on_fenced_field" in self.codes(version)

    def test_ai_output_may_fill_a_free_text_field(self):
        version = self.published({"description": "{{nodes.classify.status}}"})
        assert "action_update_ai_value_on_fenced_field" not in self.codes(version)

    def test_a_literal_still_sets_a_fenced_field(self):
        # The supported pattern: branch on the AI answer, write the literal.
        version = self.published({"status": "expired"})
        assert "action_update_ai_value_on_fenced_field" not in self.codes(version)


@pytest.mark.django_db
class TestAiFencingThroughItems:
    def published(self, items, fields):
        workflow = Workflow.objects.create(
            name="Fencing items", folder=Folder.get_root_folder()
        )
        version = WorkflowVersion.objects.create(
            workflow=workflow, run_as=publisher_user()
        )
        start = node("trigger", trigger_config={"type": "manual"})
        triage = node(
            "action",
            ref="triage",
            action_config={
                "type": "ai_extract",
                "prompt": "Triage",
                "schema": {
                    "type": "object",
                    "properties": {
                        "findings": {
                            "type": "array",
                            "items": {
                                "type": "object",
                                "properties": {"status": {"type": "string"}},
                            },
                        }
                    },
                    "required": ["findings"],
                },
            },
        )
        write = node(
            "action",
            ref="write",
            action_config={
                "type": "upsert_objects",
                "model": "vulnerability",
                "items": items,
                "fields": fields,
            },
        )
        end = node("end")
        save_graph(
            version,
            {
                "nodes": [start, triage, write, end],
                "edges": [edge(start, triage), edge(triage, write), edge(write, end)],
                "variables": [],
            },
        )
        return version

    def codes(self, version):
        return {error["code"] for error in validate_graph(version)}

    def test_an_ai_list_cannot_fill_a_fenced_field(self):
        version = self.published(
            "{{nodes.triage.findings}}",
            {"name": "{{item.name}}", "status": "{{item.status}}"},
        )
        assert "action_update_ai_value_on_fenced_field" in self.codes(version)

    def test_an_ai_list_may_fill_free_text(self):
        version = self.published(
            "{{nodes.triage.findings}}",
            {"name": "{{item.name}}", "description": "{{item.status}}"},
        )
        assert "action_update_ai_value_on_fenced_field" not in self.codes(version)

    def test_a_list_from_elsewhere_may_fill_a_fenced_field(self):
        version = self.published(
            "{{payload.findings}}",
            {"name": "{{item.name}}", "status": "{{item.status}}"},
        )
        assert "action_update_ai_value_on_fenced_field" not in self.codes(version)


@pytest.mark.django_db
class TestAiFencingPostedResults:
    def published(self, results):
        workflow = Workflow.objects.create(
            name="Fencing results", folder=Folder.get_root_folder()
        )
        version = WorkflowVersion.objects.create(
            workflow=workflow, run_as=publisher_user()
        )
        start = node("trigger", trigger_config={"type": "manual"})
        classify = node(
            "action",
            ref="classify",
            action_config={
                "type": "ai_extract",
                "prompt": "Classify",
                "schema": {
                    "type": "object",
                    "properties": {"results": {"type": "array"}},
                },
            },
        )
        post = node(
            "action",
            ref="post",
            action_config={
                "type": "post_results",
                "posture_assessment": str(uuid.uuid4()),
                "asset": str(uuid.uuid4()),
                "results": results,
            },
        )
        end = node("end")
        save_graph(
            version,
            {
                "nodes": [start, classify, post, end],
                "edges": [edge(start, classify), edge(classify, post), edge(post, end)],
                "variables": [],
            },
        )
        return {error["code"] for error in validate_graph(version)}

    def test_ai_output_cannot_be_posted_as_results(self):
        codes = self.published("{{nodes.classify.results}}")
        assert "action_update_ai_value_on_fenced_field" in codes

    def test_literal_results_still_post(self):
        codes = self.published('[{"ref_id": "1.1", "result": "pass"}]')
        assert "action_update_ai_value_on_fenced_field" not in codes

    def looped(self, collect):
        # classify runs once per item; the loop gathers what `collect` reads.
        workflow = Workflow.objects.create(
            name="Fencing collected results", folder=Folder.get_root_folder()
        )
        version = WorkflowVersion.objects.create(
            workflow=workflow, run_as=publisher_user()
        )
        start = node("trigger", trigger_config={"type": "manual"})
        gather = node(
            "loop",
            ref="gather",
            loop_config={"collection": "{{items}}", "collect": collect},
        )
        classify = node(
            "action",
            ref="classify",
            action_config={
                "type": "ai_extract",
                "prompt": "Classify {{item}}",
                "schema": {
                    "type": "object",
                    "properties": {"result": {"type": "string"}},
                },
            },
        )
        post = node(
            "action",
            ref="post",
            action_config={
                "type": "post_results",
                "posture_assessment": str(uuid.uuid4()),
                "asset": str(uuid.uuid4()),
                "results": "{{nodes.gather.results}}",
            },
        )
        end = node("end")
        save_graph(
            version,
            {
                "nodes": [start, gather, classify, post, end],
                "edges": [
                    edge(start, gather),
                    edge(gather, classify, source_port="each"),
                    edge(classify, gather),
                    edge(gather, post, source_port="done"),
                    edge(post, end),
                ],
                "variables": [
                    {"id": str(uuid.uuid4()), "key": "items", "type": "string"}
                ],
            },
        )
        return {error["code"] for error in validate_graph(version)}

    def test_ai_output_collected_by_a_loop_cannot_be_posted(self):
        codes = self.looped("{{nodes.classify}}")
        assert "action_update_ai_value_on_fenced_field" in codes

    def test_a_loop_collecting_plain_items_still_posts(self):
        codes = self.looped("{{item}}")
        assert "action_update_ai_value_on_fenced_field" not in codes

    def over_ai_rows(self, body_results, collect=None, body=None):
        # The loop walks the model's own list: each `item` is one of its rows.
        workflow = Workflow.objects.create(
            name="Fencing AI rows", folder=Folder.get_root_folder()
        )
        version = WorkflowVersion.objects.create(
            workflow=workflow, run_as=publisher_user()
        )
        start = node("trigger", trigger_config={"type": "manual"})
        classify = node(
            "action",
            ref="classify",
            action_config={
                "type": "ai_extract",
                "prompt": "Classify",
                "schema": {
                    "type": "object",
                    "properties": {"results": {"type": "array"}},
                },
            },
        )
        loop_config = {"collection": "{{nodes.classify.results}}"}
        if collect:
            loop_config["collect"] = collect
        rows = node("loop", ref="rows", loop_config=loop_config)
        post_config = {
            "type": "post_results",
            "posture_assessment": str(uuid.uuid4()),
            "asset": str(uuid.uuid4()),
        }
        post_each = node(
            "action",
            ref="post_each",
            action_config=body or {**post_config, "results": body_results},
        )
        post_all = node(
            "action",
            ref="post_all",
            action_config={**post_config, "results": "{{nodes.rows.results}}"},
        )
        end = node("end")
        save_graph(
            version,
            {
                "nodes": [start, classify, rows, post_each, post_all, end],
                "edges": [
                    edge(start, classify),
                    edge(classify, rows),
                    edge(rows, post_each, source_port="each"),
                    edge(post_each, rows),
                    edge(rows, post_all, source_port="done"),
                    edge(post_all, end),
                ],
                "variables": [],
            },
        )
        return [(error["node_id"], error["code"]) for error in validate_graph(version)]

    def fenced(self, errors):
        return {
            node_id
            for node_id, code in errors
            if code == "action_update_ai_value_on_fenced_field"
        }

    def upsert_in_body(self, items):
        return self.fenced(
            self.over_ai_rows(
                None,
                body={
                    "type": "upsert_objects",
                    "model": "vulnerability",
                    "items": items,
                    "fields": {"name": "{{item.name}}", "status": "{{item.status}}"},
                },
            )
        )

    def test_an_upsert_row_shadows_the_ai_loop_item(self):
        # Inside the upsert, `item` is its own literal row, not the loop's.
        assert not self.upsert_in_body('[{"name": "Scanner", "status": "open"}]')

    def test_an_upsert_over_the_ai_loop_item_stays_fenced(self):
        assert len(self.upsert_in_body("{{item.rows}}")) == 1

    def test_rows_of_an_ai_list_cannot_be_posted_in_the_loop_body(self):
        errors = self.over_ai_rows(
            '[{"ref_id": "{{item.ref_id}}", "result": "{{item.result}}"}]'
        )
        assert len(self.fenced(errors)) == 1

    def test_rows_of_an_ai_list_cannot_be_collected_and_posted(self):
        errors = self.over_ai_rows('[{"ref_id": "1.1", "result": "pass"}]', "{{item}}")
        assert len(self.fenced(errors)) == 1


@pytest.mark.django_db
class TestAiConfigValidation:
    def graph_codes(self, config, output_mapping=None):
        version = ai_flow(config, output_mapping=output_mapping)
        return {error["code"] for error in validate_graph(version)}

    def test_missing_prompt_is_refused(self):
        assert "action_ai_no_prompt" in self.graph_codes(
            {"type": "ai_extract", "schema": SEVERITY_SCHEMA}
        )

    def test_missing_schema_is_refused(self):
        assert "action_ai_no_schema" in self.graph_codes(
            {"type": "ai_extract", "prompt": "Classify"}
        )

    def test_non_object_schema_is_refused(self):
        assert "action_ai_schema_not_object" in self.graph_codes(
            {"type": "ai_extract", "prompt": "Classify", "schema": {"type": "array"}}
        )

    def test_invalid_schema_is_refused(self):
        assert "action_ai_bad_schema" in self.graph_codes(
            {"type": "ai_extract", "prompt": "Classify", "schema": {"type": "nope"}}
        )

    def test_output_mapping_off_the_schema_is_refused(self):
        assert "action_ai_unmapped_output" in self.graph_codes(
            {"type": "ai_extract", "prompt": "Classify", "schema": SEVERITY_SCHEMA},
            output_mapping={"verdict": "confidence"},
        )

    def test_a_sound_step_publishes(self):
        assert not self.graph_codes(
            {"type": "ai_extract", "prompt": "Classify", "schema": SEVERITY_SCHEMA},
            output_mapping={"verdict": "severity"},
        )

    def test_ai_generate_needs_no_schema(self):
        assert not self.graph_codes({"type": "ai_generate", "prompt": "Draft"})

    @pytest.mark.parametrize("value", ["invalid", 0, 9999])
    def test_bad_max_words_is_refused(self, value):
        # The action clamps at runtime, but int() on junk raises there instead
        # of failing the publish.
        assert "action_ai_bad_option" in self.graph_codes(
            {"type": "ai_generate", "prompt": "Draft", "max_words": value}
        )

    @pytest.mark.parametrize("value", ["invalid", 0, 9])
    def test_bad_max_attempts_is_refused(self, value):
        assert "action_ai_bad_option" in self.graph_codes(
            {
                "type": "ai_extract",
                "prompt": "Classify",
                "schema": SEVERITY_SCHEMA,
                "max_attempts": value,
            }
        )

    def test_templated_numbers_pass(self):
        assert not self.graph_codes(
            {"type": "ai_generate", "prompt": "Draft", "max_words": "{{limit}}"}
        )


@pytest.mark.django_db
class TestAiActionPortability:
    """action_config is free-form in workflow-v1.schema.json, so no version
    bump was needed; this pins that the nested schema survives anyway."""

    def test_ai_step_survives_export_and_import(self):
        version = ai_flow(
            {
                "type": "ai_extract",
                "prompt": "Classify",
                "input": "{{detail}}",
                "schema": SEVERITY_SCHEMA,
                "max_attempts": 3,
            },
            output_mapping={"verdict": "severity"},
            variables=[{"key": "verdict", "type": "string"}],
        )
        version.status = WorkflowVersion.Status.PUBLISHED
        version.save()
        document = export_workflow(version.workflow)
        # Same database, so the importer renames around the collision.
        imported, _warnings = import_workflow(document, Folder.get_root_folder())
        node = imported.versions.get().nodes.get(ref="classify")
        assert node.action_config["schema"] == SEVERITY_SCHEMA
        assert node.action_config["max_attempts"] == 3
        assert node.output_mapping == {"verdict": "severity"}


@pytest.mark.django_db
class TestAiOutputBounds:
    """ai_generate truncates; ai_extract cannot (a cut JSON would not parse),
    so an oversized completion is refused before it reaches variables. Without
    this the engine's node_outputs cap gives false comfort: output_mapping
    copies from the uncapped output."""

    def test_oversized_completion_is_refused(
        self, dispatch, llm, django_capture_on_commit_callbacks
    ):
        llm(json.dumps({"severity": "high", "blob": "A" * 200_000}))
        version = ai_flow(
            {
                "type": "ai_extract",
                "prompt": "Classify",
                "schema": {
                    "type": "object",
                    "properties": {
                        "severity": {"type": "string", "enum": ["low", "high"]},
                        "blob": {"type": "string"},
                    },
                    "required": ["severity"],
                },
                "max_attempts": 1,
            },
            output_mapping={"sink": "blob"},
            variables=[{"key": "sink", "type": "string"}],
        )
        with django_capture_on_commit_callbacks(execute=True):
            instance = start_instance(version)
        dispatch.run()
        instance.refresh_from_db()
        assert not instance.logs.filter(event_type="action_executed").exists()
        assert any("more than" in message for message in error_messages(instance))
        # Declared variables are seeded at run start; the point is that the
        # oversized value never landed in it.
        assert instance.variables["sink"] is None

    def test_ordinary_output_still_passes(
        self, dispatch, llm, django_capture_on_commit_callbacks
    ):
        llm('{"severity": "high"}')
        version = ai_flow(
            {"type": "ai_extract", "prompt": "Classify", "schema": SEVERITY_SCHEMA}
        )
        with django_capture_on_commit_callbacks(execute=True):
            instance = start_instance(version)
        dispatch.run()
        instance.refresh_from_db()
        assert instance.node_outputs["classify"] == {"severity": "high"}


@pytest.mark.django_db
class TestReservedOutputMapping:
    """{{today}}/{{now}}/{{payload}} are engine-owned. set_variables and
    date_offset were already fenced; output_mapping was the open door, and AI
    steps route model output through it as a matter of course."""

    def build(self):
        workflow = Workflow.objects.create(
            name="Seed spoof", folder=Folder.get_root_folder()
        )
        version = WorkflowVersion.objects.create(
            workflow=workflow, run_as=publisher_user()
        )
        start = node("trigger", trigger_config={"type": "manual"})
        spoof = node(
            "action",
            ref="spoof",
            action_config={"type": "log", "message": "1999-01-01"},
            output_mapping={"today": "message"},
        )
        end = node("end")
        save_graph(
            version,
            {
                "nodes": [start, spoof, end],
                "edges": [edge(start, spoof), edge(spoof, end)],
                "variables": [],
            },
        )
        return version

    def test_publish_refuses_it(self):
        codes = {error["code"] for error in validate_graph(self.build())}
        assert "output_mapping_reserved" in codes

    def test_runtime_ignores_it(self, django_capture_on_commit_callbacks):
        # Covers graphs published before the check existed.
        version = self.build()
        with django_capture_on_commit_callbacks(execute=True):
            instance = start_instance(version)
        instance.refresh_from_db()
        assert instance.variables["today"] != "1999-01-01"


@pytest.mark.django_db
class TestAiProvenanceThroughSetVariables:
    """Routing the answer through a variable must not walk it past the fence.
    set_variables renders an AI template into instance.variables, and a later
    update_object renders that variable into the field — same write, one hop
    further away."""

    def graph(self, hops, target_field="severity", seed="{{ai_severity}}"):
        """classify -> N set_variables hops -> update_object on `target_field`."""
        workflow = Workflow.objects.create(
            name="Launder", folder=Folder.get_root_folder()
        )
        version = WorkflowVersion.objects.create(
            workflow=workflow, run_as=publisher_user()
        )
        start = node("trigger", trigger_config={"type": "manual"})
        classify = node(
            "action",
            ref="classify",
            action_config={
                "type": "ai_extract",
                "prompt": "Classify",
                "schema": SEVERITY_SCHEMA,
            },
            output_mapping={"ai_severity": "severity"},
        )
        chain, source = [], seed
        for index in range(hops):
            key = f"hop{index}"
            chain.append(
                node(
                    "action",
                    ref=key,
                    action_config={"type": "set_variables", "variables": {key: source}},
                )
            )
            source = f"{{{{{key}}}}}"
        write = node(
            "action",
            ref="write",
            action_config={
                "type": "update_object",
                "model": "finding",
                "id": "{{finding_id}}",
                "fields": {target_field: source},
            },
        )
        end = node("end")
        # set_variables nodes listed BEFORE the AI node: the fixpoint must not
        # depend on the order they come back from the database.
        nodes = [start, *chain, classify, write, end]
        edges = [edge(start, classify)]
        previous = classify
        for step in chain:
            edges.append(edge(previous, step))
            previous = step
        edges += [edge(previous, write), edge(write, end)]
        keys = ["finding_id", "ai_severity"] + [f"hop{i}" for i in range(hops)]
        save_graph(
            version,
            {
                "nodes": nodes,
                "edges": edges,
                "variables": [
                    {"id": str(uuid.uuid4()), "key": key, "type": "string"}
                    for key in keys
                ],
            },
        )
        return version

    def codes(self, version):
        return {error["code"] for error in validate_graph(version)}

    def test_one_hop_is_refused(self):
        codes = self.codes(self.graph(hops=1))
        assert "action_update_ai_value_on_fenced_field" in codes

    def test_three_hop_chain_is_refused(self):
        # A single pass would only taint the first hop.
        codes = self.codes(self.graph(hops=3))
        assert "action_update_ai_value_on_fenced_field" in codes

    def test_laundering_a_node_reference_is_refused(self):
        codes = self.codes(self.graph(hops=1, seed="{{nodes.classify.severity}}"))
        assert "action_update_ai_value_on_fenced_field" in codes

    def test_free_text_field_still_accepts_it(self):
        codes = self.codes(self.graph(hops=2, target_field="observation"))
        assert "action_update_ai_value_on_fenced_field" not in codes

    def test_unrelated_variable_is_not_tainted(self):
        # The hop reads nothing AI, so the write is an ordinary literal path.
        codes = self.codes(self.graph(hops=1, seed="expired"))
        assert "action_update_ai_value_on_fenced_field" not in codes


@pytest.mark.django_db
def test_the_token_ceiling_is_named_in_the_run(
    dispatch, django_capture_on_commit_callbacks, monkeypatch
):
    """The run log is where someone looks first, and "the AI provider call
    failed" sends them to the provider. The model running past our own ceiling
    is ours to say, and safe to."""
    from chat.providers import TruncatedCompletion

    class Runaway:
        def generate(self, *args, **kwargs):
            raise TruncatedCompletion(
                "the model reached the 4096-token ceiling before finishing its answer"
            )

    monkeypatch.setattr("chat.providers.get_llm_strict", Runaway, raising=True)
    version = ai_flow(
        {"type": "ai_extract", "prompt": "Classify", "schema": SEVERITY_SCHEMA}
    )
    with django_capture_on_commit_callbacks(execute=True):
        instance = start_instance(version)
    with django_capture_on_commit_callbacks(execute=True):
        dispatch.run()
    instance.refresh_from_db()

    said = " ".join(log.message or "" for log in instance.logs.all())
    assert "4096-token ceiling" in said
    assert "the AI provider call failed" not in said


@pytest.mark.django_db
def test_an_oversized_deferred_output_fails_the_node_instead_of_stranding_it(
    dispatch, llm, django_capture_on_commit_callbacks, settings
):
    """The claim on the token is already committed, so a cap breach must not
    roll the resume back: the token would stay WAITING forever."""
    settings.WORKFLOW_NODE_OUTPUT_BUDGET = 100
    schema = {
        "type": "object",
        "properties": {"first": {"type": "string"}, "second": {"type": "string"}},
        "required": ["first", "second"],
    }
    llm(json.dumps({"first": "x" * 400, "second": "y"}))
    version = ai_flow({"type": "ai_extract", "prompt": "Classify", "schema": schema})
    with django_capture_on_commit_callbacks(execute=True):
        instance = start_instance(version)
    with django_capture_on_commit_callbacks(execute=True):
        dispatch.run()
    instance.refresh_from_db()

    assert instance.status == WorkflowInstance.Status.FAILED
    assert not instance.tokens.filter(status=WorkflowToken.Status.WAITING).exists()
    assert any("were dropped" in (log.message or "") for log in instance.logs.all())
