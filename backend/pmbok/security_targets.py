"""What an accepted qualification writes on its asset.

`asset.security_tier` takes the bands and mapping of `entity.tier`, plus
`name_question`: the text question naming an asset to create when none is picked.
`asset.internet_facing` is true when `choice`, a choice's urn, was selected.
`asset.project` makes the asset the main asset of a project and starts its journey:

    preset: <preset library urn>
    project_question: <urn>        # an existing project
    project_name_question: <urn>   # or the name of one to create
"""

import uuid

from django.db.models import F
from django.utils import timezone

from core.asset_tiers import replan, set_asset_tier
from core.models import (
    Actor,
    Answer,
    Asset,
    Preset,
    PresetJourneyStep,
    StoredLibrary,
    Terminology,
)
from core.quick_form_apply import _allowed_in
from core.quick_form_targets import Proposal, Target, register
from core.serializers import AssetWriteSerializer
from iam.models import Folder, RoleAssignment
from library.preset_executor import PresetExecutor
from pmbok.models import Project
from pmbok.serializers import ProjectWriteSerializer
from tprm.tier_target import EntityTierTarget


def _answer(response, urn):
    if response is None or not urn:
        return None
    return (
        Answer.objects.filter(response=response, question__urn=str(urn).lower())
        .values_list("value", flat=True)
        .first()
    )


def _text(response, urn) -> str:
    value = _answer(response, urn)
    return value.strip() if isinstance(value, str) else ""


def _picked_project(response, config) -> Project | None:
    ids = _answer(response, config.get("project_question"))
    return Project.objects.filter(pk__in=ids).first() if ids else None


def _may_write(user, project) -> bool:
    codenames = ["change_project"]
    if not project.journeys.exists():
        codenames.append("add_presetjourney")
    return all(_allowed_in(user, codename, project.folder) for codename in codenames)


def _names(projects, user) -> str:
    viewable = RoleAssignment.get_viewable_object_ids(user, Project)
    projects = projects.distinct().order_by("name")
    names = [p.name for p in projects.filter(pk__in=viewable)]
    return ", ".join(names + ["…"] * (projects.count() > len(names)))


def _requester(response) -> Actor | None:
    return response.respondents.filter(user__isnull=False).first()


def _yes_no(value: bool) -> str:
    return "yes" if value else "no"


def stored_preset(urn) -> StoredLibrary | None:
    stored = StoredLibrary.objects.filter(urn=urn).order_by("-version").first()
    return stored if stored and stored.content.get("preset") else None


def installed_preset(urn) -> Preset | None:
    return Preset.objects.filter(
        urn=str(urn).replace(":library:", ":preset:", 1)
    ).first()


def may_use_preset(user, urn) -> bool:
    """Starting from a preset that is not installed yet installs it for everyone."""
    return installed_preset(urn) is not None or _allowed_in(
        user, "add_loadedlibrary", Folder.get_root_folder()
    )


def start_journey(project, stored, user):
    """Only once the main asset has a tier: the qualification step is over.
    Callers check `may_use_preset` first."""
    # An installed preset is used as it is: refreshing it is up to library admins.
    installed = installed_preset(stored.urn)
    journey = PresetExecutor(installed or stored, user).apply(
        folder_id=str(project.folder_id),
        create_objects=False,
        apply_feature_flags=False,
        project=project,
        load_dependencies=installed is None,
    )
    journey.steps.filter(key="qualification").update(
        status=PresetJourneyStep.Status.DONE,
        completed_at=timezone.now(),
        completed_by=user,
    )
    return journey


@register
class AssetSecurityTierTarget(EntityTierTarget):
    key = "asset.security_tier"
    subject_model = "core.Asset"
    permission = "change_asset"
    create_permission = "add_asset"
    label = "securityTier"
    effect = "effectAssetSecurityTier"
    blocking_reasons = frozenset({"subjectPermissionRequired", "targetError"})

    def effects(self, config):
        found = super().effects(config)
        if config.get("name_question"):
            found.append({"label": "asset", "text": "effectAssetCreated"})
        return found

    def tiers(self):
        return Terminology.objects.filter(
            field_path=Terminology.FieldPath.ASSET_SECURITY_TIER
        ).annotate(key=F("name"), rank=-F("order"))

    def current(self, subject):
        tier = subject.security_tier
        return (str(tier.id), tier.name) if tier else (None, "")

    def origin(self, subject, response):
        change = subject.tier_changes.order_by("-created_at").first()
        if (
            change is None
            or change.response is None
            or change.response.quick_form_id == response.quick_form_id
        ):
            return None
        return {
            "form": change.response.quick_form.get_name_translated,
            "set_at": change.created_at.isoformat(),
        }

    def affects(self, subject, user):
        # `replan` fits the steps of every one of them to the new tier.
        return _names(subject.main_projects.filter(journeys__isnull=False), user)

    def set_tier(self, subject, tier, **kwargs):
        set_asset_tier(subject, tier, **kwargs)

    def new_subject(self, response, config) -> Proposal:
        if not config.get("name_question"):
            return Proposal.refuse("noSubject")
        name = _text(response, config["name_question"])
        if not name:
            return Proposal.refuse("assetNameMissing")
        if Asset.objects.filter(folder=response.folder, name__iexact=name).exists():
            return Proposal.refuse("assetNameTaken")
        project = _picked_project(response, config)
        owner = (project and project.owner) or _requester(response)
        return Proposal(
            ok=True,
            value={"name": name, "owner": [str(owner.id)] if owner else []},
            display=name,
        )

    def create_subject(self, fields, response, user):
        serializer = AssetWriteSerializer(
            data={
                "folder": str(response.folder_id),
                "type": Asset.Type.PRIMARY,
                **fields,
            }
        )
        serializer.is_valid(raise_exception=True)
        return serializer.save()


@register
class AssetInternetFacingTarget(Target):
    key = "asset.internet_facing"
    subject_model = "core.Asset"
    permission = "change_asset"
    label = "isInternetFacing"
    effect = "effectAssetInternetFacing"
    blocking_reasons = frozenset({"subjectPermissionRequired", "targetError"})

    def validate_config(self, config, quick_form) -> list[str]:
        return [] if isinstance(config.get("choice"), str) else ["choiceRequired"]

    def current(self, subject):
        return subject.is_internet_facing, _yes_no(subject.is_internet_facing)

    def resolve(self, response, config, override=None) -> Proposal:
        # A projection passes the results only, with the response when there is one.
        response = getattr(response, "response", response)
        chosen = response and (
            Answer.objects.filter(
                response=response, question__choices__urn=config["choice"]
            )
            .values_list("selected_choices__urn", flat=True)
            .first()
        )
        if not chosen:
            return Proposal.refuse("notAnswered")
        value = chosen == config["choice"]
        return Proposal(ok=True, value=value, display=_yes_no(value))

    def apply(self, subject, proposal, *, response, user) -> None:
        subject.is_internet_facing = proposal.value
        subject.save(update_fields=["is_internet_facing", "updated_at"])


@register
class AssetProjectTarget(Target):
    key = "asset.project"
    subject_model = "core.Asset"
    permission = "view_asset"
    label = "project"
    effect = "effectAssetProject"
    idle_reasons = frozenset({"noProject"})
    blocking_reasons = frozenset(
        {
            "mainAssetLocked",
            "presetNotFound",
            "presetNotInstalled",
            "projectHasOtherAsset",
            "projectNameTaken",
            "projectPermissionRequired",
            "targetError",
        }
    )

    def validate_config(self, config, quick_form) -> list[str]:
        return [] if isinstance(config.get("preset"), str) else ["presetRequired"]

    def health(self, config, quick_form, cache=None) -> list[str]:
        problems = self.validate_config(config, quick_form)
        if not problems and stored_preset(config["preset"]) is None:
            problems = ["presetNotFound"]
        return problems

    def refusal(self, user, response, config) -> str:
        project = _picked_project(response, config)
        if project:
            allowed = _may_write(user, project)
        elif _text(response, config.get("project_name_question")):
            allowed = all(
                _allowed_in(user, codename, response.folder)
                for codename in ("add_project", "add_presetjourney")
            )
        else:
            return ""
        starts = project is None or not project.journeys.exists()
        if not allowed:
            return "projectPermissionRequired"
        if starts and not may_use_preset(user, config.get("preset")):
            return "presetNotInstalled"
        return ""

    def resolve(self, response, config, override=None) -> Proposal:
        # A projection passes the results only, with the response when there is one.
        response = getattr(response, "response", response)
        if response is None:
            return Proposal.refuse("noProject")
        project = _picked_project(response, config)
        name = _text(response, config.get("project_name_question"))
        if not project and not name:
            return Proposal.refuse("noProject")
        if stored_preset(config.get("preset")) is None:
            return Proposal.refuse("presetNotFound")
        if not project:
            renamed = str((override or {}).get("name") or "").strip()
            name = renamed or name
            if Project.objects.filter(
                folder=response.folder, name__iexact=name
            ).exists():
                return Proposal.refuse("projectNameTaken")
            return Proposal(
                ok=True,
                value={"name": name, "preset": config["preset"]},
                display=name,
                overridden=bool(renamed),
            )
        if project.main_asset_id not in (None, response.subject_object_id):
            return Proposal.refuse("projectHasOtherAsset")
        if project.main_asset_id is None and project.security_work_started():
            return Proposal.refuse("mainAssetLocked")
        return Proposal(
            ok=True,
            value={"projects": [str(project.id)], "preset": config["preset"]},
            display=project.name,
        )

    def current(self, subject):
        projects = list(subject.main_projects.order_by("name"))
        return (
            [str(p.id) for p in projects] or None,
            ", ".join(p.name for p in projects),
        )

    def apply(self, subject, proposal, *, response, user) -> None:
        # The tier target wrote through another instance.
        subject.refresh_from_db()
        ids = proposal.value.get("projects")
        projects = (
            list(Project.objects.select_for_update().filter(pk__in=ids).order_by("pk"))
            if ids
            else [self._create_project(proposal.value["name"], subject, response)]
        )
        if not projects:
            raise ValueError("The project was deleted meanwhile")
        proposal.value["projects"] = [str(p.id) for p in projects]
        for project in projects:
            if project.main_asset_id not in (None, subject.pk):
                raise ValueError("The project got another main asset meanwhile")
            # It may have moved to another domain since the plan.
            if ids and not _may_write(user, project):
                raise PermissionError("The project is out of the reviewer's reach")
            if project.main_asset_id is None:
                if project.security_work_started():
                    raise ValueError("The project's security work has started")
                project.main_asset = subject
                project.save(update_fields=["main_asset", "updated_at"])
                replan(subject)
            if subject.security_tier_id and not project.journeys.exists():
                if not may_use_preset(user, proposal.value["preset"]):
                    raise PermissionError("The reviewer may not install the preset")
                start_journey(project, stored_preset(proposal.value["preset"]), user)

    def display(self, value, text, user) -> str:
        ids = value.get("projects") if isinstance(value, dict) else value
        projects = Project.objects.filter(pk__in=ids or []).order_by("name")
        readable = projects.filter(
            pk__in=RoleAssignment.get_viewable_object_ids(user, Project)
        )
        if readable.count() == projects.count():
            return text
        return ", ".join(p.name for p in readable) or "…"

    def link(self, application, user) -> str | None:
        ids = (application.new_value or {}).get("projects") or []
        if len(ids) != 1 or not RoleAssignment.is_object_readable(
            user, Project, uuid.UUID(ids[0])
        ):
            return None
        return f"/projects/{ids[0]}"

    def _create_project(self, name, asset, response) -> Project:
        owner = asset.owner.first() or _requester(response)
        serializer = ProjectWriteSerializer(
            data={
                "folder": str(response.folder_id),
                "name": name,
                "kind": Project.Kind.PROJECT,
                "main_asset": str(asset.id),
                "owner": str(owner.id) if owner else None,
            }
        )
        serializer.is_valid(raise_exception=True)
        return serializer.save()
