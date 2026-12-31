import io
from dataclasses import replace
from typing import Optional
from xml.etree.ElementTree import ParseError


from core.models import (
    AppliedControl,
    Asset,
    Folder,
    RiskMatrix,
    Terminology,
)
from core.serializers import (
    AppliedControlWriteSerializer,
    AssetWriteSerializer,
    RiskAssessmentWriteSerializer,
)
from data_wizard.arm_helpers import (
    ARM_ARCHIVE_ERRORS,
    ARMArchiveError,
    process_arm_file,
)
from ebios_rm.models import (
    AttackPath,
    EbiosRMStudy,
    ElementaryAction,
    FearedEvent,
    KillChain,
    RoTo,
    Stakeholder,
    StrategicScenario,
)
from ebios_rm.serializers import (
    EbiosRMStudyWriteSerializer,
)

from tprm.models import Entity

from ..ebios_rm_excel_helpers import (
    process_excel_file as process_ebios_rm_excel,
)
from ..egerie_xml_helpers import (
    map_egerie_status,
    quartile_to_index,
)
from ..egerie_xml_helpers import (
    process_xml_file as process_egerie_xml,
)

from .consumers import AppliedControlRecordConsumer, RiskAssessmentRecordConsumer
from .helpers import (
    BaseContext,
    ConflictMode,
    logger,
    readable_error,
    resolve_container_name,
)


class EbiosRMImportMixin:
    """LoadFileView methods for EBIOS RM imports (ARM, Excel, EGERIE XML)."""

    def _process_ebios_rm_study_arm(
        self,
        request,
        excel_file: io.BytesIO,
        folder_id,
        matrix_id,
        on_conflict=ConflictMode.STOP,
    ):
        """
        Process EBIOS RM Study import from ARM Excel format.
        This creates an EbiosRMStudy with Workshop 1, 2, and 3 objects:
        - Workshop 1: Assets, Feared Events, Applied Controls
        - Workshop 2: RoTo Couples
        - Workshop 3: Stakeholders, Strategic Scenarios, Attack Paths
        """

        results = {
            "successful": 0,
            "failed": 0,
            "errors": [],
            "details": {
                "study": None,
                "assets_created": 0,
                "assets_updated": 0,
                "assets_skipped": 0,
                "feared_events_created": 0,
                "feared_events_updated": 0,
                "feared_events_skipped": 0,
                "applied_controls_created": 0,
                "applied_controls_updated": 0,
                "applied_controls_skipped": 0,
            },
        }

        try:
            # Validate folder exists
            folder = Folder.objects.get(id=folder_id)

            # Validate matrix exists
            risk_matrix = None
            if matrix_id:
                risk_matrix = RiskMatrix.objects.get(id=matrix_id)

            # Parse ARM Excel file
            excel_file.seek(0)
            try:
                arm_data = process_arm_file(excel_file.read())
            except ARMArchiveError as e:
                logger.warning("Invalid ARM archive", error=e)
                results["failed"] = 1
                results["errors"].append({"error": ARM_ARCHIVE_ERRORS[e.code]})
                return results

            results["warnings"] = [
                {
                    "sheet": key,
                    "warning": "Sheet not found in the ARM file, related data was not imported",
                }
                for key in arm_data.get("missing_sheets", [])
            ] + [
                {
                    "file": name,
                    "warning": "File not recognized as an ARM table, it was not imported",
                }
                for name in arm_data.get("unrecognized_files", [])
            ]

            # Generate study name
            study_name = resolve_container_name(request, "EBIOS_RM_Study")

            # Use missions as description
            study_description = arm_data.get("study_description", "")

            # =========================================================
            # Step 1: Create Assets (primary and supporting)
            # =========================================================
            stopped = False
            asset_name_to_id = {}
            # Track parent relationships to set up after all assets are created
            # Format: {child_name_lower: parent_name}
            supporting_asset_parents = {}
            # Track primary -> supporting relationships from Base de valeurs métier
            # Format: {primary_name_lower: [supporting_name1, supporting_name2, ...]}
            primary_to_supporting = {}

            # Create supporting assets first (from dedicated sheet)
            for asset_data in arm_data.get("supporting_assets", []):
                try:
                    asset_name = asset_data["name"]
                    # Check for existing asset with the same name in this folder
                    existing_asset = Asset.objects.filter(
                        name__iexact=asset_name,
                        folder=folder,
                    ).first()

                    if existing_asset:
                        match on_conflict:
                            case ConflictMode.SKIP:
                                asset_name_to_id[asset_name.lower()] = existing_asset.id
                                results["details"]["assets_skipped"] += 1
                                if asset_data.get("parent_name"):
                                    supporting_asset_parents[asset_name.lower()] = (
                                        asset_data["parent_name"]
                                    )
                                continue
                            case ConflictMode.STOP:
                                results["errors"].append(
                                    {
                                        "asset": asset_name,
                                        "error": "Asset already exists (conflict policy: stop)",
                                    }
                                )
                                stopped = True
                                break
                            case ConflictMode.UPDATE:
                                existing_asset.description = asset_data.get(
                                    "description", existing_asset.description
                                )
                                existing_asset.type = "SP"
                                existing_asset.save()
                                asset_name_to_id[asset_name.lower()] = existing_asset.id
                                results["details"]["assets_updated"] += 1
                                if asset_data.get("parent_name"):
                                    supporting_asset_parents[asset_name.lower()] = (
                                        asset_data["parent_name"]
                                    )
                                continue

                    serializer = AssetWriteSerializer(
                        data={
                            "name": asset_name,
                            "description": asset_data["description"],
                            "type": "SP",
                            "folder": folder_id,
                        },
                        context={"request": request},
                    )
                    if serializer.is_valid():
                        asset = serializer.save()
                        asset_name_to_id[asset_name.lower()] = asset.id
                        results["details"]["assets_created"] += 1

                        # Track parent relationship if specified
                        if asset_data.get("parent_name"):
                            supporting_asset_parents[asset_name.lower()] = asset_data[
                                "parent_name"
                            ]
                    else:
                        results["errors"].append(
                            {"asset": asset_name, "error": serializer.errors}
                        )
                except Exception as e:
                    results["errors"].append(
                        {"asset": asset_data["name"], "error": readable_error(e)}
                    )

            # Create primary assets and their linked supporting assets
            for asset_data in arm_data.get("primary_assets", []):
                try:
                    # Track supporting assets for this primary asset
                    supporting_names = asset_data.get("supporting_asset_names", [])
                    if supporting_names:
                        primary_to_supporting[asset_data["name"].lower()] = (
                            supporting_names
                        )

                    # Create any supporting assets mentioned in this primary asset
                    for supporting_name in supporting_names:
                        if supporting_name.lower() not in asset_name_to_id:
                            # Check for existing asset
                            existing_sp = Asset.objects.filter(
                                name__iexact=supporting_name,
                                folder=folder,
                            ).first()

                            if existing_sp:
                                asset_name_to_id[supporting_name.lower()] = (
                                    existing_sp.id
                                )
                                match on_conflict:
                                    case ConflictMode.SKIP:
                                        results["details"]["assets_skipped"] += 1
                                    case ConflictMode.STOP:
                                        results["errors"].append(
                                            {
                                                "asset": supporting_name,
                                                "error": "Asset already exists (conflict policy: stop)",
                                            }
                                        )
                                        stopped = True
                                        break
                                    case ConflictMode.UPDATE:
                                        existing_sp.type = "SP"
                                        existing_sp.save()
                                        results["details"]["assets_updated"] += 1
                                continue

                            serializer = AssetWriteSerializer(
                                data={
                                    "name": supporting_name,
                                    "type": "SP",
                                    "folder": folder_id,
                                },
                                context={"request": request},
                            )
                            if serializer.is_valid():
                                asset = serializer.save()
                                asset_name_to_id[supporting_name.lower()] = asset.id
                                results["details"]["assets_created"] += 1

                    if stopped:
                        break

                    # Check for existing primary asset
                    primary_name = asset_data["name"]
                    existing_primary = Asset.objects.filter(
                        name__iexact=primary_name,
                        folder=folder,
                    ).first()

                    if existing_primary:
                        match on_conflict:
                            case ConflictMode.SKIP:
                                asset_name_to_id[primary_name.lower()] = (
                                    existing_primary.id
                                )
                                results["details"]["assets_skipped"] += 1
                                continue
                            case ConflictMode.STOP:
                                results["errors"].append(
                                    {
                                        "asset": primary_name,
                                        "error": "Asset already exists (conflict policy: stop)",
                                    }
                                )
                                stopped = True
                                break
                            case ConflictMode.UPDATE:
                                existing_primary.description = asset_data.get(
                                    "description", existing_primary.description
                                )
                                existing_primary.type = "PR"
                                existing_primary.save()
                                asset_name_to_id[primary_name.lower()] = (
                                    existing_primary.id
                                )
                                results["details"]["assets_updated"] += 1
                                continue

                    # Create the primary asset
                    serializer = AssetWriteSerializer(
                        data={
                            "name": primary_name,
                            "description": asset_data["description"],
                            "type": "PR",
                            "folder": folder_id,
                        },
                        context={"request": request},
                    )
                    if serializer.is_valid():
                        asset = serializer.save()
                        asset_name_to_id[primary_name.lower()] = asset.id
                        results["details"]["assets_created"] += 1
                    else:
                        results["errors"].append(
                            {"asset": primary_name, "error": serializer.errors}
                        )
                except Exception as e:
                    results["errors"].append(
                        {"asset": asset_data["name"], "error": readable_error(e)}
                    )

            if stopped:
                return results

            # =========================================================
            # Step 1b: Set up asset parent relationships
            # =========================================================
            logger.info(
                f"Setting up asset hierarchy: "
                f"{len(supporting_asset_parents)} explicit parents, "
                f"{len(primary_to_supporting)} primary->supporting mappings"
            )

            # First, apply explicit parent relationships from "Bien support parent"
            for child_name_lower, parent_name in supporting_asset_parents.items():
                child_id = asset_name_to_id.get(child_name_lower)
                parent_id = asset_name_to_id.get(parent_name.lower())
                if child_id and parent_id:
                    try:
                        child_asset = Asset.objects.get(id=child_id)
                        child_asset.parent_assets.add(parent_id)
                        logger.info(
                            f"Set explicit parent '{parent_name}' for asset '{child_name_lower}'"
                        )
                    except Exception as e:
                        logger.warning(f"Failed to set parent for asset: {e}")

            # Then, for supporting assets, use primary asset from "Base de valeurs métier" as parent
            for primary_name_lower, supporting_names in primary_to_supporting.items():
                primary_id = asset_name_to_id.get(primary_name_lower)
                if not primary_id:
                    logger.warning(
                        f"Primary asset '{primary_name_lower}' not found in asset_name_to_id"
                    )
                    continue

                primary_asset = Asset.objects.get(id=primary_id)

                for supporting_name in supporting_names:
                    supporting_name_lower = supporting_name.lower()
                    supporting_id = asset_name_to_id.get(supporting_name_lower)

                    if supporting_id:
                        try:
                            supporting_asset = Asset.objects.get(id=supporting_id)
                            # Add primary as parent of supporting (supporting.parent_assets contains primary)
                            supporting_asset.parent_assets.add(primary_id)
                            logger.info(
                                f"Linked: '{supporting_name}' -> parent: '{primary_asset.name}'"
                            )
                        except Exception as e:
                            logger.warning(
                                f"Failed to set parent for asset '{supporting_name}': {e}"
                            )
                    else:
                        logger.debug(
                            f"Supporting asset '{supporting_name}' not found in asset_name_to_id"
                        )

            if stopped:
                return results

            # =========================================================
            # Step 2: Create Applied Controls
            # =========================================================
            for control_data in arm_data.get("applied_controls", []):
                try:
                    control_name = control_data["name"]
                    # Check for existing applied control with the same name in this folder
                    existing_control = AppliedControl.objects.filter(
                        name__iexact=control_name,
                        folder=folder,
                    ).first()

                    if existing_control:
                        match on_conflict:
                            case ConflictMode.SKIP:
                                results["details"]["applied_controls_skipped"] += 1
                                continue
                            case ConflictMode.STOP:
                                results["errors"].append(
                                    {
                                        "control": control_name,
                                        "error": "Applied control already exists (conflict policy: stop)",
                                    }
                                )
                                stopped = True
                                break
                            case ConflictMode.UPDATE:
                                existing_control.description = control_data.get(
                                    "description", existing_control.description
                                )
                                if control_data.get("ref_id"):
                                    existing_control.ref_id = control_data["ref_id"]
                                if control_data.get("status"):
                                    existing_control.status = control_data["status"]
                                existing_control.save()
                                results["details"]["applied_controls_updated"] += 1
                                continue

                    serializer = AppliedControlWriteSerializer(
                        data={
                            "name": control_name,
                            "description": control_data["description"],
                            "ref_id": control_data["ref_id"] or None,
                            "folder": folder_id,
                            **(
                                {"status": control_data["status"]}
                                if control_data.get("status")
                                else {}
                            ),
                        },
                        context={"request": request},
                    )
                    if serializer.is_valid():
                        serializer.save()
                        results["details"]["applied_controls_created"] += 1
                    else:
                        results["errors"].append(
                            {
                                "control": control_name,
                                "error": serializer.errors,
                            }
                        )
                except Exception as e:
                    results["errors"].append(
                        {"control": control_data["name"], "error": readable_error(e)}
                    )

            if stopped:
                return results

            # =========================================================
            # Step 3: Create EBIOS RM Study
            # =========================================================
            study_data = {
                "name": study_name,
                "folder": folder_id,
                "description": study_description,
            }

            if risk_matrix:
                study_data["risk_matrix"] = matrix_id

            serializer = EbiosRMStudyWriteSerializer(
                data=study_data, context={"request": request}
            )

            if serializer.is_valid(raise_exception=True):
                study = serializer.save()
                results["details"]["study"] = study.id
                logger.info(f"Created EBIOS RM Study: {study_name} with ID {study.id}")

                # Track workshop progress
                meta_updated = False

                # Mark step 1 (index 0) as done if we have a description
                if study_description:
                    study.meta["workshops"][0]["steps"][0]["status"] = "done"
                    meta_updated = True

                # Link assets to study
                asset_ids = list(asset_name_to_id.values())
                if asset_ids:
                    study.assets.set(asset_ids)
                    # Mark step 2 (index 1) as done if we have assets
                    study.meta["workshops"][0]["steps"][1]["status"] = "done"
                    meta_updated = True

                # =========================================================
                # Step 4: Create Feared Events
                # =========================================================
                impact_levels = (
                    len(risk_matrix.json_definition.get("impact", []))
                    if risk_matrix
                    else 0
                )
                for fe_data in arm_data.get("feared_events", []):
                    try:
                        fe_name = fe_data["name"]
                        gravity = fe_data.get("gravity", -1)
                        if gravity >= impact_levels:
                            gravity = -1
                        # Find linked assets
                        linked_asset_ids = []
                        for asset_name in fe_data.get("asset_names", []):
                            asset_id = asset_name_to_id.get(asset_name.lower())
                            if asset_id:
                                linked_asset_ids.append(asset_id)

                        # Check for existing feared event
                        existing_fe = FearedEvent.objects.filter(
                            ebios_rm_study=study,
                            name__iexact=fe_name,
                        ).first()

                        if existing_fe:
                            match on_conflict:
                                case ConflictMode.SKIP:
                                    results["details"]["feared_events_skipped"] += 1
                                    continue
                                case ConflictMode.STOP:
                                    results["errors"].append(
                                        {
                                            "feared_event": fe_name,
                                            "error": "Feared event already exists (conflict policy: stop)",
                                        }
                                    )
                                    stopped = True
                                    break
                                case ConflictMode.UPDATE:
                                    existing_fe.justification = fe_data.get(
                                        "justification", existing_fe.justification
                                    )
                                    existing_fe.gravity = gravity
                                    existing_fe.is_selected = fe_data.get(
                                        "is_selected", existing_fe.is_selected
                                    )
                                    existing_fe.save()
                                    if linked_asset_ids:
                                        existing_fe.assets.set(linked_asset_ids)
                                    results["details"]["feared_events_updated"] += 1
                                    continue

                        # Create feared event
                        feared_event = FearedEvent.objects.create(
                            ebios_rm_study=study,
                            name=fe_name,
                            justification=fe_data.get("justification", ""),
                            gravity=gravity,
                            is_selected=fe_data.get("is_selected", False),
                        )

                        # Link assets
                        if linked_asset_ids:
                            feared_event.assets.set(linked_asset_ids)

                        results["details"]["feared_events_created"] += 1

                    except Exception as e:
                        results["errors"].append(
                            {
                                "feared_event": fe_data["name"],
                                "error": readable_error(e),
                            }
                        )

                # Mark step 3 (index 2) as done if we created or updated feared events
                fe_count = (
                    results["details"]["feared_events_created"]
                    + results["details"]["feared_events_updated"]
                )
                if fe_count > 0:
                    study.meta["workshops"][0]["steps"][2]["status"] = "done"
                    meta_updated = True

                if stopped:
                    if meta_updated:
                        study.save()
                    return results

                # =========================================================
                # Step 5: Create RoTo Couples (Workshop 2)
                # =========================================================
                results["details"]["roto_couples_created"] = 0
                results["details"]["roto_couples_updated"] = 0
                results["details"]["roto_couples_skipped"] = 0

                roto_couples_data = arm_data.get("roto_couples", [])
                logger.info(
                    f"[RoTo Import] Received {len(roto_couples_data)} RoTo couples from extraction"
                )
                for idx, roto_data in enumerate(roto_couples_data):
                    logger.info(f"[RoTo Import] Processing #{idx + 1}: {roto_data}")

                for roto_data in roto_couples_data:
                    try:
                        # Find or create the risk origin terminology
                        risk_origin_name = roto_data["risk_origin"]
                        normalized_name = risk_origin_name.lower().replace(" ", "_")

                        # Try to find existing terminology by name (case-insensitive)
                        # Check both the original name and the normalized form
                        risk_origin = Terminology.objects.filter(
                            field_path=Terminology.FieldPath.ROTO_RISK_ORIGIN,
                            name__iexact=risk_origin_name,
                        ).first()

                        if not risk_origin:
                            risk_origin = Terminology.objects.filter(
                                field_path=Terminology.FieldPath.ROTO_RISK_ORIGIN,
                                name__iexact=normalized_name,
                            ).first()

                        if not risk_origin:
                            # Create a new terminology entry for this risk origin
                            risk_origin = Terminology.objects.create(
                                field_path=Terminology.FieldPath.ROTO_RISK_ORIGIN,
                                name=normalized_name,
                                is_visible=True,
                                builtin=False,
                            )
                            logger.info(
                                f"Created new risk origin terminology: {risk_origin_name}"
                            )

                        # Check if a RoTo couple already exists for this study + risk_origin + target_objective
                        existing_roto = RoTo.objects.filter(
                            ebios_rm_study=study,
                            risk_origin=risk_origin,
                            target_objective__iexact=roto_data["target_objective"],
                        ).first()

                        if existing_roto:
                            match on_conflict:
                                case ConflictMode.SKIP:
                                    results["details"]["roto_couples_skipped"] += 1
                                    logger.info(
                                        f"[RoTo Import] Skipped existing RoTo couple: "
                                        f"{risk_origin_name} - {roto_data['target_objective']}"
                                    )
                                    continue
                                case ConflictMode.STOP:
                                    results["errors"].append(
                                        {
                                            "roto_couple": f"{roto_data.get('risk_origin', 'unknown')} - {roto_data.get('target_objective', 'unknown')}",
                                            "error": "RoTo couple already exists (conflict policy: stop)",
                                        }
                                    )
                                    stopped = True
                                    break
                                case ConflictMode.UPDATE:
                                    existing_roto.motivation = roto_data.get(
                                        "motivation", existing_roto.motivation
                                    )
                                    existing_roto.resources = roto_data.get(
                                        "resources", existing_roto.resources
                                    )
                                    existing_roto.activity = roto_data.get(
                                        "activity", existing_roto.activity
                                    )
                                    existing_roto.is_selected = roto_data.get(
                                        "is_selected", existing_roto.is_selected
                                    )
                                    existing_roto.justification = roto_data.get(
                                        "justification", existing_roto.justification
                                    )
                                    existing_roto.save()
                                    existing_roto.feared_events.add(
                                        *study.feared_events.filter(
                                            name__in=roto_data.get(
                                                "feared_event_names", []
                                            )
                                        )
                                    )
                                    results["details"]["roto_couples_updated"] += 1
                                    logger.info(
                                        f"[RoTo Import] Updated existing RoTo couple: "
                                        f"{risk_origin_name} - {roto_data['target_objective']}"
                                    )
                                    continue
                        else:
                            roto = RoTo.objects.create(
                                ebios_rm_study=study,
                                risk_origin=risk_origin,
                                target_objective=roto_data["target_objective"],
                                motivation=roto_data.get("motivation", 0),
                                resources=roto_data.get("resources", 0),
                                activity=roto_data.get("activity", 0),
                                is_selected=roto_data.get("is_selected", False),
                                justification=roto_data.get("justification", ""),
                            )
                            roto.feared_events.set(
                                study.feared_events.filter(
                                    name__in=roto_data.get("feared_event_names", [])
                                )
                            )

                            results["details"]["roto_couples_created"] += 1
                            logger.debug(
                                f"Created RoTo couple: {risk_origin_name} - {roto_data['target_objective']}"
                            )

                    except Exception as e:
                        results["errors"].append(
                            {
                                "roto_couple": f"{roto_data.get('risk_origin', 'unknown')} - {roto_data.get('target_objective', 'unknown')}",
                                "error": readable_error(e),
                            }
                        )

                # Mark workshop 2 step 1 (index 0) as done if we created or updated RoTo couples
                roto_count = (
                    results["details"]["roto_couples_created"]
                    + results["details"]["roto_couples_updated"]
                )
                if roto_count > 0:
                    study.meta["workshops"][1]["steps"][0]["status"] = "done"
                    meta_updated = True
                    logger.info(
                        f"Created {results['details']['roto_couples_created']} RoTo couples"
                    )

                    # Check if any RoTo couple has motivation or resources data
                    # If so, mark workshop 2 step 2 (index 1) as done
                    has_quotation_data = any(
                        roto.get("motivation", 0) > 0 or roto.get("resources", 0) > 0
                        for roto in arm_data.get("roto_couples", [])
                    )
                    if has_quotation_data:
                        study.meta["workshops"][1]["steps"][1]["status"] = "done"
                        logger.info(
                            "Marked workshop 2 step 2 as done (motivation/resources data captured)"
                        )

                if stopped:
                    if meta_updated:
                        study.save()
                    return results

                # =========================================================
                # Step 6: Create Stakeholders (Workshop 3)
                # =========================================================
                results["details"]["entities_created"] = 0
                results["details"]["stakeholders_created"] = 0
                results["details"]["stakeholders_updated"] = 0
                results["details"]["stakeholders_skipped"] = 0

                # First, create or find category terminologies
                category_name_to_terminology = {}
                for cat_data in arm_data.get("stakeholder_categories", []):
                    normalized_name = cat_data["normalized_name"]
                    if not normalized_name:
                        continue

                    # Try to find existing terminology
                    terminology = Terminology.objects.filter(
                        field_path=Terminology.FieldPath.ENTITY_RELATIONSHIP,
                        name__iexact=normalized_name,
                    ).first()

                    if not terminology:
                        # Also try without the trailing 's' stripped
                        terminology = Terminology.objects.filter(
                            field_path=Terminology.FieldPath.ENTITY_RELATIONSHIP,
                            name__iexact=cat_data["name"].lower(),
                        ).first()

                    if not terminology:
                        # Create a new terminology entry
                        terminology = Terminology.objects.create(
                            field_path=Terminology.FieldPath.ENTITY_RELATIONSHIP,
                            name=normalized_name,
                            is_visible=True,
                            builtin=False,
                        )
                        logger.info(
                            f"Created new stakeholder category: {normalized_name}"
                        )

                    category_name_to_terminology[normalized_name] = terminology
                    # Also map the raw name for direct lookups
                    category_name_to_terminology[cat_data["name"].lower()] = terminology

                # Now create entities and stakeholders
                for stakeholder_data in arm_data.get("stakeholders", []):
                    try:
                        entity_name = stakeholder_data["name"]

                        # Create or get the entity
                        entity, created = Entity.objects.get_or_create(
                            name=entity_name,
                            defaults={
                                "folder": folder,
                                "description": stakeholder_data.get("description", ""),
                            },
                        )
                        if created:
                            results["details"]["entities_created"] += 1
                            logger.debug(f"Created entity: {entity_name}")

                        # Find the category terminology
                        category_normalized = stakeholder_data.get("category", "")
                        category = category_name_to_terminology.get(category_normalized)

                        if not category:
                            # Try to find by normalized name directly
                            category = Terminology.objects.filter(
                                field_path=Terminology.FieldPath.ENTITY_RELATIONSHIP,
                                name__iexact=category_normalized,
                            ).first()

                        if not category:
                            # Use 'other' as fallback
                            category = Terminology.objects.filter(
                                field_path=Terminology.FieldPath.ENTITY_RELATIONSHIP,
                                name="other",
                            ).first()

                        if category:
                            # Check for existing stakeholder
                            existing_stakeholder = Stakeholder.objects.filter(
                                ebios_rm_study=study,
                                entity=entity,
                                category=category,
                            ).first()

                            if existing_stakeholder:
                                match on_conflict:
                                    case ConflictMode.SKIP:
                                        results["details"]["stakeholders_skipped"] += 1
                                        continue
                                    case ConflictMode.STOP:
                                        results["errors"].append(
                                            {
                                                "stakeholder": entity_name,
                                                "error": "Stakeholder already exists (conflict policy: stop)",
                                            }
                                        )
                                        stopped = True
                                        break
                                    case ConflictMode.UPDATE:
                                        existing_stakeholder.is_selected = (
                                            stakeholder_data.get(
                                                "is_selected",
                                                existing_stakeholder.is_selected,
                                            )
                                        )
                                        existing_stakeholder.current_dependency = (
                                            stakeholder_data.get(
                                                "current_dependency",
                                                existing_stakeholder.current_dependency,
                                            )
                                        )
                                        existing_stakeholder.current_penetration = stakeholder_data.get(
                                            "current_penetration",
                                            existing_stakeholder.current_penetration,
                                        )
                                        existing_stakeholder.current_maturity = (
                                            stakeholder_data.get(
                                                "current_maturity",
                                                existing_stakeholder.current_maturity,
                                            )
                                        )
                                        existing_stakeholder.current_trust = (
                                            stakeholder_data.get(
                                                "current_trust",
                                                existing_stakeholder.current_trust,
                                            )
                                        )
                                        existing_stakeholder.residual_dependency = stakeholder_data.get(
                                            "residual_dependency",
                                            existing_stakeholder.residual_dependency,
                                        )
                                        existing_stakeholder.residual_penetration = stakeholder_data.get(
                                            "residual_penetration",
                                            existing_stakeholder.residual_penetration,
                                        )
                                        existing_stakeholder.residual_maturity = (
                                            stakeholder_data.get(
                                                "residual_maturity",
                                                existing_stakeholder.residual_maturity,
                                            )
                                        )
                                        existing_stakeholder.residual_trust = (
                                            stakeholder_data.get(
                                                "residual_trust",
                                                existing_stakeholder.residual_trust,
                                            )
                                        )
                                        existing_stakeholder.save()
                                        results["details"]["stakeholders_updated"] += 1
                                        logger.debug(
                                            f"Updated stakeholder: {entity_name} ({category.name})"
                                        )
                                        continue

                            # Create the stakeholder
                            stakeholder = Stakeholder.objects.create(
                                ebios_rm_study=study,
                                entity=entity,
                                category=category,
                                is_selected=stakeholder_data.get("is_selected", False),
                                current_dependency=stakeholder_data.get(
                                    "current_dependency", 0
                                ),
                                current_penetration=stakeholder_data.get(
                                    "current_penetration", 0
                                ),
                                current_maturity=stakeholder_data.get(
                                    "current_maturity", 1
                                ),
                                current_trust=stakeholder_data.get("current_trust", 1),
                                # Set residual to same as current initially
                                residual_dependency=stakeholder_data.get(
                                    "current_dependency", 0
                                ),
                                residual_penetration=stakeholder_data.get(
                                    "current_penetration", 0
                                ),
                                residual_maturity=stakeholder_data.get(
                                    "current_maturity", 1
                                ),
                                residual_trust=stakeholder_data.get("current_trust", 1),
                            )

                            results["details"]["stakeholders_created"] += 1
                            logger.debug(
                                f"Created stakeholder: {entity_name} ({category.name})"
                            )
                        else:
                            results["errors"].append(
                                {
                                    "stakeholder": entity_name,
                                    "error": "Could not find or create category terminology",
                                }
                            )

                    except Exception as e:
                        results["errors"].append(
                            {
                                "stakeholder": stakeholder_data.get("name", "unknown"),
                                "error": readable_error(e),
                            }
                        )

                # Mark workshop 3 step 1 (index 0) as done if we created or updated stakeholders
                stakeholder_count = (
                    results["details"]["stakeholders_created"]
                    + results["details"]["stakeholders_updated"]
                )
                if stakeholder_count > 0:
                    study.meta["workshops"][2]["steps"][0]["status"] = "done"
                    meta_updated = True
                    logger.info(
                        f"Created {results['details']['stakeholders_created']} stakeholders "
                        f"({results['details']['entities_created']} new entities)"
                    )

                    # Check if any stakeholder has assessment data (dependency or penetration > 0)
                    has_assessment_data = any(
                        s.get("current_dependency", 0) > 0
                        or s.get("current_penetration", 0) > 0
                        for s in arm_data.get("stakeholders", [])
                    )
                    if has_assessment_data:
                        study.meta["workshops"][2]["steps"][1]["status"] = "done"
                        logger.info(
                            "Marked workshop 3 step 2 as done (assessment data captured)"
                        )

                if stopped:
                    if meta_updated:
                        study.save()
                    return results

                # =========================================================
                # Step 7: Create Strategic Scenarios and Attack Paths (Workshop 3)
                # =========================================================
                results["details"]["strategic_scenarios_created"] = 0
                results["details"]["strategic_scenarios_updated"] = 0
                results["details"]["strategic_scenarios_skipped"] = 0
                results["details"]["attack_paths_created"] = 0

                logger.info(
                    "[Strategic Scenarios Import] Starting strategic scenario creation"
                )

                # Build a lookup for RoTo couples by risk_origin + target_objective
                roto_lookup = {}
                for roto in study.roto_set.all():
                    # Store both the normalized name and the original for flexible matching
                    key = (
                        roto.risk_origin.name.lower(),
                        roto.target_objective.lower(),
                    )
                    roto_lookup[key] = roto
                    logger.info(
                        f"[Strategic Scenarios Import] RoTo lookup entry: "
                        f"key={key}, roto_id={roto.id}, "
                        f"risk_origin_name='{roto.risk_origin.name}', "
                        f"target_objective='{roto.target_objective}'"
                    )

                logger.info(
                    f"[Strategic Scenarios Import] RoTo lookup built with {len(roto_lookup)} entries"
                )
                logger.info(
                    f"[Strategic Scenarios Import] RoTo lookup keys: {list(roto_lookup.keys())}"
                )

                scenarios_from_arm = arm_data.get("strategic_scenarios", [])
                logger.info(
                    f"[Strategic Scenarios Import] Processing {len(scenarios_from_arm)} scenarios from ARM data"
                )

                for scenario_data in scenarios_from_arm:
                    try:
                        scenario_name = scenario_data["name"]
                        if not scenario_name:
                            logger.debug(
                                "[Strategic Scenarios Import] Skipping scenario with no name"
                            )
                            continue

                        logger.info(
                            f"[Strategic Scenarios Import] Processing scenario: '{scenario_name}'"
                        )

                        # Find the matching RoTo couple
                        # Normalize the risk origin name the same way we do when creating terminologies
                        risk_origin_raw = scenario_data.get("risk_origin", "")
                        risk_origin_name = risk_origin_raw.lower().replace(" ", "_")
                        target_objective = scenario_data.get(
                            "target_objective", ""
                        ).lower()

                        logger.info(
                            f"[Strategic Scenarios Import] Looking for RoTo match: "
                            f"risk_origin_raw='{risk_origin_raw}', "
                            f"risk_origin_normalized='{risk_origin_name}', "
                            f"target_objective='{target_objective}'"
                        )

                        # Attempt 1: Exact match with underscore normalization
                        lookup_key_1 = (risk_origin_name, target_objective)
                        roto = roto_lookup.get(lookup_key_1)
                        logger.info(
                            f"[Strategic Scenarios Import] Attempt 1 (underscore normalized): "
                            f"key={lookup_key_1}, found={roto is not None}"
                        )

                        if not roto:
                            # Attempt 2: Try without underscore normalization
                            risk_origin_name_alt = risk_origin_raw.lower()
                            lookup_key_2 = (risk_origin_name_alt, target_objective)
                            roto = roto_lookup.get(lookup_key_2)
                            logger.info(
                                f"[Strategic Scenarios Import] Attempt 2 (lowercase only): "
                                f"key={lookup_key_2}, found={roto is not None}"
                            )

                        if not roto:
                            # Attempt 3: Try partial matching on target objective
                            logger.info(
                                f"[Strategic Scenarios Import] Attempt 3 (partial match): "
                                f"searching for risk_origin containing '{risk_origin_name}' "
                                f"and target_objective containing '{target_objective}'"
                            )
                            for key, r in roto_lookup.items():
                                if (
                                    key[0] == risk_origin_name
                                    and target_objective in key[1]
                                ):
                                    roto = r
                                    logger.info(
                                        f"[Strategic Scenarios Import] Attempt 3: Partial match found with key={key}"
                                    )
                                    break

                        if not roto:
                            error_msg = f"Could not find RoTo couple for '{risk_origin_name}' - '{target_objective}'"
                            logger.warning(
                                f"[Strategic Scenarios Import] FAILED to match scenario '{scenario_name}': {error_msg}"
                            )
                            results["errors"].append(
                                {
                                    "strategic_scenario": scenario_name,
                                    "error": error_msg,
                                }
                            )
                            continue

                        logger.info(
                            f"[Strategic Scenarios Import] SUCCESS: Matched scenario '{scenario_name}' "
                            f"to RoTo id={roto.id} ('{roto.risk_origin.name}' - '{roto.target_objective}')"
                        )

                        # Check if a strategic scenario already exists for this study + name + ref_id
                        existing_scenario = StrategicScenario.objects.filter(
                            ebios_rm_study=study,
                            name__iexact=scenario_name,
                        ).first()

                        if existing_scenario:
                            match on_conflict:
                                case ConflictMode.SKIP:
                                    results["details"][
                                        "strategic_scenarios_skipped"
                                    ] += 1
                                    logger.info(
                                        f"[Strategic Scenarios Import] Skipped existing scenario: '{scenario_name}'"
                                    )
                                    continue
                                case ConflictMode.STOP:
                                    results["errors"].append(
                                        {
                                            "strategic_scenario": scenario_name,
                                            "error": "Strategic scenario already exists (conflict policy: stop)",
                                        }
                                    )
                                    stopped = True
                                    break
                                case ConflictMode.UPDATE:
                                    existing_scenario.ro_to_couple = roto
                                    existing_scenario.ref_id = scenario_data.get(
                                        "ref_id", existing_scenario.ref_id
                                    )
                                    existing_scenario.save()
                                    results["details"][
                                        "strategic_scenarios_updated"
                                    ] += 1
                                    logger.info(
                                        f"[Strategic Scenarios Import] Updated existing scenario: '{scenario_name}'"
                                    )
                                    for path_data in scenario_data.get(
                                        "attack_paths", []
                                    ):
                                        if AttackPath.objects.filter(
                                            ebios_rm_study=study,
                                            strategic_scenario=existing_scenario,
                                            name__iexact=path_data["name"],
                                        ).exists():
                                            continue
                                        AttackPath.objects.create(
                                            ebios_rm_study=study,
                                            strategic_scenario=existing_scenario,
                                            name=path_data["name"],
                                            ref_id=path_data["ref_id"],
                                        )
                                        results["details"]["attack_paths_created"] += 1
                                    continue

                        # Create the strategic scenario
                        strategic_scenario = StrategicScenario.objects.create(
                            ebios_rm_study=study,
                            ro_to_couple=roto,
                            name=scenario_name,
                            ref_id=scenario_data.get("ref_id", ""),
                        )
                        results["details"]["strategic_scenarios_created"] += 1
                        logger.info(
                            f"[Strategic Scenarios Import] Created StrategicScenario id={strategic_scenario.id}, name='{scenario_name}'"
                        )

                        for path_data in scenario_data.get("attack_paths", []):
                            AttackPath.objects.create(
                                ebios_rm_study=study,
                                strategic_scenario=strategic_scenario,
                                name=path_data["name"],
                                ref_id=path_data["ref_id"],
                            )
                            results["details"]["attack_paths_created"] += 1

                    except Exception as e:
                        logger.error(
                            f"[Strategic Scenarios Import] Exception processing scenario '{scenario_data.get('name', 'unknown')}': {str(e)}",
                            exc_info=True,
                        )
                        results["errors"].append(
                            {
                                "strategic_scenario": scenario_data.get(
                                    "name", "unknown"
                                ),
                                "error": readable_error(e),
                            }
                        )

                # Mark workshop 3 step 3 (index 2) as done if we created or updated strategic scenarios
                scenario_count = (
                    results["details"]["strategic_scenarios_created"]
                    + results["details"]["strategic_scenarios_updated"]
                )
                if scenario_count > 0:
                    study.meta["workshops"][2]["steps"][2]["status"] = "done"
                    meta_updated = True
                    logger.info(
                        f"Created {results['details']['strategic_scenarios_created']} strategic scenarios, "
                        f"{results['details']['attack_paths_created']} attack paths"
                    )

                if stopped:
                    if meta_updated:
                        study.save()
                    return results

                # =========================================================
                # Step 8: Create Elementary Actions (Workshop 4)
                # =========================================================
                results["details"]["elementary_actions_created"] = 0
                results["details"]["elementary_actions_updated"] = 0
                results["details"]["elementary_actions_skipped"] = 0

                for ea_data in arm_data.get("elementary_actions", []):
                    try:
                        ea_name = ea_data["name"]
                        if not ea_name:
                            continue

                        # Check for existing elementary action
                        existing_ea = ElementaryAction.objects.filter(
                            name__iexact=ea_name,
                            folder=folder,
                        ).first()

                        if existing_ea:
                            match on_conflict:
                                case ConflictMode.SKIP:
                                    results["details"][
                                        "elementary_actions_skipped"
                                    ] += 1
                                    continue
                                case ConflictMode.STOP:
                                    results["errors"].append(
                                        {
                                            "elementary_action": ea_name,
                                            "error": "Elementary action already exists (conflict policy: stop)",
                                        }
                                    )
                                    stopped = True
                                    break
                                case ConflictMode.UPDATE:
                                    existing_ea.description = ea_data.get(
                                        "description", existing_ea.description
                                    )
                                    if ea_data.get("ref_id"):
                                        existing_ea.ref_id = ea_data["ref_id"]
                                    existing_ea.save()
                                    results["details"][
                                        "elementary_actions_updated"
                                    ] += 1
                                    continue

                        # Create the elementary action
                        elementary_action = ElementaryAction.objects.create(
                            name=ea_name,
                            description=ea_data.get("description", ""),
                            ref_id=ea_data.get("ref_id", ""),
                            folder=folder,
                        )

                        results["details"]["elementary_actions_created"] += 1
                        logger.debug(f"Created elementary action: {ea_name}")

                    except Exception as e:
                        results["errors"].append(
                            {
                                "elementary_action": ea_data.get("name", "unknown"),
                                "error": readable_error(e),
                            }
                        )

                # Mark workshop 4 step 1 (index 0) as done if we created or updated elementary actions
                ea_count = (
                    results["details"]["elementary_actions_created"]
                    + results["details"]["elementary_actions_updated"]
                )
                if ea_count > 0:
                    study.meta["workshops"][3]["steps"][0]["status"] = "done"
                    meta_updated = True
                    logger.info(
                        f"Created {results['details']['elementary_actions_created']} elementary actions"
                    )

                # Save the study if meta was updated
                if meta_updated:
                    study.save()

                if not stopped:
                    results["successful"] = 1

            else:
                results["failed"] = 1
                results["errors"].append(
                    {"error": "Failed to create study", "details": serializer.errors}
                )

        except Folder.DoesNotExist:
            results["failed"] = 1
            results["errors"].append(
                {"error": f"Folder with ID {folder_id} does not exist"}
            )
        except RiskMatrix.DoesNotExist:
            results["failed"] = 1
            results["errors"].append(
                {"error": f"Risk matrix with ID {matrix_id} does not exist"}
            )
        except Exception as e:
            logger.error(f"Error processing EBIOS RM Study: {str(e)}", exc_info=True)
            results["failed"] = 1
            results["errors"].append({"error": readable_error(e)})

        return results

    def _process_ebios_rm_study_excel(
        self,
        request,
        excel_file: io.BytesIO,
        folder_id,
        matrix_id,
        on_conflict=ConflictMode.STOP,
    ):
        """
        Process EBIOS RM Study from the Excel export format.
        This format uses sheet prefixes like "1.1 Study", "1.3 Feared Events", etc.
        """
        from ebios_rm.models import OperatingMode

        results = {
            "successful": 0,
            "failed": 0,
            "errors": [],
            "details": {
                "study": None,
                "assets_created": 0,
                "assets_updated": 0,
                "assets_skipped": 0,
                "feared_events_created": 0,
                "feared_events_updated": 0,
                "feared_events_skipped": 0,
                "ro_to_couples_created": 0,
                "ro_to_couples_updated": 0,
                "ro_to_couples_skipped": 0,
                "stakeholders_created": 0,
                "stakeholders_updated": 0,
                "stakeholders_skipped": 0,
                "strategic_scenarios_created": 0,
                "strategic_scenarios_updated": 0,
                "strategic_scenarios_skipped": 0,
                "attack_paths_created": 0,
                "attack_paths_updated": 0,
                "attack_paths_skipped": 0,
                "elementary_actions_created": 0,
                "elementary_actions_updated": 0,
                "elementary_actions_skipped": 0,
                "operational_scenarios_created": 0,
                "operational_scenarios_updated": 0,
                "operational_scenarios_skipped": 0,
                "operating_modes_created": 0,
                "operating_modes_updated": 0,
                "operating_modes_skipped": 0,
            },
        }

        try:
            folder = Folder.objects.get(id=folder_id)
            risk_matrix = RiskMatrix.objects.get(id=matrix_id) if matrix_id else None

            # Build matrix mappings for looking up likelihood/gravity by display name
            matrix_mappings = {"probability": {}, "impact": {}}
            if risk_matrix:
                matrix_mappings = self._build_matrix_mappings(risk_matrix)

            # Parse the Excel file
            data = process_ebios_rm_excel(excel_file.read())
            study_data = data.get("study", {})

            # Create the study. Header override wins over the value parsed
            # from the Excel file, which in turn wins over the generic fallback.
            override_name = (request.headers.get("X-Name") or "").strip()
            study_payload = {
                "name": override_name or study_data.get("name") or "Imported Study",
                "description": study_data.get("description", ""),
                "ref_id": study_data.get("ref_id", ""),
                "version": study_data.get("version", ""),
                "folder": str(folder.id),
            }
            if risk_matrix:
                study_payload["risk_matrix"] = str(risk_matrix.id)

            serializer = EbiosRMStudyWriteSerializer(
                data=study_payload, context={"request": request}
            )

            if serializer.is_valid():
                study = serializer.save()
                results["details"]["study"] = str(study.id)
                stopped = False

                # Create assets and build name->id mapping
                asset_name_to_id = {}
                for asset_data in data.get("assets", []):
                    existing_asset = Asset.objects.filter(
                        name__iexact=asset_data["name"],
                        folder=folder,
                    ).first()

                    if existing_asset:
                        match on_conflict:
                            case ConflictMode.SKIP:
                                asset_name_to_id[existing_asset.name] = existing_asset
                                results["details"]["assets_skipped"] += 1
                                continue
                            case ConflictMode.STOP:
                                results["errors"].append(
                                    {
                                        "asset": asset_data["name"],
                                        "error": "Asset already exists (conflict policy: stop)",
                                    }
                                )
                                stopped = True
                                break
                            case ConflictMode.UPDATE:
                                if asset_data.get("description"):
                                    existing_asset.description = asset_data[
                                        "description"
                                    ]
                                if asset_data.get("ref_id"):
                                    existing_asset.ref_id = asset_data["ref_id"]
                                if asset_data.get("type"):
                                    existing_asset.type = asset_data["type"]
                                existing_asset.save()
                                asset_name_to_id[existing_asset.name] = existing_asset
                                results["details"]["assets_updated"] += 1
                                continue

                    asset, created = Asset.objects.get_or_create(
                        name=asset_data["name"],
                        folder=folder,
                        defaults={
                            "ref_id": asset_data.get("ref_id", ""),
                            "description": asset_data.get("description", ""),
                            "type": asset_data.get("type", ""),
                        },
                    )
                    asset_name_to_id[asset.name] = asset
                    if created:
                        results["details"]["assets_created"] += 1

                # Link assets to study
                study.assets.set(asset_name_to_id.values())

                if stopped:
                    return results

                # Create feared events and build name lookup
                feared_event_lookup = {}
                for fe_data in data.get("feared_events", []):
                    fe_name = fe_data["name"]
                    # Map gravity display name to value
                    gravity_val = self._map_risk_value(
                        fe_data.get("gravity", ""), matrix_mappings["impact"]
                    )

                    existing_fe = FearedEvent.objects.filter(
                        ebios_rm_study=study,
                        name__iexact=fe_name,
                    ).first()

                    if existing_fe:
                        feared_event_lookup[existing_fe.name] = existing_fe
                        match on_conflict:
                            case ConflictMode.SKIP:
                                results["details"]["feared_events_skipped"] += 1
                                continue
                            case ConflictMode.STOP:
                                results["errors"].append(
                                    {
                                        "feared_event": fe_name,
                                        "error": "Feared event already exists (conflict policy: stop)",
                                    }
                                )
                                stopped = True
                                break
                            case ConflictMode.UPDATE:
                                existing_fe.gravity = gravity_val
                                existing_fe.is_selected = fe_data.get(
                                    "is_selected", existing_fe.is_selected
                                )
                                existing_fe.justification = fe_data.get(
                                    "justification", existing_fe.justification
                                )
                                existing_fe.description = fe_data.get(
                                    "description", existing_fe.description
                                )
                                existing_fe.save()
                                for asset_name in fe_data.get("assets", []):
                                    if asset_name in asset_name_to_id:
                                        existing_fe.assets.add(
                                            asset_name_to_id[asset_name]
                                        )
                                results["details"]["feared_events_updated"] += 1
                                continue

                    fe = FearedEvent.objects.create(
                        ebios_rm_study=study,
                        name=fe_name,
                        ref_id=fe_data.get("ref_id", ""),
                        description=fe_data.get("description", ""),
                        gravity=gravity_val,
                        is_selected=fe_data.get("is_selected", False),
                        justification=fe_data.get("justification", ""),
                        folder=folder,
                    )
                    # Link assets to feared event
                    for asset_name in fe_data.get("assets", []):
                        if asset_name in asset_name_to_id:
                            fe.assets.add(asset_name_to_id[asset_name])
                    feared_event_lookup[fe.name] = fe
                    results["details"]["feared_events_created"] += 1

                if stopped:
                    return results

                # Create RO/TO couples
                roto_lookup = {}
                for roto_data in data.get("ro_to_couples", []):
                    risk_origin_name = roto_data.get("risk_origin", "")
                    # Find or create risk origin terminology
                    risk_origin = None
                    if risk_origin_name:
                        # Try to find existing terminology by name (case-insensitive)
                        risk_origin = Terminology.objects.filter(
                            field_path=Terminology.FieldPath.ROTO_RISK_ORIGIN,
                            name__iexact=risk_origin_name,
                        ).first()
                        if not risk_origin:
                            risk_origin = Terminology.objects.create(
                                name=risk_origin_name,
                                field_path=Terminology.FieldPath.ROTO_RISK_ORIGIN,
                                folder=Folder.get_root_folder(),
                                is_visible=True,
                            )

                    target_objective = roto_data.get("target_objective", "")

                    # Check for existing RoTo couple
                    existing_roto = (
                        RoTo.objects.filter(
                            ebios_rm_study=study,
                            risk_origin=risk_origin,
                            target_objective__iexact=target_objective,
                        ).first()
                        if risk_origin
                        else None
                    )

                    if existing_roto:
                        key = (
                            risk_origin_name.lower() if risk_origin_name else "",
                            target_objective.lower(),
                        )
                        roto_lookup[key] = existing_roto
                        match on_conflict:
                            case ConflictMode.SKIP:
                                results["details"]["ro_to_couples_skipped"] += 1
                                continue
                            case ConflictMode.STOP:
                                results["errors"].append(
                                    {
                                        "roto_couple": f"{risk_origin_name} - {target_objective}",
                                        "error": "RoTo couple already exists (conflict policy: stop)",
                                    }
                                )
                                stopped = True
                                break
                            case ConflictMode.UPDATE:
                                existing_roto.is_selected = roto_data.get(
                                    "is_selected", existing_roto.is_selected
                                )
                                existing_roto.justification = roto_data.get(
                                    "justification", existing_roto.justification
                                )
                                existing_roto.save()
                                for fe_name in roto_data.get("feared_events", []):
                                    if fe_name in feared_event_lookup:
                                        existing_roto.feared_events.add(
                                            feared_event_lookup[fe_name]
                                        )
                                results["details"]["ro_to_couples_updated"] += 1
                                continue

                    roto = RoTo.objects.create(
                        ebios_rm_study=study,
                        risk_origin=risk_origin,
                        target_objective=target_objective,
                        is_selected=roto_data.get("is_selected", False),
                        justification=roto_data.get("justification", ""),
                        folder=folder,
                    )
                    # Link feared events to RO/TO
                    for fe_name in roto_data.get("feared_events", []):
                        if fe_name in feared_event_lookup:
                            roto.feared_events.add(feared_event_lookup[fe_name])
                    # Build lookup key
                    key = (
                        risk_origin_name.lower() if risk_origin_name else "",
                        target_objective.lower(),
                    )
                    roto_lookup[key] = roto
                    results["details"]["ro_to_couples_created"] += 1

                if stopped:
                    return results

                # Create stakeholders
                stakeholder_lookup = {}
                for sh_data in data.get("stakeholders", []):
                    entity_name = sh_data.get("entity", "")
                    entity = None
                    if entity_name:
                        entity, _ = Entity.objects.get_or_create(
                            name=entity_name,
                            folder=folder,
                        )

                    category_name = sh_data.get("category", "")
                    category = None
                    if category_name:
                        # Try to find existing terminology by name (case-insensitive)
                        category = Terminology.objects.filter(
                            field_path=Terminology.FieldPath.ENTITY_RELATIONSHIP,
                            name__iexact=category_name,
                        ).first()
                        if not category:
                            category = Terminology.objects.create(
                                name=category_name,
                                field_path=Terminology.FieldPath.ENTITY_RELATIONSHIP,
                                folder=Folder.get_root_folder(),
                                is_visible=True,
                            )

                    # Check for existing stakeholder
                    existing_sh = None
                    if entity and category:
                        existing_sh = Stakeholder.objects.filter(
                            ebios_rm_study=study,
                            entity=entity,
                            category=category,
                        ).first()

                    if existing_sh:
                        stakeholder_lookup[str(existing_sh)] = existing_sh
                        match on_conflict:
                            case ConflictMode.SKIP:
                                results["details"]["stakeholders_skipped"] += 1
                                continue
                            case ConflictMode.STOP:
                                results["errors"].append(
                                    {
                                        "stakeholder": entity_name,
                                        "error": "Stakeholder already exists (conflict policy: stop)",
                                    }
                                )
                                stopped = True
                                break
                            case ConflictMode.UPDATE:
                                val = sh_data.get("current_dependency")
                                if val is not None:
                                    existing_sh.current_dependency = val
                                val = sh_data.get("current_penetration")
                                if val is not None:
                                    existing_sh.current_penetration = val
                                val = sh_data.get("current_maturity")
                                if val is not None:
                                    existing_sh.current_maturity = val
                                val = sh_data.get("current_trust")
                                if val is not None:
                                    existing_sh.current_trust = val
                                val = sh_data.get("residual_dependency")
                                if val is not None:
                                    existing_sh.residual_dependency = val
                                val = sh_data.get("residual_penetration")
                                if val is not None:
                                    existing_sh.residual_penetration = val
                                val = sh_data.get("residual_maturity")
                                if val is not None:
                                    existing_sh.residual_maturity = val
                                val = sh_data.get("residual_trust")
                                if val is not None:
                                    existing_sh.residual_trust = val
                                existing_sh.is_selected = sh_data.get(
                                    "is_selected", existing_sh.is_selected
                                )
                                existing_sh.justification = sh_data.get(
                                    "justification", existing_sh.justification
                                )
                                existing_sh.save()
                                results["details"]["stakeholders_updated"] += 1
                                continue

                    stakeholder = Stakeholder.objects.create(
                        ebios_rm_study=study,
                        entity=entity,
                        category=category,
                        current_dependency=sh_data.get("current_dependency") or 0,
                        current_penetration=sh_data.get("current_penetration") or 0,
                        current_maturity=sh_data.get("current_maturity") or 0,
                        current_trust=sh_data.get("current_trust") or 0,
                        residual_dependency=sh_data.get("residual_dependency") or 0,
                        residual_penetration=sh_data.get("residual_penetration") or 0,
                        residual_maturity=sh_data.get("residual_maturity") or 0,
                        residual_trust=sh_data.get("residual_trust") or 0,
                        is_selected=sh_data.get("is_selected", False),
                        justification=sh_data.get("justification", ""),
                        folder=folder,
                    )
                    stakeholder_lookup[str(stakeholder)] = stakeholder
                    results["details"]["stakeholders_created"] += 1

                if stopped:
                    return results

                # Create strategic scenarios
                scenario_lookup = {}
                for ss_data in data.get("strategic_scenarios", []):
                    ro_name = ss_data.get("risk_origin", "").lower()
                    to_name = ss_data.get("target_objective", "").lower()
                    roto = roto_lookup.get((ro_name, to_name))
                    ss_name = ss_data["name"]

                    existing_ss = StrategicScenario.objects.filter(
                        ebios_rm_study=study,
                        name__iexact=ss_name,
                    ).first()

                    if existing_ss:
                        scenario_lookup[existing_ss.name] = existing_ss
                        match on_conflict:
                            case ConflictMode.SKIP:
                                results["details"]["strategic_scenarios_skipped"] += 1
                                continue
                            case ConflictMode.STOP:
                                results["errors"].append(
                                    {
                                        "strategic_scenario": ss_name,
                                        "error": "Strategic scenario already exists (conflict policy: stop)",
                                    }
                                )
                                stopped = True
                                break
                            case ConflictMode.UPDATE:
                                if roto:
                                    existing_ss.ro_to_couple = roto
                                if ss_data.get("ref_id"):
                                    existing_ss.ref_id = ss_data["ref_id"]
                                if ss_data.get("description"):
                                    existing_ss.description = ss_data["description"]
                                existing_ss.save()
                                results["details"]["strategic_scenarios_updated"] += 1
                                continue

                    scenario = StrategicScenario.objects.create(
                        ebios_rm_study=study,
                        name=ss_name,
                        ref_id=ss_data.get("ref_id", ""),
                        description=ss_data.get("description", ""),
                        ro_to_couple=roto,
                        folder=folder,
                    )
                    scenario_lookup[scenario.name] = scenario
                    results["details"]["strategic_scenarios_created"] += 1

                if stopped:
                    return results

                # Create attack paths
                attack_path_lookup = {}
                for ap_data in data.get("attack_paths", []):
                    scenario_name = ap_data.get("strategic_scenario", "")
                    scenario = scenario_lookup.get(scenario_name)
                    ap_name = ap_data["name"]

                    existing_ap = AttackPath.objects.filter(
                        ebios_rm_study=study,
                        name__iexact=ap_name,
                    ).first()

                    if existing_ap:
                        attack_path_lookup[existing_ap.name] = existing_ap
                        match on_conflict:
                            case ConflictMode.SKIP:
                                results["details"]["attack_paths_skipped"] += 1
                                continue
                            case ConflictMode.STOP:
                                results["errors"].append(
                                    {
                                        "attack_path": ap_name,
                                        "error": "Attack path already exists (conflict policy: stop)",
                                    }
                                )
                                stopped = True
                                break
                            case ConflictMode.UPDATE:
                                if scenario:
                                    existing_ap.strategic_scenario = scenario
                                if ap_data.get("ref_id"):
                                    existing_ap.ref_id = ap_data["ref_id"]
                                if ap_data.get("description"):
                                    existing_ap.description = ap_data["description"]
                                existing_ap.is_selected = ap_data.get(
                                    "is_selected", existing_ap.is_selected
                                )
                                existing_ap.justification = ap_data.get(
                                    "justification", existing_ap.justification
                                )
                                existing_ap.save()
                                for sh_str in ap_data.get("stakeholders", []):
                                    if sh_str in stakeholder_lookup:
                                        existing_ap.stakeholders.add(
                                            stakeholder_lookup[sh_str]
                                        )
                                results["details"]["attack_paths_updated"] += 1
                                continue

                    attack_path = AttackPath.objects.create(
                        ebios_rm_study=study,
                        name=ap_name,
                        ref_id=ap_data.get("ref_id", ""),
                        description=ap_data.get("description", ""),
                        strategic_scenario=scenario,
                        is_selected=ap_data.get("is_selected", False),
                        justification=ap_data.get("justification", ""),
                        folder=folder,
                    )
                    # Link stakeholders
                    for sh_str in ap_data.get("stakeholders", []):
                        if sh_str in stakeholder_lookup:
                            attack_path.stakeholders.add(stakeholder_lookup[sh_str])
                    attack_path_lookup[attack_path.name] = attack_path
                    results["details"]["attack_paths_created"] += 1

                if stopped:
                    return results

                # Create elementary actions
                ea_lookup = {}
                for ea_data in data.get("elementary_actions", []):
                    ea_name = ea_data["name"]
                    # Map attack_stage display name back to value
                    attack_stage = 0  # Default to KNOW
                    stage_name = ea_data.get("attack_stage", "").lower()
                    if "initial" in stage_name or "enter" in stage_name:
                        attack_stage = 1
                    elif "discovery" in stage_name or "discover" in stage_name:
                        attack_stage = 2
                    elif "exploit" in stage_name:
                        attack_stage = 3

                    existing_ea = ElementaryAction.objects.filter(
                        name__iexact=ea_name,
                        folder=folder,
                    ).first()

                    if existing_ea:
                        ea_lookup[existing_ea.name] = existing_ea
                        match on_conflict:
                            case ConflictMode.SKIP:
                                results["details"]["elementary_actions_skipped"] += 1
                                continue
                            case ConflictMode.STOP:
                                results["errors"].append(
                                    {
                                        "elementary_action": ea_name,
                                        "error": "Elementary action already exists (conflict policy: stop)",
                                    }
                                )
                                stopped = True
                                break
                            case ConflictMode.UPDATE:
                                if ea_data.get("ref_id"):
                                    existing_ea.ref_id = ea_data["ref_id"]
                                if ea_data.get("description"):
                                    existing_ea.description = ea_data["description"]
                                existing_ea.attack_stage = attack_stage
                                existing_ea.save()
                                results["details"]["elementary_actions_updated"] += 1
                                continue

                    ea = ElementaryAction.objects.create(
                        name=ea_name,
                        ref_id=ea_data.get("ref_id", ""),
                        description=ea_data.get("description", ""),
                        attack_stage=attack_stage,
                        folder=folder,
                    )
                    ea_lookup[ea.name] = ea
                    results["details"]["elementary_actions_created"] += 1

                if stopped:
                    return results

                # Create operational scenarios
                # Note: OperationalScenario.name is a computed property from attack_path
                op_scenario_lookup = {}
                for os_data in data.get("operational_scenarios", []):
                    from ebios_rm.models import OperationalScenario

                    ap_name = os_data.get("attack_path", "")
                    attack_path = attack_path_lookup.get(ap_name)

                    if not attack_path:
                        continue

                    # Map likelihood display name to value
                    likelihood_val = self._map_risk_value(
                        os_data.get("likelihood", ""), matrix_mappings["probability"]
                    )

                    # Check for existing operational scenario by attack_path
                    existing_os = OperationalScenario.objects.filter(
                        ebios_rm_study=study,
                        attack_path=attack_path,
                    ).first()

                    if existing_os:
                        op_scenario_lookup[existing_os.name] = existing_os
                        match on_conflict:
                            case ConflictMode.SKIP:
                                results["details"]["operational_scenarios_skipped"] += 1
                                continue
                            case ConflictMode.STOP:
                                results["errors"].append(
                                    {
                                        "operational_scenario": ap_name,
                                        "error": "Operational scenario already exists (conflict policy: stop)",
                                    }
                                )
                                stopped = True
                                break
                            case ConflictMode.UPDATE:
                                existing_os.operating_modes_description = os_data.get(
                                    "operating_modes_description",
                                    existing_os.operating_modes_description,
                                )
                                existing_os.likelihood = likelihood_val
                                existing_os.is_selected = os_data.get(
                                    "is_selected", existing_os.is_selected
                                )
                                existing_os.justification = os_data.get(
                                    "justification", existing_os.justification
                                )
                                existing_os.save()
                                results["details"]["operational_scenarios_updated"] += 1
                                continue

                    op_scenario = OperationalScenario.objects.create(
                        ebios_rm_study=study,
                        attack_path=attack_path,
                        operating_modes_description=os_data.get(
                            "operating_modes_description", ""
                        ),
                        likelihood=likelihood_val,
                        is_selected=os_data.get("is_selected", False),
                        justification=os_data.get("justification", ""),
                        folder=folder,
                    )
                    op_scenario_lookup[op_scenario.name] = op_scenario
                    results["details"]["operational_scenarios_created"] += 1

                if stopped:
                    return results

                # Create operating modes
                for om_data in data.get("operating_modes", []):
                    os_name = om_data.get("operational_scenario", "")
                    op_scenario = op_scenario_lookup.get(os_name)
                    om_name = om_data["name"]

                    if op_scenario:
                        # Map likelihood display name to value
                        om_likelihood = self._map_risk_value(
                            om_data.get("likelihood", ""),
                            matrix_mappings["probability"],
                        )

                        # Check for existing operating mode
                        existing_om = OperatingMode.objects.filter(
                            name__iexact=om_name,
                            operational_scenario=op_scenario,
                        ).first()

                        if existing_om:
                            match on_conflict:
                                case ConflictMode.SKIP:
                                    results["details"]["operating_modes_skipped"] += 1
                                    continue
                                case ConflictMode.STOP:
                                    results["errors"].append(
                                        {
                                            "operating_mode": om_name,
                                            "error": "Operating mode already exists (conflict policy: stop)",
                                        }
                                    )
                                    stopped = True
                                    break
                                case ConflictMode.UPDATE:
                                    if om_data.get("ref_id"):
                                        existing_om.ref_id = om_data["ref_id"]
                                    if om_data.get("description"):
                                        existing_om.description = om_data["description"]
                                    existing_om.likelihood = om_likelihood
                                    existing_om.save()
                                    for ea_name in om_data.get(
                                        "elementary_actions", []
                                    ):
                                        if ea_name in ea_lookup:
                                            ea = ea_lookup[ea_name]
                                            if not KillChain.objects.filter(
                                                operating_mode=existing_om,
                                                elementary_action=ea,
                                            ).exists():
                                                KillChain.objects.create(
                                                    operating_mode=existing_om,
                                                    elementary_action=ea,
                                                    folder=folder,
                                                )
                                    results["details"]["operating_modes_updated"] += 1
                                    continue

                        om = OperatingMode.objects.create(
                            name=om_name,
                            ref_id=om_data.get("ref_id", ""),
                            description=om_data.get("description", ""),
                            operational_scenario=op_scenario,
                            likelihood=om_likelihood,
                            folder=folder,
                        )
                        # Create kill chain steps for elementary actions
                        for ea_name in om_data.get("elementary_actions", []):
                            if ea_name in ea_lookup:
                                KillChain.objects.create(
                                    operating_mode=om,
                                    elementary_action=ea_lookup[ea_name],
                                    folder=folder,
                                )
                        results["details"]["operating_modes_created"] += 1

                if stopped:
                    return results

                # Workshop 5: risk assessment, security measures, then scenarios
                ra_data = data.get("risk_assessment") or {}
                if ra_data or data.get("risk_scenarios"):
                    ra_serializer = RiskAssessmentWriteSerializer(
                        data={
                            "name": ra_data.get("name") or study.name,
                            "ref_id": ra_data.get("ref_id", ""),
                            "version": ra_data.get("version", ""),
                            "description": ra_data.get("description", ""),
                            "folder": str(folder.id),
                            "risk_matrix": str(study.risk_matrix_id),
                            "ebios_rm_study": str(study.id),
                        },
                        context={"request": request},
                    )
                    if not ra_serializer.is_valid():
                        results["errors"].append(
                            {
                                "risk_assessment": ra_data.get("name", ""),
                                "error": readable_error(ra_serializer.errors),
                            }
                        )
                        return results
                    risk_assessment = ra_serializer.save()
                    results["details"]["risk_assessment"] = str(risk_assessment.id)

                    base_context = BaseContext(
                        request, folder_id=str(folder.id), on_conflict=on_conflict
                    )
                    for key, consumer, records, context in (
                        (
                            "security_measures",
                            AppliedControlRecordConsumer,
                            data.get("security_measures", []),
                            base_context,
                        ),
                        (
                            "risk_scenarios",
                            RiskAssessmentRecordConsumer,
                            data.get("risk_scenarios", []),
                            replace(base_context, target_id=str(risk_assessment.id)),
                        ),
                    ):
                        res = consumer(context).process_records(records).to_dict()
                        results["details"][key] = res
                        results["errors"].extend(res["errors"])
                        if res["stopped"]:
                            return results

                    for rs_data in data.get("risk_scenarios", []):
                        op_scenario = op_scenario_lookup.get(
                            rs_data.get("operational_scenario")
                        )
                        if op_scenario:
                            risk_assessment.risk_scenarios.filter(
                                name__iexact=rs_data.get("name")
                            ).update(operational_scenario=op_scenario)

                results["successful"] = 1

            else:
                results["failed"] = 1
                results["errors"].append(
                    {"error": "Failed to create study", "details": serializer.errors}
                )

        except Folder.DoesNotExist:
            results["failed"] = 1
            results["errors"].append(
                {"error": f"Folder with ID {folder_id} does not exist"}
            )
        except RiskMatrix.DoesNotExist:
            results["failed"] = 1
            results["errors"].append(
                {"error": f"Risk matrix with ID {matrix_id} does not exist"}
            )
        except Exception as e:
            logger.error(
                f"Error processing EBIOS RM Study Excel: {str(e)}", exc_info=True
            )
            results["failed"] = 1
            results["errors"].append({"error": readable_error(e)})

        return results

    def _process_ebios_rm_study_egerie_xml(
        self,
        request,
        xml_file: io.BytesIO,
        folder_id,
        matrix_id,
        on_conflict=ConflictMode.STOP,
    ):
        """Import an EBIOS RM study from an Egerie Suite XML export.

        Cross-references in the XML use Egerie internal IDs (PA_, SA_, FE_, RS_, etc.).
        We build id→model maps as we go and resolve floats to matrix indices using
        the chosen risk matrix's size (quartile mapping).
        """
        from ebios_rm.models import OperationalScenario

        results = {
            "successful": 0,
            "failed": 0,
            "errors": [],
            "warnings": [],
            "details": {
                "study": None,
                "primary_assets_created": 0,
                "primary_assets_updated": 0,
                "primary_assets_skipped": 0,
                "supporting_assets_created": 0,
                "supporting_assets_updated": 0,
                "supporting_assets_skipped": 0,
                "feared_events_created": 0,
                "feared_events_updated": 0,
                "feared_events_skipped": 0,
                "ro_to_couples_created": 0,
                "ro_to_couples_updated": 0,
                "ro_to_couples_skipped": 0,
                "stakeholders_created": 0,
                "stakeholders_updated": 0,
                "stakeholders_skipped": 0,
                "strategic_scenarios_created": 0,
                "strategic_scenarios_updated": 0,
                "strategic_scenarios_skipped": 0,
                "attack_paths_created": 0,
                "attack_paths_updated": 0,
                "attack_paths_skipped": 0,
                "operational_scenarios_created": 0,
                "operational_scenarios_updated": 0,
                "operational_scenarios_skipped": 0,
                "elementary_actions_created": 0,
                "elementary_actions_updated": 0,
                "elementary_actions_skipped": 0,
                "applied_controls_created": 0,
                "applied_controls_updated": 0,
                "applied_controls_skipped": 0,
            },
        }

        def _warn(
            entity_type: str, name: str, reason: str, egerie_id: str = ""
        ) -> None:
            results["warnings"].append(
                {
                    "entity_type": entity_type,
                    "name": name,
                    "reason": reason,
                    "egerie_id": egerie_id,
                }
            )

        try:
            folder = Folder.objects.get(id=folder_id)
            risk_matrix = RiskMatrix.objects.get(id=matrix_id) if matrix_id else None

            # Matrix size drives quartile mapping (Egerie's 0..1 floats -> 0..n-1 index)
            impact_size = 4
            probability_size = 4
            if risk_matrix is not None:
                try:
                    matrix_def = risk_matrix.json_definition
                    impact_size = len(matrix_def.get("impact", [])) or 4
                    probability_size = len(matrix_def.get("probability", [])) or 4
                except (AttributeError, TypeError) as e:
                    logger.warning("Falling back to 4-level matrix sizes: %s", e)

            data = process_egerie_xml(xml_file.read())
            study_data = data.get("study", {})

            override_name = (request.headers.get("X-Name") or "").strip()
            study_payload = {
                "name": override_name
                or study_data.get("name")
                or "Imported Egerie Study",
                "description": study_data.get("description", ""),
                "ref_id": study_data.get("ref_id", "")[:100],
                "version": (study_data.get("version", "") or "")[:100],
                "folder": str(folder.id),
                # Egerie rates the scenarios; computed methods need operating modes.
                "quotation_method": EbiosRMStudy.QuotationMethod.MANUAL,
            }
            if risk_matrix:
                study_payload["risk_matrix"] = str(risk_matrix.id)

            serializer = EbiosRMStudyWriteSerializer(
                data=study_payload, context={"request": request}
            )
            if not serializer.is_valid():
                results["failed"] = 1
                results["errors"].append(
                    {"error": "Failed to create study", "details": serializer.errors}
                )
                return results

            study = serializer.save()
            results["details"]["study"] = str(study.id)
            stopped = False

            asset_by_egerie_id: dict[str, Asset] = {}
            for kind, key_c, key_u, key_s in [
                (
                    "primary_assets",
                    "primary_assets_created",
                    "primary_assets_updated",
                    "primary_assets_skipped",
                ),
                (
                    "supporting_assets",
                    "supporting_assets_created",
                    "supporting_assets_updated",
                    "supporting_assets_skipped",
                ),
            ]:
                if stopped:
                    break
                for a in data.get(kind, []):
                    egerie_id = a["id"]
                    name = a["name"] or egerie_id
                    existing = None
                    if egerie_id:
                        existing = Asset.objects.filter(
                            ref_id=egerie_id, folder=folder
                        ).first()
                    if existing is None:
                        existing = Asset.objects.filter(
                            name__iexact=name, folder=folder
                        ).first()
                    if existing:
                        asset_by_egerie_id[egerie_id] = existing
                        match on_conflict:
                            case ConflictMode.STOP:
                                results["errors"].append(
                                    {
                                        "asset": name,
                                        "error": "already exists (conflict policy: stop)",
                                    }
                                )
                                stopped = True
                                break
                            case ConflictMode.UPDATE:
                                if a.get("description"):
                                    existing.description = a["description"]
                                existing.type = a["type"]
                                if egerie_id and not existing.ref_id:
                                    existing.ref_id = egerie_id
                                existing.save()
                                results["details"][key_u] += 1
                                continue
                            case _:
                                results["details"][key_s] += 1
                                _warn(
                                    kind.rstrip("s"),
                                    name,
                                    "asset already exists in folder (or duplicate in XML)",
                                    egerie_id,
                                )
                                continue
                    asset = Asset.objects.create(
                        name=name,
                        ref_id=egerie_id,
                        description=a.get("description", ""),
                        type=a["type"],
                        folder=folder,
                    )
                    asset_by_egerie_id[egerie_id] = asset
                    results["details"][key_c] += 1

            if stopped:
                return results
            study.assets.set(asset_by_egerie_id.values())

            fe_by_egerie_id: dict[str, FearedEvent] = {}
            for fe in data.get("feared_events", []):
                if stopped:
                    break
                egerie_id = fe["id"]
                name = fe["name"] or egerie_id
                gravity = quartile_to_index(fe.get("severity"), impact_size)
                if gravity is None:
                    gravity = -1
                existing = None
                if egerie_id:
                    existing = FearedEvent.objects.filter(
                        ebios_rm_study=study, ref_id=egerie_id
                    ).first()
                if existing is None:
                    existing = FearedEvent.objects.filter(
                        ebios_rm_study=study, name__iexact=name
                    ).first()
                if existing:
                    fe_by_egerie_id[egerie_id] = existing
                    match on_conflict:
                        case ConflictMode.STOP:
                            results["errors"].append(
                                {
                                    "feared_event": name,
                                    "error": "already exists (conflict policy: stop)",
                                }
                            )
                            stopped = True
                            break
                        case ConflictMode.UPDATE:
                            existing.description = fe.get(
                                "description", existing.description
                            )
                            existing.gravity = gravity
                            if egerie_id and not existing.ref_id:
                                existing.ref_id = egerie_id
                            existing.save()
                            pa_id = fe.get("primary_asset_id")
                            if pa_id and pa_id in asset_by_egerie_id:
                                existing.assets.add(asset_by_egerie_id[pa_id])
                            results["details"]["feared_events_updated"] += 1
                            continue
                        case _:
                            results["details"]["feared_events_skipped"] += 1
                            _warn(
                                "feared_event",
                                name,
                                "feared event already exists in study",
                                egerie_id,
                            )
                            continue
                obj = FearedEvent.objects.create(
                    ebios_rm_study=study,
                    name=name,
                    ref_id=egerie_id,
                    description=fe.get("description", ""),
                    gravity=gravity,
                    is_selected=True,
                    folder=folder,
                )
                pa_id = fe.get("primary_asset_id")
                if pa_id and pa_id in asset_by_egerie_id:
                    obj.assets.add(asset_by_egerie_id[pa_id])
                fe_by_egerie_id[egerie_id] = obj
                results["details"]["feared_events_created"] += 1

            if stopped:
                return results

            # --- RO/TO couples: derived from strategic scenarios' (riskSource, objective) pairs ---
            risk_sources_by_id = {rs["id"]: rs for rs in data.get("risk_sources", [])}
            objectives_by_id = {ob["id"]: ob for ob in data.get("objectives", [])}

            def _get_or_create_risk_origin(name: str) -> Optional["Terminology"]:
                if not name:
                    return None
                t = Terminology.objects.filter(
                    field_path=Terminology.FieldPath.ROTO_RISK_ORIGIN,
                    name__iexact=name,
                ).first()
                if t:
                    return t
                return Terminology.objects.create(
                    name=name,
                    field_path=Terminology.FieldPath.ROTO_RISK_ORIGIN,
                    folder=Folder.get_root_folder(),
                    is_visible=True,
                )

            # Keyed by (risk_source_egerie_id, objective_egerie_id) so we reuse the same RoTo
            # when multiple Egerie strategic scenarios share the same pair (rare but possible).
            roto_by_pair: dict[tuple[str, str], RoTo] = {}

            def _get_or_create_roto(rs_id: str, ob_id: str) -> Optional[RoTo]:
                nonlocal stopped
                if stopped or not rs_id or not ob_id:
                    return None
                key = (rs_id, ob_id)
                if key in roto_by_pair:
                    return roto_by_pair[key]
                rs = risk_sources_by_id.get(rs_id, {})
                ob = objectives_by_id.get(ob_id, {})
                risk_origin = _get_or_create_risk_origin(rs.get("name", ""))
                target_objective = ob.get("name", "") or "(unspecified)"
                existing = (
                    RoTo.objects.filter(
                        ebios_rm_study=study,
                        risk_origin=risk_origin,
                        target_objective__iexact=target_objective,
                    ).first()
                    if risk_origin
                    else None
                )
                if existing:
                    roto_by_pair[key] = existing
                    match on_conflict:
                        case ConflictMode.STOP:
                            results["errors"].append(
                                {
                                    "ro_to_couple": f"{rs.get('name', '')} / {target_objective}",
                                    "error": "already exists (conflict policy: stop)",
                                }
                            )
                            stopped = True
                            return None
                        case ConflictMode.UPDATE:
                            results["details"]["ro_to_couples_updated"] += 1
                            return existing
                        case _:
                            results["details"]["ro_to_couples_skipped"] += 1
                            _warn(
                                "ro_to_couple",
                                f"{rs.get('name', '')} / {target_objective}",
                                "RO/TO couple already exists in study",
                            )
                            return existing
                roto = RoTo.objects.create(
                    ebios_rm_study=study,
                    risk_origin=risk_origin,
                    target_objective=target_objective,
                    is_selected=True,
                    folder=folder,
                )
                roto_by_pair[key] = roto
                results["details"]["ro_to_couples_created"] += 1
                return roto

            # --- Stakeholders ---
            sh_by_egerie_id: dict[str, Stakeholder] = {}
            default_category, _ = Terminology.objects.get_or_create(
                field_path=Terminology.FieldPath.ENTITY_RELATIONSHIP,
                name="third_party",
                defaults={
                    "folder": Folder.get_root_folder(),
                    "is_visible": True,
                },
            )

            for sh in data.get("stakeholders", []):
                if stopped:
                    break
                egerie_id = sh["id"]
                name = sh["name"] or egerie_id
                entity, _ = Entity.objects.get_or_create(name=name, folder=folder)
                dep = quartile_to_index(sh.get("dependence"), impact_size) or 0
                pen = quartile_to_index(sh.get("penetration"), impact_size) or 0
                mat = quartile_to_index(sh.get("maturity"), impact_size) or 0
                trust = quartile_to_index(sh.get("trust"), impact_size) or 0
                existing = Stakeholder.objects.filter(
                    ebios_rm_study=study, entity=entity
                ).first()
                if existing:
                    sh_by_egerie_id[egerie_id] = existing
                    match on_conflict:
                        case ConflictMode.STOP:
                            results["errors"].append(
                                {
                                    "stakeholder": name,
                                    "error": "already exists (conflict policy: stop)",
                                }
                            )
                            stopped = True
                            break
                        case ConflictMode.UPDATE:
                            existing.current_dependency = dep
                            existing.current_penetration = pen
                            existing.current_maturity = mat
                            existing.current_trust = trust
                            existing.save()
                            results["details"]["stakeholders_updated"] += 1
                            continue
                        case _:
                            results["details"]["stakeholders_skipped"] += 1
                            _warn(
                                "stakeholder",
                                name,
                                "stakeholder for this entity already exists",
                                egerie_id,
                            )
                            continue
                stakeholder = Stakeholder.objects.create(
                    ebios_rm_study=study,
                    entity=entity,
                    category=default_category,
                    current_dependency=dep,
                    current_penetration=pen,
                    current_maturity=mat,
                    current_trust=trust,
                    is_selected=True,
                    folder=folder,
                )
                sh_by_egerie_id[egerie_id] = stakeholder
                results["details"]["stakeholders_created"] += 1

            if stopped:
                return results

            ss_by_egerie_id: dict[str, StrategicScenario] = {}
            ap_by_egerie_id: dict[str, AttackPath] = {}
            for ss in data.get("strategic_scenarios", []):
                if stopped:
                    break
                roto = _get_or_create_roto(ss["risk_source_id"], ss["objective_id"])
                if stopped:
                    break
                if roto is None:
                    continue
                for fe_id in ss.get("feared_event_ids", []):
                    if fe_id in fe_by_egerie_id:
                        roto.feared_events.add(fe_by_egerie_id[fe_id])

                ss_egerie_id = ss["id"]
                ss_name = ss["name"] or ss_egerie_id
                existing_ss = None
                if ss_egerie_id:
                    existing_ss = StrategicScenario.objects.filter(
                        ebios_rm_study=study, ref_id=ss_egerie_id
                    ).first()
                if existing_ss is None:
                    existing_ss = StrategicScenario.objects.filter(
                        ebios_rm_study=study, name__iexact=ss_name
                    ).first()
                if existing_ss:
                    ss_by_egerie_id[ss_egerie_id] = existing_ss
                    match on_conflict:
                        case ConflictMode.STOP:
                            results["errors"].append(
                                {
                                    "strategic_scenario": ss_name,
                                    "error": "already exists (conflict policy: stop)",
                                }
                            )
                            stopped = True
                            break
                        case ConflictMode.UPDATE:
                            existing_ss.ro_to_couple = roto
                            if ss_egerie_id and not existing_ss.ref_id:
                                existing_ss.ref_id = ss_egerie_id
                            existing_ss.save()
                            results["details"]["strategic_scenarios_updated"] += 1
                        case _:
                            results["details"]["strategic_scenarios_skipped"] += 1
                            _warn(
                                "strategic_scenario",
                                ss_name,
                                "strategic scenario already exists in study",
                                ss_egerie_id,
                            )
                else:
                    existing_ss = StrategicScenario.objects.create(
                        ebios_rm_study=study,
                        name=ss_name,
                        ref_id=ss_egerie_id,
                        ro_to_couple=roto,
                        folder=folder,
                    )
                    ss_by_egerie_id[ss_egerie_id] = existing_ss
                    results["details"]["strategic_scenarios_created"] += 1

                for ap in ss.get("attack_paths", []):
                    if stopped:
                        break
                    ap_egerie_id = ap["id"]
                    ap_name = f"{ss_name} - AP {len(ap_by_egerie_id) + 1:02d}"
                    existing_ap = None
                    if ap_egerie_id:
                        existing_ap = AttackPath.objects.filter(
                            ebios_rm_study=study, ref_id=ap_egerie_id
                        ).first()
                    if existing_ap is None:
                        existing_ap = AttackPath.objects.filter(
                            ebios_rm_study=study,
                            strategic_scenario=existing_ss,
                            name__iexact=ap_name,
                        ).first()
                    if existing_ap:
                        ap_by_egerie_id[ap_egerie_id] = existing_ap
                        match on_conflict:
                            case ConflictMode.STOP:
                                results["errors"].append(
                                    {
                                        "attack_path": ap_name,
                                        "error": "already exists (conflict policy: stop)",
                                    }
                                )
                                stopped = True
                                break
                            case ConflictMode.UPDATE:
                                existing_ap.strategic_scenario = existing_ss
                                if ap_egerie_id and not existing_ap.ref_id:
                                    existing_ap.ref_id = ap_egerie_id
                                existing_ap.save()
                                results["details"]["attack_paths_updated"] += 1
                                continue
                            case _:
                                results["details"]["attack_paths_skipped"] += 1
                                _warn(
                                    "attack_path",
                                    ap_name,
                                    "attack path already exists under this strategic scenario",
                                    ap_egerie_id,
                                )
                                continue
                    new_ap = AttackPath.objects.create(
                        ebios_rm_study=study,
                        strategic_scenario=existing_ss,
                        name=ap_name,
                        ref_id=ap_egerie_id,
                        is_selected=True,
                        folder=folder,
                    )
                    ap_by_egerie_id[ap_egerie_id] = new_ap
                    results["details"]["attack_paths_created"] += 1

            if stopped:
                return results

            ea_by_egerie_id: dict[str, ElementaryAction] = {}
            for ea in data.get("elementary_actions", []):
                if stopped:
                    break
                egerie_id = ea["id"]
                name = ea["name"] or egerie_id
                existing = None
                if egerie_id:
                    existing = ElementaryAction.objects.filter(
                        ref_id=egerie_id, folder=folder
                    ).first()
                if existing is None:
                    existing = ElementaryAction.objects.filter(
                        name__iexact=name, folder=folder
                    ).first()
                if existing:
                    ea_by_egerie_id[egerie_id] = existing
                    match on_conflict:
                        case ConflictMode.STOP:
                            results["errors"].append(
                                {
                                    "elementary_action": name,
                                    "error": "already exists (conflict policy: stop)",
                                }
                            )
                            stopped = True
                            break
                        case ConflictMode.UPDATE:
                            if ea.get("description"):
                                existing.description = ea["description"]
                            if egerie_id and not existing.ref_id:
                                existing.ref_id = egerie_id
                            existing.save()
                            results["details"]["elementary_actions_updated"] += 1
                            continue
                        case _:
                            results["details"]["elementary_actions_skipped"] += 1
                            _warn(
                                "elementary_action",
                                name,
                                "elementary action already exists in folder",
                                egerie_id,
                            )
                            continue
                obj = ElementaryAction.objects.create(
                    name=name,
                    ref_id=egerie_id,
                    description=ea.get("description", ""),
                    folder=folder,
                )
                ea_by_egerie_id[egerie_id] = obj
                results["details"]["elementary_actions_created"] += 1

            if stopped:
                return results

            for os_data in data.get("operational_scenarios", []):
                if stopped:
                    break
                os_name = os_data.get("name", "") or os_data.get("id", "")
                ap_ids = os_data.get("attack_path_ids", [])
                first_ap = next(
                    (
                        ap_by_egerie_id[ap_id]
                        for ap_id in ap_ids
                        if ap_id in ap_by_egerie_id
                    ),
                    None,
                )
                if first_ap is None:
                    results["details"]["operational_scenarios_skipped"] += 1
                    _warn(
                        "operational_scenario",
                        os_name,
                        "no importable attack path; CISO Assistant requires one",
                        os_data.get("id", ""),
                    )
                    continue

                likelihood = quartile_to_index(
                    os_data.get("likelihood"), probability_size
                )
                if likelihood is None:
                    likelihood = -1

                desc_lines = [os_data.get("name", "")]
                if len(ap_ids) > 1:
                    desc_lines.append(
                        f"(Egerie scenario also spans {len(ap_ids) - 1} other attack path(s); only the first is linked here.)"
                    )
                description = "\n".join(filter(None, desc_lines))

                existing = OperationalScenario.objects.filter(
                    ebios_rm_study=study, attack_path=first_ap
                ).first()
                if existing:
                    match on_conflict:
                        case ConflictMode.STOP:
                            results["errors"].append(
                                {
                                    "operational_scenario": os_name,
                                    "error": "already exists (conflict policy: stop)",
                                }
                            )
                            stopped = True
                            break
                        case ConflictMode.UPDATE:
                            existing.likelihood = likelihood
                            existing.operating_modes_description = description
                            existing.save()
                            results["details"]["operational_scenarios_updated"] += 1
                            continue
                        case _:
                            results["details"]["operational_scenarios_skipped"] += 1
                            _warn(
                                "operational_scenario",
                                os_name,
                                f"attack path '{first_ap.name}' is already linked to another OS (CISO Assistant enforces one OS per attack path)",
                                os_data.get("id", ""),
                            )
                            continue

                OperationalScenario.objects.create(
                    ebios_rm_study=study,
                    attack_path=first_ap,
                    likelihood=likelihood,
                    operating_modes_description=description,
                    is_selected=True,
                    folder=folder,
                )
                results["details"]["operational_scenarios_created"] += 1

            if stopped:
                return results

            for ctl in data.get("controls", []):
                if stopped:
                    break
                egerie_id = ctl["id"]
                name = ctl["name"] or egerie_id
                if not name:
                    continue
                status_val = map_egerie_status(ctl.get("egerie_status", ""))
                existing = None
                if egerie_id:
                    existing = AppliedControl.objects.filter(
                        ref_id=egerie_id, folder=folder
                    ).first()
                if existing is None:
                    existing = AppliedControl.objects.filter(
                        name__iexact=name, folder=folder
                    ).first()
                if existing:
                    match on_conflict:
                        case ConflictMode.STOP:
                            results["errors"].append(
                                {
                                    "applied_control": name,
                                    "error": "already exists (conflict policy: stop)",
                                }
                            )
                            stopped = True
                            break
                        case ConflictMode.UPDATE:
                            if ctl.get("description"):
                                existing.description = ctl["description"]
                            if status_val:
                                existing.status = status_val
                            if egerie_id and not existing.ref_id:
                                existing.ref_id = egerie_id
                            existing.save()
                            results["details"]["applied_controls_updated"] += 1
                            continue
                        case _:
                            results["details"]["applied_controls_skipped"] += 1
                            _warn(
                                "applied_control",
                                name,
                                "applied control already exists in folder",
                                egerie_id,
                            )
                            continue
                payload = {
                    "name": name,
                    "ref_id": egerie_id,
                    "description": ctl.get("description", ""),
                    "folder": str(folder.id),
                }
                if status_val:
                    payload["status"] = status_val
                ac_serializer = AppliedControlWriteSerializer(
                    data=payload, context={"request": request}
                )
                if ac_serializer.is_valid():
                    ac_serializer.save()
                    results["details"]["applied_controls_created"] += 1
                else:
                    results["errors"].append(
                        {
                            "applied_control": name,
                            "errors": ac_serializer.errors,
                        }
                    )

            results["successful"] = 1

        except Folder.DoesNotExist:
            results["failed"] = 1
            results["errors"].append(
                {"error": f"Folder with ID {folder_id} does not exist"}
            )
        except RiskMatrix.DoesNotExist:
            results["failed"] = 1
            results["errors"].append(
                {"error": f"Risk matrix with ID {matrix_id} does not exist"}
            )
        except ParseError:
            results["failed"] = 1
            results["errors"].append({"error": "The file is not valid XML"})
        except Exception as e:
            logger.error(f"Error processing Egerie XML: {str(e)}", exc_info=True)
            results["failed"] = 1
            results["errors"].append({"error": readable_error(e)})

        return results
