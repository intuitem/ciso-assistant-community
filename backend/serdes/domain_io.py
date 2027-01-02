"""Domain export / import helpers extracted from FolderViewSet.

Exposes the logic used by the DRF actions on FolderViewSet (`export`,
`import_domain`) as module-level functions so the ViewSet stays thin.
"""

from __future__ import annotations

import io
import json
import os
import re
import uuid
import zipfile
from hashlib import sha256
from pathlib import Path
from typing import Any, Dict, List, Tuple
from uuid import UUID

from collections import defaultdict

import structlog
from django.apps import apps
from django.contrib.auth.models import Permission
from django.contrib.contenttypes.models import ContentType
from django.core.files.storage import default_storage
from django.db import models, transaction
from django.db.models import Q, QuerySet
from django.db.models.signals import m2m_changed, pre_save
from django.forms import ValidationError
from django.http import HttpResponse
from django.utils import timezone
from django.utils.encoding import smart_str
from django.utils.text import slugify
from rest_framework.exceptions import PermissionDenied

from core.models import (
    Actor,
    Answer,
    AppliedControl,
    Asset,
    AssetClass,
    Commitment,
    CommitmentMixin,
    ComplianceAssessment,
    Evidence,
    EvidenceRevision,
    FindingsAssessment,
    Framework,
    LoadedLibrary,
    OrganisationObjective,
    Perimeter,
    Question,
    QuickForm,
    QuickFormResponse,
    QuestionChoice,
    ReferenceControl,
    RequirementAssessment,
    RequirementAssignment,
    RequirementNode,
    RiskAcceptance,
    RiskAssessment,
    RiskMatrix,
    RiskScenario,
    SecurityException,
    StoredLibrary,
    TaskNode,
    TaskTemplate,
    Team,
    Terminology,
    Threat,
    Vulnerability,
)
from core.utils import compare_schema_versions
from ebios_rm.models import (
    AttackPath,
    EbiosRMStudy,
    FearedEvent,
    RoTo,
    Stakeholder,
    StrategicScenario,
)
from iam.models import Folder, RoleAssignment, User
from sec_intel.models import CWE, SecurityAdvisory, Tactic, Technique, TTPCatalog
from tprm.models import (
    Contract,
    Entity,
    EntityAssessment,
    Representative,
    Solution,
    Tier,
)
from tprm.tiers import set_entity_tier, set_solution_tier

from .serializers import CommitmentImportSerializer, ExportSerializer
from .utils import (
    actor_fields,
    build_dependency_graph,
    get_domain_export_objects,
    get_self_referencing_field,
    import_export_serializer_class,
    leave_out_hidden_objects,
    sort_objects_by_self_reference,
    topological_sort,
)

logger = structlog.get_logger(__name__)

BATCH_SIZE = 100  # Batch size for domain import validation / creation


# --------------------------------------------------------------------------- #
# Export                                                                      #
# --------------------------------------------------------------------------- #


def export_domain(
    instance: Folder,
    user: User,
    include_attachments: bool = True,
    *,
    include_assignments: bool = False,
) -> HttpResponse:
    """Build the domain export zip (JSON dump + evidence attachments).

    The dump holds the objects alone. Who they are assigned to, their commitments
    and the requirement assignments travel only on `include_assignments`: they name
    users by email address, so disclosing them is a choice.
    """
    logger.info(
        "Starting domain export",
        domain_id=instance.id,
        domain_name=instance.name,
        include_attachments=include_attachments,
        include_assignments=include_assignments,
        user=user.username,
    )

    objects = get_domain_export_objects(instance)
    if not include_assignments:
        del objects["requirementassignment"]
    # Commitments travel inside their target's row, so their right is checked apart.
    needed = [*objects.keys()]
    if include_assignments and any(
        issubclass(qs.model, CommitmentMixin) for qs in objects.values()
    ):
        needed.append("commitment")

    for model in needed:
        if not RoleAssignment.is_access_allowed(
            user=user,
            perm=Permission.objects.get(codename=f"view_{model}"),
            folder=instance,
        ):
            logger.error(
                "User does not have permission to export object",
                user=user,
                model=model,
            )
            raise PermissionDenied({"error": "userDoesNotHavePermissionToExportDomain"})

    objects, hidden = leave_out_hidden_objects(objects, user)
    hidden_count = sum(len(ids) for ids in hidden.values())
    if hidden_count:
        logger.warning(
            "Objects the user cannot view are left out of the domain export",
            domain_id=instance.id,
            hidden_per_model={name: len(ids) for name, ids in hidden.items() if ids},
        )

    logger.debug(
        "Retrieved domain objects for export",
        object_types=list(objects.keys()),
        total_objects=sum(len(queryset) for queryset in objects.values()),
        objects_per_model={model: len(queryset) for model, queryset in objects.items()},
    )

    zip_buffer = io.BytesIO()

    with zipfile.ZipFile(zip_buffer, "w", zipfile.ZIP_DEFLATED) as zipf:
        if include_attachments:
            revisions = objects.get(
                "evidencerevision", EvidenceRevision.objects.none()
            ).filter(attachment__isnull=False)
            logger.info(
                "Processing evidence attachments",
                total_revisions=revisions.count(),
                domain_id=instance.id,
            )

            for revision in revisions:
                if revision.attachment and default_storage.exists(
                    revision.attachment.name
                ):
                    with default_storage.open(revision.attachment.name) as file:
                        file_content = file.read()
                        zipf.writestr(
                            os.path.join(
                                "attachments",
                                "evidence-revisions",
                                f"{revision.evidence_id}_v{revision.version}_"
                                f"{os.path.basename(revision.attachment.name)}",
                            ),
                            file_content,
                        )

        dumpfile_name = (
            f"ciso-assistant-{slugify(instance.name)}-domain-{timezone.now()}"
        )
        dump_data = ExportSerializer.dump_data(
            scope=[*objects.values()],
            user=user,
            include_assignments=include_assignments,
            hidden_objects=hidden_count,
        )

        logger.debug(
            "Adding JSON dump to zip",
            json_size=len(json.dumps(dump_data).encode("utf-8")),
            filename=f"{dumpfile_name}.json",
        )

        zipf.writestr("data.json", json.dumps(dump_data).encode("utf-8"))

    zip_buffer.seek(0)
    final_size = len(zip_buffer.getvalue())

    response = HttpResponse(zip_buffer.getvalue(), content_type="application/zip")
    response["Content-Disposition"] = f'attachment; filename="{dumpfile_name}.zip"'
    response["X-Hidden-Objects"] = str(hidden_count)

    logger.info(
        "Domain export completed successfully",
        domain_id=instance.id,
        domain_name=instance.name,
        zip_size=final_size,
        filename=f"{dumpfile_name}.zip",
    )

    return response


# --------------------------------------------------------------------------- #
# Import                                                                      #
# --------------------------------------------------------------------------- #


def process_uploaded_file(dump_file: str | Path) -> Any:
    """Parse an uploaded domain zip and return its JSON payload."""
    if not zipfile.is_zipfile(dump_file):
        logger.error("Invalid ZIP file format")
        raise ValidationError({"file": "invalidZipFileFormat"})

    with zipfile.ZipFile(dump_file, mode="r") as zipf:
        if "data.json" not in zipf.namelist():
            logger.error(
                "No data.json file found in uploaded file", files=zipf.namelist()
            )
            raise ValidationError({"file": "noDataJsonFileFound"})
        infolist = zipf.infolist()
        directories = list(set([Path(f.filename).parent.name for f in infolist]))
        decompressed_data = zipf.read("data.json")
        if isinstance(decompressed_data, bytes):
            decompressed_data = decompressed_data.decode("utf-8")
        try:
            json_dump = json.loads(decompressed_data)
            import_version = json_dump["meta"]["media_version"]
            schema_version = json_dump["meta"].get("schema_version")
        except json.JSONDecodeError:
            logger.error("Invalid JSON format in uploaded file", exc_info=True)
            raise
        if "objects" not in json_dump:
            raise ValidationError("badly formatted json")

        # Older dumps may omit schema_version; compare_schema_versions()
        # handles None by falling back to media_version, so leave it as-is
        # in that case instead of erroring on int(None).
        if schema_version is not None:
            try:
                schema_version = int(schema_version)
            except (ValueError, TypeError) as e:
                logger.error(
                    "Invalid schema version format",
                    schema_version=schema_version,
                    exc_info=e,
                )
                raise ValidationError({"error": "invalidSchemaVersionFormat"})
        # v2 dumps only lack what v3 added (actors, commitments, assignments), which
        # the import treats as absent; an older instance still refuses a v3 dump.
        compare_schema_versions(schema_version, import_version, oldest_schema_ver=2)

        # Collect every file living under `attachments/` (including the
        # evidence-revisions/ subdir used by the current exporter).
        attachments = [
            f
            for f in infolist
            if not f.is_dir() and "attachments" in Path(f.filename).parts
        ]
        saved_names = set()
        if attachments:
            logger.info(
                "Attachments found in uploaded file",
                attachments_count=len(attachments),
            )
            revision_re = re.compile(r"^([0-9a-fA-F\-]{36})_v(\d+)_(.+)$")
            for attachment in attachments:
                try:
                    content = zipf.read(attachment)
                    parts = Path(attachment.filename).parts
                    zip_name = parts[-1]

                    if "evidence-revisions" in parts:
                        # Exporter path: attachments/evidence-revisions/
                        #   {evidence_uuid}_v{version}_{basename}
                        m = revision_re.match(zip_name)
                        if not m:
                            logger.warning(
                                "Skipping attachment with unrecognized filename",
                                filename=zip_name,
                            )
                            continue
                        evidence_uuid, version_str, basename = m.groups()
                        evidence_hash = sha256(str(evidence_uuid).encode()).hexdigest()[
                            :12
                        ]
                        version = int(version_str)
                        matching = [
                            x
                            for x in json_dump["objects"]
                            if x["model"] == "core.evidencerevision"
                            and x["fields"].get("evidence") == evidence_hash
                            and int(x["fields"].get("version", 0)) == version
                        ]
                        if not matching:
                            # Don't persist arbitrary files from the ZIP if
                            # nothing in data.json references them.
                            logger.warning(
                                "Skipping unreferenced evidence-revision attachment",
                                filename=zip_name,
                            )
                            continue
                        new_name = default_storage.save(basename, io.BytesIO(content))
                        saved_names.add(new_name)
                        for x in matching:
                            x["fields"]["attachment"] = new_name
                    else:
                        # Legacy layout: attachments/<basename> tied to
                        # core.evidence.attachment
                        matching = [
                            x
                            for x in json_dump["objects"]
                            if x["model"] == "core.evidence"
                            and x["fields"].get("attachment") == zip_name
                        ]
                        if not matching:
                            logger.warning(
                                "Skipping unreferenced attachment",
                                filename=zip_name,
                            )
                            continue
                        new_name = default_storage.save(zip_name, io.BytesIO(content))
                        saved_names.add(new_name)
                        if new_name != zip_name:
                            for x in matching:
                                x["fields"]["attachment"] = new_name

                except Exception:
                    logger.error("Error extracting attachment", exc_info=True)

        for x in json_dump["objects"]:
            if (
                x["model"] in ("core.evidence", "core.evidencerevision")
                and x["fields"].get("attachment")
                and x["fields"]["attachment"] not in saved_names
            ):
                x["fields"]["attachment"] = ""

    return json_dump


def get_models_map(objects: List[dict]) -> Dict[str, type[models.Model]]:
    """Build a map of model names to model classes."""
    model_names = {obj["model"] for obj in objects}
    return {name: apps.get_model(name) for name in model_names}


def resolve_dependencies(
    all_models: List[type[models.Model]],
) -> List[type[models.Model]]:
    """Resolve model dependencies and detect cycles."""
    logger.debug("Resolving model dependencies", all_models=all_models)

    graph = build_dependency_graph(all_models)

    logger.debug("Dependency graph", graph=graph)

    try:
        return topological_sort(graph)
    except ValueError as e:
        logger.error("Cyclic dependency detected", error=str(e))
        raise ValidationError({"error": "Cyclic dependency detected"})


def import_terminologies(
    names: str | List[str] | None,
    field_path: Terminology.FieldPath,
) -> QuerySet[Terminology] | Terminology | None:
    """Ensure requested terminologies exist."""
    if not names:
        return None

    single_value = False
    if isinstance(names, str):
        names = [names]
        single_value = True

    existing = Terminology.objects.filter(name__in=names, field_path=field_path)
    existing_names = set(existing.values_list("name", flat=True))

    missing_names = set(names) - existing_names
    if missing_names:
        first = Terminology.next_order(field_path)
        Terminology.objects.bulk_create(
            [
                Terminology(
                    name=name,
                    field_path=field_path,
                    is_visible=True,
                    order=first + i,
                    hexcolor=Terminology.default_hexcolor(field_path, name),
                )
                for i, name in enumerate(sorted(missing_names))
            ],
            ignore_conflicts=True,
        )

    # An entry hidden on this instance stays hidden: an import must not override
    # a deliberate visibility decision.
    result_qs = Terminology.objects.filter(name__in=names, field_path=field_path)

    if single_value:
        return result_qs.first()
    return result_qs


def _imported_catalog_entries(model, ref_ids: list, **context) -> list:
    """The catalog entries (advisories, CWEs) an export names by ref_id. They
    don't travel with a domain, so a ref_id this instance lacks, or holds more
    than once, is skipped rather than guessed."""
    found: dict[str, list] = {}
    for entry in model.objects.filter(ref_id__in=ref_ids):
        found.setdefault(entry.ref_id, []).append(entry)
    entries = []
    for ref_id in ref_ids:
        matches = found.get(ref_id, [])
        if len(matches) == 1:
            entries.append(matches[0])
        else:
            logger.warning(
                "Import: catalog entry not matched on this instance",
                model=model._meta.model_name,
                ref_id=ref_id,
                matches=len(matches),
                **context,
            )
    return entries


def _imported_tier(ref: str, **context) -> Tier | None:
    """The tier an export names: by key, or by name for exports made before
    tiers had keys. A missing one is not created: a tier without a rank would
    break the ordering of the scale."""
    tier = Tier.objects.filter(key=ref).first() or Tier.objects.filter(name=ref).first()
    if tier is None:
        logger.warning("Import: tier not found on this instance", tier=ref, **context)
    return tier


def import_asset_class(
    full_path: str | None, create_missing: bool = True
) -> AssetClass | None:
    """Resolve a canonical asset class path, optionally creating missing segments.

    Created classes land in the root folder, where every user sees them, so the
    caller decides whether an import may publish them.
    """
    if not full_path or not isinstance(full_path, str):
        return None

    segments = [part.strip() for part in full_path.split("/") if part.strip()]
    if not segments:
        return None

    parent = None
    for segment in segments:
        # unique_together is case-sensitive, so match first to avoid creating a
        # near-duplicate sibling differing only in case.
        existing = AssetClass.objects.filter(
            parent=parent, name__iexact=segment
        ).first()
        if existing is None and not create_missing:
            return None
        parent = existing or AssetClass.objects.create(
            name=segment, parent=parent, builtin=False, is_visible=True
        )
    return parent


def import_objects(
    parsed_data: dict,
    domain_name: str,
    load_missing_libraries: bool,
    user: User,
    create_missing_asset_classes: bool = False,
) -> dict[str, Any]:
    """Import and validate domain objects using their ImportExport serializers."""
    validation_errors: list = []
    required_libraries: list = []
    missing_libraries: list = []
    link_dump_database_ids: dict = {}

    objects = parsed_data.get("objects")
    if not objects:
        logger.error("No objects found in the dump")
        raise ValidationError({"error": "No objects found in the dump"})

    # Referentials missing on this instance are created on the fly, in the root
    # folder where everyone sees them. Snapshot so the caller is told which.
    known_asset_classes = set(AssetClass.objects.values_list("id", flat=True))
    known_terminologies = set(Terminology.objects.values_list("id", flat=True))

    try:
        models_map = get_models_map(objects)
        # A domain export carries its enclaves and nothing else folder-wise, so
        # any other folder means this is a foreign dump — a full DB backup, or a
        # domain tree that would smuggle sub-domains past the Pro gating.
        if any(
            obj["model"] == "iam.folder"
            and obj.get("fields", {}).get("content_type") != Folder.ContentType.ENCLAVE
            for obj in objects
        ):
            logger.error("Dump contains a domain")
            raise ValidationError({"error": "Dump contains a domain"})

        error_dict = {}
        for model in filter(
            lambda x: x not in [RequirementAssessment, TaskNode], models_map.values()
        ):
            if not RoleAssignment.is_access_allowed(
                user=user,
                perm=Permission.objects.get(codename=f"add_{model._meta.model_name}"),
                folder=Folder.get_root_folder(),
            ):
                error_dict[model._meta.model_name] = "permission_denied"
        if error_dict:
            logger.error(
                "User does not have permission to import objects",
                error_dict=error_dict,
            )
            raise PermissionDenied()

        creation_order = resolve_dependencies(list(models_map.values()))

        logger.debug("Resolved creation order", creation_order=creation_order)
        logger.debug("Starting objects validation", objects_count=len(objects))

        for model in creation_order:
            validate_model_objects(
                model=model,
                objects=objects,
                validation_errors=validation_errors,
                required_libraries=required_libraries,
            )

        logger.debug("required_libraries", required_libraries=required_libraries)

        if validation_errors:
            logger.error(
                "Failed to validate objects", validation_errors=validation_errors
            )
            # Django's ValidationError can't wrap a list of dicts: it tries to
            # read `.error_list` off each nested entry (which, built from a
            # dict, only has `.error_dict`) and raises AttributeError. That
            # AttributeError used to be swallowed by the outer `except
            # Exception` and reported as an opaque "errorOccuredDuringImport".
            # Flatten to readable strings so the real per-object errors reach
            # the caller.
            raise ValidationError(
                {
                    "validation_errors": [
                        f"{err['model']} ({err['id']}): {err['errors']}"
                        for err in validation_errors
                    ]
                }
            )

        with transaction.atomic():
            base_folder = Folder.objects.create(
                name=domain_name,
                content_type=Folder.ContentType.DOMAIN,
                create_iam_groups=True,
            )
            link_dump_database_ids["base_folder"] = base_folder
            Folder.create_default_ug_and_ra(base_folder)

            for library in required_libraries:
                if not LoadedLibrary.objects.filter(
                    urn=library["urn"], version=library["version"]
                ).exists():
                    # Pick the newest compatible stored version to avoid
                    # MultipleObjectsReturned when several are on disk.
                    stored = (
                        StoredLibrary.objects.filter(
                            urn=library["urn"], version__gte=library["version"]
                        )
                        .order_by("-version")
                        .first()
                    )
                    if stored and load_missing_libraries:
                        stored.load()
                    else:
                        missing_libraries.append(library)

            logger.debug("missing_libraries", missing_libraries=missing_libraries)

            if missing_libraries:
                logger.warning(f"Missing libraries: {missing_libraries}")
                raise ValidationError({"missing_libraries": missing_libraries})

            logger.info(
                "Starting objects creation",
                objects_count=len(objects),
                creation_order=creation_order,
            )

            for model in creation_order:
                create_model_objects(
                    model=model,
                    objects=objects,
                    link_dump_database_ids=link_dump_database_ids,
                    create_missing_asset_classes=create_missing_asset_classes,
                )

            resolve_security_exception_m2m(objects, link_dump_database_ids)
            resolve_self_referencing_fks(objects, link_dump_database_ids)
            resolve_self_referencing_m2m(objects, link_dump_database_ids)
            restore_entity_assessment_enclaves(objects, link_dump_database_ids)
            actors = ActorResolver(link_dump_database_ids)
            restore_actor_links(objects, link_dump_database_ids, actors)
            restore_commitments(objects, link_dump_database_ids, actors)
            grant_imported_respondent_access(objects, link_dump_database_ids, actors)

        return {
            "message": "Import successful",
            # Accounts are never created on import: these assignments were dropped.
            "unresolved_actors": sorted(actors.unresolved),
            # Left out at export, by whoever could not see them (ExportSerializer).
            "hidden_actors": hidden_actors
            if isinstance(
                hidden_actors := parsed_data.get("meta", {}).get("hidden_actors"), int
            )
            else 0,
            "hidden_objects": hidden_objects
            if isinstance(
                hidden_objects := parsed_data.get("meta", {}).get("hidden_objects"), int
            )
            else 0,
            "created_referentials": {
                "asset_classes": sorted(
                    node.full_path
                    for node in AssetClass.objects.exclude(id__in=known_asset_classes)
                ),
                "terminologies": sorted(
                    Terminology.objects.exclude(id__in=known_terminologies).values_list(
                        "name", flat=True
                    )
                ),
            },
        }

    except (ValidationError, PermissionDenied) as e:
        # Keep 403 semantics — don't let the broad Exception branch below
        # repackage a PermissionDenied into a generic ValidationError.
        logger.error(f"error: {e}")
        raise
    except Exception as e:
        logger.exception(f"Failed to import objects: {str(e)}")
        raise ValidationError({"non_field_errors": "errorOccuredDuringImport"})


def validate_model_objects(
    model: type[models.Model],
    objects: List[dict],
    validation_errors: list,
    required_libraries: list,
) -> None:
    """Validate all objects for a model before creation."""
    model_name = f"{model._meta.app_label}.{model._meta.model_name}"
    model_objects = [obj for obj in objects if obj["model"] == model_name]

    if not model_objects:
        return

    for i in range(0, len(model_objects), BATCH_SIZE):
        batch = model_objects[i : i + BATCH_SIZE]
        validate_batch(
            model=model,
            batch=batch,
            validation_errors=validation_errors,
            required_libraries=required_libraries,
        )


def validate_batch(
    model: type[models.Model],
    batch: List[dict],
    validation_errors: list,
    required_libraries: list,
) -> None:
    """Validate a batch of objects."""
    model_name = f"{model._meta.app_label}.{model._meta.model_name}"

    for obj in batch:
        obj_id = obj.get("id")
        fields = obj.get("fields", {}).copy()

        try:
            if model == LoadedLibrary:
                required_libraries.append(
                    {"urn": fields["urn"], "version": fields["version"]}
                )
                logger.info("Adding library to required libraries", urn=fields["urn"])
                continue
            if fields.get("library"):
                continue

            serializer_class = import_export_serializer_class(model)
            serializer = serializer_class(data=fields)

            if not serializer.is_valid():
                validation_errors.append(
                    {
                        "model": model_name,
                        "id": obj_id,
                        "errors": serializer.errors,
                    }
                )
            if "commitments" in fields:
                if errors := validate_commitments(model, obj["fields"]):
                    validation_errors.append(
                        {"model": model_name, "id": obj_id, "errors": errors}
                    )

        except Exception as e:
            logger.error(
                f"Error validating object {obj_id} in {model_name}: {str(e)}",
                exc_info=True,
            )
            validation_errors.append(
                {
                    "model": model_name,
                    "id": obj_id,
                    "errors": [str(e)],
                }
            )


def validate_commitments(model: type[models.Model], fields: dict) -> dict:
    """Check an object's exported commitment cycles, and swap in the cleaned values
    restore_commitments will store ("false" would otherwise read as true)."""
    entries = fields["commitments"]
    if entries is None:
        return {}
    if not issubclass(model, CommitmentMixin):
        return {"commitments": "This object takes no commitment."}
    if not isinstance(entries, list):
        return {"commitments": "Expected a list."}
    checks = [CommitmentImportSerializer(data=entry) for entry in entries]
    errors = {i: c.errors for i, c in enumerate(checks) if not c.is_valid()}
    if errors:
        return {"commitments": errors}
    cleaned = [c.validated_data for c in checks]
    # Also a database constraint, but caught there it fails the whole import blindly.
    if sum(bool(entry.get("is_current")) for entry in cleaned) > 1:
        return {"commitments": "More than one current cycle."}
    fields["commitments"] = cleaned
    return {}


def create_model_objects(
    model: type[models.Model],
    objects: List[dict],
    link_dump_database_ids: dict[str, Any],
    create_missing_asset_classes: bool = True,
) -> None:
    """Create all objects for a model after validation."""
    logger.debug("Creating objects for model", model=model)

    model_name = f"{model._meta.app_label}.{model._meta.model_name}"
    model_objects = [obj for obj in objects if obj["model"] == model_name]

    logger.debug("Model objects", model=model, count=len(model_objects))

    if not model_objects:
        return

    self_ref_field = get_self_referencing_field(model)
    if self_ref_field:
        try:
            model_objects = sort_objects_by_self_reference(
                model_objects, self_ref_field
            )
        except ValueError as e:
            logger.error(f"Cyclic dependency detected in {model_name}: {str(e)}")
            raise ValidationError(
                {"error": f"Cyclic dependency detected in {model_name}"}
            )

    for i in range(0, len(model_objects), BATCH_SIZE):
        batch = model_objects[i : i + BATCH_SIZE]
        create_batch(
            model=model,
            batch=batch,
            link_dump_database_ids=link_dump_database_ids,
            create_missing_asset_classes=create_missing_asset_classes,
        )


def imported_folder(
    folder_hash: Any,
    link_dump_database_ids: dict[str, Any],
    cache: dict[Any, Folder | None],
) -> Folder:
    """Where an exported object belongs: its enclave if one travelled, else the
    new base folder. Domain folders never travel, so they flatten. `cache` keeps
    this to one query per enclave rather than one per row."""
    mapped = link_dump_database_ids.get(folder_hash)
    if not mapped:
        return link_dump_database_ids.get("base_folder")
    if mapped not in cache:
        cache[mapped] = Folder.objects.filter(id=mapped).first()
    return cache[mapped] or link_dump_database_ids.get("base_folder")


def dedup_clashing_fields(
    model: type[models.Model], fields: dict[str, Any], error: ValidationError
) -> List[str]:
    """Suffix one clashing fields_to_check value, in place.

    Returns the fields changed. Only one eligible field is suffixed, `name`
    first: making one value unique makes the tuple unique, while clean() reports
    every field it re-checks alone — so suffixing them all would stamp a UUID
    onto ComplianceAssessment.version, which always collides on "1.0", and
    starting from fields_to_check order would mangle ref_id and leave two rows
    reading identically in list views. Dates / FKs / enums (e.g.
    TaskNode.fields_to_check = ["task_template", "due_date"]), fields the model's
    own clean() rejected for another reason, and over-long values are left alone.
    """
    error_dict = getattr(error, "error_dict", {})
    candidates = list(getattr(model, "fields_to_check", []) or [])
    if "name" in candidates:
        candidates = ["name"] + [field for field in candidates if field != "name"]
    for field in candidates:
        errors = error_dict.get(field)
        current = fields.get(field)
        if errors is None or not isinstance(current, str):
            continue
        # Values are still raw dump JSON here, so a DateField's is a str too:
        # only the model's own field type says a suffix means anything.
        model_field = model._meta.get_field(field)
        if not isinstance(model_field, (models.CharField, models.TextField)):
            continue
        if any(getattr(err, "code", None) == "max_length" for err in errors):
            continue
        suffix = f" {uuid.uuid4()}"
        max_length = model_field.max_length
        if max_length:
            if max_length <= len(suffix):
                suffix = f" {uuid.uuid4().hex[:8]}"[:max_length]
            current = current[: max(0, max_length - len(suffix))]
        fields[field] = f"{current}{suffix}"
        return [field]
    return []


def create_batch(
    model: type[models.Model],
    batch: List[dict],
    link_dump_database_ids: dict[str, Any],
    create_missing_asset_classes: bool = True,
) -> None:
    """Create a batch of objects with proper relationship handling."""
    with transaction.atomic():
        try:
            objects_creation_data = []
            folder_cache: dict[Any, Folder | None] = {}
            # Restored once every row exists: restore_actor_links / restore_commitments.
            deferred_keys = [f.name for f in actor_fields(model)] + ["commitments"]

            for obj in batch:
                obj_id = obj.get("id")
                fields = obj.get("fields", {}).copy()
                for key in deferred_keys:
                    fields.pop(key, None)

                if fields.get("library") or model == LoadedLibrary:
                    logger.info(f"Skipping creation of library object {obj_id}")
                    link_dump_database_ids[obj_id] = fields.get("urn")
                    continue

                if fields.get("folder"):
                    fields["folder"] = imported_folder(
                        fields["folder"], link_dump_database_ids, folder_cache
                    )

                many_to_many_map_ids: dict = {}
                fields = process_model_relationships(
                    model=model,
                    fields=fields,
                    link_dump_database_ids=link_dump_database_ids,
                    many_to_many_map_ids=many_to_many_map_ids,
                    create_missing_asset_classes=create_missing_asset_classes,
                )

                try:
                    model(**fields).clean()
                except ValidationError as e:
                    dedup_clashing_fields(model, fields, e)
                    try:
                        model(**fields).clean()
                    except ValidationError as retry_err:
                        # Not a name collision we can paper over. bulk_create()
                        # never re-validates, so abort rather than persist it.
                        logger.warning(
                            "Import validation still failing after UUID dedup",
                            model=model._meta.model_name,
                            obj_id=obj_id,
                            errors=getattr(retry_err, "error_dict", {}),
                        )
                        raise

                logger.debug("Creating object", fields=fields)
                objects_creation_data.append(
                    {
                        "id": obj_id,
                        "fields": fields,
                        "many_to_many_map_ids": many_to_many_map_ids,
                    }
                )

            is_requirement_assessment = model is RequirementAssessment
            has_save_override = model.save is not models.Model.save

            if has_save_override and not is_requirement_assessment:
                created_objects = []
                for object_creation_data in objects_creation_data:
                    fields = object_creation_data["fields"]
                    try:
                        obj_created = model.objects.create(**fields)
                    except ValidationError as e:
                        # A sibling created earlier in this batch took the value.
                        if not dedup_clashing_fields(model, fields, e):
                            raise
                        obj_created = model.objects.create(**fields)
                    if model is Vulnerability and not fields.get("remediated_at"):
                        model.objects.filter(pk=obj_created.pk).update(
                            remediated_at=None
                        )
                        obj_created.remediated_at = None
                    created_objects.append(obj_created)
            else:
                objects_to_create = [
                    model(**ocd["fields"]) for ocd in objects_creation_data
                ]
                created_objects = model.objects.bulk_create(objects_to_create)

            if is_requirement_assessment:
                seen_cas = set()
                for ra in created_objects:
                    ca_id = ra.compliance_assessment_id
                    if ca_id not in seen_cas:
                        seen_cas.add(ca_id)
                        ra.trigger_compliance_assessment_update_hooks()

            for obj_created, object_creation_data in zip(
                created_objects, objects_creation_data
            ):
                if obj_created.id is None:
                    obj_created.refresh_from_db()

                obj_id = object_creation_data["id"]
                link_dump_database_ids[obj_id] = obj_created.id

                many_to_many_map_ids = object_creation_data["many_to_many_map_ids"]
                set_many_to_many_relations(
                    model=model,
                    obj=obj_created,
                    many_to_many_map_ids=many_to_many_map_ids,
                )

        except Exception as e:
            logger.error(
                "Error creating object batch",
                model=model._meta.model_name,
                exc_info=True,
            )
            raise ValidationError(f"Error creating {model._meta.model_name}: {str(e)}")


def adopt_framework_labels(fields: dict[str, Any]) -> None:
    """Exports predating score_scale_preset relied on the framework's labels at
    display time; give such audits a copy, as migration 0190 does."""
    if "score_scale_preset" in fields:
        return
    framework = fields["framework"]
    definition = fields.get("scores_definition")
    own = definition.get("scale") if isinstance(definition, dict) else definition
    if own or (fields.get("min_score"), fields.get("max_score")) != (
        framework.min_score,
        framework.max_score,
    ):
        return
    fields["scores_definition"] = framework.scores_definition


def process_model_relationships(
    model: type[models.Model],
    fields: dict[str, Any],
    link_dump_database_ids: dict[str, Any],
    many_to_many_map_ids: dict[str, QuerySet | List[UUID | str] | None],
    create_missing_asset_classes: bool = True,
) -> dict[str, Any]:
    """Resolve FK references and split out M2M fields for post-create handling."""

    def get_mapped_ids(
        ids: List[str], link_dump_database_ids: Dict[str, str]
    ) -> List[str]:
        return [
            link_dump_database_ids[id] for id in ids if id in link_dump_database_ids
        ]

    model_name = model._meta.model_name
    _fields = fields.copy()

    logger.debug("Processing model relationships", model=model_name, _fields=_fields)

    match model_name:
        case "folder":
            # Only enclaves travel, and their domain parent stayed behind.
            _fields["parent_folder"] = link_dump_database_ids.get("base_folder")
            # Folder ref_ids are unique instance-wide: re-importing or copying a
            # domain keeps an enclave's ref_id only while it is free.
            ref_id = _fields.get("ref_id")
            if ref_id and Folder.ref_id_in_use(ref_id):
                _fields["ref_id"] = None

        case "asset":
            # Wired by resolve_self_referencing_m2m: a parent in the same batch
            # has no database id yet.
            _fields.pop("parent_assets", None)
            _fields["asset_class"] = import_asset_class(
                _fields.get("asset_class"), create_missing_asset_classes
            )
            _fields["lifecycle_stage"] = import_terminologies(
                _fields.get("lifecycle_stage"),
                Terminology.FieldPath.ASSET_LIFECYCLE_STAGE,
            )
            _fields["security_tier"] = import_terminologies(
                _fields.get("security_tier"),
                Terminology.FieldPath.ASSET_SECURITY_TIER,
            )

        case "riskassessment":
            _fields["perimeter"] = Perimeter.objects.filter(
                id=link_dump_database_ids.get(_fields["perimeter"])
            ).first()
            _fields["risk_matrix"] = RiskMatrix.objects.get(
                urn=_fields.get("risk_matrix")
            )
            # Optional link: the study may live outside the exported domain.
            _fields["ebios_rm_study"] = EbiosRMStudy.objects.filter(
                id=link_dump_database_ids.get(_fields.get("ebios_rm_study"))
            ).first()

        case "complianceassessment":
            _fields["perimeter"] = Perimeter.objects.filter(
                id=link_dump_database_ids.get(_fields["perimeter"])
            ).first()
            _fields["framework"] = Framework.objects.get(urn=_fields["framework"])
            adopt_framework_labels(_fields)
            many_to_many_map_ids["evidence_ids"] = get_mapped_ids(
                _fields.pop("evidences", []), link_dump_database_ids
            )
            many_to_many_map_ids["asset_ids"] = get_mapped_ids(
                _fields.pop("assets", []), link_dump_database_ids
            )

        case "appliedcontrol":
            many_to_many_map_ids["evidence_ids"] = get_mapped_ids(
                _fields.pop("evidences", []), link_dump_database_ids
            )
            many_to_many_map_ids["objective_ids"] = get_mapped_ids(
                _fields.pop("objectives", []), link_dump_database_ids
            )
            many_to_many_map_ids["asset_ids"] = get_mapped_ids(
                _fields.pop("assets", []), link_dump_database_ids
            )
            ref_control_id = link_dump_database_ids.get(_fields["reference_control"])
            _fields["reference_control"] = ReferenceControl.objects.filter(
                urn=ref_control_id
            ).first()

        case "evidencerevision":
            _fields.pop("size", None)
            _fields.pop("attachment_hash", None)
            _fields["evidence"] = Evidence.objects.get(
                id=link_dump_database_ids.get(_fields["evidence"])
            )

        case "requirementassessment":
            logger.debug("Looking for requirement", urn=_fields.get("requirement"))
            _fields["requirement"] = RequirementNode.objects.get(
                urn=_fields.get("requirement")
            )
            _fields["compliance_assessment"] = ComplianceAssessment.objects.get(
                id=link_dump_database_ids.get(_fields["compliance_assessment"])
            )
            _fields.pop("answers", None)
            many_to_many_map_ids.update(
                {
                    "applied_controls": get_mapped_ids(
                        _fields.pop("applied_controls", []), link_dump_database_ids
                    ),
                    "evidence_ids": get_mapped_ids(
                        _fields.pop("evidences", []), link_dump_database_ids
                    ),
                }
            )

        case "requirementassignment":
            _fields["compliance_assessment"] = ComplianceAssessment.objects.get(
                id=link_dump_database_ids.get(_fields["compliance_assessment"])
            )
            many_to_many_map_ids["requirement_assessment_ids"] = get_mapped_ids(
                _fields.pop("requirement_assessments", []), link_dump_database_ids
            )

        case "quickformresponse":
            _fields["quick_form"] = QuickForm.objects.get(urn=_fields["quick_form"])

        case "answer":
            question = Question.objects.get(urn=_fields.get("question"))
            if _fields.get("response"):
                _fields["requirement_assessment"] = None
                _fields["response"] = QuickFormResponse.objects.get(
                    id=link_dump_database_ids.get(_fields["response"])
                )
                response = _fields["response"]
                if (
                    question.page_id is None
                    or question.page.quick_form_id != response.quick_form_id
                ):
                    raise ValidationError(
                        f"Question {question.urn} does not belong to quick form {response.quick_form_id}"
                    )
            else:
                _fields.pop("response", None)
                _fields["requirement_assessment"] = RequirementAssessment.objects.get(
                    id=link_dump_database_ids.get(_fields["requirement_assessment"])
                )
                ra = _fields["requirement_assessment"]
                if question.requirement_node_id != ra.requirement_id:
                    raise ValidationError(
                        f"Question {question.urn} does not belong to requirement {ra.requirement_id}"
                    )
            _fields["question"] = question

            choice_urns = _fields.pop("selected_choices_urns", None)
            if choice_urns:
                many_to_many_map_ids["selected_choices_urns"] = choice_urns

        case "vulnerability":
            for field in ("applied_controls", "assets", "evidences"):
                many_to_many_map_ids[f"{field}_ids"] = get_mapped_ids(
                    _fields.pop(field, []), link_dump_database_ids
                )
            # Catalog entries, named by ref_id: matched in set_many_to_many_relations.
            for field in ("security_advisories", "cwes"):
                many_to_many_map_ids[f"{field}_refs"] = _fields.pop(field, [])

        case "riskscenario":
            _fields["risk_assessment"] = RiskAssessment.objects.get(
                id=link_dump_database_ids.get(_fields["risk_assessment"])
            )
            _fields["risk_origin"] = import_terminologies(
                _fields.get("risk_origin"), Terminology.FieldPath.ROTO_RISK_ORIGIN
            )
            _fields.pop("antecedent_scenarios", None)  # resolve_self_referencing_m2m
            # Keys here must match those read in set_many_to_many_relations.
            # (Previously derived with `.rstrip('s')`, which strips *chars*,
            # not the suffix — silently dropping vulnerabilities /
            # applied_controls / existing_applied_controls.)
            related_fields = {
                "threats": "threat_ids",
                "vulnerabilities": "vulnerability_ids",
                "assets": "asset_ids",
                "applied_controls": "applied_control_ids",
                "existing_applied_controls": "existing_applied_control_ids",
                "qualifications": "qualification_ids",
            }
            for field, map_key in related_fields.items():
                if field == "qualifications":
                    many_to_many_map_ids[map_key] = import_terminologies(
                        _fields.pop(field, []), Terminology.FieldPath.QUALIFICATIONS
                    )
                else:
                    many_to_many_map_ids[map_key] = get_mapped_ids(
                        _fields.pop(field, []), link_dump_database_ids
                    )

        case "entity":
            _fields.pop("owned_folders", None)
            # parent_entity is a self-reference; the parent may be created in
            # the same batch, so link_dump_database_ids isn't populated yet.
            # Create with no parent and wire it up in the post-pass
            # resolve_self_referencing_fks once every entity exists.
            _fields["parent_entity"] = None
            if tier_ref := _fields.pop("tier", None):
                many_to_many_map_ids["tier"] = _imported_tier(
                    tier_ref, entity=_fields.get("name")
                )
            many_to_many_map_ids["relationship_ids"] = import_terminologies(
                _fields.pop("relationship", []),
                Terminology.FieldPath.ENTITY_RELATIONSHIP,
            )

        case "solution":
            _fields["provider_entity"] = Entity.objects.get(
                id=link_dump_database_ids.get(_fields["provider_entity"])
            )
            recipient_id = link_dump_database_ids.get(_fields.get("recipient_entity"))
            _fields["recipient_entity"] = (
                Entity.objects.filter(id=recipient_id).first() if recipient_id else None
            )
            many_to_many_map_ids["asset_ids"] = get_mapped_ids(
                _fields.pop("assets", []), link_dump_database_ids
            )
            if tier_ref := _fields.pop("tier", None):
                many_to_many_map_ids["tier"] = _imported_tier(
                    tier_ref, solution=_fields.get("name")
                )

        case "solutionsubcontractor":
            _fields["solution"] = Solution.objects.get(
                id=link_dump_database_ids.get(_fields["solution"])
            )
            _fields["subcontractor"] = Entity.objects.get(
                id=link_dump_database_ids.get(_fields["subcontractor"])
            )
            recipient_id = link_dump_database_ids.get(_fields.get("recipient"))
            _fields["recipient"] = (
                Entity.objects.filter(id=recipient_id).first() if recipient_id else None
            )

        case "representative":
            _fields["entity"] = Entity.objects.get(
                id=link_dump_database_ids.get(_fields["entity"])
            )

        case "entityassessment":
            perimeter_id = link_dump_database_ids.get(_fields.get("perimeter"))
            _fields["perimeter"] = (
                Perimeter.objects.filter(id=perimeter_id).first()
                if perimeter_id
                else None
            )
            _fields["entity"] = Entity.objects.get(
                id=link_dump_database_ids.get(_fields["entity"])
            )
            ca_id = link_dump_database_ids.get(_fields.get("compliance_assessment"))
            _fields["compliance_assessment"] = (
                ComplianceAssessment.objects.filter(id=ca_id).first() if ca_id else None
            )
            evidence_id = link_dump_database_ids.get(_fields.get("evidence"))
            _fields["evidence"] = (
                Evidence.objects.filter(id=evidence_id).first() if evidence_id else None
            )
            many_to_many_map_ids["solution_ids"] = get_mapped_ids(
                _fields.pop("solutions", []), link_dump_database_ids
            )

        case "contract":
            provider_id = link_dump_database_ids.get(_fields.get("provider_entity"))
            _fields["provider_entity"] = (
                Entity.objects.filter(id=provider_id).first() if provider_id else None
            )
            beneficiary_id = link_dump_database_ids.get(
                _fields.get("beneficiary_entity")
            )
            _fields["beneficiary_entity"] = (
                Entity.objects.filter(id=beneficiary_id).first()
                if beneficiary_id
                else None
            )
            # overarching_contract is a self-reference; the parent contract may
            # be created in the same batch. Wire it up in the post-pass
            # resolve_self_referencing_fks once every contract exists.
            _fields["overarching_contract"] = None
            many_to_many_map_ids["evidence_ids"] = get_mapped_ids(
                _fields.pop("evidences", []), link_dump_database_ids
            )
            many_to_many_map_ids["solution_ids"] = get_mapped_ids(
                _fields.pop("solutions", []), link_dump_database_ids
            )

        case "ebiosrmstudy":
            _fields.update(
                {
                    "risk_matrix": RiskMatrix.objects.get(
                        urn=_fields.get("risk_matrix")
                    ),
                    "reference_entity": Entity.objects.get(
                        id=link_dump_database_ids.get(_fields["reference_entity"])
                    ),
                }
            )
            many_to_many_map_ids.update(
                {
                    "asset_ids": get_mapped_ids(
                        _fields.pop("assets", []), link_dump_database_ids
                    ),
                    "compliance_assessment_ids": get_mapped_ids(
                        _fields.pop("compliance_assessments", []),
                        link_dump_database_ids,
                    ),
                }
            )

        case "fearedevent":
            _fields["ebios_rm_study"] = EbiosRMStudy.objects.get(
                id=link_dump_database_ids.get(_fields["ebios_rm_study"])
            )
            many_to_many_map_ids.update(
                {
                    "qualification_ids": import_terminologies(
                        _fields.pop("qualifications", []),
                        Terminology.FieldPath.QUALIFICATIONS,
                    ),
                    "asset_ids": get_mapped_ids(
                        _fields.pop("assets", []), link_dump_database_ids
                    ),
                }
            )

        case "roto":
            _fields["ebios_rm_study"] = EbiosRMStudy.objects.get(
                id=link_dump_database_ids.get(_fields["ebios_rm_study"])
            )
            many_to_many_map_ids["feared_event_ids"] = get_mapped_ids(
                _fields.pop("feared_events", []), link_dump_database_ids
            )
            _fields["risk_origin"] = import_terminologies(
                _fields["risk_origin"],
                Terminology.FieldPath.ROTO_RISK_ORIGIN,
            )
            _fields["target_objective_category"] = import_terminologies(
                _fields.get("target_objective_category"),
                Terminology.FieldPath.ROTO_TARGET_OBJECTIVE_CATEGORY,
            )

        case "stakeholder":
            _fields.update(
                {
                    "ebios_rm_study": EbiosRMStudy.objects.get(
                        id=link_dump_database_ids.get(_fields["ebios_rm_study"])
                    ),
                    "entity": Entity.objects.get(
                        id=link_dump_database_ids.get(_fields["entity"])
                    ),
                }
            )
            _fields["category"] = import_terminologies(
                _fields["category"],
                Terminology.FieldPath.ENTITY_RELATIONSHIP,
            )
            many_to_many_map_ids["applied_controls"] = get_mapped_ids(
                _fields.pop("applied_controls", []), link_dump_database_ids
            )

        case "strategicscenario":
            _fields.update(
                {
                    "ebios_rm_study": EbiosRMStudy.objects.get(
                        id=link_dump_database_ids.get(_fields["ebios_rm_study"])
                    ),
                    "ro_to_couple": RoTo.objects.get(
                        id=link_dump_database_ids.get(_fields["ro_to_couple"])
                    ),
                    "focused_feared_event": FearedEvent.objects.filter(
                        id=link_dump_database_ids.get(
                            _fields.get("focused_feared_event")
                        )
                    ).first(),
                }
            )

        case "attackpath":
            _fields.update(
                {
                    "ebios_rm_study": EbiosRMStudy.objects.get(
                        id=link_dump_database_ids.get(_fields["ebios_rm_study"])
                    ),
                    "strategic_scenario": StrategicScenario.objects.get(
                        id=link_dump_database_ids.get(_fields["strategic_scenario"])
                    ),
                }
            )
            many_to_many_map_ids["stakeholder_ids"] = get_mapped_ids(
                _fields.pop("stakeholders", []), link_dump_database_ids
            )

        case "technique":
            # Library techniques never reach here: create_batch maps them to
            # their urn. A custom one still carries referential links as urns.
            # urn is unique but nullable, so `urn=None` matches every custom
            # row — never look one up for a missing link.
            catalog_urn = _fields.get("catalog")
            _fields["catalog"] = (
                TTPCatalog.objects.filter(urn=catalog_urn).first()
                if catalog_urn
                else None
            )
            parent_urn = _fields.get("parent")
            _fields["parent"] = (
                Technique.objects.filter(urn=parent_urn).first() if parent_urn else None
            )
            many_to_many_map_ids["tactic_urns"] = _fields.pop("tactics", [])
            many_to_many_map_ids["reference_control_urns"] = _fields.pop(
                "reference_controls", []
            )

        case "operationalscenario":
            _fields.update(
                {
                    "ebios_rm_study": EbiosRMStudy.objects.get(
                        id=link_dump_database_ids.get(_fields["ebios_rm_study"])
                    ),
                    "attack_path": AttackPath.objects.get(
                        id=link_dump_database_ids.get(_fields["attack_path"])
                    ),
                }
            )
            many_to_many_map_ids["threat_ids"] = get_mapped_ids(
                _fields.pop("threats", []), link_dump_database_ids
            )
            many_to_many_map_ids["technique_ids"] = get_mapped_ids(
                _fields.pop("techniques", []), link_dump_database_ids
            )

        case "findingsassessment":
            perimeter_id = link_dump_database_ids.get(_fields.get("perimeter"))
            _fields["perimeter"] = (
                Perimeter.objects.filter(id=perimeter_id).first()
                if perimeter_id
                else None
            )
            audit_id = link_dump_database_ids.get(_fields.get("compliance_assessment"))
            _fields["compliance_assessment"] = (
                ComplianceAssessment.objects.filter(id=audit_id).first()
                if audit_id
                else None
            )
            many_to_many_map_ids["evidence_ids"] = get_mapped_ids(
                _fields.pop("evidences", []), link_dump_database_ids
            )

        case "finding":
            findings_assessment_id = link_dump_database_ids.get(
                _fields.get("findings_assessment")
            )
            _fields["findings_assessment"] = (
                FindingsAssessment.objects.filter(id=findings_assessment_id).first()
                if findings_assessment_id
                else None
            )
            # Optional links: the asset may live outside the exported domain
            # and the requirement node's framework may not be loaded on the
            # target instance, so drop the link rather than fail the import.
            asset_id = link_dump_database_ids.get(_fields.get("asset"))
            _fields["asset"] = (
                Asset.objects.filter(id=asset_id).first() if asset_id else None
            )
            requirement_node_urn = _fields.get("requirement_node")
            _fields["requirement_node"] = (
                RequirementNode.objects.filter(urn=requirement_node_urn).first()
                if requirement_node_urn
                else None
            )
            for field in (
                "threats",
                "vulnerabilities",
                "reference_controls",
                "applied_controls",
                "evidences",
            ):
                many_to_many_map_ids[f"{field}_ids"] = get_mapped_ids(
                    _fields.pop(field, []), link_dump_database_ids
                )

        case "riskacceptance":
            many_to_many_map_ids["risk_scenarios_ids"] = get_mapped_ids(
                _fields.pop("risk_scenarios", []), link_dump_database_ids
            )

        case "incident":
            for field in (
                "threats",
                "assets",
                "entities",
                "vulnerabilities",
                "applied_controls",
            ):
                many_to_many_map_ids[f"{field}_ids"] = get_mapped_ids(
                    _fields.pop(field, []), link_dump_database_ids
                )
            many_to_many_map_ids["qualifications"] = import_terminologies(
                _fields.pop("qualifications", []), Terminology.FieldPath.QUALIFICATIONS
            )

        case "campaign":
            many_to_many_map_ids["framework_urns"] = _fields.pop("frameworks", [])
            many_to_many_map_ids["perimeters_ids"] = get_mapped_ids(
                _fields.pop("perimeters", []), link_dump_database_ids
            )
            many_to_many_map_ids["entities_ids"] = get_mapped_ids(
                _fields.pop("entities", []), link_dump_database_ids
            )

        case "tasktemplate":
            for field in (
                "evidences",
                "assets",
                "applied_controls",
                "compliance_assessments",
                "requirement_assessments",
                "risk_assessments",
                "findings_assessment",
                "vulnerabilities",
            ):
                many_to_many_map_ids[f"{field}_ids"] = get_mapped_ids(
                    _fields.pop(field, []), link_dump_database_ids
                )

        case "tasknode":
            tt_id = link_dump_database_ids.get(_fields.get("task_template"))
            _fields["task_template"] = (
                TaskTemplate.objects.filter(id=tt_id).first() if tt_id else None
            )
            many_to_many_map_ids["evidences_ids"] = get_mapped_ids(
                _fields.pop("evidences", []), link_dump_database_ids
            )

        case "securityexception":
            # Reverse M2M targets (Asset/AppliedControl/etc.) may be created
            # after SecurityException in the topo sort, so we only drop the
            # hash lists here and resolve them in a post-pass once every
            # object exists. See resolve_security_exception_m2m.
            for field in (
                "assets",
                "applied_controls",
                "vulnerabilities",
                "risk_scenarios",
                "requirement_assessments",
                "evidences",
            ):
                _fields.pop(field, None)

    return _fields


def set_many_to_many_relations(
    model: type[models.Model],
    obj: models.Model,
    many_to_many_map_ids: dict[str, QuerySet | List[UUID | str] | None],
) -> None:
    """Set M2M relations on a freshly-created object."""
    model_name = model._meta.model_name

    match model_name:
        case "complianceassessment":
            if evidence_ids := many_to_many_map_ids.get("evidence_ids"):
                obj.evidences.set(Evidence.objects.filter(id__in=evidence_ids))
            if asset_ids := many_to_many_map_ids.get("asset_ids"):
                obj.assets.set(Asset.objects.filter(id__in=asset_ids))

        case "appliedcontrol":
            if evidence_ids := many_to_many_map_ids.get("evidence_ids"):
                obj.evidences.set(Evidence.objects.filter(id__in=evidence_ids))

            if objectives_ids := many_to_many_map_ids.get("objective_ids"):
                obj.objectives.set(
                    OrganisationObjective.objects.filter(id__in=objectives_ids)
                )
            if asset_ids := many_to_many_map_ids.get("asset_ids"):
                obj.assets.set(Asset.objects.filter(id__in=asset_ids))

        case "requirementassessment":
            if applied_control_ids := many_to_many_map_ids.get("applied_controls"):
                obj.applied_controls.set(
                    AppliedControl.objects.filter(id__in=applied_control_ids)
                )
            if evidence_ids := many_to_many_map_ids.get("evidence_ids"):
                obj.evidences.set(Evidence.objects.filter(id__in=evidence_ids))

        case "requirementassignment":
            if ra_ids := many_to_many_map_ids.get("requirement_assessment_ids"):
                obj.requirement_assessments.set(
                    RequirementAssessment.objects.filter(id__in=ra_ids)
                )

        case "vulnerability":
            for key, mcls, attr in (
                ("applied_controls_ids", AppliedControl, "applied_controls"),
                ("assets_ids", Asset, "assets"),
                ("evidences_ids", Evidence, "evidences"),
            ):
                if ids := many_to_many_map_ids.get(key):
                    getattr(obj, attr).set(mcls.objects.filter(id__in=ids))
            for key, mcls, attr in (
                ("security_advisories_refs", SecurityAdvisory, "security_advisories"),
                ("cwes_refs", CWE, "cwes"),
            ):
                if ref_ids := many_to_many_map_ids.get(key):
                    getattr(obj, attr).set(
                        _imported_catalog_entries(mcls, ref_ids, vulnerability=obj.name)
                    )

        case "riskscenario":
            if threat_ids := many_to_many_map_ids.get("threat_ids"):
                uuids, urns = split_uuids_urns(threat_ids)
                obj.threats.set(
                    Threat.objects.filter(Q(id__in=uuids) | Q(urn__in=urns))
                )
            if qualification_ids := many_to_many_map_ids.get("qualification_ids"):
                obj.qualifications.set(qualification_ids)

            for field, model_class in {
                "vulnerability_ids": (Vulnerability, "vulnerabilities"),
                "asset_ids": (Asset, "assets"),
                "applied_control_ids": (AppliedControl, "applied_controls"),
                "existing_applied_control_ids": (
                    AppliedControl,
                    "existing_applied_controls",
                ),
            }.items():
                if ids := many_to_many_map_ids.get(field):
                    getattr(obj, model_class[1]).set(
                        model_class[0].objects.filter(id__in=ids)
                    )

        case "ebiosrmstudy":
            if asset_ids := many_to_many_map_ids.get("asset_ids"):
                obj.assets.set(Asset.objects.filter(id__in=asset_ids))
            if compliance_assessment_ids := many_to_many_map_ids.get(
                "compliance_assessment_ids"
            ):
                obj.compliance_assessments.set(
                    ComplianceAssessment.objects.filter(
                        id__in=compliance_assessment_ids
                    )
                )

        case "fearedevent":
            if qualification_ids := many_to_many_map_ids.get("qualification_ids"):
                obj.qualifications.set(qualification_ids)

            if asset_ids := many_to_many_map_ids.get("asset_ids"):
                obj.assets.set(Asset.objects.filter(id__in=asset_ids))

        case "roto":
            if feared_event_ids := many_to_many_map_ids.get("feared_event_ids"):
                obj.feared_events.set(
                    FearedEvent.objects.filter(id__in=feared_event_ids)
                )

        case "stakeholder":
            if applied_control_ids := many_to_many_map_ids.get("applied_controls"):
                obj.applied_controls.set(
                    AppliedControl.objects.filter(id__in=applied_control_ids)
                )

        case "attackpath":
            if stakeholder_ids := many_to_many_map_ids.get("stakeholder_ids"):
                obj.stakeholders.set(Stakeholder.objects.filter(id__in=stakeholder_ids))

        case "technique":
            if tactic_urns := many_to_many_map_ids.get("tactic_urns"):
                obj.tactics.set(Tactic.objects.filter(urn__in=tactic_urns))
            if ref_control_urns := many_to_many_map_ids.get("reference_control_urns"):
                obj.reference_controls.set(
                    ReferenceControl.objects.filter(urn__in=ref_control_urns)
                )

        case "operationalscenario":
            if threat_ids := many_to_many_map_ids.get("threat_ids"):
                uuids, urns = split_uuids_urns(threat_ids)
                obj.threats.set(
                    Threat.objects.filter(Q(id__in=uuids) | Q(urn__in=urns))
                )
            if technique_ids := many_to_many_map_ids.get("technique_ids"):
                uuids, urns = split_uuids_urns(technique_ids)
                obj.techniques.set(
                    Technique.objects.filter(Q(id__in=uuids) | Q(urn__in=urns))
                )

        case "answer":
            if urns := many_to_many_map_ids.get("selected_choices_urns"):
                if obj.question.type not in (
                    Question.Type.UNIQUE_CHOICE,
                    Question.Type.MULTIPLE_CHOICE,
                ):
                    logger.warning(
                        "Answer import: choice identifiers (selected_choices_ref_ids/selected_choices_urns) "
                        "provided for non-choice question %s",
                        obj.question.urn,
                    )
                else:
                    choices = list(
                        QuestionChoice.objects.filter(
                            question=obj.question, urn__in=urns
                        )
                    )
                    found_urns = {c.urn for c in choices}
                    missing = set(urns) - found_urns
                    if missing:
                        logger.warning(
                            "Answer import: could not resolve choice urns %s "
                            "for question %s",
                            missing,
                            obj.question.urn,
                        )
                    if (
                        obj.question.type == Question.Type.UNIQUE_CHOICE
                        and len(choices) > 1
                    ):
                        logger.warning(
                            "Answer import: multiple choices provided for "
                            "unique_choice question %s, keeping only first",
                            obj.question.urn,
                        )
                        choices = choices[:1]
                    obj.selected_choices.set(choices)

        case "entity":
            if relationship_ids := many_to_many_map_ids.get("relationship_ids"):
                obj.relationship.set(relationship_ids)
            if tier := many_to_many_map_ids.get("tier"):
                set_entity_tier(obj, tier)

        case "solution":
            if asset_ids := many_to_many_map_ids.get("asset_ids"):
                obj.assets.set(Asset.objects.filter(id__in=asset_ids))
            if tier := many_to_many_map_ids.get("tier"):
                set_solution_tier(obj, tier, propagate=False)

        case "entityassessment":
            if solution_ids := many_to_many_map_ids.get("solution_ids"):
                obj.solutions.set(Solution.objects.filter(id__in=solution_ids))

        case "contract":
            if evidence_ids := many_to_many_map_ids.get("evidence_ids"):
                obj.evidences.set(Evidence.objects.filter(id__in=evidence_ids))
            if solution_ids := many_to_many_map_ids.get("solution_ids"):
                obj.solutions.set(Solution.objects.filter(id__in=solution_ids))

        case "findingsassessment":
            if evidence_ids := many_to_many_map_ids.get("evidence_ids"):
                obj.evidences.set(Evidence.objects.filter(id__in=evidence_ids))

        case "finding":
            if threat_ids := many_to_many_map_ids.get("threats_ids"):
                uuids, urns = split_uuids_urns(threat_ids)
                obj.threats.set(
                    Threat.objects.filter(Q(id__in=uuids) | Q(urn__in=urns))
                )
            if rc_ids := many_to_many_map_ids.get("reference_controls_ids"):
                uuids, urns = split_uuids_urns(rc_ids)
                obj.reference_controls.set(
                    ReferenceControl.objects.filter(Q(id__in=uuids) | Q(urn__in=urns))
                )
            if vuln_ids := many_to_many_map_ids.get("vulnerabilities_ids"):
                obj.vulnerabilities.set(Vulnerability.objects.filter(id__in=vuln_ids))
            if ac_ids := many_to_many_map_ids.get("applied_controls_ids"):
                obj.applied_controls.set(AppliedControl.objects.filter(id__in=ac_ids))
            if evidence_ids := many_to_many_map_ids.get("evidences_ids"):
                obj.evidences.set(Evidence.objects.filter(id__in=evidence_ids))

        case "riskacceptance":
            if rs_ids := many_to_many_map_ids.get("risk_scenarios_ids"):
                obj.risk_scenarios.set(RiskScenario.objects.filter(id__in=rs_ids))

        case "incident":
            if threat_ids := many_to_many_map_ids.get("threats_ids"):
                uuids, urns = split_uuids_urns(threat_ids)
                obj.threats.set(
                    Threat.objects.filter(Q(id__in=uuids) | Q(urn__in=urns))
                )
            if asset_ids := many_to_many_map_ids.get("assets_ids"):
                obj.assets.set(Asset.objects.filter(id__in=asset_ids))
            if entity_ids := many_to_many_map_ids.get("entities_ids"):
                obj.entities.set(Entity.objects.filter(id__in=entity_ids))
            if vulnerability_ids := many_to_many_map_ids.get("vulnerabilities_ids"):
                obj.vulnerabilities.set(
                    Vulnerability.objects.filter(id__in=vulnerability_ids)
                )
            if ac_ids := many_to_many_map_ids.get("applied_controls_ids"):
                obj.applied_controls.set(AppliedControl.objects.filter(id__in=ac_ids))
            if qualifications := many_to_many_map_ids.get("qualifications"):
                obj.qualifications.set(qualifications)

        case "campaign":
            if framework_urns := many_to_many_map_ids.get("framework_urns"):
                obj.frameworks.set(Framework.objects.filter(urn__in=framework_urns))
            if perimeter_ids := many_to_many_map_ids.get("perimeters_ids"):
                obj.perimeters.set(Perimeter.objects.filter(id__in=perimeter_ids))
            if entity_ids := many_to_many_map_ids.get("entities_ids"):
                obj.entities.set(Entity.objects.filter(id__in=entity_ids))

        case "tasktemplate":
            for key, mcls, attr in (
                ("evidences_ids", Evidence, "evidences"),
                ("assets_ids", Asset, "assets"),
                ("applied_controls_ids", AppliedControl, "applied_controls"),
                (
                    "compliance_assessments_ids",
                    ComplianceAssessment,
                    "compliance_assessments",
                ),
                (
                    "requirement_assessments_ids",
                    RequirementAssessment,
                    "requirement_assessments",
                ),
                ("risk_assessments_ids", RiskAssessment, "risk_assessments"),
                (
                    "findings_assessment_ids",
                    FindingsAssessment,
                    "findings_assessment",
                ),
                ("vulnerabilities_ids", Vulnerability, "vulnerabilities"),
            ):
                if ids := many_to_many_map_ids.get(key):
                    getattr(obj, attr).set(mcls.objects.filter(id__in=ids))

        case "tasknode":
            if evidence_ids := many_to_many_map_ids.get("evidences_ids"):
                obj.evidences.set(Evidence.objects.filter(id__in=evidence_ids))


def resolve_security_exception_m2m(
    objects: List[dict], link_dump_database_ids: dict[str, Any]
) -> None:
    """Post-pass: set SecurityException reverse M2Ms once every target exists.

    These relations (assets, applied_controls, vulnerabilities, risk_scenarios,
    requirement_assessments) are defined on the other side, so the topological
    sort doesn't guarantee SE is created last; we resolve them here instead.
    """
    se_model_name = "core.securityexception"
    reverse_m2m = (
        ("assets", Asset),
        ("applied_controls", AppliedControl),
        ("vulnerabilities", Vulnerability),
        ("risk_scenarios", RiskScenario),
        ("requirement_assessments", RequirementAssessment),
        ("evidences", Evidence),
    )
    for obj in objects:
        if obj["model"] != se_model_name:
            continue
        se_db_id = link_dump_database_ids.get(obj["id"])
        if not se_db_id:
            continue
        try:
            se = SecurityException.objects.get(id=se_db_id)
        except SecurityException.DoesNotExist:
            continue
        fields = obj.get("fields", {})
        for field_name, model_cls in reverse_m2m:
            hash_ids = fields.get(field_name) or []
            ids = [
                link_dump_database_ids[h]
                for h in hash_ids
                if h in link_dump_database_ids
            ]
            if ids:
                getattr(se, field_name).set(model_cls.objects.filter(id__in=ids))


def resolve_self_referencing_fks(
    objects: List[dict], link_dump_database_ids: dict[str, Any]
) -> None:
    """Post-pass: wire up nullable self-referencing FKs once every row exists.

    parent_entity / overarching_contract point at another row of the same
    model that may be created in the same batch, so they can't be resolved at
    construction time (link_dump_database_ids is only populated after each
    batch is created). We create those rows with a null parent and set the
    link here. Targets outside the exported scope stay null by design.

    Uses .update() so no model save() side effects (e.g. ActorSync) fire and
    the historical timestamps are left untouched.
    """
    self_ref = (
        ("tprm.entity", Entity, "parent_entity"),
        ("tprm.contract", Contract, "overarching_contract"),
    )
    for model_name, model_cls, field_name in self_ref:
        for obj in objects:
            if obj["model"] != model_name:
                continue
            db_id = link_dump_database_ids.get(obj["id"])
            if not db_id:
                continue
            parent_hash = obj.get("fields", {}).get(field_name)
            parent_id = link_dump_database_ids.get(parent_hash) if parent_hash else None
            if not parent_id:
                continue
            model_cls.objects.filter(id=db_id).update(**{f"{field_name}_id": parent_id})


def resolve_self_referencing_m2m(
    objects: List[dict], link_dump_database_ids: dict[str, Any]
) -> None:
    """Post-pass: set self-referencing M2Ms once every row exists.

    Same reason as resolve_self_referencing_fks: links are mapped before a
    batch is created, so a target in the same batch would be dropped.
    """
    self_ref = (
        ("core.asset", Asset, "parent_assets"),
        ("core.riskscenario", RiskScenario, "antecedent_scenarios"),
    )
    for model_name, model_cls, field_name in self_ref:
        for obj in objects:
            if obj["model"] != model_name:
                continue
            db_id = link_dump_database_ids.get(obj["id"])
            targets = [
                link_dump_database_ids[h]
                for h in obj.get("fields", {}).get(field_name) or []
                if h in link_dump_database_ids
            ]
            if db_id and targets:
                getattr(model_cls.objects.get(id=db_id), field_name).set(
                    model_cls.objects.filter(id__in=targets)
                )


def restore_entity_assessment_enclaves(
    objects: List[dict], link_dump_database_ids: dict[str, Any]
) -> None:
    """Put questionnaires from a pre-enclave dump back into an enclave.

    Such a dump carries no folders, so its audits land flat in the domain — and
    `grant_respondent_access` builds a recursive assignment on `audit.folder`,
    which would hand the respondent everything.

    Decided per assessment, not per dump: an enclave-aware export can still carry
    pre-enclave questionnaires next to migrated ones, and skipping the repair for
    all of them because some enclave travelled would leave those respondents with
    the whole domain. An audit that did arrive in an enclave keeps that placement.

    Only the questionnaire itself moves. Evidence and tasks from a pre-enclave
    dump stay in the domain folder: everything there shares one folder, so
    nothing tells the respondent's uploads from the organisation's, and sweeping
    them into the enclave would hand internal evidence to the third party.
    """
    from tprm.services import enclave_folder

    for obj in objects:
        if obj["model"] != "tprm.entityassessment":
            continue
        db_id = link_dump_database_ids.get(obj["id"])
        if not db_id:
            continue
        entity_assessment = (
            EntityAssessment.objects.filter(id=db_id)
            .select_related("compliance_assessment")
            .first()
        )
        if entity_assessment is None or entity_assessment.compliance_assessment is None:
            continue
        audit = entity_assessment.compliance_assessment
        if audit.folder.content_type == Folder.ContentType.ENCLAVE:
            continue
        enclave = enclave_folder(entity_assessment)
        # .update(): Assessment.save would pull the folder back to the perimeter's.
        ComplianceAssessment.objects.filter(id=audit.id).update(folder=enclave)
        RequirementAssessment.objects.filter(compliance_assessment=audit).update(
            folder=enclave
        )
        Answer.objects.filter(
            requirement_assessment__compliance_assessment=audit
        ).update(folder=enclave)
        # Left in the domain, a respondent could not see it, nor submit their answers.
        RequirementAssignment.objects.filter(compliance_assessment=audit).update(
            folder=enclave
        )


class ActorResolver:
    """Matches exported actor refs (see serdes.utils.actor_ref) to what exists here.

    Users by email, teams of the root folder by name when it is unique there,
    entities through the import's own id map. Nothing is created: what finds no match is dropped and named in
    `unresolved`.
    """

    def __init__(self, link_dump_database_ids: dict[str, Any]):
        self.link_dump_database_ids = link_dump_database_ids
        self.unresolved: set[str] = set()
        self._cache: dict[tuple, Actor | User | None] = {}

    def __call__(self, ref: dict | None, as_user: bool = False) -> Actor | User | None:
        # Exports between #2550 and #3051 carried evidence owners as bare ids of
        # actors that never travelled: skipped, as the import always did.
        if not isinstance(ref, dict) or not ref:
            return None
        key = (as_user, *sorted(ref.items()))
        if key not in self._cache:
            self._cache[key] = self._resolve(ref, as_user)
            if self._cache[key] is None:
                self.unresolved.add(
                    ref.get("user") or ref.get("team") or ref.get("name", ref["entity"])
                )
        return self._cache[key]

    def many(self, refs: list | None, as_user: bool = False) -> set[Actor | User]:
        """What a list of refs resolves to, once each: two refs may meet one actor."""
        return {target for ref in refs or [] if (target := self(ref, as_user))}

    def _resolve(self, ref: dict, as_user: bool) -> Actor | User | None:
        if "user" in ref:
            user = match_user(ref["user"])
            if as_user or user is None:
                return user
            return Actor.objects.filter(user=user).first()
        if as_user:
            return None
        if "team" in ref:
            # Teams elsewhere belong to some other domain, maybe another client's.
            teams = list(
                Team.objects.filter(name=ref["team"], folder=Folder.get_root_folder())[
                    :2
                ]
            )
            if len(teams) != 1:
                return None
            return Actor.objects.filter(team=teams[0]).first()
        # The main entity first: an entity assessment of it exports it, and the
        # import turns it into a plain copy that must not take its place.
        if ref.get("builtin"):
            entity_id = (
                Entity.objects.filter(builtin=True).values_list("id", flat=True).first()
            )
        else:
            entity_id = self.link_dump_database_ids.get(ref["entity"])
        return Actor.objects.filter(entity_id=entity_id).first() if entity_id else None


def match_user(email: str) -> User | None:
    """The exact email, else the one account differing only in case.

    Uniqueness is case-sensitive in the database: two accounts may differ in case
    alone, and picking either would hand one the other's assignments.
    """
    user = User.objects.filter(email=email).first()
    if user is None:
        matches = list(User.objects.filter(email__iexact=email)[:2])
        user = matches[0] if len(matches) == 1 else None
    return user


def restore_actor_links(
    objects: List[dict],
    link_dump_database_ids: dict[str, Any],
    actors: ActorResolver,
) -> None:
    """Post-pass: set owners, authors, assignees... once every row exists.

    Entity actors may be created after the objects naming them. Written straight
    to the tables, a few queries per field rather than per row: that keeps save()
    side effects and assignment notifications (sent by the API serializers) out of
    the import. The audit trail is written apart (log_m2m_additions).
    """
    for model, rows in imported_rows(objects, link_dump_database_ids).items():
        for field in actor_fields(model):
            as_user = field.related_model is not Actor
            if field.many_to_many:
                through = field.remote_field.through
                source = f"{field.m2m_field_name()}_id"
                target = f"{field.m2m_reverse_field_name()}_id"
                added = {
                    db_id: targets
                    for db_id, fields in rows
                    if (targets := actors.many(fields.get(field.name), as_user))
                }
                through.objects.bulk_create(
                    [
                        through(**{source: db_id, target: actor.pk})
                        for db_id, targets in added.items()
                        for actor in targets
                    ],
                    batch_size=BATCH_SIZE,
                )
                # bulk_create sends no m2m_changed: auditlog, its listener on the
                # fields it tracks, would miss who the import assigned.
                if added and m2m_changed.has_listeners(through):
                    log_m2m_additions(model, field.name, added)
                continue
            by_target: dict[Any, list] = defaultdict(list)
            for db_id, fields in rows:
                value = fields.get(field.name)
                if not value or not (actor := actors(value, as_user)):
                    continue
                if model is RiskAcceptance and not approver_can_decide(db_id, actor):
                    # The API refuses such an approver: drop it the same way.
                    actors.unresolved.add(actor.email)
                    continue
                by_target[actor.pk].append(db_id)
            for pk, ids in by_target.items():
                model.objects.filter(id__in=ids).update(**{field.attname: pk})


def log_m2m_additions(
    model: type[models.Model], field_name: str, added: dict[Any, set]
) -> None:
    """The entries auditlog writes on m2m_changed (LogEntryManager.log_m2m_changes),
    in one insert. pre_save goes out by hand: auditlog's set_actor hooks it to stamp
    the user behind the request, here whoever imports."""
    from auditlog import get_logentry_model
    from auditlog.cid import get_cid

    log_entry = get_logentry_model()
    content_type = ContentType.objects.get_for_model(model)
    cid = get_cid()
    entries = []
    for instance in model.objects.filter(id__in=added):
        get_additional_data = getattr(instance, "get_additional_data", None)
        entry = log_entry(
            content_type=content_type,
            object_pk=str(instance.pk),
            object_repr=smart_str(instance),
            action=log_entry.Action.UPDATE,
            changes={
                field_name: {
                    "type": "m2m",
                    "operation": "add",
                    "objects": sorted(smart_str(a) for a in added[instance.pk]),
                }
            },
            additional_data=get_additional_data()
            if callable(get_additional_data)
            else None,
            cid=cid,
        )
        pre_save.send(
            sender=log_entry,
            instance=entry,
            raw=False,
            using=log_entry.objects.db,
            update_fields=None,
        )
        entries.append(entry)
    log_entry.objects.bulk_create(entries, batch_size=BATCH_SIZE)


def imported_rows(
    objects: List[dict], link_dump_database_ids: dict[str, Any]
) -> dict[type[models.Model], list[tuple[Any, dict]]]:
    """(database id, dumped fields) of every created object, by model."""
    models_map = get_models_map(objects)
    rows = defaultdict(list)
    for obj in objects:
        if db_id := link_dump_database_ids.get(obj["id"]):
            rows[models_map[obj["model"]]].append((db_id, obj.get("fields", {})))
    return rows


def approver_can_decide(acceptance_id, approver: User) -> bool:
    acceptance = RiskAcceptance.objects.get(id=acceptance_id)
    return RiskAcceptance.approver_can_decide(
        approver, acceptance.folder, acceptance.risk_scenarios.all()
    )


def restore_commitments(
    objects: List[dict],
    link_dump_database_ids: dict[str, Any],
    actors: ActorResolver,
) -> None:
    """Post-pass: recreate every commitment cycle of the imported objects."""
    rows: list[Commitment] = []
    timestamps: list[dict[str, str]] = []
    for model, targets in imported_rows(objects, link_dump_database_ids).items():
        targets = [(i, f) for i, f in targets if f.get("commitments")]
        if not targets:
            continue
        content_type = ContentType.objects.get_for_model(model)
        ids = [db_id for db_id, _ in targets]
        # bulk_create skips Commitment.save, which copies the target's folder.
        folders = dict(model.objects.filter(id__in=ids).values_list("id", "folder_id"))
        actor_field = model.COMMITMENT_ACTOR_FIELD
        accountable = set(
            model.objects.filter(
                id__in=ids, **{f"{actor_field}__isnull": False}
            ).values_list("id", flat=True)
        )
        for db_id, fields in targets:
            rows_and_stamps = commitment_rows(
                fields,
                content_type,
                db_id,
                folders.get(db_id),
                actors,
                # Accountable in the source but none found here: with nobody left on
                # the owner side, anyone could close the promise
                # (core.commitment.side_allows).
                accountable_lost=bool(fields.get(actor_field))
                and db_id not in accountable,
            )
            for row, stamps in rows_and_stamps:
                rows.append(row)
                timestamps.append(stamps)
    created = Commitment.objects.bulk_create(rows, batch_size=BATCH_SIZE)
    stamped = []
    for row, stamps in zip(created, timestamps):
        # auto_now(_add) overwrote both: the cycles are ordered by created_at and
        # the history reads updated_at as a closed cycle's closing time.
        if stamps:
            for key, value in stamps.items():
                setattr(row, key, value)
            stamped.append(row)
    # bulk_update, unlike save(), leaves auto_now alone.
    Commitment.objects.bulk_update(
        stamped, ["created_at", "updated_at"], batch_size=BATCH_SIZE
    )


def commitment_rows(
    fields: dict,
    content_type: ContentType,
    db_id,
    folder_id,
    actors: ActorResolver,
    accountable_lost: bool,
) -> list[tuple[Commitment, dict]]:
    """The unsaved cycles of one target, each with the timestamps to put back."""
    entries = fields["commitments"]
    if accountable_lost:
        entries = reopen_orphaned_promise(entries)
    result = []
    for entry in entries:
        row = Commitment(
            content_type=content_type,
            object_id=db_id,
            folder_id=folder_id,
            state=entry["state"],
            committed_eta=entry.get("committed_eta"),
            committed_by=actors(entry.get("committed_by")),
            committed_at=entry.get("committed_at"),
            notes=entry.get("notes"),
            is_current=entry.get("is_current", False),
        )
        stamps = {
            key: entry[key] for key in ("created_at", "updated_at") if entry.get(key)
        }
        result.append((row, stamps))
    return result


def reopen_orphaned_promise(entries: list[dict]) -> list[dict]:
    """Reopen a live promise whose accountable side did not survive the import.

    Done as a renegotiation would (core.commitment.apply_transition): the promise
    closes now, its date carries over to a new cycle in negotiation.
    """
    reopened = []
    for entry in entries:
        if entry.get("is_current") and entry["state"] == Commitment.State.COMMITTED:
            # No updated_at: the cycle closes at import time, not at its last edit.
            reopened.append({**entry, "is_current": False, "updated_at": None})
            reopened.append(
                {
                    "state": Commitment.State.IN_NEGOTIATION,
                    "committed_eta": entry.get("committed_eta"),
                    "notes": Commitment.REOPENED_ON_IMPORT,
                    "is_current": True,
                }
            )
        else:
            reopened.append(entry)
    return reopened


def grant_imported_respondent_access(
    objects: List[dict],
    link_dump_database_ids: dict[str, Any],
    actors: ActorResolver,
) -> None:
    """Let restored representatives into their questionnaire and onto its rows.

    restore_actor_links sets them with .set(), which skips the serializer that
    grants this access. A respondent also sees no row they are not assigned
    (core.utils.respondent_hidden_rows): assignments travel now, but not in older
    dumps, nor when none of their actors was found here.
    """
    from core.utils import ensure_audit_assignment
    from tprm.services import grant_respondent_access

    ids = [
        link_dump_database_ids[obj["id"]]
        for obj in objects
        if obj["model"] == "tprm.entityassessment"
        and obj["id"] in link_dump_database_ids
    ]
    # An email can match an internal account here: the API never makes one a
    # representative, and grant_respondent_access would only log it.
    internal = EntityAssessment.representatives.through.objects.filter(
        entityassessment_id__in=ids, user__is_third_party=False
    )
    actors.unresolved.update(internal.values_list("user__email", flat=True))
    internal.delete()
    # Nor an entity's contact: through Actor.get_all_for_user, the account would act
    # for the vendor, a link the API refuses (errorUserAlreadyExistsAsInternal).
    internal_contacts = Representative.objects.filter(
        id__in=[
            link_dump_database_ids[obj["id"]]
            for obj in objects
            if obj["model"] == "tprm.representative"
            and obj["id"] in link_dump_database_ids
        ],
        user__is_third_party=False,
    )
    actors.unresolved.update(internal_contacts.values_list("user__email", flat=True))
    internal_contacts.update(user=None)
    # Only assessments with restored representatives: with none, both calls fall
    # back to the entity's contacts, granting access nobody chose on import.
    for entity_assessment in (
        EntityAssessment.objects.filter(
            id__in=ids,
            compliance_assessment__isnull=False,
            representatives__isnull=False,
        )
        .distinct()
        .select_related("compliance_assessment__folder")
    ):
        grant_respondent_access(entity_assessment)
        # Only fills a gap, as when the audit is mailed (core.views mailing): a
        # restored assignment someone holds keeps its rows and its status.
        ensure_audit_assignment(entity_assessment.compliance_assessment)


def split_uuids_urns(ids: List[str]) -> Tuple[List[UUID], List[str]]:
    """Split a list of strings into UUIDs and URNs."""
    uuids: list[UUID] = []
    urns: list[str] = []
    for item in ids:
        try:
            uuids.append(UUID(str(item)))
        except ValueError:
            urns.append(item)
    return uuids, urns
