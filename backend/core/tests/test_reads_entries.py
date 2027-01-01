"""Integrity of the readable-models registry. Every entry is a contract
between a consumer and the database; these tests hold each one to the rules
in ReadEntry's docstring so a new entry cannot quietly break them."""

import dataclasses

import pytest
from django.contrib.auth.models import Permission
from django.db.models import IntegerField, Q
from django.db.models.fields.related import ForeignObjectRel
from iam.models import RoleAssignment

from core.reads import BASE_READ_FIELDS, READABLE_MODELS, ReadEntry, get_model_field

ENTRIES = sorted(READABLE_MODELS.items())


def follow(model, path):
    """The field at the end of a ``__`` path, or None when a segment does
    not exist. Reverse relations count: prefetches walk them."""
    field = None
    for segment in path.split("__"):
        try:
            field = model._meta.get_field(segment)
        except Exception:  # noqa: BLE001 - FieldDoesNotExist and friends
            return None
        model = field.related_model
        if model is None:
            return None
    return field


@pytest.mark.parametrize("key, entry", ENTRIES)
class TestEveryEntry:
    def test_keys_are_snake_case_model_names(self, key, entry):
        assert key == key.lower() and " " not in key

    def test_fields_are_concrete_columns_of_the_model(self, key, entry):
        for name in entry.fields:
            assert "__" not in name, f"{key}.{name} tunnels into another object"
            assert get_model_field(entry.model, name) is not None, f"{key}.{name}"

    def test_readable_fields_keep_the_base_columns_the_model_has(self, key, entry):
        readable = entry.readable_fields()
        columns = {f.name for f in entry.model._meta.concrete_fields}
        for base in BASE_READ_FIELDS:
            assert (base in readable) == (base in columns), f"{key}.{base}"
        tail = len(entry.fields) + len(entry.annotations)
        assert readable[-tail:] == entry.fields + list(entry.annotations)
        assert len(readable) == len(set(readable)), f"{key} lists a column twice"

    def test_annotations_are_not_columns_and_declare_a_kind(self, key, entry):
        from core.reads import KINDS, Annotation

        for name, annotation in entry.annotations.items():
            assert isinstance(annotation, Annotation), f"{key}.{name}"
            assert annotation.kind in KINDS, f"{key}.{name}"
            assert get_model_field(entry.model, name) is None, (
                f"{key}.{name} shadows a column"
            )
            assert name not in entry.fields and name not in entry.computed, (
                f"{key}.{name}"
            )

    def test_the_model_is_folder_scoped(self, key, entry):
        # Raises for a model permissions cannot place in a folder.
        assert RoleAssignment.get_iam_folder_field(entry.model), key

    def test_optional_values_do_not_shadow_always_on_ones(self, key, entry):
        assert not set(entry.optional_computed) & set(entry.computed), key

    def test_computed_values_are_callables(self, key, entry):
        for name, resolve in {**entry.computed, **entry.optional_computed}.items():
            assert callable(resolve), f"{key}.{name}"

    def test_relation_paths_resolve(self, key, entry):
        for path in entry.select_related:
            field = follow(entry.model, path)
            assert field is not None and not isinstance(field, ForeignObjectRel), (
                f"{key}: select_related {path!r}"
            )
        for path in entry.prefetch_related:
            assert follow(entry.model, path) is not None, f"{key}: prefetch {path!r}"

    def test_scoped_prefetch_paths_resolve_to_the_declared_model(self, key, entry):
        for name, group in entry.prefetch_scoped.items():
            assert name in entry.computed or name in entry.optional_computed, (
                f"{key}: prefetch_scoped {name!r} is keyed by no computed value"
            )
            for path, model in group.items():
                field = follow(entry.model, path)
                assert field is not None, f"{key}: prefetch_scoped {path!r}"
                assert field.related_model is model, f"{key}: {path!r} is not {model}"
                parent = path.rpartition("__")[0]
                assert not parent or parent in group, (
                    f"{key}: {path!r} nests under an undeclared parent"
                )

    def test_unrated_sentinels_are_integer_columns(self, key, entry):
        for name in entry.skip_unrated:
            field = get_model_field(entry.model, name)
            assert isinstance(field, IntegerField), f"{key}.{name}"
            assert name in entry.fields, f"{key}.{name} is guarded but not readable"

    def test_base_filter_is_a_q_or_absent(self, key, entry):
        assert entry.base_filter is None or isinstance(entry.base_filter, Q)

    def test_categorical_fields_never_hold_free_text(self, key, entry):
        """A derived metric groups only by these, and its value is visible
        without read rights on the rows: a key must name a category, never
        row content."""
        categorical = entry.categorical_fields()
        assert set(categorical) <= set(entry.readable_fields()), key
        for name in ("id", "name", "description", "ref_id", "link"):
            assert name not in categorical, f"{key}.{name}"
        assert not set(categorical) & set(entry.annotations), key


@pytest.mark.django_db
class TestEveryEntryWithDatabase:
    @pytest.mark.parametrize("key, entry", ENTRIES)
    def test_the_model_has_a_view_permission(self, key, entry):
        codename = f"view_{entry.model._meta.model_name}"
        assert Permission.objects.filter(codename=codename).exists(), codename


class TestReadEntry:
    def test_is_frozen(self):
        entry = READABLE_MODELS["applied_control"]
        with pytest.raises(dataclasses.FrozenInstanceError):
            entry.fields = []

    def test_models_are_distinct_across_entries(self):
        models = [entry.model for _key, entry in ENTRIES]
        assert len(models) == len(set(models))

    def test_nameless_models_drop_name_from_the_base_columns(self):
        for key in ("requirement_assessment", "validation_flow", "task_node"):
            readable = READABLE_MODELS[key].readable_fields()
            assert "name" not in readable, key
            assert {"id", "created_at", "updated_at"} <= set(readable), key

    def test_categorical_fields_are_choices_booleans_and_relations(self):
        assert READABLE_MODELS["applied_control"].categorical_fields() == [
            "status",
            "priority",
        ]
        assert {"framework", "perimeter", "status"} <= set(
            READABLE_MODELS["compliance_assessment"].categorical_fields()
        )
        assert "is_active" in READABLE_MODELS["entity"].categorical_fields()

    def test_a_fresh_entry_defaults_to_nothing_extra(self):
        from core.models import AppliedControl

        entry = ReadEntry(model=AppliedControl, fields=["status"])
        assert entry.computed == {} and entry.optional_computed == {}
        assert entry.prefetch_scoped == {} and entry.base_filter is None
        assert entry.skip_unrated == frozenset()
        assert entry.select_related == [] and entry.prefetch_related == []
        assert entry.readable_fields() == [*BASE_READ_FIELDS, "status"]


@pytest.mark.django_db
def test_quick_form_subject_is_identity_without_label():
    from django.contrib.contenttypes.models import ContentType

    from core.models import QuickForm, QuickFormResponse
    from iam.models import Folder
    from tprm.models import Entity

    entry = READABLE_MODELS["quick_form_response"]
    folder = Folder.get_root_folder()
    entity = Entity.objects.create(name="Acme", folder=folder)
    form = QuickForm.objects.create(name="Form", folder=folder)
    response = QuickFormResponse.objects.create(
        name="r",
        quick_form=form,
        folder=folder,
        subject_content_type=ContentType.objects.get_for_model(entity),
        subject_object_id=entity.pk,
    )
    assert entry.computed["subject"](response) == {
        "id": str(entity.id),
        "model": "entity",
    }
    response.subject_content_type_id = None
    response.subject_object_id = None
    assert entry.computed["subject"](response) is None


@pytest.mark.django_db
class TestRequirementAssignmentEntry:
    def setup_assignment(self):
        from core.models import (
            Actor,
            ComplianceAssessment,
            Framework,
            Perimeter,
            RequirementAssignment,
            Team,
        )
        from iam.models import Folder, User
        from tprm.models import Entity, Representative

        domain = Folder.objects.create(
            name="Assignment domain",
            parent_folder=Folder.get_root_folder(),
            content_type=Folder.ContentType.DOMAIN,
        )
        framework = Framework.objects.create(
            name="Assigned", urn="urn:test:risk:framework:assigned", folder=domain
        )
        perimeter = Perimeter.objects.create(name="Perimeter", folder=domain)
        audit = ComplianceAssessment.objects.create(
            name="Audit", framework=framework, perimeter=perimeter, folder=domain
        )
        direct = User.objects.create_user(email="direct@example.com")
        leader = User.objects.create_user(email="leader@example.com")
        member = User.objects.create_user(email="member@example.com")
        rep_user = User.objects.create_user(email="rep@example.com")
        User.objects.create_user(email="bystander@example.com")
        team = Team.objects.create(name="Team", leader=leader)
        team.members.add(member)
        entity = Entity.objects.create(name="Vendor")
        Representative.objects.create(
            entity=entity, email="rep@example.com", user=rep_user
        )
        Representative.objects.create(entity=entity, email="noaccount@example.com")
        assignment = RequirementAssignment.objects.create(
            compliance_assessment=audit, folder=domain
        )
        assignment.actor.set(
            [
                Actor.objects.get(user=direct),
                Actor.objects.get(team=team),
                Actor.objects.get(entity=entity),
            ]
        )
        return domain

    def read(self, domain, viewable=None):
        from core.reads import (
            ReadScope,
            accessible_folder_ids,
            build_queryset,
            subtree_folder_ids,
        )

        scope = ReadScope(
            folder_ids=subtree_folder_ids(domain),
            viewable=viewable,
            related_folder_ids=accessible_folder_ids(domain),
        )
        config = {"model": "requirement_assignment", "include": ["users"]}
        entry, _fields, queryset = build_queryset(config, scope)
        row = queryset.get()
        return {name: resolve(row) for name, resolve in entry.computed.items()} | {
            "users": entry.optional_computed["users"](row)
        }

    def test_framework_and_audit_folder_come_from_the_audit(self):
        domain = self.setup_assignment()
        row = self.read(domain)
        assert row["framework"]["urn"] == "urn:test:risk:framework:assigned"
        assert row["audit_folder"] == str(domain.id)

    def test_users_resolve_users_teams_and_entity_representatives(self):
        domain = self.setup_assignment()
        emails = sorted(user["email"] for user in self.read(domain)["users"])
        assert emails == [
            "direct@example.com",
            "leader@example.com",
            "member@example.com",
            "rep@example.com",
        ]

    def test_users_the_identity_cannot_view_are_left_out(self):
        from iam.models import User

        domain = self.setup_assignment()

        def viewable(model):
            queryset = model.objects.all()
            if model is User:
                queryset = queryset.exclude(email="leader@example.com")
            return queryset.values_list("id", flat=True)

        emails = {user["email"] for user in self.read(domain, viewable)["users"]}
        assert "leader@example.com" not in emails
        assert "member@example.com" in emails


@pytest.mark.django_db
class TestSolutionEntry:
    def setup_domain(self, name):
        from iam.models import Folder
        from tprm.models import Entity, Solution

        domain = Folder.objects.create(
            name=name,
            parent_folder=Folder.get_root_folder(),
            content_type=Folder.ContentType.DOMAIN,
        )
        provider = Entity.objects.create(name=f"{name} provider", folder=domain)
        solution = Solution.objects.create(
            name=f"{name} solution", provider_entity=provider
        )
        return domain, provider, solution

    def read(self, domain, filters=None):
        from core.reads import (
            ReadScope,
            build_queryset,
            serialize_row,
            subtree_folder_ids,
        )

        config = {"model": "solution", "filters": filters or {}}
        scope = ReadScope(folder_ids=subtree_folder_ids(domain))
        _entry, fields, queryset = build_queryset(config, scope)
        return [serialize_row(obj, fields) for obj in queryset]

    def test_a_solution_is_scoped_by_its_provider(self):
        domain, provider, solution = self.setup_domain("Mine")
        self.setup_domain("Other")
        rows = self.read(domain)
        assert [row["id"] for row in rows] == [str(solution.id)]
        assert rows[0]["provider_entity"] == {
            "id": str(provider.id),
            "str": str(provider),
        }

    def test_filters_on_the_provider(self):
        from tprm.models import Entity, Solution

        domain, provider, solution = self.setup_domain("Mine")
        second = Entity.objects.create(name="Second provider", folder=domain)
        Solution.objects.create(name="Second solution", provider_entity=second)
        rows = self.read(
            domain,
            {
                "operator": "and",
                "conditions": [
                    {"field": "provider_entity", "op": "eq", "value": str(provider.id)}
                ],
            },
        )
        assert [row["id"] for row in rows] == [str(solution.id)]

    def test_providers_are_loaded_with_the_rows(self):
        from django.db import connection
        from django.test.utils import CaptureQueriesContext
        from tprm.models import Entity, Solution

        domain, _provider, _solution = self.setup_domain("Mine")
        with CaptureQueriesContext(connection) as one:
            assert len(self.read(domain)) == 1
        for index in range(3):
            extra = Entity.objects.create(name=f"Provider {index}", folder=domain)
            Solution.objects.create(name=f"Solution {index}", provider_entity=extra)
        with CaptureQueriesContext(connection) as many:
            assert len(self.read(domain)) == 4
        assert len(many) == len(one)
