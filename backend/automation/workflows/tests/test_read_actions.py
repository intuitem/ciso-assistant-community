"""read_objects action: catalog reads scoped to the instance
folder's subtree, filter-tree compilation, modes, and publish validation."""

import uuid
from datetime import date

import pytest
from django.contrib.auth.models import Permission

from core.models import AppliedControl, Incident
from iam.models import Folder, Role, RoleAssignment, User
from automation.workflows.actions import required_permissions, validate_read_config
from automation.workflows.engine import start_instance
from automation.workflows.graph import save_graph
from automation.workflows.models import (
    Workflow,
    WorkflowInstance,
    WorkflowNode,
    WorkflowToken,
    WorkflowVersion,
)
from automation.workflows.validation import validate_graph
from automation.workflows.tests.helpers import publisher_user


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


def make_domain(name, parent=None):
    return Folder.objects.create(
        name=name,
        parent_folder=parent or Folder.get_root_folder(),
        content_type=Folder.ContentType.DOMAIN,
    )


def read_flow(folder, config, variables=None, input_mapping=None, run_as=None):
    workflow = Workflow.objects.create(name=f"Read flow {uuid.uuid4()}", folder=folder)
    version = WorkflowVersion.objects.create(
        workflow=workflow, run_as=run_as or publisher_user()
    )
    start = node(
        "trigger", trigger_config={"type": "manual"}, input_mapping=input_mapping or {}
    )
    read = node(
        "action",
        label="Fetch rows",
        action_config={"type": "read_objects", **config},
    )
    end = node("end")
    save_graph(
        version,
        {
            "nodes": [start, read, end],
            "edges": [edge(start, read), edge(read, end)],
            "variables": variables or [],
        },
    )
    return version


def read_output(instance):
    return instance.node_outputs["fetch_rows"]


@pytest.mark.django_db
class TestReadObjectsAction:
    def test_list_mode_returns_scoped_rows_with_count(self):
        domain = make_domain("Domain A")
        for index in range(3):
            AppliedControl.objects.create(name=f"AC {index}", folder=domain)
        version = read_flow(domain, {"model": "applied_control", "mode": "list"})
        instance = start_instance(version)
        assert instance.status == WorkflowInstance.Status.COMPLETED
        output = read_output(instance)
        assert output["count"] == 3
        assert {row["name"] for row in output["results"]} == {"AC 0", "AC 1", "AC 2"}
        assert set(output["results"][0]) >= {"id", "name", "status", "eta"}

    def test_count_is_unpaged_while_results_respect_limit(self):
        domain = make_domain("Domain limit")
        for index in range(5):
            AppliedControl.objects.create(name=f"AC {index}", folder=domain)
        version = read_flow(
            domain, {"model": "applied_control", "mode": "list", "limit": 2}
        )
        output = read_output(start_instance(version))
        assert output["count"] == 5
        assert len(output["results"]) == 2

    def test_ordering(self):
        domain = make_domain("Domain order")
        AppliedControl.objects.create(name="B", folder=domain, eta=date(2026, 9, 1))
        AppliedControl.objects.create(name="A", folder=domain, eta=date(2026, 8, 1))
        version = read_flow(
            domain, {"model": "applied_control", "mode": "list", "order_by": "eta"}
        )
        output = read_output(start_instance(version))
        assert [row["name"] for row in output["results"]] == ["A", "B"]
        assert output["results"][0]["eta"] == "2026-08-01"

    def test_scope_excludes_sibling_and_parent_but_includes_subfolder(self):
        parent = make_domain("Parent")
        domain = make_domain("Mine", parent=parent)
        sub = make_domain("Sub", parent=domain)
        sibling = make_domain("Sibling", parent=parent)
        AppliedControl.objects.create(name="parent row", folder=parent)
        AppliedControl.objects.create(name="my row", folder=domain)
        AppliedControl.objects.create(name="sub row", folder=sub)
        AppliedControl.objects.create(name="sibling row", folder=sibling)
        version = read_flow(domain, {"model": "applied_control", "mode": "list"})
        output = read_output(start_instance(version))
        assert {row["name"] for row in output["results"]} == {"my row", "sub row"}

    def test_filters_eq_contains_in_and_not_group(self):
        domain = make_domain("Domain filters")
        Incident.objects.create(name="Phishing wave", folder=domain, status="new")
        Incident.objects.create(name="Ransomware", folder=domain, status="closed")
        Incident.objects.create(name="Phishing retro", folder=domain, status="closed")
        version = read_flow(
            domain,
            {
                "model": "incident",
                "mode": "list",
                "filters": {
                    "operator": "and",
                    "conditions": [
                        {"field": "name", "op": "contains", "value": "phishing"},
                        {"field": "status", "op": "in", "value": ["new", "closed"]},
                    ],
                    "children": [
                        {
                            "operator": "not",
                            "conditions": [
                                {"field": "status", "op": "eq", "value": "closed"}
                            ],
                        }
                    ],
                },
            },
        )
        output = read_output(start_instance(version))
        assert [row["name"] for row in output["results"]] == ["Phishing wave"]

    def test_filter_value_templating_from_payload(self):
        domain = make_domain("Domain template")
        AppliedControl.objects.create(name="MFA rollout", folder=domain)
        AppliedControl.objects.create(name="Backups", folder=domain)
        version = read_flow(
            domain,
            {
                "model": "applied_control",
                "mode": "first",
                "filters": {
                    "operator": "and",
                    "conditions": [
                        {"field": "name", "op": "eq", "value": "{{wanted}}"}
                    ],
                },
            },
            variables=[{"id": str(uuid.uuid4()), "key": "wanted", "type": "string"}],
            input_mapping={"wanted": "wanted"},
        )
        instance = start_instance(version, payload={"wanted": "MFA rollout"})
        output = read_output(instance)
        assert output["found"] is True
        assert output["object"]["name"] == "MFA rollout"

    def test_first_mode_miss_is_not_an_error(self):
        domain = make_domain("Domain miss")
        version = read_flow(
            domain,
            {
                "model": "applied_control",
                "mode": "first",
                "filters": {
                    "operator": "and",
                    "conditions": [{"field": "name", "op": "eq", "value": "nope"}],
                },
            },
        )
        instance = start_instance(version)
        assert instance.status == WorkflowInstance.Status.COMPLETED
        output = read_output(instance)
        assert output == {"found": False, "object": None}

    def test_unknown_model_parks_the_token(self):
        domain = make_domain("Domain bad model")
        version = read_flow(domain, {"model": "user", "mode": "list"})
        instance = start_instance(version)
        assert instance.status != WorkflowInstance.Status.COMPLETED
        assert any(
            "unknown model" in (log.message or "")
            for log in instance.logs.filter(event_type="error")
        )

    def test_incompatible_filter_value_parks_the_token(self):
        domain = make_domain("Domain bad value")
        AppliedControl.objects.create(name="AC", folder=domain, eta=date(2026, 8, 1))
        version = read_flow(
            domain,
            {
                "model": "applied_control",
                "mode": "list",
                "filters": {
                    "operator": "and",
                    "conditions": [{"field": "eta", "op": "gt", "value": "not-a-date"}],
                },
            },
        )
        instance = start_instance(version)
        assert instance.status != WorkflowInstance.Status.COMPLETED


@pytest.mark.django_db
class TestComputedReadFields:
    def test_compliance_assessment_scores_and_breakdown(self):
        from core.models import (
            ComplianceAssessment,
            Framework,
            Perimeter,
            RequirementAssessment,
            RequirementNode,
        )

        domain = make_domain("Computed domain")
        framework = Framework.objects.create(
            name="FW", urn="urn:test:fw", folder=Folder.get_root_folder()
        )
        nodes = [
            RequirementNode.objects.create(
                name=f"Req {i}",
                urn=f"urn:test:fw:req{i}",
                framework=framework,
                assessable=True,
                folder=Folder.get_root_folder(),
            )
            for i in range(3)
        ]
        perimeter = Perimeter.objects.create(name="P", folder=domain)
        assessment = ComplianceAssessment.objects.create(
            name="Audit", framework=framework, perimeter=perimeter, folder=domain
        )
        results = ["compliant", "compliant", "non_compliant"]
        for node_row, result in zip(nodes, results):
            RequirementAssessment.objects.create(
                compliance_assessment=assessment,
                requirement=node_row,
                folder=domain,
                result=result,
                is_scored=True,
                score=3,
            )

        version = read_flow(domain, {"model": "compliance_assessment", "mode": "first"})
        output = read_output(start_instance(version))
        assert output["found"] is True
        row = output["object"]
        assert row["requirements"]["total"] == 3
        assert row["requirements"]["compliant"] == 2
        assert row["requirements"]["non_compliant"] == 1
        assert row["requirements"]["not_assessed"] == 0
        assert set(row["scores"]) == {
            "implementation_score",
            "documentation_score",
            "maturity_score",
        }
        assert "computed_outcome" in row

    def test_computed_fields_are_not_filterable(self):
        from automation.workflows.actions import validate_read_config

        domain = make_domain("Computed filter domain")
        version = read_flow(
            domain,
            {
                "model": "compliance_assessment",
                "filters": {
                    "operator": "and",
                    "conditions": [{"field": "scores", "op": "eq", "value": "x"}],
                },
            },
        )
        read_node = version.nodes.get(type=WorkflowNode.Type.ACTION)
        codes = [code for code, _m in validate_read_config(read_node)]
        assert codes == ["action_read_invalid_filters"]


@pytest.mark.django_db
class TestReadValidation:
    def _version_with_config(self, config):
        domain = make_domain(f"Domain val {uuid.uuid4()}")
        return read_flow(domain, config)

    def _codes(self, config):
        version = self._version_with_config(config)
        read_node = version.nodes.get(type=WorkflowNode.Type.ACTION)
        return [code for code, _message in validate_read_config(read_node)]

    def test_valid_config_passes_publish_validation(self):
        version = self._version_with_config(
            {
                "model": "applied_control",
                "mode": "list",
                "filters": {
                    "operator": "and",
                    "conditions": [{"field": "status", "op": "eq", "value": "active"}],
                },
                "order_by": "-eta",
                "limit": 10,
            }
        )
        codes = [e["code"] for e in validate_graph(version)]
        assert not any(code.startswith("action_read") for code in codes)

    def test_unknown_model(self):
        assert self._codes({"model": "user"}) == ["action_read_unknown_model"]

    def test_unknown_filter_field(self):
        codes = self._codes(
            {
                "model": "applied_control",
                "filters": {
                    "operator": "and",
                    "conditions": [{"field": "folder__name", "op": "eq", "value": "x"}],
                },
            }
        )
        assert codes == ["action_read_invalid_filters"]

    def test_changed_flag_rejected(self):
        codes = self._codes(
            {
                "model": "applied_control",
                "filters": {
                    "operator": "and",
                    "conditions": [
                        {"field": "status", "op": "eq", "value": "x", "changed": True}
                    ],
                },
            }
        )
        assert codes == ["action_read_invalid_filters"]

    def test_bad_mode_order_and_limit(self):
        codes = self._codes(
            {
                "model": "applied_control",
                "mode": "all",
                "order_by": "secret",
                "limit": 5000,
            }
        )
        assert set(codes) == {
            "action_read_invalid_mode",
            "action_read_invalid_order",
            "action_read_invalid_limit",
        }

    def test_errors_surface_in_validate_graph(self):
        version = self._version_with_config({"model": "user"})
        codes = [e["code"] for e in validate_graph(version)]
        assert "action_read_unknown_model" in codes

    def test_required_permissions_returns_view_codename(self):
        assert required_permissions(
            {"type": "read_objects", "model": "applied_control"}
        ) == ["view_appliedcontrol"]
        assert required_permissions({"type": "read_objects", "model": "nope"}) == []


@pytest.mark.django_db
class TestRegistryIntegrity:
    def test_every_field_is_a_concrete_scoped_column(self):
        """The field list doubles as the filter/order whitelist, so a
        non-column entry would explode at query time; the scope filter
        assumes a folder permissions can resolve."""
        from core.reads import READABLE_MODELS

        for key, entry in READABLE_MODELS.items():
            columns = {f.name for f in entry.model._meta.concrete_fields}
            assert RoleAssignment.get_iam_folder_field(entry.model), key
            for field in entry.readable_fields():
                # Annotations are the database's own values, declared as such.
                assert field in columns or field in entry.annotations, f"{key}.{field}"


@pytest.mark.django_db
class TestNamelessModels:
    def test_validation_flow_reads_without_name_column(self):
        from core.models import ValidationFlow

        domain = make_domain("Domain validations")
        ValidationFlow.objects.create(folder=domain)
        version = read_flow(domain, {"model": "validation_flow", "mode": "list"})
        instance = start_instance(version)
        assert instance.status == WorkflowInstance.Status.COMPLETED
        output = read_output(instance)
        assert output["count"] == 1
        row = output["results"][0]
        assert "name" not in row
        assert row["status"] == "submitted"
        assert row["ref_id"]
        # API parity: the display key for this nameless model is "str".
        assert row["str"] == row["ref_id"]

    def test_null_ref_id_rows_read_with_empty_str(self):
        """ref_id is only auto-assigned in save(); bulk-created rows can hold
        NULL, and str() must not blow up the whole read on them."""
        from core.models import ValidationFlow

        domain = make_domain("Domain null ref")
        flow = ValidationFlow.objects.create(folder=domain)
        ValidationFlow.objects.filter(id=flow.id).update(ref_id=None)
        version = read_flow(domain, {"model": "validation_flow", "mode": "list"})
        instance = start_instance(version)
        assert instance.status == WorkflowInstance.Status.COMPLETED
        row = read_output(instance)["results"][0]
        assert row["str"] == ""
        assert row["ref_id"] is None

    def test_name_is_not_filterable_on_nameless_models(self):
        domain = make_domain("Domain nameless filter")
        version = read_flow(
            domain,
            {
                "model": "validation_flow",
                "filters": {
                    "operator": "and",
                    "conditions": [{"field": "name", "op": "eq", "value": "x"}],
                },
            },
        )
        read_node = version.nodes.get(type=WorkflowNode.Type.ACTION)
        codes = [code for code, _message in validate_read_config(read_node)]
        assert codes == ["action_read_invalid_filters"]


@pytest.mark.django_db
class TestDeadlineSweepModels:
    def test_risk_acceptance_expiry_filter(self):
        from core.models import RiskAcceptance

        domain = make_domain("Domain acceptances")
        RiskAcceptance.objects.create(
            name="Expiring", folder=domain, expiry_date=date(2026, 1, 1)
        )
        RiskAcceptance.objects.create(
            name="Far out", folder=domain, expiry_date=date(2030, 1, 1)
        )
        version = read_flow(
            domain,
            {
                "model": "risk_acceptance",
                "mode": "list",
                "filters": {
                    "operator": "and",
                    "conditions": [
                        {"field": "expiry_date", "op": "lt", "value": "2027-01-01"}
                    ],
                },
            },
        )
        instance = start_instance(version)
        assert instance.status == WorkflowInstance.Status.COMPLETED
        output = read_output(instance)
        assert output["count"] == 1
        assert output["results"][0]["name"] == "Expiring"

    def test_requirement_assessment_sweep_carries_identifiers(self):
        from core.models import (
            ComplianceAssessment,
            Framework,
            Perimeter,
            RequirementAssessment,
            RequirementNode,
        )

        domain = make_domain("Domain requirements")
        framework = Framework.objects.create(
            name="FW", urn="urn:test:fw:ra", folder=Folder.get_root_folder()
        )
        # R1 is ref_id-only (no name), like most shipped framework nodes.
        requirements = [
            RequirementNode.objects.create(
                name="Req 0" if i == 0 else None,
                ref_id=f"R{i}",
                urn=f"urn:test:fw:ra:req{i}",
                framework=framework,
                assessable=True,
                folder=Folder.get_root_folder(),
            )
            for i in range(2)
        ]
        perimeter = Perimeter.objects.create(name="P", folder=domain)
        assessment = ComplianceAssessment.objects.create(
            name="Audit", framework=framework, perimeter=perimeter, folder=domain
        )
        for requirement, result in zip(requirements, ["compliant", "non_compliant"]):
            RequirementAssessment.objects.create(
                compliance_assessment=assessment,
                requirement=requirement,
                folder=domain,
                result=result,
            )

        version = read_flow(
            domain,
            {
                "model": "requirement_assessment",
                "mode": "list",
                "filters": {
                    "operator": "and",
                    "conditions": [
                        {"field": "result", "op": "eq", "value": "non_compliant"}
                    ],
                },
            },
        )
        instance = start_instance(version)
        assert instance.status == WorkflowInstance.Status.COMPLETED
        output = read_output(instance)
        assert output["count"] == 1
        row = output["results"][0]
        assert row["result"] == "non_compliant"
        # API-shaped identifiers: name is __str__, falling back to the
        # requirement's ref_id when the node has no name.
        assert row["name"] == "R1"
        assert row["requirement"]["ref_id"] == "R1"
        assert row["requirement"]["name"] is None
        assert row["compliance_assessment"]["name"] == "Audit"


def make_scenarios(domain):
    """One rated (current_level=1) and one unrated (-1 sentinel) scenario."""
    from core.models import Perimeter, RiskAssessment, RiskMatrix, RiskScenario

    perimeter = Perimeter.objects.create(name="P", folder=domain)
    matrix = RiskMatrix.objects.create(
        name="M",
        folder=Folder.get_root_folder(),
        json_definition={"risk": [{"name": "Low"}, {"name": "Medium"}]},
    )
    assessment = RiskAssessment.objects.create(
        name="RA", perimeter=perimeter, risk_matrix=matrix, folder=domain
    )
    rated = RiskScenario.objects.create(
        name="Rated", risk_assessment=assessment, folder=domain
    )
    RiskScenario.objects.create(
        name="Unrated", risk_assessment=assessment, folder=domain
    )
    # save() resets levels to -1 while proba/impact are unset; rate one row
    # at the column level.
    RiskScenario.objects.filter(id=rated.id).update(current_level=1)
    return assessment


@pytest.mark.django_db
class TestRiskScenarioLevels:
    def test_threshold_filters_skip_unrated_scenarios(self):
        domain = make_domain("Domain scenario levels")
        make_scenarios(domain)
        version = read_flow(
            domain,
            {
                "model": "risk_scenario",
                "mode": "list",
                "filters": {
                    "operator": "and",
                    "conditions": [{"field": "current_level", "op": "lte", "value": 2}],
                },
            },
        )
        output = read_output(start_instance(version))
        assert [row["name"] for row in output["results"]] == ["Rated"]

    def test_eq_minus_one_still_targets_unrated_rows(self):
        domain = make_domain("Domain unrated eq")
        make_scenarios(domain)
        version = read_flow(
            domain,
            {
                "model": "risk_scenario",
                "mode": "list",
                "filters": {
                    "operator": "and",
                    "conditions": [{"field": "current_level", "op": "eq", "value": -1}],
                },
            },
        )
        output = read_output(start_instance(version))
        assert [row["name"] for row in output["results"]] == ["Unrated"]

    def test_levels_serialize_as_matrix_cells(self):
        domain = make_domain("Domain level labels")
        make_scenarios(domain)
        version = read_flow(
            domain, {"model": "risk_scenario", "mode": "list", "order_by": "name"}
        )
        rated, unrated = read_output(start_instance(version))["results"]
        assert rated["current_level"] == {"name": "Medium", "value": 1}
        assert unrated["current_level"]["value"] == -1
        assert unrated["current_level"]["name"] == "--"
        assert rated["inherent_level"]["value"] == -1

    def test_negations_still_exclude_unrated_scenarios(self):
        """The >= 0 guard must survive negation: 'not', neq and not_in would
        otherwise flip it into 'OR level < 0' and sweep unrated rows in."""
        domain = make_domain("Domain unrated negation")
        make_scenarios(domain)
        cases = [
            {
                "operator": "not",
                "conditions": [{"field": "current_level", "op": "lte", "value": 0}],
            },
            {
                "operator": "and",
                "conditions": [{"field": "current_level", "op": "neq", "value": 0}],
            },
            {
                "operator": "and",
                "conditions": [
                    {"field": "current_level", "op": "not_in", "value": [0]}
                ],
            },
        ]
        for filters in cases:
            version = read_flow(
                domain, {"model": "risk_scenario", "mode": "list", "filters": filters}
            )
            output = read_output(start_instance(version))
            assert [row["name"] for row in output["results"]] == ["Rated"], filters

    def test_stale_matrix_level_fails_with_clean_error(self):
        """A library update can shrink the matrix while scenarios keep their
        old level indices; the read must fail as ActionError, not IndexError."""
        from core.models import RiskScenario

        domain = make_domain("Domain stale matrix")
        make_scenarios(domain)
        RiskScenario.objects.filter(name="Rated").update(current_level=5)
        version = read_flow(domain, {"model": "risk_scenario", "mode": "list"})
        instance = start_instance(version)
        assert instance.status == WorkflowInstance.Status.FAILED
        token = instance.tokens.get(status=WorkflowToken.Status.ERROR)
        assert "no longer exists in the risk matrix" in token.error_message


@pytest.mark.django_db
class TestApiShapeParity:
    def test_enum_fields_render_display_labels_but_filter_on_raw_values(self):
        domain = make_domain("Domain enum labels")
        Incident.objects.create(name="Breach", folder=domain, status="new", severity=1)
        Incident.objects.create(name="Old", folder=domain, status="closed", severity=5)
        version = read_flow(
            domain,
            {
                "model": "incident",
                "mode": "first",
                "filters": {
                    "operator": "and",
                    "conditions": [{"field": "status", "op": "eq", "value": "new"}],
                },
            },
        )
        obj = read_output(start_instance(version))["object"]
        # Same shape as IncidentReadSerializer: display labels out, raw in.
        assert obj["name"] == "Breach"
        assert obj["status"] == "New"
        assert obj["severity"] == "Critical"


@pytest.mark.django_db
class TestAssessableFilter:
    def test_non_assessable_rows_are_excluded(self):
        from core.models import (
            ComplianceAssessment,
            Framework,
            Perimeter,
            RequirementAssessment,
            RequirementNode,
        )

        domain = make_domain("Domain assessable")
        framework = Framework.objects.create(
            name="FW", urn="urn:test:fw:hdr", folder=Folder.get_root_folder()
        )
        header = RequirementNode.objects.create(
            name=None,
            ref_id="1",
            urn="urn:test:fw:hdr:1",
            framework=framework,
            assessable=False,
            folder=Folder.get_root_folder(),
        )
        leaf = RequirementNode.objects.create(
            name=None,
            ref_id="1.1",
            urn="urn:test:fw:hdr:1.1",
            framework=framework,
            assessable=True,
            folder=Folder.get_root_folder(),
        )
        perimeter = Perimeter.objects.create(name="P", folder=domain)
        audit = ComplianceAssessment.objects.create(
            name="Audit", framework=framework, perimeter=perimeter, folder=domain
        )
        for requirement in (header, leaf):
            RequirementAssessment.objects.create(
                compliance_assessment=audit, requirement=requirement, folder=domain
            )

        version = read_flow(domain, {"model": "requirement_assessment", "mode": "list"})
        output = read_output(start_instance(version))
        assert output["count"] == 1
        assert output["results"][0]["requirement"]["ref_id"] == "1.1"


@pytest.mark.django_db
class TestAssessmentScoping:
    def test_requirement_assessment_filterable_by_audit(self):
        from core.models import (
            ComplianceAssessment,
            Framework,
            Perimeter,
            RequirementAssessment,
            RequirementNode,
        )

        domain = make_domain("Domain audit scoping")
        framework = Framework.objects.create(
            name="FW", urn="urn:test:fw:scope", folder=Folder.get_root_folder()
        )
        requirement = RequirementNode.objects.create(
            ref_id="R1",
            urn="urn:test:fw:scope:req1",
            framework=framework,
            assessable=True,
            folder=Folder.get_root_folder(),
        )
        perimeter = Perimeter.objects.create(name="P", folder=domain)
        audits = [
            ComplianceAssessment.objects.create(
                name=f"Audit {i}",
                framework=framework,
                perimeter=perimeter,
                folder=domain,
            )
            for i in range(2)
        ]
        for audit in audits:
            RequirementAssessment.objects.create(
                compliance_assessment=audit,
                requirement=requirement,
                folder=domain,
                result="non_compliant",
            )

        version = read_flow(
            domain,
            {
                "model": "requirement_assessment",
                "mode": "list",
                "filters": {
                    "operator": "and",
                    "conditions": [
                        {
                            "field": "compliance_assessment",
                            "op": "eq",
                            "value": str(audits[0].id),
                        }
                    ],
                },
            },
        )
        output = read_output(start_instance(version))
        assert output["count"] == 1
        row = output["results"][0]
        # Same nested shape as the API's FieldsRelatedField.
        assert row["compliance_assessment"] == {
            "str": str(audits[0]),
            "id": str(audits[0].id),
            "name": "Audit 0",
        }

    def test_risk_scenario_filterable_by_risk_assessment(self):
        from core.models import Perimeter, RiskAssessment, RiskMatrix, RiskScenario

        domain = make_domain("Domain scenario scoping")
        assessment = make_scenarios(domain)
        perimeter = Perimeter.objects.create(name="P2", folder=domain)
        matrix = RiskMatrix.objects.create(name="M2", folder=Folder.get_root_folder())
        other = RiskAssessment.objects.create(
            name="Other", perimeter=perimeter, risk_matrix=matrix, folder=domain
        )
        RiskScenario.objects.create(
            name="Elsewhere", risk_assessment=other, folder=domain
        )

        version = read_flow(
            domain,
            {
                "model": "risk_scenario",
                "mode": "list",
                "filters": {
                    "operator": "and",
                    "conditions": [
                        {
                            "field": "risk_assessment",
                            "op": "eq",
                            "value": str(assessment.id),
                        }
                    ],
                },
            },
        )
        output = read_output(start_instance(version))
        assert {row["name"] for row in output["results"]} == {"Rated", "Unrated"}


@pytest.mark.django_db
class TestRequirementBacking:
    """Asked for it, a requirement assessment read carries what is claimed to
    satisfy the requirement — enough to weigh a result against its support
    without a second read per row. Opt-in, because it is also the heaviest
    thing the read can carry: see test_read_quality_check."""

    def make_audit(self, domain, rows=1, with_backing=True):
        from core.models import (
            AppliedControl,
            ComplianceAssessment,
            Evidence,
            EvidenceRevision,
            Framework,
            Perimeter,
            RequirementAssessment,
            RequirementNode,
        )

        suffix = uuid.uuid4().hex[:8]
        framework = Framework.objects.create(
            name="FW", urn=f"urn:test:fw-{suffix}", folder=Folder.get_root_folder()
        )
        perimeter = Perimeter.objects.create(name=f"P {suffix}", folder=domain)
        audit = ComplianceAssessment.objects.create(
            name="Audit", framework=framework, perimeter=perimeter, folder=domain
        )
        for index in range(rows):
            requirement = RequirementNode.objects.create(
                name=f"Access control {index}",
                description="Access to systems is restricted to authorised users.",
                urn=f"urn:test:fw-{suffix}:req{index}",
                framework=framework,
                assessable=True,
                folder=Folder.get_root_folder(),
            )
            assessment = RequirementAssessment.objects.create(
                compliance_assessment=audit,
                requirement=requirement,
                folder=domain,
                result="compliant",
                observation="Reviewed with the platform team.",
            )
            if not with_backing:
                continue
            control = AppliedControl.objects.create(
                name=f"SSO enforced {index}", ref_id="AC-1", folder=domain
            )
            # Attached to the control, not to the requirement: the indirect
            # side of the question.
            indirect = Evidence.objects.create(
                name=f"SSO config {index}", folder=domain
            )
            EvidenceRevision.objects.create(
                evidence=indirect, version=1, link="https://example.test/sso"
            )
            control.evidences.add(indirect)
            # Attached to the requirement itself, and with nothing behind it.
            direct = Evidence.objects.create(
                name=f"Access review {index}", folder=domain
            )
            assessment.applied_controls.add(control)
            assessment.evidences.add(direct)
        return audit

    def read(self, domain, mode="first"):
        version = read_flow(
            domain,
            {
                "model": "requirement_assessment",
                "mode": mode,
                "limit": 50,
                "include": ["applied_controls", "evidences"],
            },
        )
        instance = start_instance(version)
        assert instance.status == WorkflowInstance.Status.COMPLETED, instance.variables
        output = read_output(instance)
        return output["object"] if mode == "first" else output["results"]

    def test_the_row_carries_the_expectation_and_the_note(self):
        domain = make_domain("Backing expectation")
        self.make_audit(domain)
        row = self.read(domain)
        assert (
            row["requirement"]["description"]
            == "Access to systems is restricted to authorised users."
        )
        assert row["observation"] == "Reviewed with the platform team."

    def test_evidence_reaches_the_row_directly_and_through_a_control(self):
        domain = make_domain("Backing evidence")
        self.make_audit(domain)
        row = self.read(domain)
        assert [e["name"] for e in row["evidences"]] == ["Access review 0"]
        control = row["applied_controls"][0]
        assert (control["ref_id"], control["name"]) == ("AC-1", "SSO enforced 0")
        assert [e["name"] for e in control["evidences"]] == ["SSO config 0"]

    def test_an_evidence_with_nothing_behind_it_says_so(self):
        """An evidence row can exist with no file and no link — the difference
        between a claim and its support."""
        domain = make_domain("Backing empty")
        self.make_audit(domain)
        row = self.read(domain)
        assert row["evidences"][0]["attached"] is False
        assert row["applied_controls"][0]["evidences"][0]["attached"] is True

    def test_a_requirement_with_no_backing_reads_as_empty_not_missing(self):
        domain = make_domain("Backing none")
        self.make_audit(domain, with_backing=False)
        row = self.read(domain)
        assert row["applied_controls"] == []
        assert row["evidences"] == []

    def test_the_relations_are_not_filterable(self):
        """They are computed, so they never become a filter surface — the
        field list is concrete columns only."""
        from automation.workflows.actions import READABLE_MODELS

        readable = READABLE_MODELS["requirement_assessment"].readable_fields()
        assert "applied_controls" not in readable
        assert "evidences" not in readable
        assert "observation" in readable

    def test_more_rows_do_not_cost_more_queries(self):
        """Without the entry's prefetch every row walks its controls, their
        evidences and each one's revisions on its own.

        Measured as the delta between two sizes, not an absolute count: a run
        is an engine, an authorization kernel and a log, and none of that is
        what this is about.
        """
        from django.db import connection
        from django.test.utils import CaptureQueriesContext

        def queries_for(rows):
            domain = make_domain(f"Backing queries {rows}")
            self.make_audit(domain, rows=rows)
            with CaptureQueriesContext(connection) as captured:
                assert len(self.read(domain, mode="list")) == rows
            return len(captured)

        small = queries_for(2)
        large = queries_for(6)
        # Four more rows, each with a control, two evidences and a revision.
        assert large - small <= 2, f"{small} queries for 2 rows, {large} for 6"


@pytest.mark.django_db
class TestOperatorTypeGating:
    def _flow(self, op, value):
        domain = make_domain(f"Domain op gate {op}")
        return read_flow(
            domain,
            {
                "model": "requirement_assessment",
                "filters": {
                    "operator": "and",
                    "conditions": [{"field": "is_scored", "op": op, "value": value}],
                },
            },
        )

    def test_boolean_contains_is_rejected_at_publish_time(self):
        version = self._flow("contains", "tru")
        read_node = version.nodes.get(type=WorkflowNode.Type.ACTION)
        codes = [code for code, _message in validate_read_config(read_node)]
        assert codes == ["action_read_invalid_filters"]

    def test_boolean_eq_still_validates(self):
        version = self._flow("eq", True)
        read_node = version.nodes.get(type=WorkflowNode.Type.ACTION)
        assert validate_read_config(read_node) == []

    def test_boolean_contains_is_rejected_at_run_time(self):
        # Published configs predate the publish gate: the same check must
        # fail loud at execution instead of diverging across databases.
        from core.reads import READABLE_MODELS, ReadError, condition_to_q

        entry = READABLE_MODELS["requirement_assessment"]
        with pytest.raises(ReadError, match="not valid for field"):
            condition_to_q(
                {"field": "is_scored", "op": "contains", "value": "tru"},
                entry,
                {"is_scored"},
            )


@pytest.mark.django_db
class TestPaging:
    def test_offset_walks_past_the_first_page(self):
        domain = make_domain("Paging")
        for index in range(7):
            AppliedControl.objects.create(name=f"AC {index}", folder=domain)
        version = read_flow(
            domain,
            {
                "model": "applied_control",
                "mode": "list",
                "order_by": "name",
                "limit": 3,
            },
        )
        first = read_output(start_instance(version))
        assert [row["name"] for row in first["results"]] == ["AC 0", "AC 1", "AC 2"]
        # count stays unpaged, and next_offset says where to continue
        assert first["count"] == 7
        assert first["offset"] == 0
        assert first["next_offset"] == 3

        version = read_flow(
            domain,
            {
                "model": "applied_control",
                "mode": "list",
                "order_by": "name",
                "limit": 3,
                "offset": 3,
            },
        )
        second = read_output(start_instance(version))
        assert [row["name"] for row in second["results"]] == ["AC 3", "AC 4", "AC 5"]
        assert second["next_offset"] == 6

    def test_the_last_page_reports_no_next_offset(self):
        domain = make_domain("Last page")
        for index in range(4):
            AppliedControl.objects.create(name=f"AC {index}", folder=domain)
        version = read_flow(
            domain,
            {
                "model": "applied_control",
                "mode": "list",
                "order_by": "name",
                "limit": 3,
                "offset": 3,
            },
        )
        output = read_output(start_instance(version))
        assert len(output["results"]) == 1
        assert output["next_offset"] == 0

    def test_the_offset_can_come_from_a_variable(self):
        domain = make_domain("Offset variable")
        for index in range(5):
            AppliedControl.objects.create(name=f"AC {index}", folder=domain)
        version = read_flow(
            domain,
            {
                "model": "applied_control",
                "mode": "list",
                "order_by": "name",
                "limit": 2,
                "offset": "{{page_start}}",
            },
            variables=[
                {
                    "id": str(uuid.uuid4()),
                    "key": "page_start",
                    "type": "number",
                    "default_value": 2,
                }
            ],
        )
        output = read_output(start_instance(version))
        assert [row["name"] for row in output["results"]] == ["AC 2", "AC 3"]

    def test_a_negative_literal_offset_is_refused_at_publish(self):
        from automation.workflows.actions import validate_read_config
        from automation.workflows.models import WorkflowNode

        codes = {
            code
            for code, _ in validate_read_config(
                WorkflowNode(
                    action_config={
                        "type": "read_objects",
                        "model": "applied_control",
                        "offset": -5,
                    }
                )
            )
        }
        assert "action_read_bad_offset" in codes


@pytest.mark.django_db
class TestEntityReadSurface:
    """A sweep must be able to select the third parties it means."""

    def test_active_and_tier_columns_filter_and_order(self):
        from tprm.models import Entity

        domain = make_domain("Vendors")
        Entity.objects.create(
            name="Critical", folder=domain, is_active=True, default_dependency=4
        )
        Entity.objects.create(
            name="Minor", folder=domain, is_active=True, default_dependency=1
        )
        Entity.objects.create(
            name="Retired", folder=domain, is_active=False, default_dependency=4
        )
        version = read_flow(
            domain,
            {
                "model": "entity",
                "mode": "list",
                "order_by": "-default_dependency",
                "filters": {
                    "operator": "and",
                    "conditions": [
                        {"field": "is_active", "op": "eq", "value": True},
                        {"field": "default_dependency", "op": "gte", "value": 3},
                    ],
                },
            },
        )
        output = read_output(start_instance(version))
        assert [row["name"] for row in output["results"]] == ["Critical"]


@pytest.mark.django_db
class TestAggregateMode:
    """Numbers about the matches instead of the matches: the action answers
    one value per aggregate, keyed by alias, through the same scope,
    identity and filters as a row read."""

    def test_answers_numbers_keyed_by_alias(self):
        domain = make_domain("Domain aggregate")
        AppliedControl.objects.create(
            name="a", folder=domain, status="active", priority=1
        )
        AppliedControl.objects.create(
            name="b", folder=domain, status="to_do", priority=3
        )
        version = read_flow(
            domain,
            {
                "model": "applied_control",
                "mode": "aggregate",
                "aggregates": [
                    {"fn": "count"},
                    {"fn": "avg", "field": "priority"},
                    {"fn": "count", "group_by": "status"},
                    {"fn": "max", "field": "priority", "as": "top"},
                ],
            },
        )
        instance = start_instance(version)
        assert instance.status == WorkflowInstance.Status.COMPLETED, instance.variables
        output = read_output(instance)
        assert output["count"] == 2
        assert output["avg_priority"] == 2.0
        assert output["by_status"]["active"] == 1
        assert output["by_status"]["to_do"] == 1
        assert output["by_status"]["deprecated"] == 0
        assert output["top"] == 3
        assert "results" not in output

    def test_scope_and_filters_apply(self):
        parent = make_domain("Parent agg")
        domain = make_domain("Mine agg", parent=parent)
        sub = make_domain("Sub agg", parent=domain)
        AppliedControl.objects.create(name="parent row", folder=parent, status="active")
        AppliedControl.objects.create(name="my row", folder=domain, status="active")
        AppliedControl.objects.create(name="sub row", folder=sub, status="active")
        AppliedControl.objects.create(name="other", folder=domain, status="to_do")
        version = read_flow(
            domain,
            {
                "model": "applied_control",
                "mode": "aggregate",
                "filters": {
                    "operator": "and",
                    "conditions": [{"field": "status", "op": "eq", "value": "active"}],
                },
                "aggregates": [{"fn": "count"}],
            },
        )
        assert read_output(start_instance(version)) == {"count": 2}

    def test_a_computed_value_runs_in_the_worker(self):
        from core.models import (
            ComplianceAssessment,
            Framework,
            Perimeter,
            RequirementAssessment,
            RequirementNode,
        )

        domain = make_domain("Domain progress")
        framework = Framework.objects.create(
            name="FW",
            urn=f"urn:test:fw-{uuid.uuid4().hex[:6]}",
            folder=Folder.get_root_folder(),
        )
        perimeter = Perimeter.objects.create(name="P", folder=domain)
        audit = ComplianceAssessment.objects.create(
            name="Audit", framework=framework, perimeter=perimeter, folder=domain
        )
        for index, status in enumerate(["done", "to_do"]):
            node_row = RequirementNode.objects.create(
                name=f"Req {index}",
                urn=f"{framework.urn}:req{index}",
                framework=framework,
                assessable=True,
                folder=Folder.get_root_folder(),
            )
            RequirementAssessment.objects.create(
                compliance_assessment=audit,
                requirement=node_row,
                folder=domain,
                status=status,
            )
        version = read_flow(
            domain,
            {
                "model": "compliance_assessment",
                "mode": "aggregate",
                "aggregates": [{"fn": "avg", "field": "progress"}],
            },
        )
        assert read_output(start_instance(version)) == {"avg_progress": 50.0}

    def test_the_row_ceiling_fails_the_node_without_retrying(self, settings):
        settings.WORKFLOW_AGGREGATE_MAX_ROWS = 1
        domain = make_domain("Domain ceiling")
        AppliedControl.objects.create(name="a", folder=domain, priority=1)
        AppliedControl.objects.create(name="b", folder=domain, priority=2)
        version = read_flow(
            domain,
            {
                "model": "applied_control",
                "mode": "aggregate",
                "aggregates": [{"fn": "median", "field": "priority"}],
            },
        )
        instance = start_instance(version)
        assert instance.status == WorkflowInstance.Status.FAILED
        assert any(
            "exceed the ceiling" in (log.message or "")
            for log in instance.logs.filter(event_type="error")
        )

    def test_publish_refuses_row_keys_and_bad_aggregates(self):
        from automation.workflows.actions import validate_read_config

        domain = make_domain("Domain agg validation")
        version = read_flow(
            domain,
            {
                "model": "applied_control",
                "mode": "aggregate",
                "limit": 25,
                "aggregates": [{"fn": "avg", "field": "status"}],
            },
        )
        read_node = version.nodes.get(type=WorkflowNode.Type.ACTION)
        codes = [code for code, _m in validate_read_config(read_node)]
        assert codes == ["action_read_invalid_aggregate"] * 2
        assert "action_read_invalid_aggregate" in [
            e["code"] for e in validate_graph(version)
        ]

    def test_a_loop_cannot_page_an_aggregate_read(self):
        from automation.workflows.validation import _validate_loop_read

        node = WorkflowNode(
            loop_config={
                "read": {
                    "model": "applied_control",
                    "mode": "aggregate",
                    "aggregates": [{"fn": "count"}],
                }
            }
        )
        assert [code for code, _m in _validate_loop_read(node)] == ["loop_read_invalid"]

    def test_the_registry_endpoint_describes_kinds_annotations_and_functions(self):
        from rest_framework.test import APIRequestFactory, force_authenticate

        from automation.workflows.views import WorkflowViewSet

        request = APIRequestFactory().get("/workflows/workflows/readable-models/")
        force_authenticate(request, user=publisher_user())
        response = WorkflowViewSet.as_view({"get": "readable_models"})(request)
        assert response.status_code == 200
        entries = {entry["key"]: entry for entry in response.data}
        control = entries["applied_control"]
        assert control["kinds"]["priority"] == "numeric"
        assert control["kinds"]["eta"] == "date"
        assert control["kinds"]["status"] == "text"
        assert control["kinds"]["evidences_count"] == "numeric"
        assert control["annotations"] == ["evidences_count"]
        assert "evidences_count" in control["fields"]
        names = {fn["name"] for fn in control["aggregates"]}
        assert {"count", "avg", "median", "percentile"} <= names
        assert entries["compliance_assessment"]["kinds"]["framework"] == "relation"
        assert "progress" in entries["compliance_assessment"]["computed"]
        assert entries["solution"]["kinds"]["provider_entity"] == "relation"


def grant(user, folder, codenames):
    role = Role.objects.create(name=f"role-{uuid.uuid4()}")
    role.permissions.set(
        Permission.objects.filter(codename__in=[*codenames, "view_folder"])
    )
    assignment = RoleAssignment.objects.create(
        user=user, role=role, folder=folder, is_recursive=True
    )
    assignment.perimeter_folders.add(folder)
    return assignment


@pytest.mark.django_db
class TestSolutionRead:
    def setup_solutions(self):
        from tprm.models import Entity, Solution

        mine = make_domain("Solution domain")
        other = make_domain("Other solution domain")
        provider = Entity.objects.create(name="Provider", folder=mine)
        foreign_provider = Entity.objects.create(name="Foreign", folder=other)
        solution = Solution.objects.create(name="Hosted app", provider_entity=provider)
        other_solution = Solution.objects.create(
            name="Foreign app", provider_entity=foreign_provider
        )
        return mine, other, provider, solution, other_solution

    def test_reads_a_solution_by_id_and_outputs_its_provider_entity_id(self):
        mine, _other, provider, solution, _foreign = self.setup_solutions()
        version = read_flow(
            mine,
            {
                "model": "solution",
                "mode": "first",
                "filters": {
                    "operator": "and",
                    "conditions": [
                        {"field": "id", "op": "eq", "value": str(solution.id)}
                    ],
                },
            },
        )
        output = read_output(start_instance(version))
        assert output["found"] is True
        assert output["object"]["provider_entity"]["id"] == str(provider.id)

    def test_identity_without_view_solution_cannot_read_solutions(self):
        mine, _other, _provider, _solution, _foreign = self.setup_solutions()
        runner = User.objects.create_user(email="nosolution@workflows.test")
        grant(runner, mine, ["add_workflowinstance"])
        version = read_flow(mine, {"model": "solution", "mode": "list"}, run_as=runner)
        instance = start_instance(version)
        assert instance.status != WorkflowInstance.Status.COMPLETED
        assert any(
            "view_solution" in (log.message or "")
            for log in instance.logs.filter(event_type="authorization_denied")
        )

    def test_identity_with_view_solution_only_sees_its_domain(self):
        mine, _other, _provider, solution, foreign = self.setup_solutions()
        runner = User.objects.create_user(email="viewer@workflows.test")
        grant(runner, mine, ["add_workflowinstance", "view_solution"])
        version = read_flow(mine, {"model": "solution", "mode": "list"}, run_as=runner)
        output = read_output(start_instance(version))
        assert [row["id"] for row in output["results"]] == [str(solution.id)]
        assert str(foreign.id) not in {row["id"] for row in output["results"]}
