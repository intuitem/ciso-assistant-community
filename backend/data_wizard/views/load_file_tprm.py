import io
import re
from typing import Any, Optional

import pandas as pd
from django.core.exceptions import ValidationError

from core.models import (
    ComplianceAssessment,
    Perimeter,
)

from iam.models import RoleAssignment
from tprm.models import Contract, Entity, EntityAssessment, Representative, Solution
from tprm.serializers import (
    ContractWriteSerializer,
    EntityAssessmentWriteSerializer,
    EntityWriteSerializer,
    RepresentativeWriteSerializer,
    SolutionWriteSerializer,
)


from .helpers import (
    ConflictMode,
    _parse_bool_cell,
    _parse_date,
    is_blank_cell,
    logger,
    normalize_datetime_columns,
    read_excel_sheet,
    readable_error,
)


class TprmImportMixin:
    """LoadFileView methods for third-party (TPRM) imports."""

    def _process_tprm_file(
        self,
        request,
        excel_file: io.BytesIO,
        folders_map,
        folder_id,
        on_conflict=ConflictMode.STOP,
    ):
        """
        Process TPRM multi-sheet Excel file with Entities, Solutions, and Contracts
        """
        try:
            # Read all sheets from Excel file
            excel_data = pd.ExcelFile(excel_file)

            # Track overall results
            overall_results = {
                "entities": {"successful": 0, "failed": 0, "errors": []},
                "solutions": {"successful": 0, "failed": 0, "errors": []},
                "entity_assessments": {"successful": 0, "failed": 0, "errors": []},
                "contracts": {"successful": 0, "failed": 0, "errors": []},
                "representatives": {"successful": 0, "failed": 0, "errors": []},
            }

            # Track ref_id to actual ID mappings
            entity_ref_map = {}  # ref_id -> actual UUID
            entity_name_map = {}  # lowercased name -> actual UUID (fallback)
            solution_ref_map = {}  # ref_id -> actual UUID

            # Process Entities sheet first
            if "Entities" in excel_data.sheet_names:
                logger.info("Processing Entities sheet")
                entities_df = normalize_datetime_columns(
                    read_excel_sheet(excel_file, sheet_name="Entities")
                ).fillna("")
                entities_records = entities_df.to_dict(orient="records")
                entities_result, entity_ref_map, entity_name_map = (
                    self._process_entities(
                        request, entities_records, folders_map, folder_id, on_conflict
                    )
                )
                overall_results["entities"] = entities_result
                if entities_result.get("stopped"):
                    return overall_results
            else:
                logger.warning("No 'Entities' sheet found in Excel file")

            # Process Solutions sheet second (requires entities to exist)
            if "Solutions" in excel_data.sheet_names:
                logger.info("Processing Solutions sheet")
                solutions_df = normalize_datetime_columns(
                    read_excel_sheet(excel_file, sheet_name="Solutions")
                ).fillna("")
                solutions_records = solutions_df.to_dict(orient="records")
                solutions_result, solution_ref_map = self._process_solutions(
                    request,
                    solutions_records,
                    entity_ref_map,
                    entity_name_map,
                    on_conflict,
                )
                overall_results["solutions"] = solutions_result
                if solutions_result.get("stopped"):
                    return overall_results
            else:
                logger.warning("No 'Solutions' sheet found in Excel file")

            # Process EntityAssessments sheet (requires entities, may reference solutions)
            if "EntityAssessments" in excel_data.sheet_names:
                logger.info("Processing EntityAssessments sheet")
                entity_assessments_df = normalize_datetime_columns(
                    read_excel_sheet(excel_file, sheet_name="EntityAssessments")
                ).fillna("")
                entity_assessments_records = entity_assessments_df.to_dict(
                    orient="records"
                )
                entity_assessments_result = self._process_entity_assessments(
                    request,
                    entity_assessments_records,
                    folders_map,
                    folder_id,
                    entity_ref_map,
                    entity_name_map,
                    solution_ref_map,
                    on_conflict,
                )
                overall_results["entity_assessments"] = entity_assessments_result
                if entity_assessments_result.get("stopped"):
                    return overall_results
            else:
                logger.warning("No 'EntityAssessments' sheet found in Excel file")

            # Process Contracts sheet last (requires entities and solutions)
            if "Contracts" in excel_data.sheet_names:
                logger.info("Processing Contracts sheet")
                contracts_df = normalize_datetime_columns(
                    read_excel_sheet(excel_file, sheet_name="Contracts")
                ).fillna("")
                contracts_records = contracts_df.to_dict(orient="records")
                contracts_result = self._process_contracts(
                    request,
                    contracts_records,
                    folders_map,
                    folder_id,
                    entity_ref_map,
                    entity_name_map,
                    solution_ref_map,
                    on_conflict,
                )
                overall_results["contracts"] = contracts_result
                if contracts_result.get("stopped"):
                    return overall_results
            else:
                logger.warning("No 'Contracts' sheet found in Excel file")

            # Process Representatives sheet last (requires entities to exist)
            if "Representatives" in excel_data.sheet_names:
                logger.info("Processing Representatives sheet")
                representatives_df = normalize_datetime_columns(
                    read_excel_sheet(excel_file, sheet_name="Representatives")
                ).fillna("")
                representatives_records = representatives_df.to_dict(orient="records")
                representatives_result = self._process_representatives(
                    request,
                    representatives_records,
                    entity_ref_map,
                    entity_name_map,
                    on_conflict,
                )
                overall_results["representatives"] = representatives_result
            else:
                logger.warning("No 'Representatives' sheet found in Excel file")

            # Calculate totals
            total_successful = (
                overall_results["entities"]["successful"]
                + overall_results["solutions"]["successful"]
                + overall_results["contracts"]["successful"]
                + overall_results["representatives"]["successful"]
            )
            total_failed = (
                overall_results["entities"]["failed"]
                + overall_results["solutions"]["failed"]
                + overall_results["contracts"]["failed"]
                + overall_results["representatives"]["failed"]
            )

            logger.info(
                f"TPRM import complete. Total success: {total_successful}, Total failed: {total_failed}"
            )

            return overall_results

        except Exception as e:
            logger.error(f"Error processing TPRM file: {str(e)}")
            return {
                "entities": {
                    "successful": 0,
                    "failed": 0,
                    "errors": [{"error": readable_error(e)}],
                },
                "solutions": {"successful": 0, "failed": 0, "errors": []},
                "contracts": {"successful": 0, "failed": 0, "errors": []},
                "representatives": {"successful": 0, "failed": 0, "errors": []},
            }

    def _empty_tprm_results(self) -> dict[str, Any]:
        return {
            "successful": 0,
            "failed": 0,
            "skipped": 0,
            "updated": 0,
            "errors": [],
        }

    def _add_tprm_record_error(self, results, record, error) -> None:
        results["failed"] += 1
        results["errors"].append({"record": record, "error": error})

    def _check_missing_tprm_required_fields(self, record, required_fields) -> list[str]:
        missing_fields = []
        for field in required_fields:
            value = record.get(field, "")
            if value is None or not str(value).strip():
                missing_fields.append(field)
        return missing_fields

    def _add_tprm_missing_fields_error(self, results, record, missing_fields) -> None:
        if len(missing_fields) == 1:
            error = f"{missing_fields[0]} field is mandatory"
        else:
            error = "Missing mandatory fields: " + ", ".join(missing_fields)
        self._add_tprm_record_error(results, record, error)

    def _resolve_tprm_entity(
        self, record, ref_field, name_field, entity_ref_map, entity_name_map
    ):
        """Resolve an entity by ref_id, or by name when no ref_id is given.

        A ref_id that is present but unknown fails the lookup instead of
        falling back to the name: a typo'd ref must surface as a row error,
        not silently bind to a same-named entity.
        """
        ref = str(record.get(ref_field, "")).strip()
        name = str(record.get(name_field, "")).strip()
        if ref:
            return entity_ref_map.get(ref), ref, name
        if name:
            return entity_name_map.get(name.lower()), ref, name
        return None, ref, name

    def _log_tprm_import_results(self, label, results) -> None:
        logger.info(
            f"{label} import complete. "
            f"Success: {results['successful']}, Failed: {results['failed']}"
        )

    def _handle_tprm_conflict(
        self,
        request,
        results,
        record,
        on_conflict,
        label,
        serializer_class,
        instance,
        data,
        post_update=None,
    ) -> str:
        """Apply the conflict policy to an existing record.

        Returns the action taken: "skipped", "stopped", "updated" or "failed".
        """
        match on_conflict:
            case ConflictMode.SKIP:
                results["skipped"] += 1
                return "skipped"
            case ConflictMode.STOP:
                self._add_tprm_record_error(
                    results,
                    record,
                    f"{label} already exists (conflict policy: stop)",
                )
                results["stopped"] = True
                return "stopped"
            case ConflictMode.UPDATE:
                serializer = serializer_class(
                    instance=instance,
                    data=data,
                    partial=True,
                    context={"request": request},
                )
                if not serializer.is_valid():
                    results["failed"] += 1
                    results["errors"].append(
                        {"record": record, "error": readable_error(serializer.errors)}
                    )
                    return "failed"
                updated_instance = serializer.save()
                if post_update:
                    post_update(updated_instance)
                results["updated"] += 1
                return "updated"
            case _:
                self._add_tprm_record_error(
                    results,
                    record,
                    f"Unsupported conflict policy: {on_conflict}",
                )
                results["stopped"] = True
                return "stopped"

    def _process_entities(
        self, request, records, folders_map, folder_id, on_conflict=ConflictMode.STOP
    ):
        """Process entities from TPRM import"""
        results = self._empty_tprm_results()
        ref_id_map = {}  # Map ref_id to actual UUID
        name_map = {}  # Map lowercased name to actual UUID — fallback when ref_id is absent
        written_ref_ids = set()
        visible_entities = Entity.objects.filter(
            id__in=RoleAssignment.get_viewable_object_ids(request.user, Entity)
        )

        for record in records:
            try:
                missing_fields = self._check_missing_tprm_required_fields(
                    record, ["name"]
                )
                if missing_fields:
                    self._add_tprm_missing_fields_error(results, record, missing_fields)
                    continue

                ref_id = record.get("ref_id", "").strip()
                name = record.get("name", "").strip()

                # Get domain from record or use fallback
                domain = folder_id
                if record.get("domain") != "":
                    domain = folders_map.get(
                        str(record.get("domain")).lower(), folder_id
                    )

                # Prepare entity data (used by both update and create)
                entity_data = {
                    "ref_id": ref_id,
                    "name": record.get("name"),
                    "description": record.get("description", ""),
                    "mission": record.get("mission", ""),
                    "folder": domain,
                }

                # Add optional fields
                if record.get("country"):
                    entity_data["country"] = record.get("country")
                if record.get("currency"):
                    entity_data["currency"] = record.get("currency")

                # Add EBIOS RM fields with type conversion
                for field in ["dependency", "penetration", "maturity", "trust"]:
                    value = record.get(field)
                    if value != "" and value is not None:
                        try:
                            entity_data[f"default_{field}"] = int(value)
                        except ValueError, TypeError:
                            pass

                # Handle legal identifiers (LEI, EUID, DUNS, VAT, etc.)
                legal_identifiers = {}
                for identifier_type in ["lei", "euid", "duns", "vat"]:
                    value = record.get(identifier_type, "")
                    if value and str(value).strip():
                        legal_identifiers[identifier_type.upper()] = str(value).strip()

                if legal_identifiers:
                    entity_data["legal_identifiers"] = legal_identifiers

                # Check for existing entity by ref_id (if provided), else by name
                existing_entity = None
                if ref_id:
                    existing_entity = visible_entities.filter(ref_id=ref_id).first()
                if not existing_entity:
                    existing_entity = visible_entities.filter(
                        name__iexact=name,
                        folder_id=domain,
                    ).first()

                if existing_entity:
                    if ref_id:
                        ref_id_map[ref_id] = str(existing_entity.id)
                    name_map[name.lower()] = str(existing_entity.id)
                    action = self._handle_tprm_conflict(
                        request,
                        results,
                        record,
                        on_conflict,
                        label="Entity",
                        serializer_class=EntityWriteSerializer,
                        instance=existing_entity,
                        data=entity_data,
                    )
                    if action == "updated":
                        written_ref_ids.add(ref_id)
                    if action == "stopped":
                        break
                    continue

                # Create the entity first, then handle parent relationship
                serializer = EntityWriteSerializer(
                    data=entity_data, context={"request": request}
                )

                serializer.is_valid(raise_exception=True)
                entity = serializer.save()
                if ref_id:
                    ref_id_map[ref_id] = str(entity.id)
                    written_ref_ids.add(ref_id)
                name_map[name.lower()] = str(entity.id)
                results["successful"] += 1
                logger.debug(f"Created entity: {entity.name} with ref_id: {ref_id}")

            except Exception as e:
                logger.warning(f"Error creating entity: {str(e)}")
                self._add_tprm_record_error(results, record, readable_error(e))

        # Second pass: handle parent_entity relationships
        for record in records:
            try:
                ref_id = record.get("ref_id", "").strip()
                parent_ref_id = record.get("parent_entity_ref_id", "").strip()

                if ref_id and parent_ref_id and ref_id in written_ref_ids:
                    if parent_ref_id in ref_id_map:
                        entity = Entity.objects.get(id=ref_id_map[ref_id])
                        entity.parent_entity_id = ref_id_map[parent_ref_id]
                        entity.save()
                        logger.debug(
                            f"Linked entity {ref_id} to parent {parent_ref_id}"
                        )
                    else:
                        logger.warning(
                            f"Parent entity ref_id '{parent_ref_id}' not found for entity '{ref_id}'"
                        )
            except Exception as e:
                logger.warning(f"Error linking parent entity: {str(e)}")

        self._log_tprm_import_results("Entity", results)
        return results, ref_id_map, name_map

    def _process_solutions(
        self,
        request,
        records,
        entity_ref_map,
        entity_name_map,
        on_conflict=ConflictMode.STOP,
    ):
        """Process solutions from TPRM import"""
        results = self._empty_tprm_results()
        ref_id_map = {}  # Map ref_id to actual UUID
        visible_solutions = Solution.objects.filter(
            id__in=RoleAssignment.get_viewable_object_ids(request.user, Solution)
        )

        for record in records:
            try:
                missing_fields = self._check_missing_tprm_required_fields(
                    record, ["ref_id", "name"]
                )
                if missing_fields:
                    self._add_tprm_missing_fields_error(results, record, missing_fields)
                    continue

                ref_id = record.get("ref_id", "").strip()
                provider_entity_id, provider_ref_id, provider_name = (
                    self._resolve_tprm_entity(
                        record,
                        "provider_entity_ref_id",
                        "provider_entity_name",
                        entity_ref_map,
                        entity_name_map,
                    )
                )
                if provider_entity_id is None:
                    self._add_tprm_record_error(
                        results,
                        record,
                        f"Provider entity with ref_id '{provider_ref_id}' or name '{provider_name}' not found",
                    )
                    continue

                # Prepare solution data (used by both update and create)
                solution_data = {
                    "ref_id": ref_id,
                    "name": record.get("name"),
                    "description": record.get("description", ""),
                    "provider_entity": provider_entity_id,
                }

                # Add criticality if provided
                if (
                    record.get("criticality") != ""
                    and record.get("criticality") is not None
                ):
                    try:
                        solution_data["criticality"] = int(record.get("criticality"))
                    except ValueError, TypeError:
                        pass
                    # Kept for existing files: the 1-4 value also sets the tier.
                    from tprm.tiers import tier_for_criticality

                    if tier := tier_for_criticality(record.get("criticality")):
                        solution_data["tier"] = tier.id

                # Check for existing solution by ref_id or name
                existing_solution = visible_solutions.filter(ref_id=ref_id).first()
                if not existing_solution:
                    existing_solution = visible_solutions.filter(
                        name__iexact=record.get("name"),
                    ).first()

                if existing_solution:
                    ref_id_map[ref_id] = str(existing_solution.id)
                    action = self._handle_tprm_conflict(
                        request,
                        results,
                        record,
                        on_conflict,
                        label="Solution",
                        serializer_class=SolutionWriteSerializer,
                        instance=existing_solution,
                        data=solution_data,
                    )
                    if action == "stopped":
                        break
                    continue

                # Create the solution
                serializer = SolutionWriteSerializer(
                    data=solution_data, context={"request": request}
                )

                serializer.is_valid(raise_exception=True)
                solution = serializer.save()
                ref_id_map[ref_id] = str(solution.id)
                results["successful"] += 1
                logger.debug(f"Created solution: {solution.name} with ref_id: {ref_id}")

            except Exception as e:
                logger.warning(f"Error creating solution: {str(e)}")
                self._add_tprm_record_error(results, record, readable_error(e))

        self._log_tprm_import_results("Solution", results)
        return results, ref_id_map

    def _resolve_tprm_perimeter(self, record) -> tuple[Optional[Perimeter], str | None]:
        """Blank column is not an error — perimeter is optional here."""
        value = str(
            record.get("perimeter") or record.get("perimeter_ref_id") or ""
        ).strip()
        if not value:
            return None, None

        try:
            perimeter = Perimeter.objects.filter(id=value).first()
            if perimeter:
                return perimeter, None
        except (ValueError, ValidationError) as exc:
            # Invalid UUID/ID format is expected for some imports; fall back to ref_id lookup.
            logger.debug(
                "Failed perimeter lookup by id, falling back to ref_id",
                value=value,
                error=str(exc),
            )

        perimeter = Perimeter.objects.filter(ref_id=value).first()
        if perimeter is None:
            return None, f"Perimeter '{value}' not found"
        return perimeter, None

    @staticmethod
    def _get_hidden_solutions(user):
        """Solutions the user cannot view: an update keeps the links to them, since
        the import can neither match nor report them."""
        return Solution.objects.exclude(
            id__in=RoleAssignment.get_viewable_object_ids(user, Solution)
        )

    def _process_entity_assessments(
        self,
        request,
        records,
        folders_map,
        folder_id,
        entity_ref_map,
        entity_name_map,
        solution_ref_map,
        on_conflict=ConflictMode.STOP,
    ):
        results = self._empty_tprm_results()
        changeable_audit_ids = RoleAssignment.get_changeable_object_ids(
            request.user, ComplianceAssessment
        )
        hidden_solutions = self._get_hidden_solutions(request.user)

        for record in records:
            try:
                missing_fields = self._check_missing_tprm_required_fields(
                    record, ["name"]
                )
                if missing_fields:
                    self._add_tprm_missing_fields_error(results, record, missing_fields)
                    continue

                entity_id, entity_ref_id, entity_name = self._resolve_tprm_entity(
                    record,
                    "entity_ref_id",
                    "entity_name",
                    entity_ref_map,
                    entity_name_map,
                )
                if entity_id is None:
                    self._add_tprm_record_error(
                        results,
                        record,
                        f"Entity with ref_id '{entity_ref_id}' or name '{entity_name}' not found",
                    )
                    continue

                # Get domain from record or use fallback
                domain = folder_id
                if record.get("domain") != "":
                    domain = folders_map.get(
                        str(record.get("domain")).lower(), folder_id
                    )

                assessment_data = {
                    "name": record.get("name"),
                    "description": record.get("description", ""),
                    "entity": entity_id,
                    "folder": domain,
                }

                perimeter, perimeter_error = self._resolve_tprm_perimeter(record)
                if perimeter_error:
                    self._add_tprm_record_error(results, record, perimeter_error)
                    continue
                if perimeter:
                    assessment_data["perimeter"] = str(perimeter.id)

                due_date = _parse_date(record.get("due_date"))
                if due_date:
                    assessment_data["due_date"] = due_date

                if record.get("criticality") not in ("", None):
                    try:
                        assessment_data["criticality"] = int(record.get("criticality"))
                    except ValueError, TypeError:
                        logger.warning(
                            "Invalid criticality value skipped during entity assessment import",
                            criticality=record.get("criticality"),
                        )

                # Same parsing/error convention as the Contracts sheet.
                solution_ids = []
                missing_solution_refs = []
                solution_ref_id_raw = str(record.get("solution_ref_id", "")).strip()
                if solution_ref_id_raw:
                    for sol_ref in re.split(r"[\n\r|,]+", solution_ref_id_raw):
                        sol_ref = sol_ref.strip()
                        if not sol_ref:
                            continue
                        if sol_ref in solution_ref_map:
                            solution_ids.append(solution_ref_map[sol_ref])
                        else:
                            missing_solution_refs.append(sol_ref)
                if missing_solution_refs:
                    results["errors"].append(
                        {
                            "record": record,
                            "error": (
                                "Unknown solution_ref_id(s) skipped: "
                                + ", ".join(missing_solution_refs)
                            ),
                        }
                    )
                if solution_ids:
                    assessment_data["solutions"] = solution_ids

                audit_ref = str(record.get("audit_ref_id", "")).strip()
                audit_name = str(record.get("audit_name", "")).strip()
                if audit_ref or audit_name:
                    # Same strict convention as entity lookups: a provided but
                    # unknown ref_id fails the row; the name is only consulted
                    # when no ref_id is given.
                    if audit_ref:
                        audit = ComplianceAssessment.objects.filter(
                            ref_id=audit_ref, id__in=changeable_audit_ids
                        ).first()
                    else:
                        audit = ComplianceAssessment.objects.filter(
                            name__iexact=audit_name, id__in=changeable_audit_ids
                        ).first()
                    if audit is None:
                        self._add_tprm_record_error(
                            results,
                            record,
                            f"Audit with ref_id '{audit_ref}' or name '{audit_name}' not found",
                        )
                        continue
                    assessment_data["link_audit"] = str(audit.id)

                # Entity assessments dedupe by (entity, name, folder)
                existing_assessment = EntityAssessment.objects.filter(
                    name__iexact=record.get("name"),
                    entity_id=entity_id,
                    folder_id=domain,
                ).first()

                if existing_assessment:
                    if solution_ids:
                        assessment_data["solutions"] = [
                            *solution_ids,
                            *hidden_solutions.filter(
                                entity_assessments=existing_assessment
                            ).values_list("id", flat=True),
                        ]
                    action = self._handle_tprm_conflict(
                        request,
                        results,
                        record,
                        on_conflict,
                        label="Entity assessment",
                        serializer_class=EntityAssessmentWriteSerializer,
                        instance=existing_assessment,
                        data=assessment_data,
                    )
                    if action == "stopped":
                        break
                    continue

                serializer = EntityAssessmentWriteSerializer(
                    data=assessment_data, context={"request": request}
                )

                serializer.is_valid(raise_exception=True)
                assessment = serializer.save()
                results["successful"] += 1
                logger.debug(f"Created entity assessment: {assessment.name}")

            except Exception as e:
                logger.warning(f"Error creating entity assessment: {str(e)}")
                self._add_tprm_record_error(results, record, readable_error(e))

        self._log_tprm_import_results("Entity assessment", results)
        return results

    def _process_contracts(
        self,
        request,
        records,
        folders_map,
        folder_id,
        entity_ref_map,
        entity_name_map,
        solution_ref_map,
        on_conflict=ConflictMode.STOP,
    ):
        """Process contracts from TPRM import"""
        results = self._empty_tprm_results()
        visible_contracts = Contract.objects.filter(
            id__in=RoleAssignment.get_viewable_object_ids(request.user, Contract)
        )
        hidden_solutions = self._get_hidden_solutions(request.user)

        for record in records:
            try:
                missing_fields = self._check_missing_tprm_required_fields(
                    record, ["ref_id", "name"]
                )
                if missing_fields:
                    self._add_tprm_missing_fields_error(results, record, missing_fields)
                    continue

                ref_id = record.get("ref_id", "").strip()
                provider_entity_id, provider_ref_id, provider_name = (
                    self._resolve_tprm_entity(
                        record,
                        "provider_entity_ref_id",
                        "provider_entity_name",
                        entity_ref_map,
                        entity_name_map,
                    )
                )
                if provider_entity_id is None:
                    self._add_tprm_record_error(
                        results,
                        record,
                        f"Provider entity with ref_id '{provider_ref_id}' or name '{provider_name}' not found",
                    )
                    continue

                # Get domain from record or use fallback
                domain = folder_id
                if record.get("domain") != "":
                    domain = folders_map.get(
                        str(record.get("domain")).lower(), folder_id
                    )

                # Prepare contract data
                contract_data = {
                    "ref_id": ref_id,
                    "name": record.get("name"),
                    "description": record.get("description", ""),
                    "provider_entity": provider_entity_id,
                    "folder": domain,
                }

                # Parse solution references (newline, pipe, or comma-separated).
                # Unknown refs are reported in results["errors"] but do not block
                # contract creation — known refs are still linked, matching the
                # pre-multi-solution lenient behavior.
                solution_ids = []
                missing_solution_refs = []
                solution_ref_id_raw = str(record.get("solution_ref_id", "")).strip()
                if solution_ref_id_raw:
                    for sol_ref in re.split(r"[\n\r|,]+", solution_ref_id_raw):
                        sol_ref = sol_ref.strip()
                        if not sol_ref:
                            continue
                        if sol_ref in solution_ref_map:
                            solution_ids.append(solution_ref_map[sol_ref])
                        else:
                            missing_solution_refs.append(sol_ref)
                            logger.warning(
                                f"Solution with ref_id '{sol_ref}' not found for contract '{ref_id}'"
                            )

                if missing_solution_refs:
                    results["errors"].append(
                        {
                            "record": record,
                            "error": (
                                "Unknown solution_ref_id(s) skipped: "
                                + ", ".join(missing_solution_refs)
                            ),
                        }
                    )

                # Add optional fields
                if record.get("status"):
                    contract_data["status"] = record.get("status")
                start_date = _parse_date(record.get("start_date"))
                if start_date:
                    contract_data["start_date"] = start_date
                end_date = _parse_date(record.get("end_date"))
                if end_date:
                    contract_data["end_date"] = end_date
                if (
                    record.get("annual_expense") != ""
                    and record.get("annual_expense") is not None
                ):
                    try:
                        contract_data["annual_expense"] = float(
                            record.get("annual_expense")
                        )
                    except ValueError, TypeError:
                        pass
                if record.get("currency"):
                    contract_data["currency"] = record.get("currency")

                def link_solutions(contract):
                    if solution_ids:
                        contract.solutions.set(
                            [
                                *solution_ids,
                                *hidden_solutions.filter(contracts=contract),
                            ]
                        )

                # Check for existing contract by ref_id or name
                existing_contract = visible_contracts.filter(ref_id=ref_id).first()
                if not existing_contract:
                    existing_contract = visible_contracts.filter(
                        name__iexact=record.get("name"),
                        folder_id=domain,
                    ).first()

                if existing_contract:
                    action = self._handle_tprm_conflict(
                        request,
                        results,
                        record,
                        on_conflict,
                        label="Contract",
                        serializer_class=ContractWriteSerializer,
                        instance=existing_contract,
                        data=contract_data,
                        post_update=link_solutions,
                    )
                    if action == "stopped":
                        break
                    continue

                # Create the contract
                serializer = ContractWriteSerializer(
                    data=contract_data, context={"request": request}
                )

                serializer.is_valid(raise_exception=True)
                contract = serializer.save()
                link_solutions(contract)
                results["successful"] += 1
                logger.debug(f"Created contract: {contract.name} with ref_id: {ref_id}")

            except Exception as e:
                logger.warning(f"Error creating contract: {str(e)}")
                self._add_tprm_record_error(results, record, readable_error(e))

        self._log_tprm_import_results("Contract", results)
        return results

    def _process_representatives(
        self,
        request,
        records,
        entity_ref_map,
        entity_name_map,
        on_conflict=ConflictMode.STOP,
    ):
        """Process representatives from TPRM import."""
        results = self._empty_tprm_results()

        for record in records:
            try:
                missing_fields = self._check_missing_tprm_required_fields(
                    record, ["email"]
                )
                if missing_fields:
                    self._add_tprm_missing_fields_error(results, record, missing_fields)
                    continue

                email = str(record.get("email", "")).strip()
                provider_entity_id, provider_ref_id, provider_name = (
                    self._resolve_tprm_entity(
                        record,
                        "provider_entity_ref_id",
                        "provider_entity_name",
                        entity_ref_map,
                        entity_name_map,
                    )
                )

                if not provider_entity_id:
                    self._add_tprm_record_error(
                        results,
                        record,
                        f"Provider entity with ref_id '{provider_ref_id}' or name '{provider_name}' not found",
                    )
                    continue

                representative_data = {
                    "email": email,
                    "entity": provider_entity_id,
                    "first_name": str(record.get("first_name", "")).strip(),
                    "last_name": str(record.get("last_name", "")).strip(),
                    "description": str(record.get("description", "")).strip(),
                    "phone": str(record.get("phone", "")).strip(),
                    "role": str(record.get("role", "")).strip(),
                }
                raw_preferred = record.get("is_preferred")
                if not is_blank_cell(raw_preferred):
                    is_preferred = _parse_bool_cell(raw_preferred, binary_only=True)
                    if is_preferred is None:
                        self._add_tprm_record_error(
                            results,
                            record,
                            f"Invalid is_preferred '{raw_preferred}': use true or false",
                        )
                        continue
                    representative_data["is_preferred"] = is_preferred

                existing_representative = Representative.objects.filter(
                    email__iexact=email
                ).first()

                if existing_representative:
                    action = self._handle_tprm_conflict(
                        request,
                        results,
                        record,
                        on_conflict,
                        label="Representative",
                        serializer_class=RepresentativeWriteSerializer,
                        instance=existing_representative,
                        data=representative_data,
                    )
                    if action == "stopped":
                        break
                    continue

                serializer = RepresentativeWriteSerializer(
                    data=representative_data, context={"request": request}
                )

                serializer.is_valid(raise_exception=True)
                representative = serializer.save()
                results["successful"] += 1
                logger.debug(
                    f"Created representative: {representative.email} for entity ref_id: {provider_ref_id}"
                )

            except Exception as e:
                logger.warning(f"Error creating representative: {str(e)}")
                self._add_tprm_record_error(results, record, readable_error(e))

        self._log_tprm_import_results("Representative", results)
        return results
