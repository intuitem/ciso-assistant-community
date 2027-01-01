"""Where projects stand on security, as one reader may see it. The figures of the
overview and the project list's filter share these rules, so that they agree."""

import uuid
from collections import Counter, defaultdict
from datetime import date, timedelta

from django.contrib.contenttypes.models import ContentType
from django.db.models import Case, Exists, OuterRef, Q, Subquery, Value, When

from core.helpers import FINDING_CLOSED_STATUSES
from core.models import (
    Asset,
    ComplianceAssessment,
    Finding,
    FindingsAssessment,
    PresetJourney,
    PresetJourneyStep,
    ProducedObjectLink,
    RequirementAssessment,
    RiskAssessment,
    RiskScenario,
    Severity,
    Terminology,
    ValidationFlow,
)
from core.utils import get_respondent_scoped_folder_ids
from iam.models import Folder, RoleAssignment
from pmbok.models import Project

StepStatus = PresetJourneyStep.Status
OPEN_STEPS = (StepStatus.NOT_STARTED, StepStatus.IN_PROGRESS)
CLOSED_PROJECTS = ("closed", "cancelled")
LIVE_STAGES = ("active", "phasing_out")
# The shipped tiers that ask for a sign-off, for projects whose steps are not there yet.
SIGN_OFF_TIERS = ("critical", "important")
PROGRESS = ("not_started", "in_progress", "waiting", "done")
# What a project calls for, most urgent first. Each has one at most: none when the
# reader's access does not tell.
SITUATIONS = ("act_now", "to_decide", "at_risk", "on_track")
DUE_SOON = timedelta(days=30)


def _rules(user) -> dict[str, Q]:
    """What each status means, on a queryset from `_annotated`. A project whose asset
    or steps the user may not view has none of the statuses that would tell."""
    asset_seen = Q(main_asset__in=RoleAssignment.get_viewable_object_ids(user, Asset))
    asset_hidden = Q(main_asset__isnull=False) & ~asset_seen
    # Without the right on the domain, "no steps" would be a guess.
    steps_seen = Q(
        folder__in=RoleAssignment.get_allowed_folder_ids(user, ("view", PresetJourney))
    ) & (
        Q(current_journey__isnull=True)
        | Q(
            current_journey__in=RoleAssignment.get_viewable_object_ids(
                user, PresetJourney
            )
        )
    )
    known = steps_seen & ~asset_hidden
    waiting = Q(has_waiting=True)
    return {
        # Not an empty Q, which "or" drops.
        "open": Q(pk__isnull=False),
        "not_qualified": Q(main_asset__isnull=True)
        | (asset_seen & Q(main_asset__security_tier__isnull=True)),
        "not_started": known
        & Q(main_asset__security_tier__isnull=False, has_started=False)
        & (Q(has_open=True) | Q(current_journey__isnull=True))
        & ~waiting,
        "in_progress": known & Q(has_started=True, has_open=True) & ~waiting,
        "waiting": known & waiting,
        # Steps that all turned out not applicable are done too.
        "done": known & Q(current_journey__isnull=False, has_open=False),
        "live_without_sign_off": known
        & Q(main_asset__lifecycle_stage__name__in=LIVE_STAGES)
        & (
            Q(has_open_gate=True)
            | Q(
                current_journey__isnull=True,
                main_asset__security_tier__name__in=SIGN_OFF_TIERS,
            )
        ),
        "tier_not_visible": asset_hidden,
    }


def _annotated(projects):
    """Open projects, with what the rules read on their current journey."""
    steps = PresetJourneyStep.objects.filter(journey=OuterRef("current_journey"))
    open_gates = steps.filter(kind=PresetJourneyStep.Kind.GATE, status__in=OPEN_STEPS)
    return (
        projects.filter(kind=Project.Kind.PROJECT)
        .exclude(status__name__in=CLOSED_PROJECTS)
        .annotate(
            current_journey=Subquery(
                PresetJourney.objects.filter(project=OuterRef("pk"))
                .order_by("-applied_at")
                .values("pk")[:1]
            )
        )
        .annotate(
            has_started=Exists(
                steps.exclude(
                    status__in=(StepStatus.NOT_STARTED, StepStatus.NOT_APPLICABLE)
                )
            ),
            has_open=Exists(steps.filter(status__in=OPEN_STEPS)),
            has_open_gate=Exists(open_gates),
            has_waiting=Exists(
                open_gates.filter(
                    validation_flow__status=ValidationFlow.Status.SUBMITTED
                )
            ),
        )
    )


def _by_rule(statuses, user) -> Q:
    """In any of `statuses`, but the situations; an unknown one matches nothing."""
    rules = _rules(user)
    wanted = Q(pk__in=[])
    for status in statuses:
        wanted |= rules.get(status, Q(pk__in=[]))
    # As a subquery: the annotations stay out of the list's own query.
    return Q(pk__in=_annotated(Project.objects.all()).filter(wanted).values("pk"))


def filter_by_status(projects, statuses, user):
    """The projects in any of `statuses`."""
    matching = _by_rule(statuses, user)
    if situations := set(statuses) & set(SITUATIONS):
        matching |= Q(
            pk__in=[
                row["id"]
                for row in _situations(projects, user)
                if row["situation"] in situations
            ]
        )
    return projects.filter(matching)


def sign_off(steps, viewable_flows) -> dict | None:
    """The sign-off a journey waits for, else the last one given. Only its status when
    the request is out of the reader's sight."""
    gates = [
        step
        for step in steps
        if step.kind == PresetJourneyStep.Kind.GATE
        and step.status != StepStatus.NOT_APPLICABLE
    ]
    if not gates:
        return None

    def is_waiting(gate):
        flow = gate.validation_flow
        return flow and flow.status == ValidationFlow.Status.SUBMITTED

    still_open = [gate for gate in gates if gate.status in OPEN_STEPS]
    gate = next(filter(is_waiting, still_open), None) or (still_open or gates[-1:])[0]
    if gate.status == StepStatus.SKIPPED:
        return {"status": "skipped"}
    flow = gate.validation_flow
    if flow is None:
        done = gate.status == StepStatus.DONE
        return {"status": "accepted" if done else "not_requested"}
    if flow.status != ValidationFlow.Status.SUBMITTED or flow.pk not in viewable_flows:
        return {"status": flow.status}
    # Sent again after changes were requested: the wait starts over.
    sent = [e.created_at for e in flow.events.all() if e.event_type == flow.status]
    return {
        "status": flow.status,
        "approvers": flow.current_approvers,
        "since": max(sent, default=flow.created_at),
    }


SIGN_OFF_PREFETCH = (
    "journeys__steps__validation_flow__events",
    "journeys__steps__validation_flow__stages__approvers__user",
    "journeys__steps__validation_flow__stages__approvers__team",
)


def _first_of(rules, statuses):
    return Case(
        *(When(rules[status], then=Value(status)) for status in statuses),
        default=Value(""),
    )


def _linked_work(journeys, user) -> dict[type, dict]:
    """{model: {project: {assessment: its step is done}}}, for the assessments linked
    to the steps that `user` may view."""
    found = {
        model: defaultdict(dict)
        for model in (ComplianceAssessment, RiskAssessment, FindingsAssessment)
    }
    by_type = {ContentType.objects.get_for_model(m).pk: m for m in found}
    by_url = {
        "compliance-assessments": ComplianceAssessment,
        "risk-assessments": RiskAssessment,
        "findings-assessments": FindingsAssessment,
    }
    steps = {
        step.pk: (project, step)
        for project, journey in journeys.items()
        for step in journey.steps.all()
        if step.status != StepStatus.NOT_APPLICABLE
    }

    def add(model, project, target, step):
        work = found[model][project]
        work[target] = work.get(target, False) or step.status == StepStatus.DONE

    for source, content_type, target in ProducedObjectLink.objects.filter(
        source_content_type=ContentType.objects.get_for_model(PresetJourneyStep),
        source_object_id__in=steps,
        content_type__in=by_type,
    ).values_list("source_object_id", "content_type", "object_id"):
        project, step = steps[source]
        add(by_type[content_type], project, target, step)
    for project, step in steps.values():
        if step.target_ref and (model := by_url.get(step.target_model)):
            try:
                add(model, project, uuid.UUID(step.target_ref), step)
            except ValueError:
                continue
    for model, by_project in found.items():
        viewable = set(
            model.objects.filter(
                pk__in={pk for work in by_project.values() for pk in work}
            )
            .filter(pk__in=RoleAssignment.get_viewable_object_ids(user, model))
            .exclude(status=model.Status.DEPRECATED)
            .values_list("pk", flat=True)
        )
        for project, work in by_project.items():
            by_project[project] = {k: v for k, v in work.items() if k in viewable}
    return found


def _open_issues(work, user) -> dict:
    """{project: issues}: serious findings still open, and risks above the tolerance of
    their assessment that nobody accepted. "None" is only said of work that was done."""
    findings, risks = Counter(), Counter()
    # Those with a result to tell, and those without a tolerance to compare with. One
    # without a finding yet says nothing, unless its step is done.
    told, untold = set(), set()
    pentests = {pk for linked in work[FindingsAssessment].values() for pk in linked}
    for pk, severity, status in (
        Finding.objects.filter(findings_assessment__in=pentests)
        .filter(pk__in=RoleAssignment.get_viewable_object_ids(user, Finding))
        .values_list("findings_assessment", "severity", "status")
    ):
        told.add(pk)
        findings[pk] += (
            severity >= Severity.HIGH and status not in FINDING_CLOSED_STATUSES
        )
    assessments = {pk for linked in work[RiskAssessment].values() for pk in linked}
    for pk, tolerance, level, treatment in (
        RiskScenario.objects.filter(
            risk_assessment__in=assessments, current_level__gte=0
        )
        .filter(pk__in=RoleAssignment.get_viewable_object_ids(user, RiskScenario))
        .values_list(
            "risk_assessment",
            "risk_assessment__risk_tolerance",
            "current_level",
            "treatment",
        )
    ):
        if tolerance < 0:
            untold.add(pk)
            continue
        told.add(pk)
        risks[pk] += level > tolerance and treatment != "accept"

    issues = {}
    for project in {*work[FindingsAssessment], *work[RiskAssessment]}:
        pentests = work[FindingsAssessment].get(project, {})
        assessments = work[RiskAssessment].get(project, {})
        issues[project] = {
            "findings": sum(findings[pk] for pk in pentests),
            "risks": sum(risks[pk] for pk in assessments),
            "assessed": any(done or pk in told for pk, done in pentests.items())
            or any(pk in told for pk in assessments),
            "no_tolerance": any(pk in untold for pk in assessments),
        }
    return issues


NO_ISSUES = {"findings": 0, "risks": 0, "assessed": False, "no_tolerance": False}


def _situations(projects, user) -> list[dict]:
    """The open projects of `projects`, most urgent first."""
    rules = _rules(user)
    projects = list(
        _annotated(projects)
        .order_by("name")
        .annotate(
            no_tier=_first_of(rules, ("tier_not_visible", "not_qualified")),
            progress_status=_first_of(rules, PROGRESS),
            unsigned=_first_of(rules, ("live_without_sign_off",)),
        )
        .select_related("main_asset__security_tier", "main_asset__lifecycle_stage")
        .prefetch_related("journeys__steps__validation_flow")
    )
    journeys = {
        project.pk: project.journeys.all()[0]
        for project in projects
        # Told apart by the rules: a hidden journey gives no progress.
        if project.progress_status and project.journeys.all()
    }
    work = _linked_work(journeys, user)
    all_issues = _open_issues(work, user)
    today = date.today()
    rows = []
    for project in projects:
        issues = all_issues.get(project.pk, NO_ISSUES)
        journey = journeys.get(project.pk)
        left = (
            sum(step.status in OPEN_STEPS for step in journey.steps.all())
            if journey
            else None
        )
        situation, reasons = _judge(project, issues, left, today)
        rows.append(
            {
                "id": project.pk,
                "project": project,
                "journey": journey,
                "situation": situation,
                "reasons": reasons,
                "issues": issues,
                "audits": set(work[ComplianceAssessment].get(project.pk, ())),
            }
        )

    def urgency(row):
        tier = _tier_of(row["project"])
        return (
            SITUATIONS.index(row["situation"]) if row["situation"] else len(SITUATIONS),
            tier.order if tier else float("inf"),
            row["project"].eta or date.max,
        )

    return sorted(rows, key=urgency)


def _tier_of(project):
    if project.no_tier or project.main_asset is None:
        return None
    return project.main_asset.security_tier


def _judge(project, issues, left, today) -> tuple[str | None, list[dict]]:
    """The situation of a project, and why. `left` is its number of open steps, None
    before they start."""
    if project.no_tier == "tier_not_visible":
        return None, []
    if project.no_tier == "not_qualified":
        return "to_decide", [{"code": "not_qualified"}]
    if not project.progress_status:
        return None, []
    waiting = project.progress_status == "waiting"
    stage = project.main_asset and project.main_asset.lifecycle_stage
    is_live = stage is not None and stage.name in LIVE_STAGES
    serious = is_live and (issues["findings"] or issues["risks"])
    if project.unsigned or serious:
        return "act_now", [
            {"code": code}
            for code, applies in (
                ("live_without_sign_off", project.unsigned),
                ("live_with_issues", serious),
                ("approval_waiting", waiting),
            )
            if applies
        ]
    if waiting:
        return "to_decide", [{"code": "approval_waiting"}]
    if left == 0:
        return "on_track", [{"code": "all_steps_done"}]
    steps = {"code": "not_started"} if left is None else {"code": "left", "count": left}
    if project.eta and project.eta <= today + DUE_SOON:
        due = {"code": "due", "days": (project.eta - today).days}
        return "at_risk", [due, steps]
    return "on_track", [steps]


def _compliance(rows, user) -> dict:
    """{project: compliance} over the audits linked to its steps and those about its
    main asset: compliant requirements among the applicable ones. A project without an
    audit is left out; one with no audit listed may have some, out of sight."""
    audits = {row["id"]: set(row["audits"]) for row in rows}
    by_asset = defaultdict(list)
    for row in rows:
        project = row["project"]
        if project.main_asset_id and project.no_tier != "tier_not_visible":
            by_asset[project.main_asset_id].append(project.pk)
    for audit, asset in (
        ComplianceAssessment.assets.through.objects.filter(asset__in=by_asset)
        .filter(
            complianceassessment__in=RoleAssignment.get_viewable_object_ids(
                user, ComplianceAssessment
            )
        )
        .exclude(complianceassessment__status=ComplianceAssessment.Status.DEPRECATED)
        .values_list("complianceassessment", "asset")
    ):
        for project in by_asset[asset]:
            audits[project].add(audit)

    # A respondent may not be shown the results of the audits they answer.
    respondent_folders = get_respondent_scoped_folder_ids(user)
    full = set(
        ComplianceAssessment.objects.filter(pk__in=set().union(*audits.values()))
        .exclude(folder__in=respondent_folders)
        .values_list("pk", flat=True)
    )
    audits = {project: linked & full for project, linked in audits.items()}

    Result = RequirementAssessment.Result
    applicable, assessed, compliant = Counter(), Counter(), Counter()
    for audit, result, selected, groups in (
        RequirementAssessment.objects.filter(
            compliance_assessment__in=full, requirement__assessable=True
        )
        .filter(
            pk__in=RoleAssignment.get_viewable_object_ids(user, RequirementAssessment)
        )
        .exclude(result=Result.NOT_APPLICABLE)
        .values_list(
            "compliance_assessment",
            "result",
            "compliance_assessment__selected_implementation_groups",
            "requirement__implementation_groups",
        )
    ):
        if selected and not set(selected) & set(groups or ()):
            continue
        applicable[audit] += 1
        assessed[audit] += result != Result.NOT_ASSESSED
        compliant[audit] += result == Result.COMPLIANT
    found = {}
    for project, linked in audits.items():
        # Told to respondents whether or not one is hidden, or it would give it away.
        if not linked and not respondent_folders:
            continue
        total = sum(applicable[audit] for audit in linked)
        done = sum(compliant[audit] for audit in linked)
        found[project] = {
            "applicable": total,
            # Not 0%: nobody has looked yet.
            "percent": int(done / total * 100)
            if any(assessed[audit] for audit in linked)
            else None,
            "audits": [str(audit) for audit in linked],
        }
    return found


def _next(row, viewable_flows) -> dict | None:
    """What happens next, and who it waits for."""
    if row["situation"] is None:
        return None
    if row["project"].no_tier:
        return {"kind": "qualify"}
    if row["journey"] is None:
        return {"kind": "start"}
    if row["reasons"] == [{"code": "live_with_issues"}]:
        return {"kind": "issues"}
    steps = row["journey"].steps.all()
    if row["project"].progress_status == "waiting":
        return {"kind": "approval", **sign_off(steps, viewable_flows)}
    step = next((step for step in steps if step.status in OPEN_STEPS), None)
    return step and {"kind": "step", "title": step.get_title_translated}


def overview(projects, user) -> dict:
    """The figures over `projects`, already limited to what `user` may view."""
    rules = _rules(user)
    rows = _situations(projects, user)
    counts = Counter({"open": len(rows)})
    by_domain, by_tier = defaultdict(Counter), defaultdict(Counter)
    for row in rows:
        project = row["project"]
        tier = str(project.main_asset and project.main_asset.security_tier_id)
        no_tier, progress = project.no_tier, project.progress_status
        counts.update(
            filter(None, (row["situation"], no_tier, progress, project.unsigned))
        )
        by_domain[project.folder_id][no_tier or tier] += 1
        if not no_tier and progress:
            by_tier[tier][progress] += 1

    names = _domain_names(by_domain, user)
    domains = [
        {"id": str(pk), "name": name, "counts": by_domain[pk]}
        for pk, name in sorted(names.items(), key=lambda item: item[1].lower())
    ]
    if hidden := sum((by_domain[pk] for pk in by_domain.keys() - names), Counter()):
        domains.append({"id": None, "name": None, "counts": hidden})
    used = {key for tiers in by_domain.values() for key in tiers}

    return {
        "counts": {status: counts[status] for status in (*SITUATIONS, *rules)},
        "tiers": [
            {"id": str(tier.pk), "name": tier.name, "hexcolor": tier.hexcolor}
            for tier in Terminology.objects.filter(
                field_path=Terminology.FieldPath.ASSET_SECURITY_TIER
            ).order_by("order", "name")
            if str(tier.pk) in used
        ],
        "domains": domains,
        "progress": by_tier,
    }


def _domain_names(domains, user) -> dict:
    """{domain: name}, for those that `user` may view."""
    return dict(
        Folder.objects.filter(
            pk__in=RoleAssignment.get_viewable_object_ids(user, Folder)
        )
        .filter(pk__in=domains)
        .values_list("pk", "name")
    )


def project_rows(projects, user, paginate, statuses=()) -> list[dict]:
    """The open projects of `projects`, already limited to what `user` may view, most
    urgent first. Only those on the page that `paginate` keeps are told in full.
    `statuses` filters as `filter_by_status`, without judging the projects twice."""
    rows = _situations(projects, user)
    if statuses:
        ruled = set(
            projects.filter(_by_rule(statuses, user)).values_list("pk", flat=True)
        )
        rows = [
            row for row in rows if row["situation"] in statuses or row["id"] in ruled
        ]
    rows = paginate(rows)
    names = _domain_names({row["project"].folder_id for row in rows}, user)
    viewable_flows = set(RoleAssignment.get_viewable_object_ids(user, ValidationFlow))
    compliance = _compliance(rows, user)
    return [_describe(row, names, compliance, viewable_flows) for row in rows]


def _describe(row, domain_names, compliance, viewable_flows) -> dict:
    project, journey = row["project"], row["journey"]
    tier = _tier_of(project)
    progress = None
    if journey:
        statuses = [step.status for step in journey.steps.all()]
        total = len(statuses) - statuses.count(StepStatus.NOT_APPLICABLE)
        left = sum(status in OPEN_STEPS for status in statuses)
        progress = {"done": total - left, "total": total}
    return {
        "id": str(project.pk),
        "name": project.name,
        "folder": {"id": str(project.folder_id), "str": domain_names[project.folder_id]}
        if project.folder_id in domain_names
        else None,
        "tier": tier and {"name": tier.name, "hexcolor": tier.hexcolor},
        "situation": row["situation"],
        "reasons": row["reasons"],
        "progress": progress,
        "compliance": compliance.get(project.pk),
        "issues": row["issues"],
        "next": _next(row, viewable_flows),
    }
