#! python3
from datetime import datetime
import gzip
import sys
from pathlib import Path
from urllib.parse import urlsplit
import shutil
import tempfile
import hashlib
import struct
import zipfile
from urllib.parse import quote, urljoin
import click
import requests
import os
from dotenv import load_dotenv
import json
from rich import print as rprint
from rich.markup import escape
from rich.text import Text
from typing import Optional, Dict
import uuid

from icecream import ic

cli_cfg = dict()
auth_data = dict()

GLOBAL_FOLDER_ID: Optional[str] = None

load_dotenv(".clica.env")


@click.group()
def cli():
    """CLICA is the CLI tool to interact with CISO Assistant REST API."""
    pass


# Read TOKEN, API_URL and VERIFY_CERTIFICATE from environment variables
API_URL = os.getenv("API_URL", "")
TOKEN = os.getenv("TOKEN", "")
VERIFY_CERTIFICATE = os.getenv("VERIFY_CERTIFICATE", "true").lower() in (
    "true",
    "1",
    "yes",
    "on",
)

# Set CLICA_DEBUG=1 to enable ic() debug prints across the CLI.
if os.getenv("CLICA_DEBUG"):
    ic(API_URL, VERIFY_CERTIFICATE)
else:
    ic.disable()


def _reply_json(res: requests.Response) -> Optional[dict]:
    """Parse a reply that should be JSON, or say what the server sent instead.

    A reverse proxy or an SSO portal answers 200 with an HTML page, and
    ``res.json()`` then raises a JSONDecodeError the caller never explains.
    """
    try:
        data = res.json()
    except ValueError:
        data = None
    if not isinstance(data, dict):
        print(
            f"The server didn't reply with a JSON object: {res.text[:200]}",
            file=sys.stderr,
        )
        return None
    return data


def ids_map(model, folder=None, url_parameters=None):
    if not TOKEN:
        print(
            "No authentication token available. Please set PAT token in .clica.env.",
            file=sys.stderr,
        )
        sys.exit(1)

    my_map = dict()
    if model == "frameworks":
        url = f"{API_URL}/{model}"
    else:
        url = f"{API_URL}/{model}/ids/"
    if isinstance(url_parameters, str):
        url = urljoin(url, url_parameters)
    headers = {"Authorization": f"Token {TOKEN}"}
    res = requests.get(url, headers=headers, verify=VERIFY_CERTIFICATE)
    if res.status_code != 200:
        print(
            f"The server didn't reply as expected: {res.status_code} {res.reason}: {res.text[:200]}",
            file=sys.stderr,
        )
        sys.exit(1)
    data = _reply_json(res)
    if data is None:
        # Same as the non-200 path above: a lookup that could not be read is a
        # failure, not an empty result, so `get-*` must not print null and
        # exit 0.
        sys.exit(1)
    if model == "frameworks" and isinstance(data, dict):
        next_url = data.get("next")
        if isinstance(next_url, str) and next_url:
            next_page = ids_map(model, None, next_url)
            data.setdefault("results", []).extend(next_page.get("results") or [])
    if folder and isinstance(data, dict):
        my_map = data.get(folder)
    else:
        my_map = data
    return my_map


def get_global_folder_id() -> Optional[str]:
    global GLOBAL_FOLDER_ID
    if GLOBAL_FOLDER_ID:
        return GLOBAL_FOLDER_ID
    # Filter server-side: the API paginates, so scanning an unfiltered first
    # page misses the root folder once more than a page of folders exists.
    url = f"{API_URL}/folders/?content_type=GL"
    headers = {"Authorization": f"Token {TOKEN}"}

    res = requests.get(url, headers=headers, verify=VERIFY_CERTIFICATE)
    if res.status_code != 200:
        print(
            f"The server didn't reply as expected: {res.status_code} {res.reason}: {res.text}",
            file=sys.stderr,
        )
        return None
    output = _reply_json(res)
    if output is None:
        return None
    for folder in output.get("results") or []:
        if folder.get("content_type") == "GLOBAL":
            GLOBAL_FOLDER_ID = folder["id"]
            return GLOBAL_FOLDER_ID
    print(
        f"The server replied without a global folder: {res.text[:200]}", file=sys.stderr
    )


@cli.command(name="get-folders")
def get_folders():
    """Get folders."""
    print(json.dumps(ids_map("folders"), ensure_ascii=False))


@cli.command(name="get-perimeters")
def get_perimeters():
    """getting perimeters as a json"""
    print(json.dumps(ids_map("perimeters"), ensure_ascii=False))


@cli.command(name="get-matrices")
def get_matrices():
    """getting loaded matrix as a json"""
    print(json.dumps(ids_map("risk-matrices", folder="Global"), ensure_ascii=False))


def is_uuid(value: Optional[str]) -> bool:
    if not value:
        return False
    try:
        uuid.UUID(str(value))
        return True
    except ValueError:
        return False


def flatten_mapping(mapping) -> Dict[str, str]:
    flat: Dict[str, str] = {}
    if isinstance(mapping, dict):
        for key, value in mapping.items():
            if isinstance(value, dict):
                flat.update(flatten_mapping(value))
            elif isinstance(value, str):
                flat[key] = value
    return flat


def flatten_frameworks_mapping(mapping) -> Dict[str, list[str]]:
    flat: Dict[str, list[str]] = {}
    if isinstance(mapping, dict):
        results = mapping.get("results")
        if isinstance(results, list):
            for framework in results:
                if isinstance(framework, dict):
                    framework_name = framework.get("name")
                    framework_id = framework.get("id")
                    if isinstance(framework_name, str) and isinstance(
                        framework_id, str
                    ):
                        flat.setdefault(framework_name, []).append(framework_id)
    return flat


def resolve_named_id(
    model: str, name: Optional[str], *, folder: Optional[str] = None
) -> Optional[str]:
    if not name:
        return None
    if is_uuid(name):
        return name
    mapping = ids_map(model, folder=folder)
    if not isinstance(mapping, dict):
        return None
    if model == "frameworks":
        flat = flatten_frameworks_mapping(mapping)
        values = flat.get(name, [])
        if len(values) > 1:
            click.echo(
                f"❌ Ambiguous framework name '{name}', found {len(values)}",
                err=True,
            )
            sys.exit(1)
        return values[0] if values else None
    else:
        flat = flatten_mapping(mapping)
    value = flat.get(name)
    if value:
        return value
    return None


def ensure_identifier(
    name: Optional[str],
    model: str,
    description: str,
    *,
    folder: Optional[str] = None,
    required: bool = False,
) -> Optional[str]:
    if not name:
        if required:
            click.echo(f"❌ Missing required {description}.", err=True)
            sys.exit(1)
        return None
    identifier = resolve_named_id(model, name, folder=folder)
    if not identifier:
        if is_uuid(name):
            return name
        click.echo(f"❌ Unable to resolve {description} '{name}'.", err=True)
        sys.exit(1)
    return identifier


def resolve_folder_id(
    folder_name: Optional[str], *, required: bool = False
) -> Optional[str]:
    if folder_name:
        if is_uuid(folder_name):
            return folder_name
        folder_map = ids_map("folders")
        if isinstance(folder_map, dict):
            folder_id = folder_map.get(folder_name)
            if folder_id:
                return folder_id
        click.echo(f"❌ Unable to resolve folder '{folder_name}'.", err=True)
        sys.exit(1)
    if required:
        folder_id = get_global_folder_id()
        if folder_id:
            return folder_id
        click.echo(
            "❌ Unable to determine a folder. Please provide --folder.", err=True
        )
        sys.exit(1)
    return None


def _import_totals(results: dict) -> tuple[dict, bool]:
    """Row counts of a wizard report, summed over its nested sheets, and whether it stopped.

    Multi-sheet imports (processing, BIA, EBIOS) nest one report per sheet, so
    the counts are read from every report in the tree rather than the top level.
    """
    totals = {"successful": 0, "created": 0, "updated": 0, "skipped": 0, "failed": 0}
    stopped = False

    def walk(node) -> None:
        nonlocal stopped
        if isinstance(node, dict):
            failed = node.get("failed")
            if isinstance(failed, int) and not isinstance(failed, bool):
                for key in totals:
                    value = node.get(key)
                    if isinstance(value, int) and not isinstance(value, bool):
                        totals[key] += value
                if node.get("stopped"):
                    stopped = True
            for key, value in node.items():
                # A row echoed in errors or warnings is data, not another
                # report: a column called "failed" in it is not a row count.
                if key in ("errors", "warnings"):
                    continue
                walk(value)
        elif isinstance(node, list):
            for value in node:
                walk(value)

    walk(results)
    return totals, stopped


def _import_errors(results: dict) -> int:
    """Rows a report recorded as rejected without counting them as failed.

    The EBIOS RM ARM import and the Excel conflict paths put a rejected row in
    ``errors`` and leave ``failed`` at zero. The EBIOS path also copies the
    nested sheets' errors to the top level, so the walk stops at the first
    report that has any: descending into it would count the copies again.
    """
    count = 0

    def walk(node) -> bool:
        nonlocal count
        if isinstance(node, dict):
            errors = node.get("errors")
            if isinstance(errors, list) and errors:
                count += len(errors)
                return True
            return any(walk(value) for value in node.values())
        if isinstance(node, list):
            return any(walk(value) for value in node)
        return False

    walk(results)
    return count


def wizard_import_problem(body) -> Optional[str]:
    """What the wizard's report says went wrong, or ``None`` for a clean import.

    A 200 only says the request was read: the report inside carries the rows
    that did not go in, a stop on the first conflict, and an error for a
    workbook the server could not read at all. Without this a script cannot
    tell a clean import from a partial one.
    """
    results = body.get("results") if isinstance(body, dict) else None
    if not isinstance(results, (dict, list)):
        return (
            "Import failed: the server answered without a report of which rows "
            "went in, so there is no way to tell whether the import worked. A "
            "proxy page or an empty body looks like this."
        )
    error = results.get("error") if isinstance(results, dict) else None
    if isinstance(error, str) and error:
        return f"Import failed: {error}"
    totals, stopped = _import_totals(results)
    errors = _import_errors(results)
    if not totals["failed"] and not errors and not stopped:
        return None
    summary = ", ".join(
        f"{totals[key]} {key}"
        for key in ("successful", "created", "updated", "skipped", "failed")
        # A compliance assessment report counts applied rows in `successful`
        # alone, so leaving it out prints "0 created, 0 updated" for an import
        # that mostly worked.
        if key != "successful" or totals[key]
    )
    return (
        f"Import incomplete: {summary}"
        + (f", {errors} error(s)" if errors else "")
        + (", stopped on the first conflict" if stopped else "")
        + ". See the report above for the rows that were rejected."
    )


def upload_data_wizard_file(
    *,
    model_type: str,
    file_path: str,
    folder: Optional[str],
    perimeter: Optional[str],
    framework: Optional[str],
    matrix: Optional[str],
    on_conflict: str = "stop",
    requires_folder: bool,
    requires_perimeter: bool,
    requires_framework: bool,
    requires_matrix: bool,
    name: Optional[str] = None,
):
    if not TOKEN:
        print(
            "No authentication token available. Please set PAT token in .clica.env.",
            file=sys.stderr,
        )
        sys.exit(1)

    folder_id = resolve_folder_id(folder, required=requires_folder)
    perimeter_id = ensure_identifier(
        perimeter, "perimeters", "perimeter", required=requires_perimeter
    )
    framework_id = ensure_identifier(
        framework, "frameworks", "framework", required=requires_framework
    )
    matrix_id = ensure_identifier(
        matrix, "risk-matrices", "matrix", required=requires_matrix
    )

    filename = Path(file_path).name
    headers = {
        "Authorization": f"Token {TOKEN}",
        "X-Model-Type": model_type,
        "Content-Disposition": f"attachment;filename*=UTF-8''{quote(filename)}",
    }
    if folder_id:
        headers["X-Folder-Id"] = folder_id
    if perimeter_id:
        headers["X-Perimeter-Id"] = perimeter_id
    if framework_id:
        headers["X-Framework-Id"] = framework_id
    if matrix_id:
        headers["X-Matrix-Id"] = matrix_id
    if on_conflict and on_conflict != "stop":
        headers["X-On-Conflict"] = on_conflict
    if name:
        headers["X-Name"] = name

    url = f"{API_URL}/data-wizard/load-file/"
    with open(file_path, "rb") as payload:
        response = requests.post(
            url, headers=headers, data=payload.read(), verify=VERIFY_CERTIFICATE
        )
    try:
        body = response.json()
        pretty_body = json.dumps(body, indent=2)
    except Exception:
        body = None
        pretty_body = response.text

    rprint(Text(f"{response.status_code} {response.reason} {response.url}"))
    rprint(Text(pretty_body))
    # A server error does not always come back as JSON: a proxy page or an
    # empty body would otherwise leave the import looking like it worked.
    if response.status_code >= 400:
        sys.exit(1)
    # A 200 does not mean every row went in: the report inside says which ones
    # did not, so an import that dropped rows must not exit 0.
    problem = wizard_import_problem(body)
    if problem:
        print(problem, file=sys.stderr)
        sys.exit(1)


DATA_WIZARD_COMMANDS = [
    {
        "command": "import_assets",
        "model_type": "Asset",
        "help": (
            "Import assets from CSV/Excel.\n"
            "\nRequired columns: name\n"
            "Optional columns: ref_id, type (PR=primary/SP=support), description, "
            "domain, business_value, observation, reference_link (or link), "
            "security_objectives (or security_capabilities for support assets), "
            "disaster_recovery_objectives (or recovery_capabilities for support assets), "
            "parent_assets, "
            "labels (or filtering_labels / étiquette / label)\n"
        ),
        "requires_folder": True,
        "requires_perimeter": False,
        "requires_framework": False,
        "requires_matrix": False,
    },
    {
        "command": "import_applied_controls",
        "model_type": "AppliedControl",
        "help": (
            "Import applied controls from CSV/Excel.\n"
            "\nRequired columns: name\n\n"
            "Optional columns: ref_id, description, category, "
            "status (to_do/in_progress/on_hold/active/deprecated), csf_function, "
            "priority, effort (XS/S/M/L/XL), control_impact (1-5), progress (0-100), "
            "start_date, eta, expiry_date, link, observation, reference_control "
            "(ref_id), filtering_labels, owner (semicolon-separated emails/team names), "
            "domain\n"
            "\nConflict detection: by name + folder"
        ),
        "requires_folder": True,
        "requires_perimeter": False,
        "requires_framework": False,
        "requires_matrix": False,
    },
    {
        "command": "import_evidences",
        "model_type": "Evidence",
        "help": (
            "Import evidence definitions from CSV/Excel.\n"
            "\nRequired columns: name\n\n"
            "Optional columns: description, domain, "
            "status (draft/missing/in_review/approved/rejected/expired), "
            "expiry_date, owner (semicolon-separated emails/team names), "
            "filtering_labels\n"
            "\nDefinitions only: attachments and links belong to a revision and are "
            "not imported.\n"
            "\nConflict detection: by name + folder"
        ),
        "requires_folder": True,
        "requires_perimeter": False,
        "requires_framework": False,
        "requires_matrix": False,
    },
    {
        "command": "import_users",
        "model_type": "User",
        "help": (
            "Import users from CSV/Excel.\n"
            "\nRequired columns: email\n\n"
            "Optional columns: first_name, last_name\n"
            "\nConflict detection: by email"
        ),
        "requires_folder": False,
        "requires_perimeter": False,
        "requires_framework": False,
        "requires_matrix": False,
    },
    {
        "command": "import_folders",
        "model_type": "Folder",
        "help": (
            "Import folders (domains) from CSV/Excel.\n"
            "\nRequired columns: name\n\n"
            "Optional columns: description, domain (parent folder name)\n"
            "\nConflict detection: by name + parent folder"
        ),
        "requires_folder": False,
        "requires_perimeter": False,
        "requires_framework": False,
        "requires_matrix": False,
    },
    {
        "command": "import_perimeters",
        "model_type": "Perimeter",
        "help": (
            "Import perimeters using the Data Wizard backend.\n"
            "\nRequired columns: name\n"
            "Optional columns: ref_id, description, domain, lc_status (or status), "
            "default_assignee (user email or team name; supports semicolon)\n"
        ),
        "requires_folder": True,
        "requires_perimeter": False,
        "requires_framework": False,
        "requires_matrix": False,
    },
    {
        "command": "import_compliance_assessments",
        "model_type": "ComplianceAssessment",
        "help": (
            "Import compliance assessment results from CSV/Excel.\n"
            "Creates a new assessment and updates matching requirement results.\n"
            "\nRequired columns: ref_id or urn, assessable (must be truthy)\n\n"
            "Optional columns: compliance_result, requirement_progress, observations, "
            "score, implementation_score, documentation_score, answers, "
            "applied_controls (ref_id or name, created in the audit's domain if missing)\n"
            "\nNote: always creates a new assessment; conflict management is not applicable."
        ),
        "requires_folder": False,
        "requires_perimeter": False,
        "requires_framework": True,
        "requires_matrix": False,
        "supports_conflict": False,
    },
    {
        "command": "import_cyfun_assessment",
        "model_type": "CyFunAssessment",
        "help": (
            "Import an official CyFun 2025 self-assessment workbook (Excel).\n"
            "Creates a new assessment on the CyFun 2025 framework (auto-loaded if missing)\n"
            "with documentation/implementation scores and comments.\n"
            "\nNote: always creates a new assessment; conflict management is not applicable."
        ),
        "requires_folder": False,
        "requires_perimeter": False,
        "requires_framework": False,
        "requires_matrix": False,
        "supports_conflict": False,
        "show_folder_option": True,
        "show_perimeter_option": True,
    },
    {
        "command": "import_findings_assessments",
        "model_type": "FindingsAssessment",
        "help": (
            "Import findings into a new findings assessment from CSV/Excel.\n"
            "\nRequired columns: name\n\n"
            "Optional columns: ref_id, description, status, "
            "severity (info/low/medium/high/critical), priority (1-4), "
            "eta, due_date, observation, filtering_labels\n"
            "\nConflict detection: by name within the created assessment"
        ),
        "requires_folder": False,
        "requires_perimeter": True,
        "requires_framework": False,
        "requires_matrix": False,
    },
    {
        "command": "import_risk_assessment",
        "model_type": "RiskAssessment",
        "help": (
            "Import risk scenarios into a new risk assessment from CSV/Excel.\n"
            "\nRequired columns: name\n\n"
            "Optional columns: ref_id, description, threat, "
            "existing_applied_controls (newline-separated names), "
            "additional_controls (newline-separated names), "
            "inherent_proba, inherent_impact, "
            "current_proba, current_impact, "
            "residual_proba, residual_impact, treatment\n"
            "\nNote: always creates a new risk assessment; conflict management is not applicable."
        ),
        "requires_folder": False,
        "requires_perimeter": False,
        "requires_framework": False,
        "requires_matrix": True,
        "supports_conflict": False,
    },
    {
        "command": "import_elementary_actions",
        "model_type": "ElementaryAction",
        "help": (
            "Import elementary actions from CSV/Excel.\n"
            "\nRequired columns: name\n\n"
            "Optional columns: ref_id, description, "
            "attack_stage (know/enter/discover/exploit), icon, domain\n"
            "\nConflict detection: by name + folder"
        ),
        "requires_folder": True,
        "requires_perimeter": False,
        "requires_framework": False,
        "requires_matrix": False,
    },
    {
        "command": "import_reference_controls",
        "model_type": "ReferenceControl",
        "help": (
            "Import reference controls from CSV/Excel.\n"
            "\nRequired columns: name\n\n"
            "Optional columns: ref_id, description, "
            "category (policy/process/technical/physical/procedure), "
            "function (govern/identify/protect/detect/respond/recover), domain\n"
            "\nConflict detection: by name + folder"
        ),
        "requires_folder": True,
        "requires_perimeter": False,
        "requires_framework": False,
        "requires_matrix": False,
    },
    {
        "command": "import_threats",
        "model_type": "Threat",
        "help": (
            "Import threats from CSV/Excel.\n"
            "\nRequired columns: name\n\n"
            "Optional columns: ref_id, description, domain\n"
            "\nConflict detection: by name + folder"
        ),
        "requires_folder": True,
        "requires_perimeter": False,
        "requires_framework": False,
        "requires_matrix": False,
    },
    {
        "command": "import_processings",
        "model_type": "Processing",
        "help": (
            "Import privacy processings from CSV/Excel.\n"
            "\nRequired columns: name\n\n"
            "Optional columns: ref_id, description, status, "
            "information_channel, usage_channel, "
            "dpia_required (true/false), dpia_reference, "
            "processing_nature (comma-separated), "
            "assigned_to (comma-separated user emails), "
            "labels (comma-separated), domain\n"
            "\nMulti-sheet Excel workbooks (as produced by the processing "
            "XLSX export) are also supported: a 'Processing' sheet plus "
            "optional 'Purposes', 'Personal data', 'Data subjects', "
            "'Data recipients', 'Contractors' and 'Transfers' sheets "
            "recreate the processing with its sub-objects, and "
            "'Controllers' and 'Security measures' sheets link existing "
            "entities and applied controls by name.\n"
            "\nConflict detection: by name + folder"
        ),
        "requires_folder": True,
        "requires_perimeter": False,
        "requires_framework": False,
        "requires_matrix": False,
    },
    {
        "command": "import_policies",
        "model_type": "Policy",
        "help": (
            "Import policies from CSV/Excel.\n"
            "\nRequired columns: name\n\n"
            "Optional columns: ref_id, description, "
            "status (to_do/in_progress/on_hold/active/deprecated), "
            "csf_function, priority, effort (XS/S/M/L/XL), progress (0-100), "
            "eta, expiry_date, link, filtering_labels, domain\n"
            "\nConflict detection: by name + folder"
        ),
        "requires_folder": True,
        "requires_perimeter": False,
        "requires_framework": False,
        "requires_matrix": False,
    },
    {
        "command": "import_security_exceptions",
        "model_type": "SecurityException",
        "help": (
            "Import security exceptions from CSV/Excel.\n"
            "\nRequired columns: name\n\n"
            "Optional columns: ref_id, description, "
            "severity (info/low/medium/high/critical), "
            "status (draft/in_review/approved/resolved/expired/deprecated), "
            "expiration_date, observation, domain\n"
            "\nConflict detection: by name + folder"
        ),
        "requires_folder": True,
        "requires_perimeter": False,
        "requires_framework": False,
        "requires_matrix": False,
    },
    {
        "command": "import_incidents",
        "model_type": "Incident",
        "help": (
            "Import incidents from CSV/Excel.\n"
            "\nRequired columns: name\n\n"
            "Optional columns: ref_id, description, "
            "severity (critical/major/moderate/minor/low/unknown), "
            "status (new/ongoing/resolved/closed/dismissed), "
            "detection (internal/external), link, reported_at, "
            "filtering_labels, domain\n"
            "\nConflict detection: by name + folder"
        ),
        "requires_folder": True,
        "requires_perimeter": False,
        "requires_framework": False,
        "requires_matrix": False,
    },
    {
        "command": "import_tprm",
        "model_type": "TPRM",
        "help": (
            "Import TPRM records from a multi-sheet Excel file.\n"
            "Expected sheets: Entities, Solutions, Contracts, Representatives (processed in order).\n"
            "\nEntities columns: name*, ref_id, description, domain\n"
            "Solutions columns: name*, ref_id, description, provider_entity_ref_id*\n"
            "Contracts columns: name*, ref_id, description, provider_entity_ref_id*, solution_ref_id\n"
            "Representatives columns: email*, first_name, last_name, description, phone, role, provider_entity_ref_id*\n"
            "\nConflict detection: by name + folder (entities/solutions/contracts), by email (representatives)"
        ),
        "requires_folder": True,
        "requires_perimeter": False,
        "requires_framework": False,
        "requires_matrix": False,
    },
    {
        "command": "import_ebios_rm_study_arm",
        "model_type": "EbiosRMStudyARM",
        "help": (
            "Import an EBIOS RM study from an ARM-format multi-sheet Excel file.\n"
            "Creates the study, feared events, RoTo couples, stakeholders, "
            "strategic scenarios, and elementary actions.\n"
            "\nConflict detection: by name within the study for each entity type"
        ),
        "requires_folder": True,
        "requires_perimeter": False,
        "requires_framework": False,
        "requires_matrix": True,
    },
    {
        "command": "import_ebios_rm_study",
        "model_type": "EbiosRMStudyExcel",
        "help": (
            "Import an EBIOS RM study from an EBIOS Excel export file.\n"
            "Processes sheets prefixed with workshop numbers (1.1 Study, 1.3 Feared Events, etc.).\n"
            "Creates the study, assets, feared events, RoTo couples, stakeholders, "
            "strategic scenarios, attack paths, elementary actions, and operational scenarios.\n"
            "\nConflict detection: by name within the study for each entity type"
        ),
        "requires_folder": True,
        "requires_perimeter": False,
        "requires_framework": False,
        "requires_matrix": True,
    },
    {
        "command": "import_ebios_rm_study_egerie_xml",
        "model_type": "EbiosRMStudyEgerieXML",
        "help": (
            "Import an EBIOS RM study from an Egerie Suite XML export (analyse_*.xml).\n"
            "Creates the study, primary + supporting assets, feared events, RoTo couples, "
            "stakeholders, strategic scenarios, attack paths, elementary actions, "
            "operational scenarios, and applied controls.\n"
            "Egerie 0..1 scales are mapped onto the chosen risk matrix; controls are "
            "imported without scenario linking.\n"
            "\nConflict detection: by name within the study (or folder for assets/EAs/controls)"
        ),
        "requires_folder": True,
        "requires_perimeter": False,
        "requires_framework": False,
        "requires_matrix": True,
    },
    {
        "command": "import_vulnerabilities",
        "model_type": "Vulnerability",
        "help": "Import vulnerabilities using the Data Wizard backend.",
        "requires_folder": True,
        "requires_perimeter": False,
        "requires_framework": False,
        "requires_matrix": False,
    },
    {
        "command": "import_bia",
        "model_type": "BusinessImpactAnalysis",
        "help": (
            "Import Business Impact Analyses from a multi-sheet Excel file.\n"
            "Single-sheet: imports BIA summary records only.\n"
            "Multi-sheet: Summary sheet + per-asset sheets + '<name> - Thresholds' sheets.\n"
            "\nSummary columns: name*, ref_id, description, observation, eta, due_date\n"
            "\nConflict detection: by name + folder (BIA), by bia + asset (asset assessments)"
        ),
        "requires_folder": False,
        "requires_perimeter": False,
        "requires_framework": False,
        "requires_matrix": False,
        "show_folder_option": True,
        "show_perimeter_option": True,
        "show_matrix_option": True,
    },
    {
        "command": "import_tasks",
        "model_type": "TaskTemplate",
        "help": (
            "Import task templates and past task node occurrences (multi-sheet Excel "
            "or CSV) using the Data Wizard backend.\n"
            "\nNames in the 'evidences' column are matched in the task's domain and "
            "created there when missing, so expected evidence is linked in one pass."
        ),
        "requires_folder": False,
        "requires_perimeter": False,
        "requires_framework": False,
        "requires_matrix": False,
        "show_folder_option": True,
    },
]


def register_data_wizard_command(config: Dict[str, object]) -> None:
    command_name = config["command"]
    cli_name = command_name.replace("_", "-")

    model_type = config["model_type"]
    help_text = config["help"]

    requires_folder = config.get("requires_folder", False)
    requires_perimeter = config.get("requires_perimeter", False)
    requires_framework = config.get("requires_framework", False)
    requires_matrix = config.get("requires_matrix", False)
    supports_conflict = config.get("supports_conflict", True)

    show_folder_option = config.get(
        "show_folder_option",
        model_type
        not in {
            "ComplianceAssessment",
            "FindingsAssessment",
            "RiskAssessment",
            "User",
            "Folder",
        },
    )
    show_perimeter_option = config.get("show_perimeter_option", requires_perimeter)
    show_framework_option = config.get("show_framework_option", requires_framework)
    show_matrix_option = config.get("show_matrix_option", requires_matrix)
    supports_name_option = model_type in {
        "ComplianceAssessment",
        "CyFunAssessment",
        "RiskAssessment",
        "FindingsAssessment",
        "EbiosRMStudyARM",
        "EbiosRMStudyExcel",
        "EbiosRMStudyEgerieXML",
    }

    @cli.command(name=cli_name, help=help_text)
    @click.option(
        "--file",
        required=True,
        type=click.Path(exists=True, dir_okay=False, path_type=str),
        help="Path to the source file.",
    )
    @click.option(
        "--folder",
        required=requires_folder,
        help="Folder name or UUID.",
        hidden=not show_folder_option,
    )
    @click.option(
        "--perimeter",
        required=requires_perimeter,
        help="Perimeter name or UUID.",
        hidden=not show_perimeter_option,
    )
    @click.option(
        "--framework",
        required=requires_framework,
        help="Framework name or UUID.",
        hidden=not show_framework_option,
    )
    @click.option(
        "--matrix",
        required=requires_matrix,
        help="Risk matrix name or UUID.",
        hidden=not show_matrix_option,
    )
    @click.option(
        "--on-conflict",
        type=click.Choice(["stop", "skip", "update"], case_sensitive=False),
        default="stop",
        help="How to handle existing records: stop (default), skip, or update.",
        hidden=not supports_conflict,
    )
    @click.option(
        "--name",
        "name",
        default=None,
        help="Name for the created object. Defaults to an auto-generated timestamped name.",
        hidden=not supports_name_option,
    )
    def command(
        file,
        folder,
        perimeter,
        framework,
        matrix,
        on_conflict,
        name,
        _model=model_type,
        _requires_folder=requires_folder,
        _requires_perimeter=requires_perimeter,
        _requires_framework=requires_framework,
        _requires_matrix=requires_matrix,
    ):
        upload_data_wizard_file(
            model_type=_model,
            file_path=file,
            folder=folder,
            perimeter=perimeter,
            framework=framework,
            matrix=matrix,
            on_conflict=on_conflict,
            requires_folder=_requires_folder,
            requires_perimeter=_requires_perimeter,
            requires_framework=_requires_framework,
            requires_matrix=_requires_matrix,
            name=name,
        )

    globals()[command_name] = command


for cfg in DATA_WIZARD_COMMANDS:
    register_data_wizard_command(cfg)


def _named_evidence_ids(name: str, headers: Dict[str, str]) -> tuple[list[str], int]:
    """IDs of the evidences named exactly `name`, and how many the API counted.

    Exits on a lookup failure, because a failed lookup is not "no such evidence".
    """
    try:
        res = requests.get(
            f"{API_URL}/evidences/",
            headers=headers,
            params={"name": name},
            verify=VERIFY_CERTIFICATE,
            timeout=(10, 60),
        )
    except requests.exceptions.RequestException as e:
        rprint(
            f"[bold red]Error looking up evidence '{escape(name)}': {escape(str(e))}[/bold red]",
            file=sys.stderr,
        )
        sys.exit(1)
    if res.status_code != 200:
        rprint(
            f"[bold red]Error looking up evidence '{escape(name)}': {res.status_code} {escape(str(res.reason))}[/bold red]",
            file=sys.stderr,
        )
        rprint(Text(res.text), file=sys.stderr)
        sys.exit(1)
    try:
        data = res.json()
    except ValueError:
        rprint(
            f"[bold red]Error looking up evidence '{escape(name)}': the server did not "
            "return JSON. Check API_URL.[/bold red]",
            file=sys.stderr,
        )
        sys.exit(1)
    results = data.get("results") or []
    # The page size is a server setting, so one page does not prove the name is
    # unique: count is the number of matches the API found in total.
    return [str(item["id"]) for item in results], (data.get("count") or len(results))


def resolve_evidence_id(name: str, headers: Dict[str, str]) -> str:
    """Evidence ID for a name, or for a UUID passed as the name.

    Evidence names are not unique: the API filters on the exact name and returns
    every match, so an ambiguous name is refused instead of filing the file
    against whichever one came back first.
    """
    if is_uuid(name):
        # The upload route only matches the canonical hyphenated form, and
        # uuid.UUID also accepts a 32-character or URN spelling.
        canonical = str(uuid.UUID(name))
        # A name can itself be a UUID string, and then this argument means two
        # different evidences. Refuse rather than pick one: the name reading
        # used to win here, and filing a file against the wrong evidence is
        # worse than asking for the right one.
        named_ids, named_total = _named_evidence_ids(name, headers)
        if named_total and canonical not in named_ids:
            shown = ", ".join(named_ids[:5])
            rprint(
                f"[bold red]'{escape(name)}' is a UUID and also the name of "
                f"{named_total} other evidence(s) ({escape(shown)}). Refusing to "
                "guess which one you mean.[/bold red]",
                file=sys.stderr,
            )
            sys.exit(1)
        return canonical
    ids, total = _named_evidence_ids(name, headers)
    if not ids:
        rprint(
            f"[bold red]No evidence found with name '{escape(name)}'[/bold red]",
            file=sys.stderr,
        )
        sys.exit(1)
    if total > 1:
        matches = ", ".join(ids)
        rprint(
            f"[bold red]{total} evidences are named '{escape(name)}' (ids on the first "
            f"page: {escape(matches)}). Pass the UUID of the one you mean with "
            "--name.[/bold red]",
            file=sys.stderr,
        )
        sys.exit(1)
    return ids[0]


@cli.command(name="upload-attachment")
@click.option("--file", required=True, help="Path to the attachment to upload")
@click.option(
    "--name",
    required=True,
    help="Name of the evidence to file the attachment against, or its UUID.",
)
def upload_attachment(file, name):
    """Upload attachment as evidence"""
    if not TOKEN:
        print(
            "No authentication token available. Please set PAT token in .clica.env.",
            file=sys.stderr,
        )
        sys.exit(1)

    if not name.strip():
        rprint("[bold red]--name cannot be blank[/bold red]", file=sys.stderr)
        sys.exit(1)

    file_path = Path(file)
    if not file_path.is_file():
        rprint(
            f"[bold red]File not found: {escape(str(file_path))}[/bold red]",
            file=sys.stderr,
        )
        sys.exit(1)

    filename = file_path.name
    if filename == "undefined":
        rprint(
            "[bold red]The server ignores files named 'undefined'. Rename the file "
            "first.[/bold red]",
            file=sys.stderr,
        )
        sys.exit(1)

    headers = {
        "Authorization": f"Token {TOKEN}",
    }
    evidence_id = resolve_evidence_id(name, headers)

    url = f"{API_URL}/evidences/{evidence_id}/upload/"
    headers = {
        "Authorization": f"Token {TOKEN}",
        "Content-Disposition": f"attachment;filename*=UTF-8''{quote(filename)}",
    }
    try:
        with open(file_path, "rb") as f:
            res = requests.post(
                url,
                headers=headers,
                data=f,
                verify=VERIFY_CERTIFICATE,
                timeout=(10, 300),
            )
    except requests.exceptions.RequestException as e:
        rprint(
            f"[bold red]Error uploading {escape(filename)}: {escape(str(e))}[/bold red]",
            file=sys.stderr,
        )
        if isinstance(e, requests.exceptions.ConnectTimeout):
            # The connection was never established, so no bytes reached the server.
            rprint("The upload did not reach the server.", file=sys.stderr)
        else:
            # A reset or a read timeout can come after the server read the body.
            rprint(
                "The server may have stored the attachment before the error; "
                "check the evidence before retrying.",
                file=sys.stderr,
            )
        sys.exit(1)
    if res.status_code != 200:
        rprint(
            f"[bold red]Error uploading {escape(filename)}: {res.status_code} {escape(str(res.reason))}[/bold red]",
            file=sys.stderr,
        )
        rprint(Text(res.text), file=sys.stderr)
        sys.exit(1)

    rprint(f"[green]✓ {escape(filename)} attached to evidence '{escape(name)}'[/green]")


@cli.command(name="backup-full")
@click.option(
    "--dest-dir",
    default="./db_backup",
    help="Destination directory to save backup files (default: ./db_backup)",
    type=click.Path(file_okay=False, dir_okay=True),
)
@click.option(
    "--batch-size",
    default=200,
    help="Number of files to download per batch (default: 200)",
    type=int,
)
@click.option(
    "--resume/--no-resume",
    default=True,
    help="Resume from existing manifest (default: True)",
)
def backup_full(dest_dir, batch_size, resume):
    """Create a full backup including database and attachments using streaming"""
    if not TOKEN:
        print(
            "No authentication token available. Please set PAT token in .clica.env.",
            file=sys.stderr,
        )
        sys.exit(1)

    headers = {"Authorization": f"Token {TOKEN}"}
    dest_path = Path(dest_dir)
    dest_path.mkdir(parents=True, exist_ok=True)

    manifest_file = dest_path / "backup-manifest.jsonl"
    attachments_dir = dest_path / "attachments" / "evidence-revisions"
    quarantine_dir = dest_path / "attachments" / "quarantine"
    attachments_dir.mkdir(parents=True, exist_ok=True)

    # Step 1: Backup database
    rprint("[bold blue]Step 1/2: Exporting database backup...[/bold blue]")
    url = f"{API_URL}/serdes/dump-db/"
    res = requests.get(url, headers=headers, verify=VERIFY_CERTIFICATE)

    if res.status_code != 200:
        rprint(
            f"[bold red]Error exporting database: {res.status_code}[/bold red]",
            file=sys.stderr,
        )
        rprint(Text(res.text), file=sys.stderr)
        sys.exit(1)

    backup_file = dest_path / "backup.json.gz"
    with open(backup_file, "wb") as f:
        f.write(res.content)
    rprint(f"[green]✓ Database backup saved to {escape(str(backup_file))}[/green]")

    # Step 2: Backup attachments using streaming approach
    rprint("[bold blue]Step 2/2: Backing up attachments...[/bold blue]")

    # Load existing manifest if resuming
    existing_manifest = {}
    if resume and manifest_file.exists():
        rprint("[dim]Loading existing manifest for resume...[/dim]")
        with open(manifest_file, "r") as f:  # FIX: "r" not "a"
            for line in f:
                if line.strip():
                    entry = json.loads(line)
                    if entry.get("downloaded"):
                        # Verify file actually exists on disk before adding to manifest
                        evidence_id = entry.get("evidence_id")
                        version = entry.get("version")
                        filename = entry.get("filename")
                        file_path = (
                            attachments_dir / f"{evidence_id}_v{version}_{filename}"
                        )

                        if file_path.exists():
                            existing_manifest[entry["id"]] = entry
                        # If file doesn't exist, simply don't add it to existing_manifest
                        # (it will be re-downloaded)

        rprint(f"[dim]Found {len(existing_manifest)} already downloaded files[/dim]")
    # Fetch all attachment metadata from API (paginated)
    rprint("[dim]Fetching attachment metadata from server...[/dim]")
    all_metadata = []
    url = f"{API_URL}/serdes/attachment-metadata/"

    while url:
        res = requests.get(url, headers=headers, verify=VERIFY_CERTIFICATE)

        if res.status_code != 200:
            rprint(
                f"[bold red]Error fetching metadata: {res.status_code}[/bold red]",
                file=sys.stderr,
            )
            rprint(Text(res.text), file=sys.stderr)
            sys.exit(1)

        data = _reply_json(res)
        if data is None or "results" not in data:
            rprint(
                "[bold red]Error fetching metadata: unexpected reply from the server[/bold red]",
                file=sys.stderr,
            )
            sys.exit(1)
        all_metadata.extend(data["results"])
        url = data.get("next")
        if url and not url.startswith("http"):
            # Convert relative URL to absolute. The API returns
            # path-relative next links ("/api/...?limit=..."), so join
            # against the origin, not the endpoint.
            if url.startswith("/"):
                split = urlsplit(API_URL)
                url = f"{split.scheme}://{split.netloc}{url}"
            else:
                url = f"{API_URL}/serdes/attachment-metadata/{url}"

    rprint(f"[cyan]Found {len(all_metadata)} total attachments[/cyan]")

    # Determine which files need to be downloaded
    to_download = []
    for meta in all_metadata:
        revision_id = meta["id"]
        file_hash = meta["attachment_hash"]

        # Skip if already downloaded with matching hash AND file exists on disk
        if revision_id in existing_manifest:
            manifest_entry = existing_manifest[revision_id]
            if manifest_entry.get("hash") == file_hash:
                # Verify file actually exists on disk
                evidence_id = meta["evidence_id"]
                version = meta["version"]
                filename = meta["filename"]
                file_path = attachments_dir / f"{evidence_id}_v{version}_{filename}"

                if file_path.exists():
                    continue

        to_download.append(meta)

    total_downloaded = 0
    total_bytes = 0
    failed_batches = 0
    unreadable_blocks = 0
    corrupt_files = 0
    unverified_files = 0
    missing_attachments = 0

    if not to_download:
        rprint("[green]✓ All attachments already downloaded[/green]")
    else:
        rprint(
            f"[cyan]Downloading {len(to_download)} attachments in batches of {batch_size}...[/cyan]"
        )

        # Download in batches
        for i in range(0, len(to_download), batch_size):
            batch = to_download[i : i + batch_size]
            batch_ids = [meta["id"] for meta in batch]
            received_ids = set()
            rejected_ids = set()

            rprint(
                f"[dim]Downloading batch {i // batch_size + 1}/{(len(to_download) + batch_size - 1) // batch_size}...[/dim]"
            )

            # Request batch download
            url = f"{API_URL}/serdes/batch-download-attachments/"
            res = requests.post(
                url,
                headers=headers,
                json={"revision_ids": batch_ids},
                verify=VERIFY_CERTIFICATE,
                stream=True,
            )

            if res.status_code != 200:
                failed_batches += 1
                rprint(
                    f"[bold red]Error downloading batch: {res.status_code}[/bold red]",
                    file=sys.stderr,
                )
                rprint(Text(res.text), file=sys.stderr)
                continue

            # Parse streaming response
            buffer = b""
            chunks = res.iter_content(chunk_size=10240 * 1024)  # NOTE: 10MB chunks
            while True:
                try:
                    chunk = next(chunks)
                except StopIteration:
                    break
                except requests.RequestException as exc:
                    failed_batches += 1
                    rprint(
                        f"[bold red]Error reading batch {i // batch_size + 1}: {escape(str(exc))}[/bold red]",
                        file=sys.stderr,
                    )
                    break

                buffer += chunk

                while len(buffer) >= 4:
                    # Read 4-byte length prefix
                    total_size = struct.unpack(">I", buffer[:4])[0]

                    if len(buffer) < 4 + total_size:
                        # Not enough data yet
                        break

                    # Extract block
                    block_data = buffer[4 : 4 + total_size]
                    buffer = buffer[4 + total_size :]

                    # Parse JSON header (try up to 1KB)
                    header = None
                    header_end = 0
                    for j in range(1, min(1024, len(block_data))):
                        try:
                            header = json.loads(block_data[:j].decode("utf-8"))
                            header_end = j
                            break
                        except json.JSONDecodeError, UnicodeDecodeError:
                            continue

                    if not header:
                        unreadable_blocks += 1
                        rprint(
                            "[yellow]Warning: Could not parse header in block[/yellow]"
                        )
                        continue

                    file_bytes = block_data[header_end:]

                    # Save file
                    evidence_id = header["evidence_id"]
                    version = header["version"]
                    filename = header["filename"]
                    file_hash = header["hash"]

                    if not file_hash:
                        unverified_files += 1
                    elif hashlib.sha256(file_bytes).hexdigest() != file_hash:
                        corrupt_files += 1
                        rejected_ids.add(header["id"])
                        quarantine_dir.mkdir(exist_ok=True)
                        quarantine_path = (
                            quarantine_dir / f"{evidence_id}_v{version}_{filename}"
                        )
                        with open(quarantine_path, "wb") as f:
                            f.write(file_bytes)
                        rprint(
                            f"[bold yellow]Warning: {escape(filename)} does not match its recorded hash, saved to {escape(str(quarantine_path))}[/bold yellow]"
                        )
                        continue

                    file_path = attachments_dir / f"{evidence_id}_v{version}_{filename}"
                    with open(file_path, "wb") as f:
                        f.write(file_bytes)

                    received_ids.add(header["id"])
                    total_downloaded += 1
                    total_bytes += len(file_bytes)

                    # Add to manifest
                    manifest_entry = {
                        "id": header["id"],
                        "evidence_id": evidence_id,
                        "version": version,
                        "filename": filename,
                        "hash": file_hash,
                        "size": len(file_bytes),
                        "downloaded": True,
                        "timestamp": datetime.now().isoformat(),
                    }

                    existing_manifest[header["id"]] = manifest_entry

            missing = [
                revision_id
                for revision_id in batch_ids
                if revision_id not in received_ids and revision_id not in rejected_ids
            ]
            if missing:
                missing_attachments += len(missing)
                rprint(
                    f"[bold yellow]Warning: {len(missing)} attachment(s) in batch {i // batch_size + 1} could not be read from the server's response[/bold yellow]"
                )

            rprint(
                f"[green]✓ Batch {i // batch_size + 1} completed ({total_downloaded} files, {total_bytes / 1024 / 1024:.1f} MB)[/green]"
            )

        rprint(
            f"[bold green]✓ Downloaded {total_downloaded} attachments ({total_bytes / 1024 / 1024:.1f} MB total)[/bold green]"
        )

    # Rewrite the manifest from what was verified on disk in this run, so a
    # rejected download cannot leave an older entry that --resume would trust.
    rprint("[dim]Cleaning up manifest...[/dim]")
    with open(manifest_file, "w") as f:
        for entry in existing_manifest.values():
            f.write(json.dumps(entry) + "\n")
    if unverified_files:
        rprint(
            f"[bold yellow]Warning: {unverified_files} attachment(s) have no recorded hash on the server, "
            "so their contents were not verified[/bold yellow]"
        )

    if failed_batches or unreadable_blocks or corrupt_files or missing_attachments:
        rprint(
            f"[bold red]Backup incomplete: {missing_attachments} missing, "
            f"{corrupt_files} failed hash verification, {unreadable_blocks} unreadable blocks, "
            f"{failed_batches} failed batches[/bold red]",
            file=sys.stderr,
        )
        rprint(
            "[bold red]The backup directory is not a complete copy. Re-run backup-full to fetch the missing files.[/bold red]",
            file=sys.stderr,
        )
        sys.exit(1)

    rprint("[bold green]Full backup completed successfully![/bold green]")
    rprint(f"[dim]Location: {escape(str(dest_path))}[/dim]")


@cli.command(name="restore-full")
@click.option(
    "--src-dir",
    default="./db_backup",
    help="Source directory containing backup files (default: ./db_backup)",
    type=click.Path(exists=True, file_okay=False, dir_okay=True),
)
@click.option(
    "--verify-hashes/--no-verify-hashes",
    default=True,
    help="Verify file hashes before upload (default: True)",
)
def restore_full(src_dir, verify_hashes):
    """Restore a full backup using atomic combo endpoint (avoids token invalidation)"""
    if not TOKEN:
        print(
            "No authentication token available. Please set PAT token in .clica.env.",
            file=sys.stderr,
        )
        sys.exit(1)

    headers = {"Authorization": f"Token {TOKEN}"}
    src_path = Path(src_dir)

    # Check for required backup file
    backup_file = src_path / "backup.json.gz"
    if not backup_file.exists():
        rprint(
            f"[bold red]Error: backup.json.gz not found in {escape(str(src_dir))}[/bold red]",
            file=sys.stderr,
        )
        sys.exit(1)

    manifest_file = src_path / "backup-manifest.jsonl"
    attachments_dir = src_path / "attachments" / "evidence-revisions"

    rprint("[bold blue]Starting atomic restore (database + attachments)...[/bold blue]")

    # Prepare attachments data if available
    attachments_data = None
    database_only = False
    unlisted_files = False
    missing_files = 0
    hash_mismatches = 0
    if manifest_file.exists():
        rprint("[dim]Loading manifest and preparing attachments...[/dim]")

        # Load manifest
        manifest = {}
        with open(manifest_file, "r") as f:
            for line in f:
                if line.strip():
                    entry = json.loads(line)
                    manifest[entry["id"]] = entry

        try:
            with gzip.open(backup_file, "rt", encoding="utf-8") as f:
                _, dumped_objects = json.load(f)
        except (OSError, EOFError, ValueError) as exc:
            rprint(
                f"[bold red]Error: could not read {backup_file.name}: {escape(str(exc))}[/bold red]",
                file=sys.stderr,
            )
            sys.exit(1)

        # A reused backup directory can list revisions the dump no longer has,
        # and an incomplete backup can lack some that it does have.
        dumped_ids = {
            obj["pk"]
            for obj in dumped_objects
            if obj["model"] == "core.evidencerevision"
            and obj["fields"].get("attachment")
        }
        manifest = {k: v for k, v in manifest.items() if k in dumped_ids}
        missing_files = len(dumped_ids - manifest.keys())

        # Scan attachments directory and match with manifest

        if not attachments_dir.exists():
            missing_files += len(manifest)

        to_upload = []
        entries = manifest.items() if attachments_dir.exists() else []
        for manifest_id, entry in entries:
            evidence_id = entry["evidence_id"]
            version = entry["version"]
            filename = entry["filename"]
            expected_hash = entry.get("hash")

            file_path = attachments_dir / f"{evidence_id}_v{version}_{filename}"

            if not file_path.exists():
                missing_files += 1
                continue

            # Verify hash if requested
            if verify_hashes and expected_hash:
                hash_obj = hashlib.sha256()
                with open(file_path, "rb") as f:
                    for chunk in iter(lambda: f.read(10240 * 1024), b""):
                        hash_obj.update(chunk)
                actual_hash = hash_obj.hexdigest()

                if actual_hash != expected_hash:
                    hash_mismatches += 1
                    rprint(
                        f"[yellow]Warning: Hash mismatch for {escape(filename)}, skipping[/yellow]"
                    )
                    continue

            to_upload.append(
                {
                    "id": manifest_id,
                    "evidence_id": evidence_id,
                    "version": version,
                    "filename": filename,
                    "hash": expected_hash or "",
                    "path": file_path,
                }
            )

        if to_upload:
            rprint(f"[cyan]Found {len(to_upload)} attachments to restore[/cyan]")

            # Stream to temp file with reasonable buffering
            temp_attachments = tempfile.NamedTemporaryFile(
                suffix=".dat", delete=False, buffering=8 * 1024 * 1024
            )  # 8MB buffer

            for file_info in to_upload:
                with open(file_info["path"], "rb") as f:
                    file_bytes = f.read()

                # Build header
                header = {
                    "id": file_info["id"],
                    "evidence_id": file_info["evidence_id"],
                    "version": file_info["version"],
                    "filename": file_info["filename"],
                    "hash": file_info["hash"],
                    "size": len(file_bytes),
                }
                header_bytes = json.dumps(header).encode("utf-8")
                total_size = len(header_bytes) + len(file_bytes)

                # Write directly (OS will buffer intelligently)
                temp_attachments.write(struct.pack(">I", total_size))
                temp_attachments.write(header_bytes)
                temp_attachments.write(file_bytes)
            temp_attachments.close()
            attachments_data = temp_attachments.name

            total_size_mb = Path(attachments_data).stat().st_size / 1024 / 1024
            rprint(
                f"[dim]Prepared {len(to_upload)} attachments for upload ({total_size_mb:.1f} MB)[/dim]"
            )

        if missing_files or hash_mismatches:
            rprint(
                f"[bold yellow]Warning: {missing_files} attachment(s) are missing from the backup "
                f"directory and {hash_mismatches} failed hash verification, so they will not be restored[/bold yellow]"
            )
    else:
        database_only = True
        unlisted_files = attachments_dir.exists() and any(attachments_dir.iterdir())
        rprint(
            f"[bold yellow]Warning: {manifest_file.name} is missing, so only the database will be "
            "restored and no attachments will be touched[/bold yellow]"
        )

    # Send SINGLE request with both database and attachments
    url = f"{API_URL}/serdes/full-restore/"

    files = {
        "backup": ("backup.json.gz", open(backup_file, "rb"), "application/gzip"),
    }

    if attachments_data:
        files["attachments"] = (
            "attachments.dat",
            open(attachments_data, "rb"),
            "application/octet-stream",
        )
        rprint(
            "[dim]Sending restore request (database + attachments in single request)...[/dim]"
        )
    else:
        rprint("[dim]Sending restore request (database only)...[/dim]")

    try:
        res = requests.post(
            url,
            headers=headers,
            files=files,
            verify=VERIFY_CERTIFICATE,
        )
    finally:
        # Close file handles
        for file_tuple in files.values():
            file_tuple[1].close()

        # Clean up temp file
        if attachments_data:
            Path(attachments_data).unlink()

    if res.status_code != 200:
        rprint(
            f"[bold red]Error during restore: {res.status_code}[/bold red]",
            file=sys.stderr,
        )
        try:
            error_data = res.json()
            rprint(Text(str(error_data), style="red"), file=sys.stderr)
        except:
            rprint(Text(res.text), file=sys.stderr)
        sys.exit(1)

    result = _reply_json(res)
    if result is None:
        rprint(
            "[bold red]The restore request was sent but its outcome is unknown: check the instance before retrying[/bold red]",
            file=sys.stderr,
        )
        sys.exit(1)

    rprint(f"[green]✓ Database restored successfully[/green]")

    if "attachments_restored" in result:
        restored = result["attachments_restored"]
        processed = result.get("attachments_processed", restored)
        skipped = result.get("attachments_skipped", 0)
        rprint(
            f"[green]✓ Attachments restored: {restored} restored, {skipped} skipped, {processed} total processed[/green]"
        )

        if result.get("attachment_errors_count"):
            rprint(
                f"[yellow]Warning: {result['attachment_errors_count']} errors encountered[/yellow]"
            )

    partial = result.get("status") == "partial_success"
    if partial:
        rprint("[bold yellow]Restore completed with warnings[/bold yellow]")
    elif database_only or missing_files or hash_mismatches:
        rprint("[bold green]Database restored successfully[/bold green]")
    else:
        rprint("[bold green]Full restore completed successfully![/bold green]")

    rprint("[dim]Note: You will need to regenerate your Personal Access Token[/dim]")

    if partial or missing_files or hash_mismatches or unlisted_files:
        reasons = []
        if unlisted_files:
            reasons.append(
                f"attachment files were found but not restored because {manifest_file.name} is missing"
            )
        if missing_files:
            reasons.append(
                f"{missing_files} attachment(s) missing from the backup directory"
            )
        if hash_mismatches:
            reasons.append(f"{hash_mismatches} failed hash verification")
        if partial:
            reasons.append(
                f"the server reported {result.get('attachment_errors_count', 0)} attachment error(s)"
            )
        rprint(
            f"[bold red]Restore incomplete: {', '.join(reasons)}[/bold red]",
            file=sys.stderr,
        )
        sys.exit(1)


@cli.command(name="export-domain")
@click.option("--folder", required=True, help="Domain name or UUID to export.")
@click.option(
    "--output",
    default=None,
    type=click.Path(dir_okay=False),
    help="Output zip path (default: ./<folder>-domain-export.zip).",
)
@click.option(
    "--include-assignments",
    is_flag=True,
    default=False,
    help="Also export who objects are assigned to (users by email address), "
    "their commitments and the audit assignments.",
)
def export_domain(folder, output, include_assignments):
    """Export a domain (folder) as a zip archive."""
    if not TOKEN:
        print(
            "No authentication token available. Please set PAT token in .clica.env.",
            file=sys.stderr,
        )
        sys.exit(1)

    folder_id = resolve_folder_id(folder, required=True)
    headers = {"Authorization": f"Token {TOKEN}"}
    url = f"{API_URL}/folders/{folder_id}/export/"
    params = {"include_assignments": "true"} if include_assignments else {}
    out_path = Path(output) if output else Path(f"./{folder}-domain-export.zip")

    hidden_objects = "0"
    try:
        with (
            tempfile.TemporaryFile() as tmp,
            requests.get(
                url,
                params=params,
                headers=headers,
                verify=VERIFY_CERTIFICATE,
                stream=True,
                timeout=(10, 3600),
            ) as res,
        ):
            if res.status_code != 200:
                rprint(
                    f"[bold red]Error exporting domain: {res.status_code} {escape(str(res.reason))}[/bold red]",
                    file=sys.stderr,
                )
                rprint(Text(res.text), file=sys.stderr)
                sys.exit(1)

            hidden_objects = res.headers.get("X-Hidden-Objects", "0")
            for chunk in res.iter_content(chunk_size=1024 * 1024):
                tmp.write(chunk)
            if not zipfile.is_zipfile(tmp):
                rprint(
                    "[bold red]Export failed: the server did not send a complete zip archive.[/bold red]",
                    file=sys.stderr,
                )
                sys.exit(1)
            tmp.seek(0)
            with open(out_path, "wb") as f:
                shutil.copyfileobj(tmp, f)
    except (requests.RequestException, OSError) as exc:
        rprint(
            f"[bold red]Export failed: {escape(str(exc))}[/bold red]", file=sys.stderr
        )
        sys.exit(1)
    rprint(f"[green]✓ Domain exported to {escape(str(out_path))}[/green]")
    if hidden_objects != "0":
        rprint(
            "[yellow]The export is incomplete. Objects left out because you don't "
            "have permission to view them or something they depend on: "
            f"{escape(hidden_objects)}[/yellow]",
            file=sys.stderr,
        )


@cli.command(name="import-domain")
@click.option("--file", required=True, help="Path to the domain export zip to import.")
@click.option("--name", default=None, help="Name for the imported domain.")
@click.option(
    "--load-missing-libraries",
    is_flag=True,
    default=False,
    help="Load libraries referenced by the dump that are missing on the target.",
)
@click.option(
    "--create-missing-asset-classes",
    is_flag=True,
    default=False,
    help="Create the custom asset classes referenced by the dump. They become visible to every user.",
)
def import_domain(file, name, load_missing_libraries, create_missing_asset_classes):
    """Import a domain (folder) from an export zip."""
    if not TOKEN:
        print(
            "No authentication token available. Please set PAT token in .clica.env.",
            file=sys.stderr,
        )
        sys.exit(1)

    file_path = Path(file)
    if not file_path.exists():
        rprint(
            f"[bold red]File not found: {escape(str(file_path))}[/bold red]",
            file=sys.stderr,
        )
        sys.exit(1)

    domain_name = name or file_path.stem
    headers = {
        "Authorization": f"Token {TOKEN}",
        "Content-Disposition": f"attachment;filename*=UTF-8''{quote(file_path.name)}",
        "X-CISOAssistantDomainName": domain_name,
    }
    url = f"{API_URL}/folders/import/"
    params = {
        "load_missing_libraries": str(load_missing_libraries).lower(),
        "create_missing_asset_classes": str(create_missing_asset_classes).lower(),
    }
    with open(file_path, "rb") as f:
        res = requests.post(
            url,
            headers=headers,
            params=params,
            data=f,
            verify=VERIFY_CERTIFICATE,
            timeout=(10, 3600),
        )

    if res.status_code != 200:
        rprint(
            f"[bold red]Error importing domain: {res.status_code} {escape(str(res.reason))}[/bold red]",
            file=sys.stderr,
        )
        rprint(Text(res.text), file=sys.stderr)
        sys.exit(1)

    rprint(f"[green]✓ Domain '{escape(domain_name)}' imported successfully[/green]")
    if hidden_objects := res.json().get("hidden_objects"):
        rprint(
            "[yellow]Objects missing from the export file, because the account that "
            "exported the domain could not see them or something they depend on: "
            f"{hidden_objects}[/yellow]",
            file=sys.stderr,
        )


if __name__ == "__main__":
    try:
        cli()
    except requests.exceptions.ConnectionError:
        print(
            f"Could not reach the CISO Assistant API at {API_URL!r}. "
            "Check that API_URL is correct and the server is running.",
            file=sys.stderr,
        )
        sys.exit(1)
    except (
        requests.exceptions.MissingSchema,
        requests.exceptions.InvalidURL,
        requests.exceptions.InvalidSchema,
    ):
        print(
            "API_URL is missing or invalid. Copy .clica.env.template to .clica.env "
            "in the cli/ directory and set API_URL, e.g. API_URL=http://localhost:8000/api",
            file=sys.stderr,
        )
        sys.exit(1)
