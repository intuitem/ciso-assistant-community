"""Write/Create MCP tools for CISO Assistant"""

import math
from datetime import datetime, timezone
from pathlib import Path
from typing import Annotated

from pydantic import BeforeValidator

from ..client import (
    make_post_request,
    make_get_request,
    make_patch_request,
    make_upload_request,
    make_delete_request,
    get_paginated_results,
)
from ..resolvers import (
    NumberOrText,
    resolve_ebios_rm_study_id,
    resolve_folder_id,
    resolve_perimeter_id,
    resolve_risk_matrix_id,
    resolve_framework_id,
    resolve_risk_assessment_id,
    resolve_applied_control_id,
    resolve_asset_id,
    resolve_actor_ids,
    resolve_reference_control_id,
    resolve_qualification_ids,
    resolve_risk_level_index,
    resolve_threat_id,
    resolve_entity_id,
    resolve_incident_id,
    resolve_metric_instance_id,
    resolve_task_template_id,
    resolve_in_folder_or_global,
    parse_duration,
    resolve_vulnerability_id,
    canonical_advisory_ref,
    public_advisory_source,
)
from ..config import GLOBAL_FOLDER_ID
from ..utils.response_formatter import (
    success_response,
    error_response,
    http_error_response,
)


# ---------------------------------------------------------------------------
# Asset objectives / capabilities (shared by create_asset and update_asset)
# ---------------------------------------------------------------------------

# Backend Asset.DEFAULT_SECURITY_OBJECTIVES / DEFAULT_DISASTER_RECOVERY_OBJECTIVES
SECURITY_CRITERIA = (
    "confidentiality",
    "integrity",
    "availability",
    "proof",
    "authenticity",
    "privacy",
    "safety",
)
RECOVERY_KEYS = ("rto", "rpo", "mtd")
# Backend Asset.SECURITY_OBJECTIVES_SCALES: displayed label per raw value 0-4
SECURITY_OBJECTIVES_SCALES = {
    "1-3": [1, 2, 3, 3, 3],
    "1-4": [1, 2, 3, 4, 4],
    "1-5": [1, 2, 3, 4, 5],
    "0-3": [0, 1, 2, 3, 3],
    "0-4": [0, 1, 2, 3, 4],
    "FIPS-199": ["low", "moderate", "moderate", "high", "high"],
}
DEFAULT_OBJECTIVE_SCALE = "1-4"


def _collect_criteria(prefix: str, params: dict) -> dict:
    """Pick the touched criteria among <prefix>_<criterion>[_enabled] params.

    Returns {criterion: (value, enabled)} for every criterion with a value or
    a flag. Values must be integers 0-4 (raises ValueError otherwise).
    """
    touched = {}
    for criterion in SECURITY_CRITERIA:
        value = params.get(f"{prefix}_{criterion}")
        enabled = params.get(f"{prefix}_{criterion}_enabled")
        if value is None and enabled is None:
            continue
        if value is not None and (
            isinstance(value, bool) or not isinstance(value, int) or not 0 <= value <= 4
        ):
            raise ValueError(
                f"{prefix}_{criterion} must be an integer between 0 and 4, got {value!r}"
            )
        if enabled is not None and not isinstance(enabled, bool):
            raise ValueError(
                f"{prefix}_{criterion}_enabled must be a boolean, got {enabled!r}"
            )
        touched[criterion] = (value, enabled)
    return touched


def _collect_durations(prefix: str, params: dict) -> dict:
    """Pick the touched <prefix>_<rto|rpo|mtd> params, parsed to seconds."""
    return {
        key: parse_duration(params[f"{prefix}_{key}"])
        for key in RECOVERY_KEYS
        if params.get(f"{prefix}_{key}") is not None
    }


def _merge_criteria(current: dict, touched: dict) -> dict:
    """Merge touched criteria over the stored ones.

    Every stored key that is not touched is kept as is. A touched value
    without its flag means enabled; a flag alone keeps the stored value.
    """
    merged = {k: dict(v) for k, v in (current or {}).items() if isinstance(v, dict)}
    for criterion, (value, enabled) in touched.items():
        entry = dict(merged.get(criterion) or {"value": 0, "is_enabled": False})
        if value is not None:
            entry["value"] = value
        entry.setdefault("value", 0)
        if enabled is not None:
            entry["is_enabled"] = enabled
        elif value is not None:
            entry["is_enabled"] = True
        else:
            entry.setdefault("is_enabled", False)
        merged[criterion] = entry
    return merged


def _merge_durations(current: dict, touched: dict) -> dict:
    merged = {k: dict(v) for k, v in (current or {}).items() if isinstance(v, dict)}
    for key, seconds in touched.items():
        entry = dict(merged.get(key) or {})
        entry["value"] = seconds
        merged[key] = entry
    return merged


def _collect_asset_objective_changes(params: dict) -> dict:
    """Validate and group the flat objective/capability params of an asset tool.

    Returns {"security_objectives": {...touched}, "security_capabilities": ...,
    "disaster_recovery_objectives": ..., "recovery_capabilities": ...} with
    only the fields that have at least one touched key.
    """
    changes = {
        "security_objectives": _collect_criteria("sec", params),
        "security_capabilities": _collect_criteria("cap", params),
        "disaster_recovery_objectives": _collect_durations("dro", params),
        "recovery_capabilities": _collect_durations("rcap", params),
    }
    return {field: touched for field, touched in changes.items() if touched}


def _read_objective_scale() -> str:
    """Security objective scale from the general settings (backend default 1-4)."""
    res = make_get_request("/settings/general/object/")
    if res.status_code != 200:
        raise ValueError(
            f"could not read the security objective scale ({res.status_code}); "
            "nothing sent"
        )
    scale = (res.json() or {}).get("security_objective_scale")
    return scale if scale in SECURITY_OBJECTIVES_SCALES else DEFAULT_OBJECTIVE_SCALE


def _canonical_value(value: int, scale: str) -> int:
    """Value the web form would store: the first raw value showing the same label.

    Under 1-4, raw 3 and 4 both display "4" and the form stores 3; storing the
    same keeps MCP and UI values comparable and stable through /object/.
    """
    labels = SECURITY_OBJECTIVES_SCALES[scale]
    return labels.index(labels[value])


def _build_asset_objectives(changes: dict, current_asset: dict = None) -> dict:
    """Payload fragment for the touched objective/capability fields.

    current_asset is the stored asset as returned by /assets/{id}/object/
    (update); None on create, where only the touched keys are sent.
    Security values are normalized to the current scale as the web form does.
    """
    scale = None
    if "security_objectives" in changes or "security_capabilities" in changes:
        scale = _read_objective_scale()
    payload = {}
    for field, touched in changes.items():
        stored = (current_asset or {}).get(field) or {}
        stored = stored.get("objectives") if isinstance(stored, dict) else {}
        stored = stored if isinstance(stored, dict) else {}
        if field in ("security_objectives", "security_capabilities"):
            touched = {
                criterion: (
                    _canonical_value(value, scale) if value is not None else None,
                    enabled,
                )
                for criterion, (value, enabled) in touched.items()
            }
            merged = _merge_criteria(stored, touched)
        else:
            merged = _merge_durations(stored, touched)
        payload[field] = {"objectives": merged}
    return payload


def _ignored_fields_warning(changes: dict, asset_type: str) -> str:
    """Warning for fields the backend computes (and ignores) for this asset type."""
    if asset_type == "SP":
        ignored = [
            f
            for f in ("security_objectives", "disaster_recovery_objectives")
            if f in changes
        ]
        why = "supporting assets inherit their objectives from their primary parents"
    elif asset_type == "PR":
        ignored = [
            f
            for f in ("security_capabilities", "recovery_capabilities")
            if f in changes
        ]
        why = "primary assets aggregate their capabilities from their supporting assets"
    else:
        return ""
    if not ignored:
        return ""
    return (
        f"\nWARNING: {', '.join(ignored)} stored as asked, but the backend computes "
        f"this for a {asset_type} asset and ignores the stored value ({why})."
    )


async def create_folder(
    name: str,
    description: str = "",
    parent_folder_id: str = None,
) -> str:
    """Create folder (domain)

    Args:
        name: Folder name
        description: Description
        parent_folder_id: Parent folder ID/name
    """
    try:
        payload = {
            "name": name,
            "description": description,
        }

        if parent_folder_id:
            parent_folder_id = resolve_folder_id(parent_folder_id)
            payload["parent_folder"] = parent_folder_id

        res = make_post_request("/folders/", payload)

        if res.status_code == 201:
            folder = res.json()
            return f"Created folder: {folder.get('name')} (ID: {folder.get('id')})"
        else:
            return f"Error creating folder: {res.status_code} - {res.text}"
    except Exception as e:
        return f"Error in create_folder: {str(e)}"


async def create_team(
    name: str,
    description: str = "",
    folder_id: str = None,
    team_email: str = None,
    leader: str = None,
    deputies: list[str] = None,
    members: list[str] = None,
) -> str:
    """Create a team

    Args:
        name: Team name
        description: Description
        folder_id: Folder ID/name
        team_email: Team contact email
        leader: Leader as User UUID, email or name
        deputies: List of deputies as User UUIDs, emails or names
        members: List of members as User UUIDs, emails or names
    """
    try:
        from ..resolvers import resolve_user_id, resolve_user_ids

        if not folder_id and GLOBAL_FOLDER_ID:
            folder_id = GLOBAL_FOLDER_ID

        payload = {
            "name": name,
            "description": description,
        }

        if folder_id:
            payload["folder"] = resolve_folder_id(folder_id)
        if team_email is not None:
            payload["team_email"] = team_email
        if leader is not None:
            payload["leader"] = resolve_user_id(leader)
        if deputies is not None:
            payload["deputies"] = resolve_user_ids(deputies)
        if members is not None:
            payload["members"] = resolve_user_ids(members)

        res = make_post_request("/teams/", payload)

        if res.status_code == 201:
            team = res.json()
            return f"Created team: {team.get('name')} (ID: {team.get('id')})"
        else:
            return f"Error creating team: {res.status_code} - {res.text}"
    except Exception as e:
        return f"Error in create_team: {str(e)}"


async def create_perimeter(
    name: str,
    description: str = "",
    folder_id: str = None,
) -> str:
    """Create perimeter (assessment scope)

    Args:
        name: Perimeter name
        description: Description
        folder_id: Folder ID/name
    """
    try:
        if not folder_id and GLOBAL_FOLDER_ID:
            folder_id = GLOBAL_FOLDER_ID

        if folder_id:
            folder_id = resolve_folder_id(folder_id)

        payload = {
            "name": name,
            "description": description,
        }

        if folder_id:
            payload["folder"] = folder_id

        res = make_post_request("/perimeters/", payload)

        if res.status_code == 201:
            perimeter = res.json()
            return f"Created perimeter: {perimeter.get('name')} (ID: {perimeter.get('id')})"
        else:
            return f"Error creating perimeter: {res.status_code} - {res.text}"
    except Exception as e:
        return f"Error in create_perimeter: {str(e)}"


async def create_asset(
    name: str,
    description: str = "",
    asset_type: str = "PR",
    folder_id: str = None,
    owner: list[str] = None,
    parent_assets: list[str] = None,
    sec_confidentiality: int = None,
    sec_confidentiality_enabled: bool = None,
    sec_integrity: int = None,
    sec_integrity_enabled: bool = None,
    sec_availability: int = None,
    sec_availability_enabled: bool = None,
    sec_proof: int = None,
    sec_proof_enabled: bool = None,
    sec_authenticity: int = None,
    sec_authenticity_enabled: bool = None,
    sec_privacy: int = None,
    sec_privacy_enabled: bool = None,
    sec_safety: int = None,
    sec_safety_enabled: bool = None,
    dro_rto: NumberOrText = None,
    dro_rpo: NumberOrText = None,
    dro_mtd: NumberOrText = None,
    cap_confidentiality: int = None,
    cap_confidentiality_enabled: bool = None,
    cap_integrity: int = None,
    cap_integrity_enabled: bool = None,
    cap_availability: int = None,
    cap_availability_enabled: bool = None,
    cap_proof: int = None,
    cap_proof_enabled: bool = None,
    cap_authenticity: int = None,
    cap_authenticity_enabled: bool = None,
    cap_privacy: int = None,
    cap_privacy_enabled: bool = None,
    cap_safety: int = None,
    cap_safety_enabled: bool = None,
    rcap_rto: NumberOrText = None,
    rcap_rpo: NumberOrText = None,
    rcap_mtd: NumberOrText = None,
) -> str:
    """Create asset in folder

    Objectives (sec_*, dro_*) are effective on primary assets (supporting ones
    inherit them); capabilities (cap_*, rcap_*) are effective on supporting
    assets (primary ones aggregate them). A value without its _enabled flag
    means enabled. Values 0-4 are stored as the web form would under the
    configured scale (e.g. under 1-4, 3 and 4 both display "4" and are stored as 3).

    Args:
        name: Asset name
        description: Description
        asset_type: PR (Primary) | SP (Supporting)
        folder_id: Folder ID/name
        owner: List of owners as actor UUIDs, emails or names
        parent_assets: List of parent asset IDs/names
        sec_confidentiality: Confidentiality objective 0-4 (0=undefined,1=low,2=med,3=high,4=critical)
        sec_confidentiality_enabled: Enable confidentiality objective
        sec_integrity: Integrity objective 0-4
        sec_integrity_enabled: Enable integrity objective
        sec_availability: Availability objective 0-4
        sec_availability_enabled: Enable availability objective
        sec_proof: Proof (traceability) objective 0-4
        sec_proof_enabled: Enable proof objective
        sec_authenticity: Authenticity objective 0-4
        sec_authenticity_enabled: Enable authenticity objective
        sec_privacy: Privacy objective 0-4
        sec_privacy_enabled: Enable privacy objective
        sec_safety: Safety objective 0-4
        sec_safety_enabled: Enable safety objective
        dro_rto: Recovery Time Objective: seconds or duration ("90s", "30m", "2h", "1d", "1h30m"); 0 = not set
        dro_rpo: Recovery Point Objective: seconds or duration; 0 = not set
        dro_mtd: Maximum Tolerable Downtime: seconds or duration; 0 = not set
        cap_confidentiality: Actual confidentiality capability 0-4
        cap_confidentiality_enabled: Enable confidentiality capability
        cap_integrity: Actual integrity capability 0-4
        cap_integrity_enabled: Enable integrity capability
        cap_availability: Actual availability capability 0-4
        cap_availability_enabled: Enable availability capability
        cap_proof: Actual proof capability 0-4
        cap_proof_enabled: Enable proof capability
        cap_authenticity: Actual authenticity capability 0-4
        cap_authenticity_enabled: Enable authenticity capability
        cap_privacy: Actual privacy capability 0-4
        cap_privacy_enabled: Enable privacy capability
        cap_safety: Actual safety capability 0-4
        cap_safety_enabled: Enable safety capability
        rcap_rto: Actual recovery time: seconds or duration; 0 = not set
        rcap_rpo: Actual recovery point: seconds or duration; 0 = not set
        rcap_mtd: Actual maximum downtime: seconds or duration; 0 = not set
    """
    try:
        # Validate objectives first: a bad value sends nothing
        changes = _collect_asset_objective_changes(locals())

        # If no folder specified, try to get the default folder
        if not folder_id and GLOBAL_FOLDER_ID:
            folder_id = GLOBAL_FOLDER_ID

        # Resolve folder name to ID if needed
        if folder_id:
            folder_id = resolve_folder_id(folder_id)

        payload = {
            "name": name,
            "description": description,
            "type": asset_type,
        }

        if folder_id:
            payload["folder"] = folder_id

        if owner is not None:
            payload["owner"] = resolve_actor_ids(owner)
        if parent_assets is not None:
            payload["parent_assets"] = [resolve_asset_id(p) for p in parent_assets]

        payload.update(_build_asset_objectives(changes))

        res = make_post_request("/assets/", payload)

        if res.status_code == 201:
            asset = res.json()
            return f"Created asset: {asset.get('name')} (ID: {asset.get('id')})" + (
                _ignored_fields_warning(changes, asset_type)
            )
        else:
            return f"Error creating asset: {res.status_code} - {res.text}"
    except Exception as e:
        return f"Error in create_asset: {str(e)}"


async def create_threat(
    name: str,
    description: str = "",
    provider: str = "",
    ref_id: str = "",
    folder_id: str = None,
) -> str:
    """Create threat in folder

    Args:
        name: Threat name
        description: Description
        provider: Provider/source (e.g. "MITRE ATT&CK")
        ref_id: Reference ID
        folder_id: Folder ID/name
    """
    try:
        # If no folder specified, try to get the default folder
        if not folder_id and GLOBAL_FOLDER_ID:
            folder_id = GLOBAL_FOLDER_ID

        # Resolve folder name to ID if needed
        if folder_id:
            folder_id = resolve_folder_id(folder_id)

        payload = {
            "name": name,
            "description": description,
        }

        if provider:
            payload["provider"] = provider

        if ref_id:
            payload["ref_id"] = ref_id

        if folder_id:
            payload["folder"] = folder_id

        res = make_post_request("/threats/", payload)

        if res.status_code == 201:
            threat = res.json()
            return f"Created threat: {threat.get('name')} (ID: {threat.get('id')})"
        else:
            return f"Error creating threat: {res.status_code} - {res.text}"
    except Exception as e:
        return f"Error in create_threat: {str(e)}"


APPLIED_CONTROL_STATUSES = [
    "to_do",
    "in_progress",
    "on_hold",
    "active",
    "degraded",
    "deprecated",
    "--",
]
# Values the tool used to advertise, which the backend rejects
LEGACY_APPLIED_CONTROL_STATUSES = {"planned": "to_do", "inactive": "deprecated"}


def _normalize_applied_control_status(status: str) -> str:
    status = LEGACY_APPLIED_CONTROL_STATUSES.get(status, status)
    if status not in APPLIED_CONTROL_STATUSES:
        raise ValueError(
            f"Invalid status. Must be one of: {', '.join(APPLIED_CONTROL_STATUSES)}"
        )
    return status


async def create_applied_control(
    name: str,
    description: str = "",
    eta: str = None,
    folder_id: str = None,
    category: str = "technical",
    status: str = None,
    reference_control: str = None,
    assets: list[str] = None,
    owner: list[str] = None,
    priority: int = None,
    ref_id: str = None,
    csf_function: str = None,
) -> str:
    """Create applied control (security measure)

    Args:
        name: Control name
        description: Description
        eta: Completion date YYYY-MM-DD
        folder_id: Folder ID/name
        category: policy | process | technical | physical | procedure
        status: to_do | in_progress | on_hold | active | degraded | deprecated | --
            (omitted = backend default "--"; legacy planned -> to_do, inactive -> deprecated)
        reference_control: Reference control UUID, URN, ref_id (e.g. "POL.AI") or name
        assets: List of asset IDs/names
        owner: List of owners as actor UUIDs, emails or names (users, teams, entities)
        priority: 1-4 (1=P1, 4=P4)
        ref_id: Reference ID
        csf_function: identify | protect | detect | respond | recover | govern
    """
    try:
        if not folder_id and GLOBAL_FOLDER_ID:
            folder_id = GLOBAL_FOLDER_ID

        # Resolve folder name to ID if needed
        if folder_id:
            folder_id = resolve_folder_id(folder_id)

        payload = {
            "name": name,
            "description": description,
            "category": category,
        }

        if status is not None:
            payload["status"] = _normalize_applied_control_status(status)

        if folder_id:
            payload["folder"] = folder_id

        if eta:
            payload["eta"] = eta

        if reference_control is not None:
            payload["reference_control"] = resolve_reference_control_id(
                reference_control
            )
        if assets is not None:
            payload["assets"] = [
                resolve_asset_id(asset, folder_id=folder_id) for asset in assets
            ]
        if owner is not None:
            payload["owner"] = resolve_actor_ids(owner)
        if priority is not None:
            payload["priority"] = priority
        if ref_id is not None:
            payload["ref_id"] = ref_id
        if csf_function is not None:
            payload["csf_function"] = csf_function

        res = make_post_request("/applied-controls/", payload)

        if res.status_code == 201:
            control = res.json()
            return f"Created applied control: {control.get('name')} (ID: {control.get('id')})"
        else:
            return f"Error creating applied control: {res.status_code} - {res.text}"
    except Exception as e:
        return f"Error in create_applied_control: {str(e)}"


async def create_risk_assessment(
    name: str,
    risk_matrix_id: str = None,
    perimeter_id: str = None,
    description: str = "",
    version: str = "1.0",
    status: str = "planned",
    folder_id: str = None,
    ebios_rm_study_id: str = None,
    risk_tolerance: NumberOrText = None,
    language: str = None,
) -> str:
    """Create risk assessment with risk matrix and perimeter

    Args:
        name: Assessment name
        risk_matrix_id: Risk matrix ID/name. Optional with ebios_rm_study_id,
            which supplies the study's own matrix
        perimeter_id: Perimeter ID/name (required)
        description: Description
        version: Version string
        status: planned | in_progress | in_review | done | deprecated
        folder_id: Folder ID/name (inherits from perimeter if not set)
        ebios_rm_study_id: EBIOS RM study ID/name to attach it to (workshop 5).
            Generates one risk scenario per selected operational scenario.
            Refuses if the study already has one; sync that instead.
        risk_tolerance: Risk level index of the matrix (-1 = unset), or a risk
            level name/abbreviation (e.g. "High") resolved against the matrix
        language: Two-letter language code (e.g. "fr", "en", "de") of the text
            generated from the study. Defaults to the user's preferred language
    """
    try:
        if ebios_rm_study_id:
            ebios_rm_study_id = resolve_ebios_rm_study_id(ebios_rm_study_id)
            if not risk_matrix_id:
                # the study's scales are what the generated scenarios are scored on
                study = make_get_request(f"/ebios-rm/studies/{ebios_rm_study_id}/")
                if study.status_code == 200:
                    matrix = study.json().get("risk_matrix")
                    risk_matrix_id = (
                        matrix.get("id") if isinstance(matrix, dict) else matrix
                    )

        if ebios_rm_study_id:
            # creating a second one silently detaches the first, so send the
            # caller down the same path the workshop-5 page takes
            existing = make_get_request(
                "/risk-assessments/", params={"ebios_rm_study": ebios_rm_study_id}
            )
            if existing.status_code == 200:
                rows = existing.json().get("results", [])
                if rows:
                    cur = rows[0]
                    label = cur.get("str") or cur.get("name") or cur.get("id")
                    return error_response(
                        "Study already has a risk assessment",
                        f"'{label}' (ID: {cur.get('id')}) is already linked to this "
                        "EBIOS RM study. Creating another would detach it.",
                        "Call sync_risk_assessment_from_ebios_rm with that ID to "
                        "refresh it from the study, or delete it first to start over.",
                        retry_allowed=False,
                    )

        if not risk_matrix_id:
            return error_response(
                "Missing risk matrix",
                "risk_matrix_id is required unless ebios_rm_study_id supplies one.",
                "Pass risk_matrix_id, or an ebios_rm_study_id whose study has a matrix.",
                retry_allowed=True,
            )

        # Resolve risk matrix name to ID if needed
        risk_matrix_id = resolve_risk_matrix_id(risk_matrix_id)

        # Resolve perimeter name to ID if needed
        perimeter_id = resolve_perimeter_id(perimeter_id)

        # Resolve folder name to ID if needed (optional)
        if folder_id:
            folder_id = resolve_folder_id(folder_id)
        elif GLOBAL_FOLDER_ID:
            folder_id = GLOBAL_FOLDER_ID

        payload = {
            "name": name,
            "risk_matrix": risk_matrix_id,
            "perimeter": perimeter_id,
            "description": description,
            "version": version,
            "status": status,
        }

        # Folder is optional - if not provided, it inherits from perimeter
        if folder_id:
            payload["folder"] = folder_id

        if ebios_rm_study_id:
            payload["ebios_rm_study"] = ebios_rm_study_id

        if risk_tolerance is not None:
            payload["risk_tolerance"] = resolve_risk_level_index(
                risk_tolerance, risk_matrix_id
            )

        res = make_post_request("/risk-assessments/", payload, language=language)

        if res.status_code == 201:
            assessment = res.json()
            result = f"Created risk assessment: {assessment.get('name')} (ID: {assessment.get('id')})"
            return success_response(
                result,
                "create_risk_assessment",
                "Risk assessment created successfully. You can now create risk scenarios for this assessment",
            )
        else:
            return http_error_response(res.status_code, res.text)
    except Exception as e:
        return error_response(
            "Internal Error",
            str(e),
            "Report this error to the user",
            retry_allowed=False,
        )


async def create_risk_scenario(
    name: str,
    description: str = "",
    risk_assessment_id: str = None,
    folder_id: str = None,
    current_proba: int = None,
    current_impact: int = None,
    assets: list[str] = None,
    threats: list[str] = None,
    threat_library: str = None,
    applied_controls: list[str] = None,
    existing_applied_controls: list[str] = None,
    qualifications: list[str] = None,
    owner: list[str] = None,
    inherent_proba: int = None,
    inherent_impact: int = None,
    residual_proba: int = None,
    residual_impact: int = None,
    treatment: str = None,
    ref_id: str = None,
    justification: str = None,
) -> str:
    """Create risk scenario with linked assets/threats/controls

    Args:
        name: Scenario name
        description: Description
        risk_assessment_id: Risk assessment ID/name
        folder_id: Folder ID/name
        current_proba: Probability 0-4 (0=very low, 4=very high)
        current_impact: Impact 0-4 (0=very low, 4=very high)
        assets: List of asset IDs/names
        threats: List of threat IDs/names
        threat_library: Library URN to filter threats (e.g. "urn:intuitem:risk:library:intuitem-common-catalog")
        applied_controls: List of planned control IDs/names
        existing_applied_controls: List of existing control IDs/names
        qualifications: List of qualifications: letters C/I/A(D)/T(P)
            (confidentiality/integrity/availability/proof), names or UUIDs
        owner: List of owners as actor UUIDs, emails or names
        inherent_proba: Inherent probability index (from risk matrix)
        inherent_impact: Inherent impact index (from risk matrix)
        residual_proba: Residual probability index (from risk matrix)
        residual_impact: Residual impact index (from risk matrix)
        treatment: open | mitigate | accept | avoid | transfer | cancelled
        ref_id: Reference ID
        justification: Justification text
    """
    try:
        from ..resolvers import resolve_asset_id, resolve_applied_control_id

        if not folder_id and GLOBAL_FOLDER_ID:
            folder_id = GLOBAL_FOLDER_ID

        # Resolve folder name to ID if needed
        if folder_id:
            folder_id = resolve_folder_id(folder_id)

        # Resolve risk assessment name to ID if needed
        if risk_assessment_id:
            risk_assessment_id = resolve_risk_assessment_id(risk_assessment_id)

        payload = {
            "name": name,
            "description": description,
        }

        if folder_id:
            payload["folder"] = folder_id

        if risk_assessment_id:
            payload["risk_assessment"] = risk_assessment_id

        if current_proba is not None:
            payload["current_proba"] = current_proba

        if current_impact is not None:
            payload["current_impact"] = current_impact

        for field, value in (
            ("inherent_proba", inherent_proba),
            ("inherent_impact", inherent_impact),
            ("residual_proba", residual_proba),
            ("residual_impact", residual_impact),
            ("treatment", treatment),
            ("ref_id", ref_id),
            ("justification", justification),
        ):
            if value is not None:
                payload[field] = value

        if qualifications is not None:
            payload["qualifications"] = resolve_qualification_ids(qualifications)

        if owner is not None:
            payload["owner"] = resolve_actor_ids(owner)

        # Resolve asset names to IDs if provided (pass folder_id to scope lookup)
        if assets:
            resolved_assets = []
            for asset in assets:
                resolved_asset_id = resolve_asset_id(asset, folder_id=folder_id)
                resolved_assets.append(resolved_asset_id)
            payload["assets"] = resolved_assets

        # Resolve threat names to IDs if provided (pass folder_id to scope lookup for custom threats)
        if threats:
            from ..resolvers import resolve_threat_id

            resolved_threats = []
            for threat in threats:
                resolved_threat_id = resolve_threat_id(
                    threat, library=threat_library, folder_id=folder_id
                )
                resolved_threats.append(resolved_threat_id)
            payload["threats"] = resolved_threats

        # Resolve new/planned applied control names to IDs if provided (pass folder_id to scope lookup)
        if applied_controls:
            resolved_controls = []
            for control in applied_controls:
                resolved_control_id = resolve_applied_control_id(
                    control, folder_id=folder_id
                )
                resolved_controls.append(resolved_control_id)
            payload["applied_controls"] = resolved_controls

        # Resolve existing applied control names to IDs if provided (pass folder_id to scope lookup)
        if existing_applied_controls:
            resolved_existing_controls = []
            for control in existing_applied_controls:
                resolved_control_id = resolve_applied_control_id(
                    control, folder_id=folder_id
                )
                resolved_existing_controls.append(resolved_control_id)
            payload["existing_applied_controls"] = resolved_existing_controls

        res = make_post_request("/risk-scenarios/", payload)

        if res.status_code == 201:
            scenario = res.json()
            message = f"Created Risk scenario: {scenario.get('name')} (ID: {scenario.get('id')})"
            if assets:
                message += f"\n   Linked to {len(assets)} asset(s)"
            if threats:
                message += f"\n   Linked to {len(threats)} threat(s)"
            if applied_controls:
                message += (
                    f"\n   Linked to {len(applied_controls)} new/planned control(s)"
                )
            if existing_applied_controls:
                message += f"\n   Linked to {len(existing_applied_controls)} existing control(s)"
            return success_response(
                message,
                "create_risk_scenario",
                "Risk scenario created successfully. You can now update risk ratings or add more scenarios",
            )
        else:
            return http_error_response(res.status_code, res.text)
    except Exception as e:
        return error_response(
            "Internal Error",
            str(e),
            "Report this error to the user",
            retry_allowed=False,
        )


async def sync_risk_assessment_from_ebios_rm(
    risk_assessment_id: str, language: str = None
) -> str:
    """Refresh a risk assessment from its linked EBIOS RM study (workshop 5)

    Use this instead of creating a second assessment for the same study.
    Scenarios are updated, created, or archived to match the study's current
    selected objects.

    Args:
        risk_assessment_id: Risk assessment ID/name linked to an EBIOS RM study
        language: Two-letter language code (e.g. "fr", "en", "de") of the
            regenerated scenario descriptions. Defaults to the user's preferred
            language
    """
    try:
        risk_assessment_id = resolve_risk_assessment_id(risk_assessment_id)
        res = make_post_request(
            f"/risk-assessments/{risk_assessment_id}/sync_from_ebios_rm/",
            {},
            language=language,
        )
        if res.status_code != 200:
            return http_error_response(res.status_code, res.text)

        data = res.json()
        result = (
            f"Synchronized from EBIOS RM: {data.get('updated', 0)} updated, "
            f"{data.get('created', 0)} created, {data.get('archived', 0)} archived"
        )
        return success_response(
            result,
            "sync_risk_assessment_from_ebios_rm",
            "Use get_risk_scenarios with this assessment to see the current scenarios.",
        )
    except Exception as e:
        return error_response(
            "Internal Error",
            str(e),
            "Report this error to the user",
            retry_allowed=False,
        )


async def create_business_impact_analysis(
    name: str,
    risk_matrix_id: str,
    perimeter_id: str,
    description: str = "",
    version: str = "1.0",
    status: str = "planned",
    folder_id: str = None,
) -> str:
    """Create Business Impact Analysis (BIA)

    Args:
        name: BIA name
        risk_matrix_id: Risk matrix ID/name (required)
        perimeter_id: Perimeter ID/name (required)
        description: Description
        version: Version string
        status: planned | in_progress | in_review | done | deprecated
        folder_id: Folder ID/name (inherits from perimeter if not set)
    """
    try:
        # Resolve risk matrix name to ID if needed
        risk_matrix_id = resolve_risk_matrix_id(risk_matrix_id)

        # Resolve perimeter name to ID if needed
        perimeter_id = resolve_perimeter_id(perimeter_id)

        # Resolve folder name to ID if needed (optional)
        if folder_id:
            folder_id = resolve_folder_id(folder_id)
        elif GLOBAL_FOLDER_ID:
            folder_id = GLOBAL_FOLDER_ID

        payload = {
            "name": name,
            "risk_matrix": risk_matrix_id,
            "perimeter": perimeter_id,
            "description": description,
            "version": version,
            "status": status,
        }

        # Folder is optional - if not provided, it inherits from perimeter
        if folder_id:
            payload["folder"] = folder_id

        res = make_post_request("/resilience/business-impact-analysis/", payload)

        if res.status_code == 201:
            bia = res.json()
            return f"Created Business Impact Analysis: {bia.get('name')} (ID: {bia.get('id')})"
        else:
            return f"Error creating Business Impact Analysis: {res.status_code} - {res.text}"
    except Exception as e:
        return f"Error in create_business_impact_analysis: {str(e)}"


async def create_compliance_assessment(
    name: str,
    framework_id: str,
    perimeter_id: str,
    description: str = "",
    version: str = "1.0",
    status: str = "planned",
    folder_id: str = None,
) -> str:
    """Create compliance assessment (audit) for framework

    Args:
        name: Assessment name
        framework_id: Framework ID/URN/name (e.g. "ISO 27001")
        perimeter_id: Perimeter ID/name
        description: Description
        version: Version string
        status: planned | in_progress | in_review | done | deprecated
        folder_id: Folder ID/name (inherits from perimeter if not set)
    """
    try:
        # Resolve framework name/URN to ID if needed
        framework_id = resolve_framework_id(framework_id)

        # Resolve perimeter name to ID if needed
        perimeter_id = resolve_perimeter_id(perimeter_id)

        # Resolve folder name to ID if needed (optional)
        if folder_id:
            folder_id = resolve_folder_id(folder_id)
        elif GLOBAL_FOLDER_ID:
            folder_id = GLOBAL_FOLDER_ID

        payload = {
            "name": name,
            "framework": framework_id,
            "perimeter": perimeter_id,
            "description": description,
            "version": version,
            "status": status,
        }

        # Folder is optional - if not provided, it inherits from perimeter
        if folder_id:
            payload["folder"] = folder_id

        res = make_post_request("/compliance-assessments/", payload)

        if res.status_code == 201:
            assessment = res.json()
            return f"Created Compliance assessment: {assessment.get('name')} (ID: {assessment.get('id')})"
        else:
            return (
                f"Error creating compliance assessment: {res.status_code} - {res.text}"
            )
    except Exception as e:
        return f"Error in create_compliance_assessment: {str(e)}"


async def create_quantitative_risk_study(
    name: str,
    description: str = "",
    status: str = "planned",
    distribution_model: str = "lognormal_ci90",
    loss_threshold: float = None,
    risk_tolerance_point1_probability: float = None,
    risk_tolerance_point1_acceptable_loss: float = None,
    risk_tolerance_point2_probability: float = None,
    risk_tolerance_point2_acceptable_loss: float = None,
    folder_id: str = None,
) -> str:
    """Create quantitative risk study with risk tolerance curve (2 points define appetite curve)

    Args:
        name: Study name
        description: Description
        status: planned | in_progress | in_review | done | deprecated
        distribution_model: Distribution model (default: lognormal_ci90)
        loss_threshold: Loss threshold (monetary)
        risk_tolerance_point1_probability: Point1 probability (0.0-1.0, e.g. 0.01=1%)
        risk_tolerance_point1_acceptable_loss: Point1 acceptable loss (monetary)
        risk_tolerance_point2_probability: Point2 probability (0.0-1.0, e.g. 0.001=0.1%)
        risk_tolerance_point2_acceptable_loss: Point2 acceptable loss (monetary)
        folder_id: Folder ID/name
    """
    try:
        if not folder_id and GLOBAL_FOLDER_ID:
            folder_id = GLOBAL_FOLDER_ID

        # Resolve folder name to ID if needed
        if folder_id:
            folder_id = resolve_folder_id(folder_id)

        payload = {
            "name": name,
            "description": description,
            "status": status,
            "distribution_model": distribution_model,
        }

        if folder_id:
            payload["folder"] = folder_id

        if loss_threshold is not None:
            payload["loss_threshold"] = loss_threshold

        # Build risk_tolerance object if points are provided
        if any(
            [
                risk_tolerance_point1_probability is not None,
                risk_tolerance_point1_acceptable_loss is not None,
                risk_tolerance_point2_probability is not None,
                risk_tolerance_point2_acceptable_loss is not None,
            ]
        ):
            risk_tolerance = {"points": {}}

            # Add point1 if any of its values are provided
            if (
                risk_tolerance_point1_probability is not None
                or risk_tolerance_point1_acceptable_loss is not None
            ):
                risk_tolerance["points"]["point1"] = {}
                if risk_tolerance_point1_probability is not None:
                    risk_tolerance["points"]["point1"]["probability"] = (
                        risk_tolerance_point1_probability
                    )
                if risk_tolerance_point1_acceptable_loss is not None:
                    risk_tolerance["points"]["point1"]["acceptable_loss"] = (
                        risk_tolerance_point1_acceptable_loss
                    )

            # Add point2 if any of its values are provided
            if (
                risk_tolerance_point2_probability is not None
                or risk_tolerance_point2_acceptable_loss is not None
            ):
                risk_tolerance["points"]["point2"] = {}
                if risk_tolerance_point2_probability is not None:
                    risk_tolerance["points"]["point2"]["probability"] = (
                        risk_tolerance_point2_probability
                    )
                if risk_tolerance_point2_acceptable_loss is not None:
                    risk_tolerance["points"]["point2"]["acceptable_loss"] = (
                        risk_tolerance_point2_acceptable_loss
                    )

            payload["risk_tolerance"] = risk_tolerance

        res = make_post_request("/crq/quantitative-risk-studies/", payload)

        if res.status_code == 201:
            study = res.json()
            return f"Created Quantitative risk study: {study.get('name')} (ID: {study.get('id')})"
        else:
            return f"Error creating quantitative risk study: {res.status_code} - {res.text}"
    except Exception as e:
        return f"Error in create_quantitative_risk_study: {str(e)}"


async def create_quantitative_risk_scenario(
    name: str,
    quantitative_risk_study_id: str,
    description: str = "",
    status: str = "draft",
    priority: int = None,
    folder_id: str = None,
    assets: list[str] = None,
    threats: list[str] = None,
    threat_library: str = None,
) -> str:
    """Create quantitative risk scenario in study

    Args:
        name: Scenario name
        quantitative_risk_study_id: Study ID/name (required)
        description: Description
        status: draft | open | mitigate | accept | transfer
        priority: Priority 1-4 (1=P1, 4=P4)
        folder_id: Folder ID/name
        assets: List of asset IDs/names
        threats: List of threat IDs/names
        threat_library: Library URN to filter threats (e.g. "urn:intuitem:risk:library:intuitem-common-catalog")
    """
    try:
        from ..resolvers import resolve_id_or_name, resolve_asset_id

        if not folder_id and GLOBAL_FOLDER_ID:
            folder_id = GLOBAL_FOLDER_ID

        # Resolve folder name to ID if needed
        if folder_id:
            folder_id = resolve_folder_id(folder_id)

        # Resolve study name to ID if needed
        study_id = resolve_id_or_name(
            quantitative_risk_study_id, "/crq/quantitative-risk-studies/"
        )

        payload = {
            "name": name,
            "quantitative_risk_study": study_id,
            "description": description,
            "status": status,
        }

        if folder_id:
            payload["folder"] = folder_id

        if priority is not None:
            payload["priority"] = priority

        # Resolve asset names to IDs if provided (pass folder_id to scope lookup)
        if assets:
            resolved_assets = []
            for asset in assets:
                resolved_asset_id = resolve_asset_id(asset, folder_id=folder_id)
                resolved_assets.append(resolved_asset_id)
            payload["assets"] = resolved_assets

        # Resolve threat names to IDs if provided (pass folder_id to scope lookup for custom threats)
        if threats:
            from ..resolvers import resolve_threat_id

            resolved_threats = []
            for threat in threats:
                resolved_threat_id = resolve_threat_id(
                    threat, library=threat_library, folder_id=folder_id
                )
                resolved_threats.append(resolved_threat_id)
            payload["threats"] = resolved_threats

        res = make_post_request("/crq/quantitative-risk-scenarios/", payload)

        if res.status_code == 201:
            scenario = res.json()
            message = f"Created Quantitative risk scenario: {scenario.get('name')} (ID: {scenario.get('id')})"
            if assets:
                message += f"\n   Linked to {len(assets)} asset(s)"
            if threats:
                message += f"\n   Linked to {len(threats)} threat(s)"
            return message
        else:
            return f"Error creating quantitative risk scenario: {res.status_code} - {res.text}"
    except Exception as e:
        return f"Error in create_quantitative_risk_scenario: {str(e)}"


async def create_quantitative_risk_hypothesis(
    name: str,
    quantitative_risk_scenario_id: str,
    risk_stage: str = "current",
    description: str = "",
    probability: float = None,
    impact_lb: float = None,
    impact_ub: float = None,
    impact_distribution: str = "LOGNORMAL-CI90",
    folder_id: str = None,
    existing_applied_controls: list[str] = None,
    added_applied_controls: list[str] = None,
) -> str:
    """Create quantitative risk hypothesis for scenario

    Args:
        name: Hypothesis name
        quantitative_risk_scenario_id: Scenario ID/name (required)
        risk_stage: inherent | current | residual
        description: Description
        probability: Probability 0.0-1.0
        impact_lb: Impact lower bound
        impact_ub: Impact upper bound
        impact_distribution: Distribution model (default: LOGNORMAL-CI90)
        folder_id: Folder ID/name
        existing_applied_controls: List of existing control IDs/names
        added_applied_controls: List of added control IDs/names
    """
    try:
        from ..resolvers import resolve_id_or_name, resolve_applied_control_id

        if not folder_id and GLOBAL_FOLDER_ID:
            folder_id = GLOBAL_FOLDER_ID

        # Resolve folder name to ID if needed
        if folder_id:
            folder_id = resolve_folder_id(folder_id)

        # Resolve scenario name to ID if needed
        scenario_id = resolve_id_or_name(
            quantitative_risk_scenario_id, "/crq/quantitative-risk-scenarios/"
        )

        payload = {
            "name": name,
            "quantitative_risk_scenario": scenario_id,
            "risk_stage": risk_stage,
            "description": description,
        }

        # Build parameters dict if probability and impact are provided
        if probability is not None or (impact_lb is not None and impact_ub is not None):
            parameters = {}

            if probability is not None:
                parameters["probability"] = probability

            if impact_lb is not None and impact_ub is not None:
                parameters["impact"] = {
                    "lb": impact_lb,
                    "ub": impact_ub,
                    "distribution": impact_distribution,
                }

            payload["parameters"] = parameters

        if folder_id:
            payload["folder"] = folder_id

        # Resolve existing applied control names to IDs if provided (pass folder_id to scope lookup)
        if existing_applied_controls:
            resolved_existing = []
            for control in existing_applied_controls:
                resolved_control_id = resolve_applied_control_id(
                    control, folder_id=folder_id
                )
                resolved_existing.append(resolved_control_id)
            payload["existing_applied_controls"] = resolved_existing

        # Resolve added applied control names to IDs if provided (pass folder_id to scope lookup)
        if added_applied_controls:
            resolved_added = []
            for control in added_applied_controls:
                resolved_control_id = resolve_applied_control_id(
                    control, folder_id=folder_id
                )
                resolved_added.append(resolved_control_id)
            payload["added_applied_controls"] = resolved_added

        res = make_post_request("/crq/quantitative-risk-hypotheses/", payload)

        if res.status_code == 201:
            hypothesis = res.json()
            message = f"Created Quantitative risk hypothesis: {hypothesis.get('name')} (ID: {hypothesis.get('id')})"
            if existing_applied_controls:
                message += f"\n   Linked to {len(existing_applied_controls)} existing control(s)"
            if added_applied_controls:
                message += (
                    f"\n   Linked to {len(added_applied_controls)} added control(s)"
                )
            return message
        else:
            return f"Error creating quantitative risk hypothesis: {res.status_code} - {res.text}"
    except Exception as e:
        return f"Error in create_quantitative_risk_hypothesis: {str(e)}"


async def refresh_quantitative_risk_study_simulations(study_id: str) -> str:
    """Refresh all Monte Carlo simulations (hypotheses, portfolio, risk tolerance). May take time

    Args:
        study_id: Study ID/name
    """
    try:
        from ..resolvers import resolve_id_or_name

        # Resolve study name to ID if needed
        resolved_study_id = resolve_id_or_name(
            study_id, "/crq/quantitative-risk-studies/"
        )

        # Call the retrigger-all-simulations endpoint
        res = make_post_request(
            f"/crq/quantitative-risk-studies/{resolved_study_id}/retrigger-all-simulations/",
            {},
        )

        if res.status_code == 200:
            result = res.json()

            # Extract summary information
            success = result.get("success", False)
            message = result.get("message", "")
            sim_results = result.get("simulation_results", {})

            hypothesis_sims = sim_results.get("hypothesis_simulations", {})
            successful_count = len(
                [h for h in hypothesis_sims.values() if h.get("success")]
            )
            failed_sims = sim_results.get("failed_simulations", [])

            response = f"Simulation refresh completed for study {study_id}\n"
            response += f"Hypothesis simulations: {successful_count} successful"
            if failed_sims:
                response += f", {len(failed_sims)} failed"
            response += f"\nPortfolio: {'yes' if sim_results.get('portfolio_generated') else 'no'}"
            response += f"\nRisk tolerance: {'yes' if sim_results.get('risk_tolerance_generated') else 'no'}"
            return response
        else:
            return f"Error refreshing simulations: {res.status_code} - {res.text}"
    except Exception as e:
        return f"Error in refresh_quantitative_risk_study_simulations: {str(e)}"


SCHEDULE_FREQUENCIES = ["DAILY", "WEEKLY", "MONTHLY", "YEARLY"]
SCHEDULE_OVERDUE_BEHAVIORS = ["DELAY_NEXT", "NO_IMPACT"]


def _build_schedule(
    frequency=None,
    interval=None,
    days_of_week=None,
    weeks_of_month=None,
    months_of_year=None,
    end_date=None,
    occurrences=None,
    overdue_behavior=None,
):
    """Build a TaskTemplate.schedule object from individual fields.

    Mirrors the backend's SCHEDULE_JSONSCHEMA (interval/frequency required
    together, everything else optional). Returns (schedule_dict, error) -
    schedule_dict is None when no schedule_* field was given at all, and
    error is a user-facing message when the given fields are invalid.
    """
    given = any(
        v is not None
        for v in (
            frequency,
            interval,
            days_of_week,
            weeks_of_month,
            months_of_year,
            end_date,
            occurrences,
            overdue_behavior,
        )
    )
    if not given:
        return None, None

    if frequency is None or interval is None:
        return (
            None,
            "Error: schedule_frequency and schedule_interval are both required "
            "to set a schedule",
        )
    if frequency not in SCHEDULE_FREQUENCIES:
        return (
            None,
            f"Error: Invalid schedule_frequency '{frequency}'. Must be one of: "
            f"{', '.join(SCHEDULE_FREQUENCIES)}",
        )
    if (
        overdue_behavior is not None
        and overdue_behavior not in SCHEDULE_OVERDUE_BEHAVIORS
    ):
        return (
            None,
            f"Error: Invalid schedule_overdue_behavior '{overdue_behavior}'. "
            f"Must be one of: {', '.join(SCHEDULE_OVERDUE_BEHAVIORS)}",
        )

    if months_of_year is not None and frequency != "YEARLY":
        return (
            None,
            "Error: schedule_months_of_year only applies to schedule_frequency YEARLY",
        )

    schedule = {"interval": interval, "frequency": frequency}
    if days_of_week is not None:
        schedule["days_of_week"] = days_of_week
    if weeks_of_month is not None:
        schedule["weeks_of_month"] = weeks_of_month
    if months_of_year is not None:
        schedule["months_of_year"] = months_of_year
    if end_date is not None:
        schedule["end_date"] = end_date
    if occurrences is not None:
        schedule["occurrences"] = occurrences
    if overdue_behavior is not None:
        schedule["overdue_behavior"] = overdue_behavior
    return schedule, None


async def create_task_template(
    name: str,
    folder_id: str,
    description: str = None,
    status: str = None,
    observation: str = None,
    evidences: list[str] = None,
    task_date: str = None,
    is_recurrent: bool = None,
    ref_id: str = None,
    schedule_frequency: str = None,
    schedule_interval: int = None,
    schedule_days_of_week: list[int] = None,
    schedule_weeks_of_month: list[int] = None,
    schedule_months_of_year: list[int] = None,
    schedule_end_date: str = None,
    schedule_occurrences: int = None,
    schedule_overdue_behavior: str = None,
    enabled: bool = True,
    link: str = None,
    assigned_to: list[str] = None,
    assets: list[str] = None,
    vulnerabilities: list[str] = None,
    applied_controls: list[str] = None,
    compliance_assessments: list[str] = None,
    risk_assessments: list[str] = None,
    findings_assessment: list[str] = None,
) -> str:
    """Create task template

    A task template is either a single occurrence (give task_date) or a
    recurring one (give the schedule_* fields): setting any schedule_* field
    makes the template recurrent automatically unless is_recurrent is passed
    explicitly.

    Args:
        name: Task template name (required)
        folder_id: Folder ID/name (required)
        description: Description
        status: Status
        observation: Observation text
        evidences: Array of evidence UUIDs
        task_date: Task date (YYYY-MM-DD)
        is_recurrent: Recurrent flag (defaults to True when a schedule is
            given, False otherwise)
        ref_id: Reference ID
        schedule_frequency: DAILY | WEEKLY | MONTHLY | YEARLY (required to set
            a schedule)
        schedule_interval: Number of periods between occurrences, e.g. 2 for
            "every 2 weeks" (required to set a schedule)
        schedule_days_of_week: Days of the week the task repeats on (Monday=1
            .. Sunday=7)
        schedule_weeks_of_month: Which week(s) of the month, for a given
            weekday (1=first .. 4=fourth, -1=last)
        schedule_months_of_year: Months of the year (1=January .. 12=December),
            YEARLY only
        schedule_end_date: Date the recurrence ends (YYYY-MM-DD)
        schedule_occurrences: Number of occurrences before the recurrence stops
        schedule_overdue_behavior: DELAY_NEXT | NO_IMPACT (default NO_IMPACT)
        enabled: Enabled flag
        link: Link to evidence (e.g. Jira ticket)
        assigned_to: List of assignees as actor UUIDs, emails or names
        assets: List of asset IDs/names
        vulnerabilities: List of vulnerability IDs/names
        applied_controls: List of applied control IDs/names
        compliance_assessments: Array of compliance assessment UUIDs
        risk_assessments: Array of risk assessment UUIDs
        findings_assessment: Array of finding assessment UUIDs
    """
    try:
        # Resolve folder name to ID if needed
        folder_id = resolve_folder_id(folder_id)

        schedule, schedule_error = _build_schedule(
            schedule_frequency,
            schedule_interval,
            schedule_days_of_week,
            schedule_weeks_of_month,
            schedule_months_of_year,
            schedule_end_date,
            schedule_occurrences,
            schedule_overdue_behavior,
        )
        if schedule_error:
            return schedule_error

        if is_recurrent is None:
            is_recurrent = schedule is not None

        payload = {
            "name": name,
            "folder": folder_id,
            "is_recurrent": is_recurrent,
            "enabled": enabled,
        }

        # Add optional fields if provided
        if description is not None:
            payload["description"] = description
        if status is not None:
            valid_statuses = ["pending", "in_progress", "cancelled", "completed"]
            if status not in valid_statuses:
                return f"Error: Invalid status '{status}'. Must be one of: {', '.join(valid_statuses)}"
            payload["status"] = status
        if observation is not None:
            payload["observation"] = observation
        if evidences is not None:
            payload["evidences"] = evidences
        if task_date is not None:
            payload["task_date"] = task_date
        if ref_id is not None:
            payload["ref_id"] = ref_id
        if schedule is not None:
            payload["schedule"] = schedule
        if link is not None:
            payload["link"] = link
        if assigned_to is not None:
            payload["assigned_to"] = resolve_actor_ids(assigned_to)
        if assets is not None:
            payload["assets"] = [
                resolve_asset_id(asset, folder_id=folder_id) for asset in assets
            ]
        if applied_controls is not None:
            resolved_controls = []
            for control in applied_controls:
                resolved_control_id = resolve_applied_control_id(
                    control, folder_id=folder_id
                )
                resolved_controls.append(resolved_control_id)
            payload["applied_controls"] = resolved_controls
        if compliance_assessments is not None:
            payload["compliance_assessments"] = compliance_assessments
        if risk_assessments is not None:
            payload["risk_assessments"] = risk_assessments
        if findings_assessment is not None:
            payload["findings_assessment"] = findings_assessment

        if vulnerabilities:
            payload["vulnerabilities"] = [
                resolve_vulnerability_id(v) for v in vulnerabilities
            ]

        res = make_post_request("/task-templates/", payload)

        if res.status_code == 201:
            task = res.json()
            return f"Created task template: {task.get('name')} (ID: {task.get('id')})"
        else:
            return f"Error creating task template: {res.status_code} - {res.text}"
    except Exception as e:
        return f"Error in create_task_template: {str(e)}"


async def create_vulnerability(
    name: str,
    description: str = None,
    observation: str = None,
    owner: list[str] = None,
    ref_id: str = None,
    status: str = "--",
    severity: int = -1,
    folder_id: str = None,
    filtering_labels: list[str] = None,
    applied_controls: list[str] = None,
    assets: list[str] = None,
    security_exceptions: list[str] = None,
    evidences: list[str] = None,
    incidents: list[str] = None,
    task_templates: list[str] = None,
    security_advisories: list[str] = None,
    detected_at: str = None,
    published_date: str = None,
    due_date: str = None,
    eta: str = None,
    remediated_at: str = None,
) -> str:
    """Create a new vulnerability

    Args:
        name: Vulnerability name (required)
        description: Description
        observation: How the vulnerability is handled (markdown)
        owner: List of owners as actor UUIDs, emails or names (users, teams, entities)
        ref_id: Reference ID (e.g. CVE identifier)
        status: -- | potential | exploitable | mitigated | fixed | not_exploitable | unaffected
        severity: -1 (undefined) | 0 (info) | 1 (low) | 2 (medium) | 3 (high) | 4 (critical)
        folder_id: Folder ID/name
        filtering_labels: List of label UUIDs
        applied_controls: List of applied control IDs/names
        assets: List of asset IDs/names
        security_exceptions: List of security exception UUIDs
        evidences: List of evidence IDs/names
        incidents: List of incident IDs/names
        task_templates: List of task IDs/names
        security_advisories: List of security advisory UUIDs, ref_ids (e.g. 'CVE-2021-44228') or names
        detected_at: Detection date (YYYY-MM-DD)
        published_date: Publication date of the advisory (YYYY-MM-DD)
        due_date: Due date (YYYY-MM-DD); computed from the SLA policy when left empty
        eta: Expected resolution date (YYYY-MM-DD)
        remediated_at: Remediation date (YYYY-MM-DD); kept whatever the status, and set to today when the status becomes resolved without one
    """
    try:
        from ..resolvers import (
            resolve_applied_control_id,
            resolve_asset_id,
            resolve_evidence_id,
            resolve_incident_id,
            resolve_security_advisory_id,
            resolve_task_template_id,
        )

        if not folder_id and GLOBAL_FOLDER_ID:
            folder_id = GLOBAL_FOLDER_ID

        payload = {"name": name}

        if description is not None:
            payload["description"] = description
        if observation is not None:
            payload["observation"] = observation
        if owner is not None:
            payload["owner"] = resolve_actor_ids(owner)
        if ref_id is not None:
            payload["ref_id"] = ref_id
        if status is not None:
            payload["status"] = status
        if severity is not None:
            payload["severity"] = severity

        if folder_id:
            payload["folder"] = resolve_folder_id(folder_id)

        if filtering_labels:
            payload["filtering_labels"] = filtering_labels

        if applied_controls:
            resolved_controls = []
            for control in applied_controls:
                resolved_controls.append(resolve_applied_control_id(control))
            payload["applied_controls"] = resolved_controls

        if assets:
            resolved_assets = []
            for asset in assets:
                resolved_assets.append(resolve_asset_id(asset))
            payload["assets"] = resolved_assets

        if security_exceptions:
            payload["security_exceptions"] = security_exceptions
        if evidences is not None:
            payload["evidences"] = [resolve_evidence_id(x) for x in evidences]
        if incidents is not None:
            payload["incidents"] = [resolve_incident_id(x) for x in incidents]
        if task_templates is not None:
            payload["task_templates"] = [
                resolve_task_template_id(x) for x in task_templates
            ]
        if security_advisories is not None:
            payload["security_advisories"] = [
                resolve_security_advisory_id(x) for x in security_advisories
            ]
        if detected_at is not None:
            payload["detected_at"] = detected_at
        if published_date is not None:
            payload["published_date"] = published_date
        if due_date is not None:
            payload["due_date"] = due_date
        if eta is not None:
            payload["eta"] = eta
        if remediated_at is not None:
            payload["remediated_at"] = remediated_at

        res = make_post_request("/vulnerabilities/", payload)

        if res.status_code == 201:
            vuln = res.json()
            return f"Created vulnerability: {vuln.get('name')} (ID: {vuln.get('id')})"
        else:
            return f"Error creating vulnerability: {res.status_code} - {res.text}"
    except Exception as e:
        return f"Error in create_vulnerability: {str(e)}"


# ---------------------------------------------------------------------------
# Security advisories (CVE / EUVD / GHSA records)
# ---------------------------------------------------------------------------

# Backend sec_intel.models.SecurityAdvisory.Source
ADVISORY_SOURCES = ("CVE", "EUVD", "GHSA", "other")

# Sources of the identifiers the backend enrich action can look up: NVD for a
# CVE id, ENISA for an EUVD id.
ENRICHABLE_SOURCES = ("CVE", "EUVD")


def _advisory_source(value):
    """The canonical source choice (case-insensitive), None if unknown."""
    if not isinstance(value, str):
        return None
    for choice in ADVISORY_SOURCES:
        if choice.casefold() == value.strip().casefold():
            return choice
    return None


def _invalid_advisory_source_error(value) -> str:
    return (
        f"Error: invalid source '{value}'. Valid values: {', '.join(ADVISORY_SOURCES)}"
    )


def _is_enrichable(ref_id) -> bool:
    """A full CVE or EUVD identifier; a custom reference that only shares the
    prefix (CVE-INTERNAL-A) is not looked up."""
    return public_advisory_source(ref_id) in ENRICHABLE_SOURCES


def _enrich_source_mismatch(ref_id, source):
    """Error when an explicit source contradicts the identifier: the backend
    looks an advisory up in EUVD only when its source is EUVD, and in NVD
    otherwise, so enrichment would fail after the advisory is created."""
    id_source = public_advisory_source(ref_id)
    if id_source not in ENRICHABLE_SOURCES or source is None:
        return None
    if (id_source == "EUVD") == (source == "EUVD"):
        return None
    return (
        f"Error: source '{source}' does not match ref_id '{ref_id}', so its "
        f"enrichment would fail. Use source='{id_source}', or enrich=False to "
        "keep this source without enrichment."
    )


def _check_advisory_links(aliases, references):
    """Error for alias/reference entries the backend would store but never show
    back: it reads aliases from source+id and references from url, so the
    {"str": ...} entries a read returns must not be sent as they are."""
    for alias in aliases or []:
        if not (
            isinstance(alias, dict)
            and str(alias.get("source") or "").strip()
            and str(alias.get("id") or "").strip()
        ):
            return (
                f"Error: invalid alias {alias!r}: each alias must be "
                '{"source": "...", "id": "..."}'
            )
    for reference in references or []:
        if not (
            isinstance(reference, dict) and str(reference.get("url") or "").strip()
        ):
            return (
                f"Error: invalid reference {reference!r}: each reference must be "
                '{"url": "https://...", "source": "..."}'
            )
    return None


def _enrichment_unavailable(reason: str) -> str:
    """Answer for an advisory kept without enrichment: the agent must ask first."""
    return (
        f"NVD/EUVD enrichment unavailable: {reason}\n"
        "ACTION REQUIRED: tell the user that automatic enrichment from NVD/EUVD "
        "is unavailable (give the reason above), then ask whether they want you "
        "to fill the details yourself (description, CVSS score and vector, "
        "published date, references) with update_security_advisory. Do not fill "
        "them without the user's explicit consent."
    )


def _enrich_advisory(advisory_id: str) -> tuple[bool, str]:
    """POST the backend enrich action; (enriched, answer line(s))."""
    try:
        res = make_post_request(f"/security-advisories/{advisory_id}/enrich/", {})
    except Exception:
        return False, _enrichment_unavailable("request failed")

    if res.status_code != 200:
        return False, _enrichment_unavailable(
            f"backend returned {res.status_code} - {res.text}"
        )

    try:
        data = res.json() or {}
    except Exception:
        data = {}
    updated = data.get("updated") or []
    if not updated:
        detail = str(data.get("detail") or "No enrichment data found")
        if detail.startswith("Enriched"):
            # NVD/EUVD answered, but every field it has was already filled.
            return True, "Already up to date: NVD/EUVD had nothing new to fill"
        return False, _enrichment_unavailable(detail)
    return True, f"Enriched from NVD/EUVD: {', '.join(updated)}"


async def create_security_advisory(
    ref_id: str,
    name: str = None,
    description: str = None,
    source: str = None,
    aliases: list[dict] = None,
    references: list[dict] = None,
    published_date: str = None,
    cvss_base_score: float = None,
    cvss_vector: str = None,
    epss_score: float = None,
    epss_percentile: float = None,
    is_actively_exploited: bool = None,
    exploited_date_added: str = None,
    folder_id: str = None,
    filtering_labels: list[str] = None,
    enrich: bool = True,
) -> str:
    """Create a security advisory (CVE, EUVD, GHSA or other record)

    For a CVE-/EUVD- ref_id, leave the details empty and keep enrich=True: the
    backend fills description, CVSS, EPSS, dates and references from NVD/EUVD.
    Do not type CVSS/EPSS values yourself unless enrichment is unavailable and
    the user agreed.

    Args:
        ref_id: Advisory identifier (e.g. 'CVE-2021-44228', 'EUVD-2025-1234', 'GHSA-xxxx-xxxx-xxxx')
        name: Display name (defaults to ref_id)
        description: Description
        source: CVE | EUVD | GHSA | other (defaults to the ref_id's own source for a CVE, EUVD or GHSA id, else CVE)
        aliases: List of {"source": "GHSA", "id": "GHSA-..."} objects
        references: List of {"url": "https://...", "source": "..."} objects
        published_date: Publication date (YYYY-MM-DD)
        cvss_base_score: CVSS base score, 0-10
        cvss_vector: CVSS vector string
        epss_score: EPSS score, 0-1
        epss_percentile: EPSS percentile, 0-1
        is_actively_exploited: Listed as actively exploited (e.g. CISA KEV)
        exploited_date_added: Date added to the exploited list (YYYY-MM-DD)
        folder_id: Folder ID/name (defaults to the global folder)
        filtering_labels: List of label UUIDs
        enrich: Enrich from NVD (CVE-) or EUVD (EUVD-) right after creation (default True)
    """
    if source is not None:
        canonical = _advisory_source(source)
        if canonical is None:
            return _invalid_advisory_source_error(source)
        source = canonical
    # The backend enrich action checks the identifier prefix case-sensitively.
    ref_id = canonical_advisory_ref(ref_id)
    if enrich:
        mismatch = _enrich_source_mismatch(ref_id, source)
        if mismatch:
            return mismatch
    invalid = _check_advisory_links(aliases, references)
    if invalid:
        return invalid
    try:
        if not folder_id and GLOBAL_FOLDER_ID:
            folder_id = GLOBAL_FOLDER_ID

        payload = {"ref_id": ref_id, "name": name if name is not None else ref_id}
        if source is None:
            # The backend defaults to CVE, even for an EUVD or GHSA id.
            source = public_advisory_source(ref_id)

        for key, value in (
            ("description", description),
            ("source", source),
            ("aliases", aliases),
            ("references", references),
            ("published_date", published_date),
            ("cvss_base_score", cvss_base_score),
            ("cvss_vector", cvss_vector),
            ("epss_score", epss_score),
            ("epss_percentile", epss_percentile),
            ("is_actively_exploited", is_actively_exploited),
            ("exploited_date_added", exploited_date_added),
            ("filtering_labels", filtering_labels),
        ):
            if value is not None:
                payload[key] = value
        if folder_id:
            payload["folder"] = resolve_folder_id(folder_id)

        res = make_post_request("/security-advisories/", payload)

        if res.status_code != 201:
            return f"Error creating security advisory: {res.status_code} - {res.text}"

        advisory = res.json()
        advisory_id = advisory.get("id")
        result = (
            f"Created security advisory: "
            f"{advisory.get('ref_id') or advisory.get('name')} (ID: {advisory_id})"
        )
        if enrich and advisory_id and _is_enrichable(advisory.get("ref_id") or ref_id):
            _, line = _enrich_advisory(advisory_id)
            result += f"\n{line}"
        return result
    except Exception as e:
        return f"Error in create_security_advisory: {str(e)}"


# ---------------------------------------------------------------------------
# Findings (severity given and returned as a label, shared with update_finding)
# ---------------------------------------------------------------------------

# Backend core.models.Severity
SEVERITY_LEVELS = {
    "undefined": -1,
    "info": 0,
    "low": 1,
    "medium": 2,
    "high": 3,
    "critical": 4,
}


def _severity_value(label):
    """Severity label (case-insensitive) to its backend value, None if unknown."""
    if not isinstance(label, str):
        return None
    return SEVERITY_LEVELS.get(label.strip().lower())


def _severity_label(value) -> str:
    """Backend severity value to its label (the raw value if unknown)."""
    for label, level in SEVERITY_LEVELS.items():
        if level == value:
            return label
    return str(value)


def _invalid_severity_error(label) -> str:
    return f"Error: invalid severity '{label}' (allowed: {', '.join(SEVERITY_LEVELS)})"


def _findings_assessment_payload(
    folder_id=None,
    perimeter_id=None,
    compliance_assessment_id=None,
    authors=None,
    reviewers=None,
    evidences=None,
    **values,
) -> dict:
    """The API fields of the arguments given, with their references resolved.
    An empty perimeter, audit or date is sent as null, which clears it.
    Shared with update_findings_assessment."""
    from ..resolvers import (
        resolve_actor_ids,
        resolve_compliance_assessment_id,
        resolve_evidence_id,
    )

    payload = {k: v for k, v in values.items() if v is not None}
    for field in ("start_date", "reported_at", "eta", "due_date"):
        if payload.get(field) == "":
            payload[field] = None
    # The resolvers do not refuse an empty name: it would match any object.
    if folder_id is not None:
        if not folder_id.strip():
            raise ValueError("Folder reference is empty")
        payload["folder"] = resolve_folder_id(folder_id)
    if perimeter_id is not None:
        payload["perimeter"] = (
            resolve_perimeter_id(perimeter_id) if perimeter_id.strip() else None
        )
    if compliance_assessment_id is not None:
        payload["compliance_assessment"] = (
            resolve_compliance_assessment_id(compliance_assessment_id)
            if compliance_assessment_id.strip()
            else None
        )
    if authors is not None:
        payload["authors"] = resolve_actor_ids(authors)
    if reviewers is not None:
        payload["reviewers"] = resolve_actor_ids(reviewers)
    if evidences is not None:
        payload["evidences"] = [resolve_evidence_id(x) for x in evidences]
    return payload


def _audit_placement(audit_id: str, perimeter_id: str | None) -> tuple:
    """The folder and perimeter a findings assessment takes from its audit,
    as FindingsAssessment.create_binder does in the backend. A perimeter_id
    already given, even empty, is kept."""
    res = make_get_request(f"/compliance-assessments/{audit_id}/")
    if res.status_code != 200:
        raise ValueError(f"Cannot read the audit: {res.status_code} - {res.text}")
    audit = res.json()
    folder_id = (audit.get("folder") or {}).get("id")
    if not folder_id:
        raise ValueError("Cannot read the audit's folder, give folder_id")
    if perimeter_id is None and audit.get("perimeter") is not None:
        # The API masks a perimeter the user cannot see as an empty object.
        perimeter_id = audit["perimeter"].get("id")
        if not perimeter_id:
            raise ValueError(
                "You cannot see the audit's perimeter, give perimeter_id "
                '("" for no perimeter)'
            )
    return folder_id, perimeter_id


async def create_findings_assessment(
    name: str,
    folder_id: str = None,
    category: str = None,
    status: str = None,
    start_date: str = None,
    reported_at: str = None,
    description: str = None,
    ref_id: str = None,
    version: str = None,
    perimeter_id: str = None,
    compliance_assessment_id: str = None,
    authors: list[str] = None,
    reviewers: list[str] = None,
    eta: str = None,
    due_date: str = None,
    objectives: str = None,
    budget: float = None,
    expenses: float = None,
    reference_link: str = None,
    observation: str = None,
    evidences: list[str] = None,
    filtering_labels: list[str] = None,
) -> str:
    """Create a new findings assessment (findings binder, e.g. a pentest report)

    The backend refuses a second binder with the same name and version in the
    same folder; its error is returned as is.

    Args:
        name: Findings assessment name (required)
        folder_id: Folder ID/name (default: the perimeter's folder, else the audit's, else Global)
        category: -- | pentest | threat_hunting | red_teaming | audit | self_identified | posture | responsible_disclosure (default: --)
        status: planned | in_progress | in_review | done | deprecated
        start_date: Start date (YYYY-MM-DD)
        reported_at: Report date (YYYY-MM-DD)
        description: Description
        ref_id: Reference ID
        version: Version (default: 1.0)
        perimeter_id: Perimeter ID/name (default: the audit's perimeter when folder_id is not given either)
        compliance_assessment_id: ID/name of the audit whose findings the binder captures
        authors: List of authors as actor UUIDs, emails or names
        reviewers: List of reviewers as actor UUIDs, emails or names
        eta: Estimated completion date (YYYY-MM-DD)
        due_date: Due date (YYYY-MM-DD)
        objectives: Objectives
        budget: Budget (>= 0)
        expenses: Budget consumed so far (>= 0)
        reference_link: External URL (e.g. report, ticket)
        observation: Observation
        evidences: List of evidence IDs/names
        filtering_labels: List of label UUIDs
    """
    try:
        # Sending Global would require rights on Global, so it is the last resort.
        if not folder_id:
            if perimeter_id and perimeter_id.strip():
                folder_id = None  # the backend uses the perimeter's folder
            elif compliance_assessment_id and compliance_assessment_id.strip():
                from ..resolvers import resolve_compliance_assessment_id

                compliance_assessment_id = resolve_compliance_assessment_id(
                    compliance_assessment_id
                )
                folder_id, perimeter_id = _audit_placement(
                    compliance_assessment_id, perimeter_id
                )
            else:
                folder_id = GLOBAL_FOLDER_ID or None

        payload = _findings_assessment_payload(
            name=name,
            folder_id=folder_id,
            category=category,
            status=status,
            start_date=start_date,
            reported_at=reported_at,
            description=description,
            ref_id=ref_id,
            version=version,
            perimeter_id=perimeter_id,
            compliance_assessment_id=compliance_assessment_id,
            authors=authors,
            reviewers=reviewers,
            eta=eta,
            due_date=due_date,
            objectives=objectives,
            budget=budget,
            expenses=expenses,
            reference_link=reference_link,
            observation=observation,
            evidences=evidences,
            filtering_labels=filtering_labels,
        )

        res = make_post_request("/findings-assessments/", payload)

        if res.status_code == 201:
            binder = res.json()
            return (
                f"Created findings assessment: {binder.get('name')} "
                f"(ID: {binder.get('id')})"
            )
        else:
            return f"Error creating findings assessment: {res.status_code} - {res.text}"
    except Exception as e:
        return f"Error in create_findings_assessment: {str(e)}"


async def create_finding(
    name: str,
    findings_assessment_id: str,
    severity: str = None,
    description: str = None,
    status: str = None,
    eta: str = None,
    evidences: list[str] = None,
    ref_id: str = None,
) -> str:
    """Create a new finding in a findings assessment (binder)

    No duplicate check on the name: like the app, two findings may share the
    same name in one binder. Callers that must not create duplicates (e.g.
    report imports) have to check the existing findings first.
    The finding takes the folder of its binder. A locked binder is refused by
    the backend, whose error is returned as is.

    Args:
        name: Finding name (required)
        findings_assessment_id: Findings assessment UUID or exact name (required)
        severity: undefined | info | low | medium | high | critical (case-insensitive, default: undefined)
        description: Description
        status: -- | identified | confirmed | dismissed | assigned | in_progress | mitigated | resolved | closed | deprecated (default: --)
        eta: Expected resolution date (YYYY-MM-DD)
        evidences: List of evidence IDs/names
        ref_id: Reference ID
    """
    if severity is not None and _severity_value(severity) is None:
        return _invalid_severity_error(severity)
    try:
        from ..resolvers import resolve_evidence_id, resolve_findings_assessment_id

        payload = {
            "name": name,
            "findings_assessment": resolve_findings_assessment_id(
                findings_assessment_id
            ),
        }
        if severity is not None:
            payload["severity"] = _severity_value(severity)
        if description is not None:
            payload["description"] = description
        if status is not None:
            payload["status"] = status
        if eta is not None:
            payload["eta"] = eta
        if evidences is not None:
            payload["evidences"] = [resolve_evidence_id(x) for x in evidences]
        if ref_id is not None:
            payload["ref_id"] = ref_id

        res = make_post_request("/findings/", payload)

        if res.status_code == 201:
            finding = res.json()
            return (
                f"Created finding: {finding.get('name')} (ID: {finding.get('id')}, "
                f"severity: {_severity_label(finding.get('severity'))})"
            )
        else:
            return f"Error creating finding: {res.status_code} - {res.text}"
    except Exception as e:
        return f"Error in create_finding: {str(e)}"


def _human_size(num_bytes: int) -> str:
    """Decimal units, matching the backend's ATTACHMENT_MAX_SIZE_MB check."""
    if num_bytes < 1000:
        return f"{num_bytes} B"
    if num_bytes < 1000**2:
        return f"{num_bytes / 1000:.1f} KB"
    return f"{num_bytes / 1000**2:.1f} MB"


def _delete_evidence_quietly(evidence_id) -> bool:
    """Roll back a just-created evidence; never raises, True on a 2xx."""
    try:
        res = make_delete_request(f"/evidences/{evidence_id}/")
        return 200 <= res.status_code < 300
    except Exception:
        return False


def _attachment_stored(evidence_id):
    """True/False if the server says whether the file was stored, None when
    that cannot be checked."""
    try:
        res = make_get_request(f"/evidences/{evidence_id}/")
        if res.status_code != 200:
            return None
        return bool(res.json().get("attachment"))
    except Exception:
        return None


def _rollback_note(evidence_id) -> str:
    if _delete_evidence_quietly(evidence_id):
        return ""
    return f" (could not delete empty evidence {evidence_id}, remove it manually)"


def _evidence_payload(
    filename, name, description, folder_id, status, findings_assessments
):
    """Creation payload of an evidence holding `filename`, and an error string
    instead when it cannot be built. Without folder_id the evidence goes to its
    binders' folder, else Global."""
    binder_ids = None
    if findings_assessments is not None:
        from ..resolvers import resolve_findings_assessment_id

        binder_ids = [resolve_findings_assessment_id(x) for x in findings_assessments]

    # Keep the evidence in its binders' folder rather than in Global.
    if not folder_id and binder_ids:
        binder_folders = set()
        for binder_id in binder_ids:
            binder_res = make_get_request(f"/findings-assessments/{binder_id}/")
            if binder_res.status_code != 200:
                return None, (
                    f"Error creating evidence: {binder_res.status_code} - "
                    f"{binder_res.text}"
                )
            folder = binder_res.json().get("folder")
            if isinstance(folder, dict):
                folder = folder.get("id")
            binder_folders.add(folder)
        if len(binder_folders) > 1:
            return None, (
                "Error: the findings assessments are in different folders, "
                "pass folder_id"
            )
        folder_id = binder_folders.pop()

    if not folder_id and GLOBAL_FOLDER_ID:
        folder_id = GLOBAL_FOLDER_ID

    payload = {"name": name or filename}
    if folder_id:
        payload["folder"] = resolve_folder_id(folder_id)
    if description is not None:
        payload["description"] = description
    if status is not None:
        payload["status"] = status
    if binder_ids is not None:
        payload["findings_assessments"] = binder_ids
    return payload, None


async def create_evidence(
    file_path: str,
    name: str = None,
    description: str = None,
    folder_id: str = None,
    status: str = None,
    findings_assessments: list[str] = None,
) -> str:
    """Create a new evidence with one attachment read from a local file

    One file per call: call again to attach several files (one evidence each).
    Only available with the local stdio transport.
    The returned evidence ID can then be linked through the `evidences`
    parameter of other tools (e.g. task templates).

    The file must exist on the user's disk. Screenshots pasted into the chat
    work only when the client saved them locally and shows their path (Claude
    Code does, e.g. "[Image: source: <path>]"): pass that path. Clients that
    keep pasted images only in the conversation (e.g. Claude Desktop) give no
    path: ask the user to save the file and give its path.

    Args:
        file_path: Local path to the file (~ is expanded); not inside a
            hidden directory. The server checks the file type and size
        name: Evidence name (defaults to the file name)
        description: Description
        folder_id: Folder ID/name (defaults to the folder of the given
            findings assessments, else Global)
        status: draft | missing | in_review | approved | rejected | expired
            (default: draft)
        findings_assessments: List of findings assessment IDs/names the
            evidence is attached to; without folder_id they must share one
            folder
    """
    try:
        path = Path(file_path).expanduser().resolve()
        if any(part.startswith(".") for part in path.parts):
            return f"Error: refusing a hidden file or directory: {file_path}"
        if not path.is_file():
            return f"Error: file not found: {file_path}"
        size = path.stat().st_size
        if not size:
            return f"Error: file is empty: {file_path}"
        filename = path.name

        # Opened before creating the evidence: an unreadable file leaves no record.
        with path.open("rb") as f:
            payload, error = _evidence_payload(
                filename, name, description, folder_id, status, findings_assessments
            )
            if error:
                return error

            res = make_post_request("/evidences/", payload)
            if res.status_code != 201:
                return f"Error creating evidence: {res.status_code} - {res.text}"

            evidence = res.json()
            evidence_id = evidence.get("id")

            created = (
                f"Created evidence: {evidence.get('name')} (ID: {evidence_id}) "
                f"with attachment {filename} ({_human_size(size)})"
            )

            try:
                upload = make_upload_request(
                    f"/evidences/{evidence_id}/upload/", filename, f
                )
            except Exception as e:
                if _attachment_stored(evidence_id):
                    return created
                return (
                    f"Error uploading attachment, outcome unknown: {e} "
                    f"(evidence {evidence_id} kept: check it before retrying)"
                )

            if upload.status_code != 200:
                return (
                    f"Error uploading attachment: {upload.status_code} - {upload.text}"
                    f"{_rollback_note(evidence_id)}"
                )
            if _attachment_stored(evidence_id) is False:
                return (
                    "Error uploading attachment: the server stored no file"
                    f"{_rollback_note(evidence_id)}"
                )

            return created
    except Exception as e:
        return f"Error in create_evidence: {str(e)}"


async def prepare_evidence_upload(
    filename: str,
    evidence_id: str = None,
    name: str = None,
    description: str = None,
    folder_id: str = None,
    status: str = None,
    findings_assessments: list[str] = None,
    new_revision: bool = True,
) -> str:
    """Get a single-use upload URL to attach a chat file to an evidence

    For files the user attached or pasted in the conversation (claude.ai):
    creates the evidence (or targets an existing one with evidence_id) and
    returns a ready `curl` command. Run that command with your code execution
    tool, in the sandbox where the chat file is, after replacing
    <sandbox path> with the file's path there: the file goes straight to the
    instance, never through this tool. The URL is valid 15 minutes, for one
    upload of this file. A refused upload (400 type, 411, 413 too large) does
    not use it up. After 410 (expired or used) call again with
    evidence_id=<the ID returned>, never without it: that would create a
    second evidence.

    If curl cannot reach the host (DNS failure, connection refused, proxy 403),
    tell the user to allow the instance domain in claude.ai settings, under
    code execution network egress (allowed domains), then retry.

    Args:
        filename: Name to store the file under, with its extension (e.g.
            "audit-report.pdf"). The server checks the file type and size
        evidence_id: Existing evidence ID/name to attach the file to; the
            fields describing a new evidence are then ignored
        name: Evidence name for a new evidence (defaults to the file name)
        description: Description of a new evidence
        folder_id: Folder ID/name of a new evidence (defaults to the folder of
            the given findings assessments, else Global)
        status: draft | missing | in_review | approved | rejected | expired
            (default: draft)
        findings_assessments: List of findings assessment IDs/names a new
            evidence is attached to; without folder_id they must share one
            folder
        new_revision: With evidence_id, add the file as a new revision and keep
            the earlier ones (default). False overwrites the latest revision's
            file, which is permanently deleted: only on the user's request
    """
    try:
        filename = str(filename or "").replace("\\", "/").rsplit("/", 1)[-1].strip()
        if not filename:
            return "Error: filename is required (with its extension)"

        created = None  # ID of the evidence this call created, for rollback
        if evidence_id:
            from ..resolvers import resolve_evidence_id

            evidence_id = resolve_evidence_id(evidence_id)
        else:
            payload, error = _evidence_payload(
                filename, name, description, folder_id, status, findings_assessments
            )
            if error:
                return error
            res = make_post_request("/evidences/", payload)
            if res.status_code != 201:
                return f"Error creating evidence: {res.status_code} - {res.text}"
            evidence = res.json()
            evidence_id = created = evidence.get("id")
            created_name = evidence.get("name")

        res = make_post_request(
            f"/evidences/{evidence_id}/upload-url/",
            {"filename": filename, "new_revision": new_revision},
        )
        if res.status_code != 200:
            note = _rollback_note(evidence_id) if created is not None else ""
            return f"Error getting an upload URL: {res.status_code} - {res.text}{note}"
        issued = res.json()
        url = issued["url"]

        head = (
            f"Created evidence: {created_name} (ID: {evidence_id})"
            if created is not None
            else f"Evidence ID: {evidence_id}"
        )
        command = (
            "curl -sS --fail-with-body -X POST "
            "-H 'Content-Type: application/octet-stream' "
            f"--data-binary @\"<sandbox path>\" '{url}'"
        )
        return (
            f"{head}\n"
            f"Upload URL for {filename}, single use, expires {issued.get('expires_at')}.\n"
            "Run in your code execution sandbox, <sandbox path> being the chat "
            "file's path there, kept inside the double quotes (escape any "
            '", $, ` or \\ it contains):\n'
            f"{command}\n"
            "A JSON answer with the evidence ID and size means the file is "
            "stored. On 410, call this tool again with "
            f"evidence_id={evidence_id}. If the host is unreachable, ask the "
            "user to allow the instance domain in claude.ai code execution "
            "network settings."
        )
    except Exception as e:
        note = _rollback_note(created) if created is not None else ""
        return f"Error in prepare_evidence_upload: {str(e)}{note}"


DOCUMENT_TYPES = [
    "policy",
    "procedure",
    "charter",
    "record",
    "meeting_minutes",
    "standard",
    "plan",
    "manual_document",
    "other",
]


async def create_document(
    name: str,
    document_type: str = "policy",
    description: str = "",
    folder_id: str = None,
    content: str = None,
    locale: str = None,
    template_used: str = None,
    policy: str = None,
) -> str:
    """Create a managed document (a markdown policy, procedure, charter, record...)

    This creates the document and its first (draft) revision in one call. The
    content can be edited later with update_document as long as the revision
    stays a draft (or has changes requested) — once submitted for review or
    published, call create_document_draft first.

    Args:
        name: Document name
        document_type: policy | procedure | charter | record | meeting_minutes | standard | plan | manual_document | other
        description: Description
        folder_id: Folder ID/name
        content: Markdown content for the initial draft revision
        locale: Locale code, e.g. "en", "fr" (defaults to your preferred language)
        template_used: Reference ID of a document template to seed the content from
            (ignored if content is also given)
        policy: Existing Policy ID/name to link this document to (groups it under
            that policy's document container instead of creating a new one)
    """
    try:
        from ..resolvers import resolve_policy_id

        if document_type not in DOCUMENT_TYPES:
            return f"Error: Invalid document_type '{document_type}'. Must be one of: {', '.join(DOCUMENT_TYPES)}"

        if not folder_id and GLOBAL_FOLDER_ID:
            folder_id = GLOBAL_FOLDER_ID

        payload = {
            "name": name,
            "description": description,
            "document_type": document_type,
        }

        if folder_id:
            payload["folder"] = resolve_folder_id(folder_id)
        if locale is not None:
            payload["locale"] = locale
        if template_used is not None:
            payload["template_used"] = template_used
        if policy is not None:
            payload["policy"] = resolve_policy_id(policy)

        res = make_post_request("/managed-documents/", payload)

        if res.status_code != 201:
            return f"Error creating document: {res.status_code} - {res.text}"

        document = res.json()
        document_id = document.get("id")
        label = document.get("display_name") or document.get("name") or name
        revision_id = document.get("current_revision")

        if content is not None:
            if not revision_id:
                return (
                    f"Error: Created document {label} (ID: {document_id}) but failed to "
                    "set content: no revision returned"
                )
            rev_res = make_patch_request(
                f"/document-revisions/{revision_id}/", {"content": content}
            )
            if rev_res.status_code != 200:
                return (
                    f"Error: Created document {label} (ID: {document_id}) but failed to "
                    f"set content: {rev_res.status_code} - {rev_res.text}"
                )

        return f"Created document: {label} (ID: {document_id}, revision: 1)"
    except Exception as e:
        return f"Error in create_document: {str(e)}"


def _get_latest_revision(document_id: str):
    """Return (revision_dict, error) for a document's most recent revision.

    This is the one any edit/submit/approve/publish action targets.
    `current_revision` is NOT safe for this: it tracks the *published*
    revision and only moves on publish(), so it goes stale as soon as a new
    draft is created after a publish cycle. DocumentRevision's default
    ordering is -version_number, so the first result here is always correct.
    """
    res = make_get_request("/document-revisions/", params={"document": document_id})
    if res.status_code != 200:
        return (
            None,
            f"Error fetching document revisions: {res.status_code} - {res.text}",
        )

    revisions = get_paginated_results(res.json())
    if not revisions:
        return None, "Error: Document has no revisions"

    return revisions[0], None


async def submit_document_for_review(document_id: str) -> str:
    """Submit a document's draft (or change-requested) revision for review

    Args:
        document_id: Document ID or name
    """
    try:
        from ..resolvers import resolve_managed_document_id

        resolved_id = resolve_managed_document_id(document_id)
        revision, error = _get_latest_revision(resolved_id)
        if error:
            return error

        res = make_post_request(
            f"/document-revisions/{revision['id']}/submit-for-review/", {}
        )
        if res.status_code != 200:
            return (
                f"Error submitting document for review: {res.status_code} - {res.text}"
            )

        return (
            f"Submitted for review: revision {revision.get('version_number', '?')} "
            f"of document (ID: {resolved_id})"
        )
    except Exception as e:
        return f"Error in submit_document_for_review: {str(e)}"


async def approve_document(document_id: str) -> str:
    """Approve (validate) a document's in-review revision

    Args:
        document_id: Document ID or name
    """
    try:
        from ..resolvers import resolve_managed_document_id

        resolved_id = resolve_managed_document_id(document_id)
        revision, error = _get_latest_revision(resolved_id)
        if error:
            return error

        res = make_post_request(f"/document-revisions/{revision['id']}/approve/", {})
        if res.status_code != 200:
            return f"Error approving document: {res.status_code} - {res.text}"

        return (
            f"Approved (validated): revision {revision.get('version_number', '?')} "
            f"of document (ID: {resolved_id})"
        )
    except Exception as e:
        return f"Error in approve_document: {str(e)}"


async def request_document_changes(document_id: str, comments: str = None) -> str:
    """Send a document's in-review or approved, unpublished revision back for changes

    Args:
        document_id: Document ID or name
        comments: Reviewer comments explaining what needs to change
    """
    try:
        from ..resolvers import resolve_managed_document_id

        resolved_id = resolve_managed_document_id(document_id)
        revision, error = _get_latest_revision(resolved_id)
        if error:
            return error

        payload = {"reviewer_comments": comments} if comments is not None else {}
        res = make_post_request(
            f"/document-revisions/{revision['id']}/request-changes/", payload
        )
        if res.status_code != 200:
            return f"Error requesting changes: {res.status_code} - {res.text}"

        return (
            f"Requested changes on revision {revision.get('version_number', '?')} "
            f"of document (ID: {resolved_id})"
        )
    except Exception as e:
        return f"Error in request_document_changes: {str(e)}"


async def publish_document(document_id: str) -> str:
    """Publish a document's validated revision, making it the current one

    Args:
        document_id: Document ID or name
    """
    try:
        from ..resolvers import resolve_managed_document_id

        resolved_id = resolve_managed_document_id(document_id)
        revision, error = _get_latest_revision(resolved_id)
        if error:
            return error

        res = make_post_request(f"/document-revisions/{revision['id']}/publish/", {})
        if res.status_code != 200:
            return f"Error publishing document: {res.status_code} - {res.text}"

        return (
            f"Published: revision {revision.get('version_number', '?')} of document "
            f"(ID: {resolved_id})"
        )
    except Exception as e:
        return f"Error in publish_document: {str(e)}"


async def create_document_draft(document_id: str) -> str:
    """Create a new draft revision for a document, cloned from its latest content

    Needed to edit a document again once it has been published (a published
    revision is locked). Fails if the document already has a revision in progress.

    Args:
        document_id: Document ID or name
    """
    try:
        from ..resolvers import resolve_managed_document_id

        resolved_id = resolve_managed_document_id(document_id)

        res = make_post_request(
            f"/managed-documents/{resolved_id}/create-new-draft/", {}
        )
        if res.status_code != 201:
            return f"Error creating draft: {res.status_code} - {res.text}"

        draft = res.json()
        return (
            f"Created draft: revision {draft.get('version_number')} "
            f"(ID: {draft.get('id')}) of document (ID: {resolved_id})"
        )
    except Exception as e:
        return f"Error in create_document_draft: {str(e)}"


async def create_incident(
    name: str,
    description: str = None,
    ref_id: str = None,
    status: str = None,
    severity: int = None,
    detection: str = None,
    reported_at: str = None,
    occurred_at: str = None,
    resolved_at: str = None,
    resolution: str = None,
    is_bcp_activated: bool = None,
    link: str = None,
    folder_id: str = None,
    threats: list[str] = None,
    owners: list[str] = None,
    assets: list[str] = None,
    vulnerabilities: list[str] = None,
    qualifications: list[str] = None,
    entities: list[str] = None,
    applied_controls: list[str] = None,
    task_templates: list[str] = None,
    filtering_labels: list[str] = None,
) -> str:
    """Create a new incident

    Args:
        name: Incident name (required)
        description: Description
        ref_id: Reference ID
        status: new | ongoing | resolved | closed | dismissed (default: new)
        severity: 1 (critical) | 2 (major) | 3 (moderate) | 4 (minor) | 5 (low) | 6 (unknown) (default: 3)
        detection: internally_detected | externally_detected
        reported_at: Reported date/time (ISO 8601, defaults to now)
        occurred_at: Occurrence date/time (ISO 8601, must not be after reported_at)
        resolved_at: Resolution date/time (ISO 8601, must not be before occurred_at or reported_at)
        resolution: Resolution notes
        is_bcp_activated: Whether the business continuity plan was activated
        link: External link (e.g. ticket URL)
        folder_id: Folder ID/name (default: Global)
        threats: List of threat IDs/names (resolved within the incident's folder, then Global)
        owners: List of owners as actor UUIDs, emails or names
        assets: List of asset IDs/names (resolved within the incident's folder, then Global)
        vulnerabilities: List of vulnerability IDs/names
        qualifications: List of qualifications: letters C/I/A/T, names or UUIDs
        entities: List of third-party entity IDs/names
        applied_controls: List of applied control IDs/names (resolved within the incident's folder, then Global)
        task_templates: List of tasks (task templates) to link, as IDs/names (resolved within the incident's folder, then Global)
        filtering_labels: List of label UUIDs
    """
    try:
        scope_folder = resolve_folder_id(folder_id) if folder_id else None
        folder = scope_folder or GLOBAL_FOLDER_ID

        payload = {"name": name}
        if folder:
            payload["folder"] = folder

        scalars = {
            "description": description,
            "ref_id": ref_id,
            "status": status,
            "severity": severity,
            "detection": detection,
            "reported_at": reported_at,
            "occurred_at": occurred_at,
            "resolved_at": resolved_at,
            "resolution": resolution,
            "is_bcp_activated": is_bcp_activated,
            "link": link,
        }
        payload.update({k: v for k, v in scalars.items() if v is not None})

        if threats:
            payload["threats"] = [
                resolve_in_folder_or_global(resolve_threat_id, t, scope_folder)
                for t in threats
            ]
        if owners:
            payload["owners"] = resolve_actor_ids(owners)
        if assets:
            payload["assets"] = [
                resolve_in_folder_or_global(resolve_asset_id, a, scope_folder)
                for a in assets
            ]
        if qualifications:
            payload["qualifications"] = resolve_qualification_ids(qualifications)
        if entities:
            payload["entities"] = [resolve_entity_id(e) for e in entities]
        if applied_controls:
            payload["applied_controls"] = [
                resolve_in_folder_or_global(resolve_applied_control_id, c, scope_folder)
                for c in applied_controls
            ]
        if task_templates:
            payload["task_templates"] = [
                resolve_in_folder_or_global(resolve_task_template_id, t, scope_folder)
                for t in task_templates
            ]
        if filtering_labels:
            payload["filtering_labels"] = filtering_labels

        if vulnerabilities:
            payload["vulnerabilities"] = [
                resolve_vulnerability_id(v) for v in vulnerabilities
            ]

        res = make_post_request("/incidents/", payload)

        if res.status_code == 201:
            incident = res.json()
            return (
                f"Created incident: {incident.get('name')} (ID: {incident.get('id')})"
            )
        else:
            return f"Error creating incident: {res.status_code} - {res.text}"
    except Exception as e:
        return f"Error in create_incident: {str(e)}"


# Backend TimelineEntry.EntryType.get_manual_entry_types(); severity_changed and
# status_changed are system-generated history and never accepted as input.
MANUAL_TIMELINE_ENTRY_TYPES = ("detection", "mitigation", "observation", "decision")
INVALID_TIMELINE_ENTRY_TYPE_ERROR = (
    f"Error: entry_type must be one of {', '.join(MANUAL_TIMELINE_ENTRY_TYPES)}"
)


async def create_timeline_entry(
    incident_id: str,
    entry: str,
    entry_type: str = None,
    timestamp: str = None,
    observation: str = None,
    evidences: list[str] = None,
) -> str:
    """Add an entry to an incident's timeline (detection, mitigation, observation or decision)

    The author is the API user and the folder is the incident's folder.

    Args:
        incident_id: Incident UUID or name (required)
        entry: Short entry text, max 200 characters (required)
        entry_type: detection | mitigation | observation | decision (default: observation)
        timestamp: Date/time of the event (ISO 8601 with timezone, e.g. 2026-01-01T10:00:00Z; defaults to now, must not be in the future)
        observation: Detailed observation notes
        evidences: List of evidence UUIDs
    """
    if entry_type is not None and entry_type not in MANUAL_TIMELINE_ENTRY_TYPES:
        return INVALID_TIMELINE_ENTRY_TYPE_ERROR
    try:
        resolved_incident = resolve_incident_id(incident_id)

        # Send the incident's folder so the backend RBAC add check is scoped to
        # the incident's domain (it falls back to the root folder otherwise).
        incident_res = make_get_request(f"/incidents/{resolved_incident}/")
        if incident_res.status_code != 200:
            return (
                f"Error creating timeline entry: {incident_res.status_code} - "
                f"{incident_res.text}"
            )
        folder = incident_res.json().get("folder")
        if isinstance(folder, dict):
            folder = folder.get("id")

        payload = {"incident": resolved_incident, "entry": entry}
        if folder:
            payload["folder"] = folder

        scalars = {
            "entry_type": entry_type,
            "timestamp": timestamp,
            "observation": observation,
        }
        payload.update({k: v for k, v in scalars.items() if v is not None})
        if evidences is not None:
            payload["evidences"] = evidences

        res = make_post_request("/timeline-entries/", payload)

        if res.status_code == 201:
            created = res.json()
            return (
                f"Created timeline entry: {created.get('entry')} "
                f"(ID: {created.get('id')})"
            )
        else:
            return f"Error creating timeline entry: {res.status_code} - {res.text}"
    except Exception as e:
        return f"Error in create_timeline_entry: {str(e)}"


def _sample_value(definition: dict, value: str):
    """The sample payload for a value: {"result": n} for a quantitative metric,
    {"choice_index": i} (1-based) for a qualitative one, chosen by name or
    ref_id, else by position."""
    if definition.get("category") == "qualitative":
        choices = definition.get("choices_definition") or []
        wanted = value.strip().casefold()
        if not wanted:
            raise ValueError("A qualitative metric needs one of its choices")
        for index, choice in enumerate(choices, start=1):
            names = {str(choice.get(k) or "").casefold() for k in ("name", "ref_id")}
            if wanted in names - {""}:
                return {"choice_index": index}
        if wanted.isdigit() and 1 <= int(wanted) <= len(choices):
            return {"choice_index": int(wanted)}
        allowed = ", ".join(str(c.get("name") or c.get("ref_id")) for c in choices)
        raise ValueError(f"'{value}' is not one of this metric's choices: {allowed}")
    try:
        return {"result": int(value)}
    except ValueError:
        pass
    try:
        number = float(value)
    except ValueError:
        number = math.nan
    if not math.isfinite(number):
        raise ValueError(f"'{value}' is not a number")
    return {"result": int(number) if number.is_integer() else number}


# A JSON number (int or float) arrives as text: _sample_value parses it.
MetricValue = Annotated[
    str,
    BeforeValidator(
        lambda v: (
            str(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else v
        )
    ),
]


async def record_metric_value(
    metric_instance: str,
    value: MetricValue,
    timestamp: str = None,
    period: str = None,
) -> str:
    """Record a value of a metric (a new sample of a metric instance)

    A value recorded at the same second, or for the same period, as an existing
    one replaces it. Metrics computed from a formula cannot be written.

    Args:
        metric_instance: Metric instance UUID or exact name (required)
        value: A number for a quantitative metric; for a qualitative one, the
            choice's name, ref_id or position (1 = first) (required)
        timestamp: When the value was measured (ISO 8601 with timezone, e.g.
            2026-01-01T10:00:00Z; defaults to now, must not be in the future)
        period: Any moment inside the period the value answers for (ISO 8601),
            e.g. 2026-03-01T00:00:00Z for March on a monthly metric. A second
            value for that period replaces the first.
    """
    try:
        instance_id = resolve_metric_instance_id(metric_instance)
        res = make_get_request(f"/metrology/metric-instances/{instance_id}/")
        if res.status_code != 200:
            return http_error_response(res.status_code, res.text)
        instance = res.json()
        if instance.get("is_derived"):
            return error_response(
                "Computed metric",
                f"'{instance.get('name')}' is computed from its formula.",
                "Record values on the metrics its formula reads instead.",
            )
        payload = {
            "metric_instance": instance_id,
            "value": _sample_value(instance.get("metric_definition") or {}, value),
            "timestamp": timestamp or datetime.now(timezone.utc).isoformat(),
        }
        if period:
            payload["period_start"] = period

        res = make_post_request("/metrology/custom-metric-samples/", payload)
        if res.status_code != 201:
            return http_error_response(res.status_code, res.text)
        sample = res.json()
        return success_response(
            f"Recorded {sample.get('display_value', value)} for "
            f"{instance.get('name')} at {sample.get('timestamp')} "
            f"(sample ID: {sample.get('id')})",
            "record_metric_value",
            "Use list_objects(object_type='custom_metric_samples', "
            f"filters={{'metric_instance': '{instance_id}'}}) to see its history.",
        )
    except ValueError as e:
        return error_response(
            "Invalid input", str(e), "Fix the input and retry.", retry_allowed=True
        )
    except Exception as e:
        return f"Error in record_metric_value: {str(e)}"
