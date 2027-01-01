"""The tab counts of an object's page, in one request.

A viewset that declares `usage_relations` serves `GET <object>/usage/`: for each
related model, how many objects linked to this one the user may view. Each
count must be the one the matching tab's list reports, for every kind of user.

Two things keep that true. A relation may only point to a list that adds no
rule of its own, which is checked on the source of every such list. And the
counts are compared with the lists on the demo dataset, relation by relation.
"""

import ast
import inspect
import textwrap

import pytest
from django.apps import apps
from django.db import transaction
from django.urls import URLResolver, get_resolver, reverse
from rest_framework.test import APIClient

from core import demo
from core.views import BaseModelViewSet, GroupByMixin
from iam.models import User, UserGroup

DOMAIN = "Usage counts test"
# How many objects of each model are compared: those with the most links.
SAMPLE = 3


def routed_viewsets() -> dict:
    """Each model's list URL and viewset, from the routes."""
    found = {}

    def walk(patterns, namespace=""):
        for pattern in patterns:
            if isinstance(pattern, URLResolver):
                inner = pattern.namespace
                walk(
                    pattern.url_patterns,
                    f"{namespace}{inner}:" if inner else namespace,
                )
                continue
            cls = getattr(pattern.callback, "cls", None)
            model = getattr(cls, "model", None)
            actions = getattr(pattern.callback, "actions", None) or {}
            if model is not None and actions.get("get") == "list":
                found.setdefault(model, (reverse(f"{namespace}{pattern.name}"), cls))

    walk(get_resolver().url_patterns)
    return found


ROUTES = routed_viewsets()
WITH_USAGE = sorted(
    (cls for _, cls in ROUTES.values() if cls.usage_relations),
    key=lambda cls: cls.__name__,
)


def client_of(user):
    client = APIClient()
    client.force_authenticate(user)
    return client


@pytest.fixture(scope="module")
def seeded(django_db_setup, django_db_blocker):
    with django_db_blocker.unblock(), transaction.atomic():
        ctx = demo.seed(domain_name=DOMAIN, out=lambda _: None, err=pytest.fail)
        clients = {"administrator": client_of(User.objects.create_superuser("u@a.io"))}
        for who, group in (("analyst", "BI-UG-ANA"), ("auditee", "BI-UG-ADE")):
            user = User.objects.create_user(f"{who}@usage.io")
            user.user_groups.add(UserGroup.objects.get(folder=ctx.domain, name=group))
            clients[who] = client_of(user)
        yield ctx, clients
        transaction.set_rollback(True)


def most_linked(cls, folders) -> list:
    """The objects of the viewset's model that have the most linked objects."""
    scored = []
    for obj in cls.model.objects.all()[:200]:
        folder_id = getattr(obj, "folder_id", None)
        if folder_id is not None and folder_id not in folders and obj.pk not in folders:
            continue
        links = sum(
            apps.get_model(label).objects.filter(**{field: obj}).count()
            for label, field in cls.usage_relations
        )
        scored.append((links, str(obj.pk), obj))
    scored.sort(key=lambda row: (-row[0], row[1]))
    return [obj for _, _, obj in scored[:SAMPLE]]


def test_some_viewsets_declare_their_tabs():
    assert len(WITH_USAGE) >= 14


# The methods that decide what a list returns, and the calls that change its rows.
LIST_METHODS = ("get_queryset", "filter_queryset", "list", "paginate_queryset")
ROW_CALLS = {"filter", "exclude", "none", "union", "intersection", "difference"}
# Grouping only narrows a list on a `group_<name>` parameter, which no tab sends.
BASE = set(BaseModelViewSet.__mro__) | {GroupByMixin}


def starts_from_a_manager(node) -> bool:
    """A call chain rooted in `<Model>.objects`: a subquery, not the list."""
    while True:
        if isinstance(node, ast.Call):
            node = node.func
        elif isinstance(node, ast.Attribute):
            if node.attr == "objects":
                return True
            node = node.value
        else:
            return False


def own_rules(function) -> list[str]:
    """What an override does beyond decorating the base method's result."""
    tree = ast.parse(textwrap.dedent(inspect.getsource(function)))
    found = set()
    starts_from_base = False
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
            receiver = node.func.value
            if (
                node.func.attr == function.__name__
                and isinstance(receiver, ast.Call)
                and getattr(receiver.func, "id", "") == "super"
            ):
                starts_from_base = True
            if node.func.attr in ROW_CALLS and not starts_from_a_manager(receiver):
                found.add(f"calls {node.func.attr}() on the list itself")
        if isinstance(node, ast.BinOp) and isinstance(node.op, (ast.BitOr, ast.BitAnd)):
            found.add("combines querysets")
    if not starts_from_base:
        found.add("does not start from the base method")
    return sorted(found)


def rules_of_its_own(cls) -> list[str]:
    """Why the list of `cls` may differ from "what the user may view, filtered
    on the relation": permission classes other than the base ones, and every
    override of a list method that does more than add joins, prefetches or
    annotations to the base queryset."""
    reasons = []
    if set(cls.permission_classes) != set(BaseModelViewSet.permission_classes):
        reasons.append(f"{cls.__name__} has permission classes of its own")
    for klass in cls.__mro__:
        if klass in BASE:
            continue
        for name in LIST_METHODS:
            if name not in vars(klass):
                continue
            if name in ("filter_queryset", "paginate_queryset"):
                reasons.append(f"{klass.__name__}.{name} is overridden")
            else:
                reasons += [
                    f"{klass.__name__}.{name} {rule}"
                    for rule in own_rules(vars(klass)[name])
                ]
    return reasons


@pytest.mark.parametrize("cls", WITH_USAGE, ids=lambda cls: cls.__name__)
def test_counted_lists_add_no_rule_of_their_own(cls):
    """A count is taken as "objects the user may view, linked to this one". A
    list that widens that (published documents), narrows it, or drops a filter
    (a field hidden from a respondent) would report another number, and one with
    permission classes of its own (a feature that is off) may refuse to answer
    at all. The count could reveal what the list hides: such a list is not to be
    counted here, its tab asks it directly."""
    for label, _ in cls.usage_relations:
        _, related = ROUTES[apps.get_model(label)]
        assert not rules_of_its_own(related), (
            f"{label} cannot be in {cls.__name__}.usage_relations: "
            f"{rules_of_its_own(related)}"
        )


@pytest.mark.parametrize(
    "label",
    [
        "core.RequirementAssessment",
        "core.ComplianceAssessment",
        "doc_management.DocumentContainer",
        "core.Threat",
        "resilience.DoraIncidentReport",
    ],
)
def test_lists_with_rules_of_their_own_are_recognised(label):
    """The check above must see the lists known to add a rule."""
    _, related = ROUTES[apps.get_model(label)]
    assert rules_of_its_own(related)
    assert not any(label in dict(cls.usage_relations) for cls in WITH_USAGE)


@pytest.mark.parametrize("cls", WITH_USAGE, ids=lambda cls: cls.__name__)
def test_declared_relations_are_served_as_lists(cls):
    """Every declared relation names a model with a list the page can show, and
    a field that list filters on."""
    for label, field in cls.usage_relations:
        model = apps.get_model(label)
        assert model in ROUTES, label
        related = model._meta.get_field(field).related_model
        assert issubclass(cls.model, related) or issubclass(related, cls.model)
    keys = [apps.get_model(label)._meta.model_name for label, _ in cls.usage_relations]
    assert len(keys) == len(set(keys)), "two relations would share one key"


@pytest.mark.django_db
class TestCountsAreThoseOfTheLists:
    @pytest.mark.parametrize("cls", WITH_USAGE, ids=lambda cls: cls.__name__)
    def test_each_count_is_the_one_its_tab_list_reports(self, seeded, cls):
        ctx, clients = seeded
        url, _ = next(route for model, route in ROUTES.items() if route[1] is cls)
        folders = {getattr(f, "pk", f) for f in ctx.folders()}
        compared = 0
        for obj in most_linked(cls, folders):
            for who, client in clients.items():
                res = client.get(f"{url}{obj.pk}/usage/")
                if res.status_code == 404:
                    continue  # this user cannot see the object itself
                assert res.status_code == 200, (who, res.content)
                counts = res.json()
                for label, field in cls.usage_relations:
                    model = apps.get_model(label)
                    listed = client.get(f"{ROUTES[model][0]}?{field}={obj.pk}&limit=1")
                    key = model._meta.model_name
                    if listed.status_code == 200:
                        assert counts[key] == listed.json()["count"], (who, label, obj)
                        compared += 1
                    else:
                        # No access to that list: nothing of it may be counted.
                        assert counts[key] == 0, (who, label, listed.status_code)
        assert compared, f"the demo holds no {cls.model.__name__} to compare"

    def test_the_demo_exercises_real_counts(self, seeded):
        """Guard against a vacuous comparison: links must exist to be counted."""
        ctx, clients = seeded
        folders = {getattr(f, "pk", f) for f in ctx.folders()}
        nonzero = 0
        for cls in WITH_USAGE:
            url, _ = next(route for model, route in ROUTES.items() if route[1] is cls)
            for obj in most_linked(cls, folders)[:1]:
                res = clients["administrator"].get(f"{url}{obj.pk}/usage/")
                nonzero += sum(1 for value in res.json().values() if value)
        assert nonzero >= 20, nonzero

    def test_a_model_without_declared_tabs_has_no_usage(self, seeded):
        _, clients = seeded
        from core.models import EvidenceRevision

        revision = EvidenceRevision.objects.first()
        res = clients["administrator"].get(
            f"/api/evidence-revisions/{revision.pk}/usage/"
        )
        assert res.status_code == 404
