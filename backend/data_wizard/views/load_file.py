import io
import os
import re
from collections import defaultdict
from datetime import date
from typing import Optional

import pandas as pd
from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import UploadedFile
from django.db import IntegrityError, transaction
from django.utils import timezone
from rest_framework import status
from rest_framework.parsers import FileUploadParser
from rest_framework.response import Response
from rest_framework.views import APIView

from core.models import (
    ComplianceAssessment,
    Framework,
    LoadedLibrary,
    Perimeter,
    RequirementAssessment,
    RequirementNode,
    StoredLibrary,
    TaskNode,
    TaskTemplate,
)
from core.serializers import (
    ComplianceAssessmentWriteSerializer,
    RequirementAssessmentWriteSerializer,
)
from core.utils import (
    build_questions_dict,
    parse_answers_cell,
)
from data_wizard.cyfun_helpers import LEVEL_TO_GROUP, process_cyfun_file
from rest_framework.exceptions import APIException

from iam.models import RoleAssignment, User
from tprm.models import Entity
from tprm.serializers import (
    EntityAssessmentWriteSerializer,
)
from tprm.services import create_enclave_audit


from ..serializers import LoadFileSerializer
from .consumers import (
    AppliedControlRecordConsumer,
    AssetRecordConsumer,
    ElementaryActionRecordConsumer,
    EvidenceRecordConsumer,
    FindingsAssessmentRecordConsumer,
    FolderRecordConsumer,
    IncidentRecordConsumer,
    MetricInstanceRecordConsumer,
    MetricSampleRecordConsumer,
    PerimeterRecordConsumer,
    PolicyRecordConsumer,
    ReferenceControlRecordConsumer,
    RiskAssessmentRecordConsumer,
    SecurityExceptionRecordConsumer,
    TaskTemplateRecordConsumer,
    ThreatRecordConsumer,
    UserRecordConsumer,
    VulnerabilityRecordConsumer,
)
from .consumers_privacy import (
    AssetAssessmentRecordConsumer,
    BusinessImpactAnalysisRecordConsumer,
    EscalationThresholdRecordConsumer,
    PROCESSING_CHILD_SHEETS,
    ProcessingRecordConsumer,
)
from .helpers import (
    BaseContext,
    ConflictMode,
    Error,
    IMPORT_ROOT_MODEL,
    ImportOptions,
    ModelType,
    PROGRESS_COLUMNS,
    RecordFileType,
    Result,
    SHEET_NAME_INVALID_CHARS,
    _parse_bool_cell,
    _parse_date,
    _resolve_applied_controls,
    build_matrix_mappings,
    get_accessible_folders_map,
    is_excel_file,
    logger,
    map_risk_value,
    may_import,
    normalize_datetime_columns,
    normalize_df_columns,
    read_csv_file,
    read_excel_sheet,
    readable_error,
    resolve_accessible_target,
    resolve_container_name,
)


from .load_file_ebios import EbiosRMImportMixin
from .load_file_tprm import TprmImportMixin


class LoadFileView(TprmImportMixin, EbiosRMImportMixin, APIView):
    parser_classes = (FileUploadParser,)
    serializer_class = LoadFileSerializer

    def _may_import(self, request, model_type: ModelType, folder_id) -> bool:
        return may_import(
            request.user,
            IMPORT_ROOT_MODEL.get(model_type, model_type.value.lower()),
            folder_id,
        )

    def process_excel_file(
        self,
        request,
        record_file: io.BytesIO,
        options: Optional[ImportOptions] = None,
    ) -> Response:
        options = options or ImportOptions.from_headers(request.META)
        model_type_string = options.model_type
        model_type = ModelType.from_string(model_type_string)
        folder_id = options.folder_id
        perimeter_id = options.perimeter_id
        framework_id = options.framework_id
        matrix_id = options.matrix_id
        target_id = options.target_id
        container_name = options.container_name
        try:
            on_conflict = ConflictMode(options.on_conflict)
        except ValueError:
            on_conflict = ConflictMode.STOP
        logger.info(
            f"Processing file with model: {model_type}, folder: {folder_id}, perimeter: {perimeter_id}, framework: {framework_id}, matrix: {matrix_id}"
        )

        # get viewable and actionable folders, perimeters and frameworks
        # build a map from the name to the id

        folders_map = get_accessible_folders_map(request.user)
        file_type: RecordFileType = RecordFileType.XLSX
        res = None
        try:
            if model_type is None:
                logger.error(f"Unknown model type: {repr(model_type_string)}")
                return Response(
                    {"error": "UnknownModelType"},
                    status=status.HTTP_400_BAD_REQUEST,
                )

            if not self._may_import(request, model_type, folder_id):
                logger.warning(
                    "Unauthorized import attempt",
                    user=request.user,
                    model_type=model_type,
                    folder_id=folder_id,
                )
                return Response(status=status.HTTP_403_FORBIDDEN)

            # Special handling for TPRM multi-sheet import
            match model_type:
                case ModelType.TPRM:
                    res = self._process_tprm_file(
                        request,
                        record_file,
                        folders_map,
                        folder_id,
                        on_conflict,
                    )
                # Special handling for EBIOS RM Study ARM format (multi-sheet)
                case ModelType.EBIOS_RM_STUDY_ARM:
                    res = self._process_ebios_rm_study_arm(
                        request, record_file, folder_id, matrix_id, on_conflict
                    )
                # Special handling for EBIOS RM Study Excel export format
                case ModelType.EBIOS_RM_STUDY_EXCEL:
                    res = self._process_ebios_rm_study_excel(
                        request, record_file, folder_id, matrix_id, on_conflict
                    )
                # Special handling for Egerie Suite XML export
                case ModelType.EBIOS_RM_STUDY_EGERIE_XML:
                    file_type = RecordFileType.XML
                    res = self._process_ebios_rm_study_egerie_xml(
                        request, record_file, folder_id, matrix_id, on_conflict
                    )
                # Special handling for BIA multi-sheet import (assessments + thresholds)
                case ModelType.BUSINESS_IMPACT_ANALYSIS:
                    res = self._process_bia_excel(
                        request,
                        record_file,
                        folders_map,
                        folder_id,
                        perimeter_id,
                        matrix_id,
                        on_conflict,
                    )
                # Special handling for TaskTemplate multi-sheet import (summary + task nodes)
                case ModelType.TASK_TEMPLATE:
                    if is_excel_file(record_file):
                        res = self._process_task_template_excel(
                            request,
                            record_file,
                            folders_map,
                            folder_id,
                            on_conflict,
                        )
                    else:
                        # CSV: flat single-sheet import of task templates only
                        file_type = RecordFileType.CSV
                        df = read_csv_file(record_file)
                        try:
                            df = normalize_df_columns(df)
                        except ValueError:
                            logger.warning(
                                "Invalid import file structure during column normalization",
                                exc_info=True,
                            )
                            return Response(
                                {"error": "Invalid file format or columns."},
                                status=status.HTTP_400_BAD_REQUEST,
                            )
                        base_context = BaseContext(
                            request,
                            folders_map=folders_map,
                            folder_id=folder_id,
                            perimeter_id=None,
                            matrix_id=None,
                            framework_id=None,
                            on_conflict=on_conflict,
                        )
                        res = (
                            TaskTemplateRecordConsumer(base_context)
                            .process_records(df.to_dict(orient="records"))
                            .to_dict()
                        )
                # Special handling for the official CyFun self-assessment workbook
                case ModelType.CYFUN_ASSESSMENT:
                    res = self._process_cyfun_assessment(
                        request, record_file, folder_id, perimeter_id
                    )
                # Special handling for Processing multi-sheet import (record + sub-objects)
                case ModelType.PROCESSING:
                    if is_excel_file(record_file):
                        res = self._process_processing_excel(
                            request,
                            record_file,
                            folders_map,
                            folder_id,
                            on_conflict,
                        )
                    else:
                        # CSV: flat single-sheet import of processings only
                        file_type = RecordFileType.CSV
                        df = read_csv_file(record_file)
                        try:
                            df = normalize_df_columns(df)
                        except ValueError:
                            logger.warning(
                                "Invalid import file structure during column normalization",
                                exc_info=True,
                            )
                            return Response(
                                {"error": "Invalid file format or columns."},
                                status=status.HTTP_400_BAD_REQUEST,
                            )
                        base_context = BaseContext(
                            request,
                            folders_map=folders_map,
                            folder_id=folder_id,
                            on_conflict=on_conflict,
                        )
                        res = (
                            ProcessingRecordConsumer(base_context)
                            .process_records(df.to_dict(orient="records"))
                            .to_dict()
                        )
                case _:
                    is_excel = is_excel_file(record_file)
                    if is_excel:
                        df = normalize_datetime_columns(
                            read_excel_sheet(
                                record_file, percent_columns=PROGRESS_COLUMNS
                            )
                        ).fillna("")
                        if options.campaign_id and "perimeter" in df:
                            df["perimeter"] = pd.read_excel(
                                record_file,
                                usecols=["perimeter"],
                                dtype=str,
                                keep_default_na=False,
                            )["perimeter"]
                    else:
                        file_type = RecordFileType.CSV
                        # Detects the delimiter: our table exports use ';'.
                        df = read_csv_file(record_file)

                    try:
                        df = normalize_df_columns(df)
                    except ValueError:
                        logger.warning(
                            "Invalid import file structure during column normalization",
                            exc_info=True,
                        )
                        return Response(
                            {"error": "Invalid file format or columns."},
                            status=status.HTTP_400_BAD_REQUEST,
                        )
                    base_context = BaseContext(
                        request,
                        folders_map=folders_map,
                        folder_id=folder_id,
                        perimeter_id=perimeter_id,
                        matrix_id=matrix_id,
                        framework_id=framework_id,
                        on_conflict=on_conflict,
                        target_id=target_id,
                        container_name=container_name,
                    )
                    records = df.to_dict(orient="records")

                    match model_type:
                        case ModelType.ASSET:
                            res = (
                                AssetRecordConsumer(base_context)
                                .process_records(records)
                                .to_dict()
                            )
                        case ModelType.APPLIED_CONTROL:
                            res = (
                                AppliedControlRecordConsumer(base_context)
                                .process_records(records)
                                .to_dict()
                            )
                        case ModelType.EVIDENCE:
                            res = (
                                EvidenceRecordConsumer(base_context)
                                .process_records(records)
                                .to_dict()
                            )
                        case ModelType.USER:
                            res = (
                                UserRecordConsumer(base_context)
                                .process_records(records)
                                .to_dict()
                            )
                        case ModelType.PERIMETER:
                            res = (
                                PerimeterRecordConsumer(base_context)
                                .process_records(records)
                                .to_dict()
                            )
                        case ModelType.THREAT:
                            res = (
                                ThreatRecordConsumer(base_context)
                                .process_records(records)
                                .to_dict()
                            )
                        case ModelType.REFERENCE_CONTROL:
                            res = (
                                ReferenceControlRecordConsumer(base_context)
                                .process_records(records)
                                .to_dict()
                            )
                        case ModelType.FINDINGS_ASSESSMENT:
                            res = (
                                FindingsAssessmentRecordConsumer(base_context)
                                .process_records(records)
                                .to_dict()
                            )
                        case ModelType.RISK_ASSESSMENT:
                            res = (
                                RiskAssessmentRecordConsumer(base_context)
                                .process_records(records)
                                .to_dict()
                            )
                        case ModelType.POLICY:
                            res = (
                                PolicyRecordConsumer(base_context)
                                .process_records(records)
                                .to_dict()
                            )
                        case ModelType.SECURITY_EXCEPTION:
                            res = (
                                SecurityExceptionRecordConsumer(base_context)
                                .process_records(records)
                                .to_dict()
                            )
                        case ModelType.INCIDENT:
                            res = (
                                IncidentRecordConsumer(base_context)
                                .process_records(records)
                                .to_dict()
                            )
                        case ModelType.VULNERABILITY:
                            res = (
                                VulnerabilityRecordConsumer(base_context)
                                .process_records(records)
                                .to_dict()
                            )
                        case ModelType.BUSINESS_IMPACT_ANALYSIS:
                            res = (
                                BusinessImpactAnalysisRecordConsumer(base_context)
                                .process_records(records)
                                .to_dict()
                            )
                        case ModelType.FOLDER:
                            res = (
                                FolderRecordConsumer(base_context)
                                .process_records(records)
                                .to_dict()
                            )
                        case ModelType.ELEMENTARY_ACTION:
                            res = (
                                ElementaryActionRecordConsumer(base_context)
                                .process_records(records)
                                .to_dict()
                            )
                        case ModelType.METRIC_INSTANCE:
                            res = (
                                MetricInstanceRecordConsumer(base_context)
                                .process_records(records)
                                .to_dict()
                            )
                        case ModelType.METRIC_SAMPLE:
                            res = (
                                MetricSampleRecordConsumer(base_context)
                                .process_records(records)
                                .to_dict()
                            )
                        case _:
                            res = self.process_data(
                                request,
                                records,
                                model_type,
                                folder_id,
                                perimeter_id,
                                framework_id,
                                matrix_id,
                                on_conflict,
                                target_id,
                                container_name,
                                options.campaign_id,
                                options.entity_id,
                            )

        except Exception as e:
            logger.error(f"Error parsing {file_type} file", exc_info=e)
            return Response(
                {"error": file_type.get_error()},
                status=status.HTTP_400_BAD_REQUEST,
            )

        return Response(
            {"message": "File loaded successfully", "results": res},
            status=status.HTTP_200_OK,
        )

    def process_data(
        self,
        request,
        records,
        model_type: ModelType,
        folder_id,
        perimeter_id,
        framework_id,
        matrix_id=None,
        on_conflict=ConflictMode.STOP,
        target_id=None,
        container_name=None,
        campaign_id=None,
        entity_id=None,
    ):
        # Dispatch to appropriate handler
        match model_type:
            case ModelType.COMPLIANCE_ASSESSMENT:
                return self._process_compliance_assessment(
                    request,
                    records,
                    folder_id,
                    perimeter_id,
                    framework_id,
                    on_conflict,
                    target_id,
                    container_name,
                    campaign_id,
                    entity_id,
                )
            case _:
                return {
                    "successful": 0,
                    "failed": 0,
                    "errors": [{"error": f"Unknown model type: {model_type}"}],
                }

    def _process_compliance_assessment(
        self,
        request,
        records,
        folder_id,
        perimeter_id,
        framework_id,
        on_conflict=ConflictMode.STOP,
        target_id=None,
        container_name=None,
        campaign_id=None,
        entity_id=None,
    ):
        results = {"successful": 0, "failed": 0, "errors": []}
        try:
            if campaign_id is not None:
                return self._reconcile_campaign(request, records, campaign_id, results)

            if target_id is not None:
                # Reconcile into an existing audit (and its already generated
                # requirement assessments); the framework is fixed by that audit.
                compliance_assessment = resolve_accessible_target(
                    ComplianceAssessment, target_id, request.user
                )
                if compliance_assessment is None:
                    results["failed"] += 1
                    results["errors"].append(
                        {"error": f"Target audit with ID {target_id} does not exist"}
                    )
                    return results
                framework_id = compliance_assessment.framework_id
                logger.info(
                    f"Reconciling import into existing compliance assessment {compliance_assessment.id}"
                )
                return self._reconcile_compliance_requirements(
                    request, records, compliance_assessment, framework_id, results
                )

            if entity_id is not None:
                compliance_assessment = self._create_entity_audit(
                    request, entity_id, folder_id, framework_id, container_name
                )
                return self._reconcile_compliance_requirements(
                    request, records, compliance_assessment, framework_id, results
                )

            # Get the perimeter object to extract its folder ID
            perimeter = None
            if perimeter_id is not None:
                perimeter = Perimeter.objects.get(id=perimeter_id)

            if perimeter is not None:
                folder_id = perimeter.folder.id
            elif folder_id is None:
                results["failed"] += 1
                results["errors"].append(
                    {"error": "A folder must be specified when there's no perimeter!"}
                )
                return results

            assessment_name = resolve_container_name(
                request, "Assessment", container_name
            )

            # Prepare data for serializer
            assessment_data = {
                "name": assessment_name,
                "perimeter": perimeter_id,
                "framework": framework_id,
                "folder": folder_id,
            }

            # Use the serializer for validation and saving
            serializer = ComplianceAssessmentWriteSerializer(
                data=assessment_data,
                context={"request": request},
            )

            if serializer.is_valid(raise_exception=True):
                # Save the compliance assessment
                compliance_assessment = serializer.save()
                compliance_assessment.create_requirement_assessments()
                logger.info(
                    f"Created compliance assessment: {assessment_name} with ID {compliance_assessment.id}"
                )

                # Reconcile the audit's requirement assessments from the rows.
                return self._reconcile_compliance_requirements(
                    request, records, compliance_assessment, framework_id, results
                )

        # Results, not a Response: the caller nests them in its own payload.
        except Perimeter.DoesNotExist:
            logger.error(f"Perimeter with ID {perimeter_id} does not exist")
            results["failed"] += 1
            results["errors"].append(
                {"error": f"Perimeter with ID {perimeter_id} does not exist"}
            )
        except (APIException, ValidationError) as e:
            results["failed"] += 1
            results["errors"].append(
                {
                    "error": f"Failed to create compliance assessment: {readable_error(e)}"
                }
            )
        except Exception as e:
            logger.error("Error creating compliance assessment", error=e)
            results["failed"] += 1
            results["errors"].append(
                {"error": "Failed to create compliance assessment"}
            )

        return results

    @staticmethod
    def _create_entity_audit(
        request, entity_id, folder_id, framework_id, container_name
    ) -> ComplianceAssessment:
        """A new entity assessment and its audit. The entity's representatives are
        left out: importing their answers must not give them access."""
        entity = Entity.objects.filter(
            id=entity_id,
            id__in=RoleAssignment.get_viewable_object_ids(request.user, Entity),
        ).first()
        framework = Framework.objects.filter(
            id=framework_id,
            id__in=RoleAssignment.get_viewable_object_ids(request.user, Framework),
        ).first()
        if entity is None or framework is None or not folder_id:
            raise ValidationError("An entity, a framework and a folder are required")
        serializer = EntityAssessmentWriteSerializer(
            data={
                "name": resolve_container_name(request, "Assessment", container_name),
                "entity": str(entity.id),
                "folder": str(folder_id),
            },
            context={"request": request},
        )
        with transaction.atomic():
            serializer.is_valid(raise_exception=True)
            return create_enclave_audit(
                serializer.save(), framework, default_representatives=False
            )

    def _process_cyfun_assessment(self, request, record_file, folder_id, perimeter_id):
        results = {"successful": 0, "failed": 0, "errors": []}

        def fail(code):
            results["failed"] += 1
            results["errors"].append({"error": code})
            return results

        try:
            parsed = process_cyfun_file(record_file.getvalue())
        except ValueError as e:
            return fail(e.args[0] if e.args else "UnrecognizedCyfunWorkbook")

        library_urn = parsed["library_urn"]
        loaded_library = LoadedLibrary.objects.filter(urn=library_urn).first()
        if loaded_library is not None and (
            StoredLibrary.objects.filter(
                urn=library_urn, version__gt=loaded_library.version
            ).exists()
        ):
            # The import relies on the scoring settings of the current library
            # (calculation method, visibility...): update the library first.
            return fail("CyfunLibraryOutdated")
        if loaded_library is None:
            stored_library = StoredLibrary.objects.filter(urn=library_urn).first()
            if stored_library is None:
                return fail("CyfunLibraryNotFound")
            error = stored_library.load()
            if error is not None:
                logger.error("CyFun library import failed", error=error)
                return fail("CyfunLibraryImportFailed")
        try:
            framework = Framework.objects.get(urn=parsed["framework_urn"])
        except Framework.DoesNotExist:
            return fail("CyfunFrameworkNotFound")

        perimeter = None
        if perimeter_id is not None:
            try:
                perimeter = Perimeter.objects.get(id=perimeter_id)
            except Perimeter.DoesNotExist:
                return fail(f"Perimeter with ID {perimeter_id} does not exist")
        if perimeter is not None:
            folder_id = perimeter.folder.id
        elif folder_id is None:
            results["failed"] += 1
            results["errors"].append(
                {"error": "A folder must be specified when there's no perimeter!"}
            )
            return results

        assessment_data = {
            "name": resolve_container_name(request, "CyFun_Assessment"),
            "perimeter": perimeter_id,
            "framework": framework.id,
            "folder": folder_id,
        }
        level = parsed["assurance_level"]
        if level:
            assessment_data["selected_implementation_groups"] = [LEVEL_TO_GROUP[level]]

        serializer = ComplianceAssessmentWriteSerializer(
            data=assessment_data, context={"request": request}
        )
        # One transaction: the outcome rules are evaluated once, at commit,
        # instead of after every imported row.
        with transaction.atomic():
            try:
                serializer.is_valid(raise_exception=True)
                compliance_assessment = serializer.save()
                compliance_assessment.create_requirement_assessments()
            except Exception as e:
                logger.error("Failed to create CyFun compliance assessment", error=e)
                transaction.set_rollback(True)
                return fail("CyfunAssessmentCreationFailed")
            logger.info(
                "Created CyFun compliance assessment",
                id=compliance_assessment.id,
                assurance_level=level,
            )
            return self._reconcile_compliance_requirements(
                request, parsed["records"], compliance_assessment, framework.id, results
            )

    @staticmethod
    def _resolve_summary_row_template(
        rec: dict, folders_map, folder_id
    ) -> Optional[TaskTemplate]:
        """Resolve the TaskTemplate targeted by a summary row (ref_id first, then name)."""
        rec_name = str(rec.get("name", "")).strip()
        if not rec_name:
            return None
        row_folder_name = str(rec.get("folder", "")).lower()
        row_folder_id = (
            folders_map.get(row_folder_name, folder_id)
            if row_folder_name
            else folder_id
        )
        ref_id = str(rec.get("ref_id", "")).strip()
        tmpl = None
        if ref_id:
            tmpl = TaskTemplate.objects.filter(
                ref_id=ref_id, folder_id=row_folder_id
            ).first()
        if tmpl is None:
            tmpl = TaskTemplate.objects.filter(
                name=rec_name, folder_id=row_folder_id
            ).first()
        return tmpl

    def _process_task_template_excel(
        self,
        request,
        excel_file: io.BytesIO,
        folders_map,
        folder_id,
        on_conflict=ConflictMode.STOP,
    ):
        """Import TaskTemplates from a multi-sheet XLSX.

        Sheet layout (matches the export produced by TaskTemplateViewSet.export_xlsx):
          - "Summary" sheet: one row per TaskTemplate
          - Per-template sheets named "{N}-{template_name}": past TaskNode occurrences

        A single-sheet file is treated as a Summary-only import (no task nodes).
        """
        task_nodes_result = Result()
        overall_results: dict = {"templates": {}}
        try:
            excel_data = pd.ExcelFile(excel_file)
            sheet_names = excel_data.sheet_names

            base_context = BaseContext(
                request,
                folders_map=folders_map,
                folder_id=folder_id,
                perimeter_id=None,
                matrix_id=None,
                framework_id=None,
                on_conflict=on_conflict,
            )

            summary_sheet = "Summary" if "Summary" in sheet_names else sheet_names[0]

            summary_df = normalize_df_columns(
                normalize_datetime_columns(
                    read_excel_sheet(excel_data, sheet_name=summary_sheet)
                )
            ).fillna("")
            summary_records = summary_df.to_dict(orient="records")

            # Rows whose template exists before this import: node-sheet conflicts on
            # them are real. Templates created by this run auto-sync a node from
            # task_date (non-recurrent), which the node sheets legitimately update.
            preexisting_rows = {
                idx
                for idx, rec in enumerate(summary_records, start=1)
                if self._resolve_summary_row_template(rec, folders_map, folder_id)
                is not None
            }

            template_results = (
                TaskTemplateRecordConsumer(base_context)
                .process_records(summary_records)
                .to_dict()
            )
            overall_results["templates"] = template_results

            if len(sheet_names) > 1 and not template_results.get("stopped"):
                self._import_task_node_sheets(
                    request.user,
                    excel_data,
                    sheet_names,
                    summary_sheet,
                    summary_records,
                    preexisting_rows,
                    folders_map,
                    folder_id,
                    on_conflict,
                    task_nodes_result,
                )
        except Exception as exc:
            logger.error("Task template import failed", exc_info=True)
            task_nodes_result.add_error(
                Error(record={}, error=f"Import aborted: {exc}")
            )

        overall_results["task_nodes"] = task_nodes_result.to_dict()
        return overall_results

    def _import_task_node_sheets(
        self,
        user: User,
        excel_data: pd.ExcelFile,
        sheet_names: list[str],
        summary_sheet: str,
        summary_records: list[dict],
        preexisting_rows: set[int],
        folders_map,
        folder_id,
        on_conflict: ConflictMode,
        result: Result,
    ) -> None:
        """Import past TaskNode occurrences from the per-template sheets."""
        # Matched by name or ref_id: occurrences of a task the user cannot change are
        # neither read nor written. Computed after the summary rows were written.
        changeable_ids = set(
            RoleAssignment.get_changeable_object_ids(user, TaskTemplate)
        )
        # Build counter → TaskTemplate map resolving each row's actual folder,
        # so multi-folder imports match nodes to the correct template.
        template_map: dict[int, TaskTemplate] = {}
        for idx, rec in enumerate(summary_records, start=1):
            tmpl = self._resolve_summary_row_template(rec, folders_map, folder_id)
            if tmpl is not None:
                template_map[idx] = tmpl

        today = timezone.localdate()
        collision_suffix = re.compile(r" \(\d+\)$")

        def _matches_hint(tmpl: TaskTemplate, hint: str) -> bool:
            sanitized = re.sub(SHEET_NAME_INVALID_CHARS, "", tmpl.name or "")
            return sanitized.lower().startswith(hint.lower())

        for sheet_name in sheet_names:
            if sheet_name == summary_sheet:
                continue

            # Sheet names are exported as "{counter}-{name}" truncated to 31 chars,
            # with an optional " (n)" suffix on name collisions.
            dash_pos = sheet_name.find("-")
            if dash_pos < 1:
                continue
            try:
                counter = int(sheet_name[:dash_pos])
            except ValueError:
                continue

            name_hint = collision_suffix.sub("", sheet_name[dash_pos + 1 :]).strip()

            mapped = template_map.get(counter)
            template = mapped
            mismatch = None
            if (
                template is not None
                and name_hint
                and not _matches_hint(template, name_hint)
            ):
                # Counter and sheet name disagree: files exported before sheet
                # numbering was aligned with summary rows skipped templates
                # without nodes. Prefer the name match, keep the counter as a
                # last resort (the template may have been renamed in Summary).
                by_name = next(
                    (t for t in template_map.values() if _matches_hint(t, name_hint)),
                    None,
                )
                if by_name is not None and by_name.pk != template.pk:
                    mismatch = template
                    template = by_name
            elif template is None:
                if name_hint:
                    template = next(
                        (
                            t
                            for t in template_map.values()
                            if _matches_hint(t, name_hint)
                        ),
                        None,
                    )
                if template is None:
                    template = TaskTemplate.objects.filter(
                        name__istartswith=sheet_name[dash_pos + 1 :].strip(),
                        folder_id=folder_id,
                    ).first()

            if template is None or template.pk not in changeable_ids:
                result.add_error(
                    Error(
                        record={"sheet": sheet_name},
                        error=f"TaskTemplate not found for sheet '{sheet_name}'; skipped.",
                    )
                )
                continue
            if mismatch is not None:
                row_name = (
                    f" ('{mismatch.name}')"
                    if RoleAssignment.is_object_readable(
                        user, TaskTemplate, mismatch.pk
                    )
                    else ""
                )
                result.warnings.append(
                    Error(
                        record={"sheet": sheet_name},
                        error=(
                            f"Sheet '{sheet_name}' does not match summary row"
                            f" #{counter}{row_name}; its task nodes were"
                            f" imported into '{template.name}' based on the sheet name."
                        ),
                        is_warning=True,
                    )
                )

            row_idx = next(
                (i for i, t in template_map.items() if t.pk == template.pk), None
            )
            template_created = row_idx is not None and row_idx not in preexisting_rows

            sheet_df = normalize_df_columns(
                normalize_datetime_columns(
                    read_excel_sheet(excel_data, sheet_name=sheet_name)
                )
            ).fillna("")

            for row in sheet_df.to_dict(orient="records"):
                due_date_raw = _parse_date(row.get("due_date"))
                if not due_date_raw:
                    continue
                try:
                    due_date = date.fromisoformat(str(due_date_raw))
                except ValueError, TypeError:
                    result.add_error(
                        Error(
                            record={"sheet": sheet_name, "due_date": str(due_date_raw)},
                            error=f"Invalid due_date '{due_date_raw}' (expected YYYY-MM-DD)",
                        )
                    )
                    continue
                if due_date > today:
                    # Future nodes are regenerated from the schedule.
                    continue

                raw_status = str(row.get("status", "")).lower().strip()
                status_val = TaskTemplateRecordConsumer.TASK_STATUS_MAP.get(
                    raw_status, "pending"
                )
                observation = str(row.get("observation", ""))
                scheduled_raw = _parse_date(row.get("scheduled_date"))
                try:
                    scheduled_date = (
                        date.fromisoformat(str(scheduled_raw))
                        if scheduled_raw
                        else due_date
                    )
                except ValueError, TypeError:
                    logger.debug(
                        "Falling back to due_date for unparsable scheduled_date",
                        scheduled_date=str(scheduled_raw),
                        sheet_name=sheet_name,
                    )
                    scheduled_date = due_date

                existing_node = TaskNode.objects.filter(
                    task_template=template, folder=template.folder, due_date=due_date
                ).first()

                # A node on a template created by this very import is the one
                # auto-synced from task_date, not a pre-existing record: apply
                # the row to it instead of treating it as a conflict.
                if existing_node is not None and not template_created:
                    match on_conflict:
                        case ConflictMode.SKIP:
                            result.add_skipped()
                            continue
                        case ConflictMode.STOP:
                            result.add_error(
                                Error(
                                    record={"due_date": str(due_date)},
                                    error=(
                                        f"Task node for '{template.name}' on"
                                        f" {due_date} already exists"
                                    ),
                                )
                            )
                            result.stopped = True
                            break
                        case ConflictMode.UPDATE:
                            self._save_task_node_row(
                                existing_node,
                                status_val,
                                observation,
                                scheduled_date,
                                result,
                                created=False,
                            )
                elif existing_node is not None:
                    self._save_task_node_row(
                        existing_node,
                        status_val,
                        observation,
                        scheduled_date,
                        result,
                        created=False,
                    )
                else:
                    node = TaskNode(
                        task_template=template,
                        due_date=due_date,
                        folder=template.folder,
                        to_delete=False,
                    )
                    self._save_task_node_row(
                        node,
                        status_val,
                        observation,
                        scheduled_date,
                        result,
                        created=True,
                    )

            if result.stopped:
                break

    @staticmethod
    def _save_task_node_row(
        node: TaskNode,
        status_val: str,
        observation: str,
        scheduled_date: date,
        result: Result,
        created: bool,
    ) -> None:
        node.status = status_val
        node.observation = observation
        node.scheduled_date = scheduled_date
        node.to_delete = False
        try:
            node.save()
        except (IntegrityError, ValidationError) as exc:
            result.add_error(
                Error(record={"due_date": str(node.due_date)}, error=str(exc))
            )
            return
        if created:
            result.add_created()
        else:
            result.add_updated()

    def _reconcile_campaign(self, request, records, campaign_id, results):
        """Update each campaign audit from the rows naming its perimeter."""
        audits = defaultdict(list)
        for audit in ComplianceAssessment.objects.filter(
            campaign_id=campaign_id,
            perimeter__isnull=False,
            id__in=RoleAssignment.get_changeable_object_ids(
                request.user, ComplianceAssessment
            ),
        ).select_related("perimeter"):
            audits[audit.perimeter.name.strip().lower()].append(audit)

        rows = defaultdict(list)
        for record in records:
            rows[str(record.get("perimeter") or "").strip().lower()].append(record)

        for key, group in rows.items():
            name = str(group[0].get("perimeter") or "").strip()
            matches = audits.get(key, [])
            if len(matches) != 1:
                found = "Several audits" if matches else "No audit"
                results["failed"] += len(group)
                results["errors"].append(
                    {
                        "record": {"perimeter": name},
                        "error": f"{found} in this campaign for perimeter '{name}' ({len(group)} rows)",
                    }
                )
                continue
            self._reconcile_compliance_requirements(
                request, group, matches[0], matches[0].framework_id, results
            )
        results.pop("compliance_assessment", None)
        results["campaign"] = str(campaign_id)
        return results

    @staticmethod
    def _strip_shared_suffix(records, framework_id) -> str:
        """Drop what a file adds to all its codes ("Q01-2026" for "Q01"), only
        when none of them is a code of the framework."""
        refs = {str(r["ref_id"]) for r in records if r.get("ref_id")}
        nodes = RequirementNode.objects.filter(framework__id=framework_id)
        known = set(nodes.values_list("ref_id", flat=True))
        if len(refs) < 2 or refs & known:
            return ""
        urns = set(nodes.values_list("urn", flat=True))
        unmatched = [r for r in records if r.get("ref_id") and r.get("urn") not in urns]
        shared = os.path.commonprefix([r[::-1] for r in refs])[::-1]
        for separator in re.finditer(r"[-_. ]", shared):
            suffix = shared[separator.start() :]
            if {str(r["ref_id"]).removesuffix(suffix) for r in unmatched} & known:
                for record in unmatched:
                    record["ref_id"] = str(record["ref_id"]).removesuffix(suffix)
                return suffix
        return ""

    def _reconcile_compliance_requirements(
        self, request, records, compliance_assessment, framework_id, results
    ):
        """Update matched requirement assessments from the rows; only populated
        cells are written, so blanks never clobber existing audit data."""
        # Non-fatal per-line problems (an answer we could not match) land here
        # rather than being dropped silently. Set here so every caller's results
        # dict carries the key.
        results.setdefault("warnings", [])
        # So the client can link to the audit it imported into.
        results["compliance_assessment"] = str(compliance_assessment.id)
        if suffix := self._strip_shared_suffix(records, framework_id):
            warning = {"warning": f"'{suffix}' was removed from the codes"}
            if warning not in results["warnings"]:
                results["warnings"].append(warning)
        controls_created: list[str] = []
        filled = set()
        repeated = 0
        for record in records:
            ref_id = record.get("ref_id")
            urn = record.get("urn")
            if not record.get("assessable"):
                logger.debug("Skipping unassessable item.")
                continue
            if not (ref_id or urn):
                results["failed"] += 1
                results["errors"].append(
                    {
                        "record": record,
                        "error": "Neither ref_id nor urn provided for requirement",
                    }
                )
                continue

            # Controls this row created; dropped if the row rolls back.
            row_controls: list[str] = []
            try:
                # A savepoint per row: a failing row rolls back alone instead of
                # aborting the caller's transaction for the rows after it.
                with transaction.atomic():
                    # ref_id wins, but a stale ref_id must still fall back to urn.
                    ReqNode = None
                    if ref_id:
                        ReqNode = RequirementNode.objects.filter(
                            framework__id=framework_id, ref_id=ref_id
                        ).first()
                    if ReqNode is None and urn:
                        ReqNode = RequirementNode.objects.filter(
                            framework__id=framework_id, urn=urn
                        ).first()

                    requirement_assessment = None
                    if ReqNode:
                        requirement_assessment = RequirementAssessment.objects.filter(
                            compliance_assessment=compliance_assessment,
                            requirement=ReqNode,
                        ).first()
                    else:
                        logger.warning("Import attempt: unknown ref_id/urn")

                    if requirement_assessment:
                        compliance_result = record.get("compliance_result")
                        extended_result = record.get("extended_result")
                        requirement_progress = record.get("requirement_progress")
                        observations = record.get("observations")
                        requirement_data = {}

                        if compliance_result not in (None, ""):
                            requirement_data["result"] = compliance_result
                        if extended_result not in (None, ""):
                            requirement_data["extended_result"] = extended_result
                        if requirement_progress not in (None, ""):
                            requirement_data["status"] = requirement_progress
                        if observations not in (None, ""):
                            requirement_data["observation"] = observations
                        controls_cell = record.get("applied_controls") or record.get(
                            "controls"
                        )
                        if controls_cell not in (None, ""):
                            controls = _resolve_applied_controls(
                                controls_cell,
                                compliance_assessment.folder,
                                request,
                                linked=requirement_assessment.applied_controls.all(),
                            )
                            row_controls.extend(controls.created)
                            requirement_data["applied_controls"] = controls.ids
                            if controls.failed:
                                results["warnings"].append(
                                    {
                                        "requirement": ReqNode.ref_id or ReqNode.urn,
                                        "warning": f"Could not resolve controls: {', '.join(controls.failed)}",
                                    }
                                )
                        # The audit export names the implementation score
                        # implementation_score when the audit has a documentation
                        # score, score otherwise. Each score is read on its own:
                        # a row may carry only one of them.
                        impl_score = record.get("implementation_score")
                        if impl_score in (None, ""):
                            impl_score = record.get("score")
                        doc_score = record.get("documentation_score")
                        clears_na = False
                        if impl_score not in (None, ""):
                            requirement_data.update(
                                {"score": impl_score, "is_scored": True}
                            )
                            clears_na = (
                                compliance_result in (None, "")
                                and requirement_assessment.result
                                == RequirementAssessment.Result.NOT_APPLICABLE
                            )
                            if clears_na:
                                requirement_data["result"] = (
                                    RequirementAssessment.Result.NOT_ASSESSED
                                )
                        # is_scored follows the implementation score alone: a
                        # documentation score does not make a requirement scored.
                        enable_doc_score = doc_score not in (None, "")
                        if enable_doc_score:
                            requirement_data["documentation_score"] = doc_score

                        # Build answers from the "answers" cell
                        answers_cell = record.get("answers")
                        questions_dict = (
                            build_questions_dict(ReqNode) if ReqNode else None
                        )
                        if answers_cell not in (None, "") and questions_dict:
                            answers, answer_warnings = parse_answers_cell(
                                answers_cell, questions_dict
                            )
                            for warning in answer_warnings:
                                results["warnings"].append(
                                    {
                                        "requirement": ReqNode.ref_id or ReqNode.urn,
                                        "warning": warning,
                                    }
                                )
                            # An empty dict means every line was a hint or was
                            # skipped; sending it would be a no-op write.
                            if answers:
                                requirement_data["answers"] = answers

                        override_cell = record.get("is_score_overridden")
                        if override_cell not in (None, ""):
                            override_value = _parse_bool_cell(
                                override_cell, binary_only=True
                            )
                            if override_value is None:
                                results["failed"] += 1
                                results["errors"].append(
                                    {
                                        "record": record,
                                        "error": f"Invalid is_score_overridden value '{override_cell}': expected a boolean",
                                    }
                                )
                                continue
                            requirement_data["is_score_overridden"] = override_value
                        elif (
                            requirement_data.get("score") not in (None, "")
                            and requirement_assessment.requirement.questions.exists()
                        ):
                            # Imported score on question-driven requirement = override
                            requirement_data["is_score_overridden"] = True

                        req_serializer = RequirementAssessmentWriteSerializer(
                            instance=requirement_assessment,
                            data=requirement_data,
                            partial=True,
                            context={"request": request},
                        )
                        if req_serializer.is_valid():
                            if (
                                clears_na
                                and "score" not in req_serializer.validated_data
                            ):
                                req_serializer.validated_data.pop("result", None)
                            req_serializer.save()
                            if (
                                enable_doc_score
                                and not compliance_assessment.show_documentation_score
                            ):
                                # show_documentation_score is a @property backed by
                                # `field_visibility`; the setter mutates that JSON
                                # column, so update_fields must point at the concrete
                                # field.
                                compliance_assessment.show_documentation_score = True
                                compliance_assessment.save(
                                    update_fields=["field_visibility"]
                                )
                            results["successful"] += 1
                            repeated += ReqNode.id in filled
                            filled.add(ReqNode.id)
                        else:
                            results["failed"] += 1
                            results["errors"].append(
                                {
                                    "record": record,
                                    "error": readable_error(req_serializer.errors),
                                }
                            )
                    else:
                        results["failed"] += 1
                        results["errors"].append(
                            {
                                "record": record,
                                "error": f"No matching requirement found with ref_id '{ref_id}'"
                                + (f" or urn '{urn}'" if urn else ""),
                            }
                        )
            except Exception as e:
                row_controls = []
                logger.warning(f"Error updating requirement assessment: {str(e)}")
                results["failed"] += 1
                results["errors"].append({"record": record, "error": str(e)})
            finally:
                # Also after a row's early `continue`, which keeps its savepoint.
                controls_created.extend(row_controls)

        if controls_created:
            details = results.setdefault("details", {})
            details["applied_controls_created"] = details.get(
                "applied_controls_created", 0
            ) + len(controls_created)
        if repeated:
            results["warnings"].append(
                {
                    "warning": f"{repeated} rows replaced an earlier row for the same requirement"
                }
            )
        logger.info(
            f"Compliance Assessment import complete. Success: {results['successful']}, Failed: {results['failed']}"
        )
        return results

    def _process_bia_excel(
        self,
        request,
        excel_file: io.BytesIO,
        folders_map,
        folder_id,
        perimeter_id,
        matrix_id,
        on_conflict=ConflictMode.STOP,
    ):
        try:
            excel_data = pd.ExcelFile(excel_file)
            sheet_names = excel_data.sheet_names

            if len(sheet_names) == 1:
                # Single-sheet file: treat it as a Summary-only import.
                df = normalize_datetime_columns(
                    read_excel_sheet(excel_file, sheet_name=sheet_names[0])
                ).fillna("")
                records = df.to_dict(orient="records")
                base_context = BaseContext(
                    request,
                    folders_map=folders_map,
                    folder_id=folder_id,
                    perimeter_id=perimeter_id,
                    matrix_id=matrix_id,
                    framework_id=None,
                    on_conflict=on_conflict,
                )
                return (
                    BusinessImpactAnalysisRecordConsumer(base_context)
                    .process_records(records)
                    .to_dict()
                )

            if "Summary" not in sheet_names:
                return {
                    "error": (
                        "Invalid BIA workbook: expected a 'Summary' sheet but only found: "
                        + ", ".join(sheet_names)
                    )
                }

            overall_results = {
                "bia": {"successful": 0, "failed": 0, "errors": []},
                "asset_assessments": {"successful": 0, "failed": 0, "errors": []},
                "escalation_thresholds": {"successful": 0, "failed": 0, "errors": []},
            }

            summary_df = normalize_datetime_columns(
                read_excel_sheet(excel_file, sheet_name="Summary")
            ).fillna("")
            summary_records = summary_df.to_dict(orient="records")

            base_context = BaseContext(
                request,
                folders_map=folders_map,
                folder_id=folder_id,
                perimeter_id=perimeter_id,
                matrix_id=matrix_id,
                framework_id=None,
                on_conflict=on_conflict,
            )

            bia_results = (
                BusinessImpactAnalysisRecordConsumer(base_context)
                .process_records(summary_records)
                .to_dict()
            )
            overall_results["bia"] = bia_results
            if bia_results.get("stopped"):
                return overall_results

            def _inject_bia_hint(records: list[dict], bia_value: str) -> list[dict]:
                for record in records:
                    if not record.get("bia") and not record.get("bia_name"):
                        record["bia_name"] = bia_value
                return records

            for sheet_name in sheet_names:
                if sheet_name == "Summary":
                    continue

                is_threshold_sheet = sheet_name.lower().endswith(" - thresholds")
                base_name = (
                    sheet_name[: -len(" - thresholds")]
                    if is_threshold_sheet
                    else sheet_name
                )

                sheet_df = normalize_datetime_columns(
                    read_excel_sheet(excel_file, sheet_name=sheet_name)
                ).fillna("")
                sheet_records = sheet_df.to_dict(orient="records")

                sheet_records = _inject_bia_hint(sheet_records, base_name)

                if is_threshold_sheet:
                    thresholds_result = (
                        EscalationThresholdRecordConsumer(base_context)
                        .process_records(sheet_records)
                        .to_dict()
                    )
                    overall_results["escalation_thresholds"]["successful"] += (
                        thresholds_result.get("successful", 0)
                    )
                    overall_results["escalation_thresholds"]["failed"] += (
                        thresholds_result.get("failed", 0)
                    )
                    overall_results["escalation_thresholds"]["errors"].extend(
                        thresholds_result.get("errors", [])
                    )
                    if thresholds_result.get("stopped"):
                        overall_results["escalation_thresholds"]["stopped"] = True
                        return overall_results
                else:
                    assessments_result = (
                        AssetAssessmentRecordConsumer(base_context)
                        .process_records(sheet_records)
                        .to_dict()
                    )
                    overall_results["asset_assessments"]["successful"] += (
                        assessments_result.get("successful", 0)
                    )
                    overall_results["asset_assessments"]["failed"] += (
                        assessments_result.get("failed", 0)
                    )
                    overall_results["asset_assessments"]["errors"].extend(
                        assessments_result.get("errors", [])
                    )
                    if assessments_result.get("stopped"):
                        overall_results["asset_assessments"]["stopped"] = True
                        return overall_results

            return overall_results
        except Exception as e:
            logger.error(f"Error processing BIA Excel file: {str(e)}")
            return {
                "bia": {
                    "successful": 0,
                    "failed": 1,
                    "errors": [
                        {"error": f"Failed to process BIA Excel file: {str(e)}"}
                    ],
                },
                "asset_assessments": {"successful": 0, "failed": 0, "errors": []},
                "escalation_thresholds": {"successful": 0, "failed": 0, "errors": []},
            }

    def _process_processing_excel(
        self,
        request,
        excel_file: io.BytesIO,
        folders_map,
        folder_id,
        on_conflict=ConflictMode.STOP,
    ):
        try:
            excel_data = pd.ExcelFile(excel_file)
            sheet_names = excel_data.sheet_names

            base_context = BaseContext(
                request,
                folders_map=folders_map,
                folder_id=folder_id,
                on_conflict=on_conflict,
            )

            parent_sheet = next(
                (s for s in sheet_names if s.strip().lower() == "processing"), None
            )
            has_child_sheets = any(
                s.strip().lower() in PROCESSING_CHILD_SHEETS for s in sheet_names
            )

            if parent_sheet is None and not has_child_sheets:
                # Flat list of processings (legacy single-sheet format)
                df = normalize_df_columns(
                    normalize_datetime_columns(read_excel_sheet(excel_file)).fillna("")
                )
                return (
                    ProcessingRecordConsumer(base_context)
                    .process_records(df.to_dict(orient="records"))
                    .to_dict()
                )

            if parent_sheet is None:
                return {
                    "error": (
                        "Invalid processing workbook: expected a 'Processing' sheet but only found: "
                        + ", ".join(sheet_names)
                    )
                }

            parent_df = normalize_df_columns(
                normalize_datetime_columns(
                    read_excel_sheet(excel_file, sheet_name=parent_sheet)
                ).fillna("")
            )
            parent_records = parent_df.to_dict(orient="records")

            parent_consumer = ProcessingRecordConsumer(base_context)
            overall_results = {
                "processing": parent_consumer.process_records(parent_records).to_dict()
            }
            if overall_results["processing"].get("stopped"):
                return overall_results

            if len(parent_records) > 1:
                overall_results["warning"] = (
                    "Multiple rows found on the 'Processing' sheet; "
                    "sub-object sheets are attached to the first row"
                )

            # Not looked up again: another processing may share its name or reference
            processing_id = parent_consumer.row_ids.get(0)
            if processing_id is None:
                overall_results["error"] = (
                    "Could not resolve the processing record; sub-object sheets were not imported"
                )
                return overall_results

            for sheet_name in sheet_names:
                key = sheet_name.strip().lower()
                if sheet_name == parent_sheet or key not in PROCESSING_CHILD_SHEETS:
                    continue

                result_key, consumer_class = PROCESSING_CHILD_SHEETS[key]
                sheet_df = normalize_df_columns(
                    normalize_datetime_columns(
                        read_excel_sheet(excel_file, sheet_name=sheet_name)
                    ).fillna("")
                )
                sheet_records = sheet_df.to_dict(orient="records")
                for record in sheet_records:
                    if not record.get("processing") and not record.get(
                        "processing_name"
                    ):
                        record["processing"] = str(processing_id)

                child_result = (
                    consumer_class(base_context)
                    .process_records(sheet_records)
                    .to_dict()
                )
                overall_results[result_key] = child_result
                if child_result.get("stopped"):
                    return overall_results

            return overall_results
        except Exception as e:
            logger.error("Error processing Processing Excel file", exc_info=e)
            return {
                "error": "Failed to process the processing Excel file",
            }

    def post(self, request, *args, **kwargs) -> Response:
        if not request.data:
            logger.error("Request has no data")
            return Response(
                {"error": "fileLoadNoData"}, status=status.HTTP_400_BAD_REQUEST
            )

        file_obj: Optional[UploadedFile] = request.data.get("file")
        if file_obj is None:
            logger.error("No file provided")
            return Response(
                {"error": "noFileProvided"}, status=status.HTTP_400_BAD_REQUEST
            )

        # Check if the file is an Excel file
        file_extension = file_obj.name.split(".")[-1].lower()
        allowed_extensions = ["xlsx", "xls", "csv", "xml"]
        if request.META.get("HTTP_X_MODEL_TYPE") == ModelType.EBIOS_RM_STUDY_ARM:
            allowed_extensions.append("zip")
        if file_extension not in allowed_extensions:
            logger.error(f"Unsupported file format: {repr(file_extension)}")
            return Response(
                {"error": "unsupportedFileFormat"}, status=status.HTTP_400_BAD_REQUEST
            )

        # Read the file content
        file_data = file_obj.read()

        # Process the Excel file
        return self.process_excel_file(request, io.BytesIO(file_data))

    def _build_matrix_mappings(self, risk_matrix):
        return build_matrix_mappings(risk_matrix)

    def _map_risk_value(self, value, mapping_dict):
        return map_risk_value(value, mapping_dict)
