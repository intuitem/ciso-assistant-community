"""Update MCP tools for CISO Assistant"""

from ..client import (
    make_get_request,
    make_patch_request,
    make_delete_request,
    get_paginated_results,
    fetch_all_results,
)
from ..resolvers import (
    NumberOrText,
    resolve_asset_id,
    resolve_asset_class_id,
    resolve_risk_scenario_id,
    resolve_risk_assessment_id,
    resolve_folder_id,
    resolve_applied_control_id,
    resolve_requirement_assessment_id,
    resolve_compliance_assessment_id,
    resolve_task_template_id,
    resolve_perimeter_id,
    resolve_actor_ids,
    resolve_reference_control_id,
    resolve_qualification_ids,
    resolve_risk_level_index,
    resolve_team_id,
    resolve_user_id,
    resolve_user_ids,
    resolve_threat_id,
    resolve_entity_id,
    resolve_incident_id,
    resolve_evidence_id,
    resolve_in_folder_or_global,
    _is_uuid,
    resolve_vulnerability_id,
    resolve_managed_document_id,
    canonical_advisory_ref,
)
from .write_tools import (
    _normalize_applied_control_status,
    _collect_asset_objective_changes,
    _build_asset_objectives,
    _ignored_fields_warning,
    _invalid_severity_error,
    _severity_label,
    _severity_value,
    MANUAL_TIMELINE_ENTRY_TYPES,
    INVALID_TIMELINE_ENTRY_TYPE_ERROR,
    _build_schedule,
    _get_latest_revision,
    _advisory_source,
    _invalid_advisory_source_error,
    _enrich_advisory,
    _check_advisory_links,
    _findings_assessment_payload,
)


async def update_asset(
    asset_id: str,
    name: str = None,
    description: str = None,
    asset_type: str = None,
    ref_id: str = None,
    observation: str = None,
    reference_link: str = None,
    is_business_function: bool = None,
    is_internet_facing: bool = None,
    is_crown_jewel: bool = None,
    folder_id: str = None,
    parent_assets: list[str] = None,
    support_assets: list[str] = None,
    applied_controls: list[str] = None,
    vulnerabilities: list[str] = None,
    security_exceptions: list[str] = None,
    filtering_labels: list[str] = None,
    owner: list[str] = None,
    dora_licenced_activity: str = None,
    dora_criticality_assessment: str = None,
    dora_criticality_justification: str = None,
    dora_discontinuing_impact: str = None,
    sec_confidentiality: int = None,
    sec_confidentiality_enabled: bool = None,
    sec_integrity: int = None,
    sec_integrity_enabled: bool = None,
    sec_availability: int = None,
    sec_availability_enabled: bool = None,
    dro_rto: NumberOrText = None,
    dro_rpo: NumberOrText = None,
    dro_mtd: NumberOrText = None,
    asset_class: str = None,
    sec_proof: int = None,
    sec_proof_enabled: bool = None,
    sec_authenticity: int = None,
    sec_authenticity_enabled: bool = None,
    sec_privacy: int = None,
    sec_privacy_enabled: bool = None,
    sec_safety: int = None,
    sec_safety_enabled: bool = None,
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
    """Update asset properties

    Objectives (sec_*, dro_*) are effective on primary assets (supporting ones
    inherit them); capabilities (cap_*, rcap_*) are effective on supporting
    assets (primary ones aggregate them). Only the criteria you pass change:
    every other stored criterion is kept. A value without its _enabled flag
    means enabled; pass <param>_enabled=False to disable a criterion.
    Values 0-4 are stored as the web form would under the configured scale
    (e.g. under 1-4, 3 and 4 both display "4" and are stored as 3).
    Not atomic: objectives/capabilities are read then written back, so a
    concurrent edit between the two can be overwritten.

    Args:
        asset_id: Asset ID/name
        name: New name
        description: New description
        asset_type: PR (Primary) | SP (Support)
        ref_id: Reference ID
        observation: Observation text
        reference_link: External URL (e.g. Jira ticket)
        is_business_function: Business function flag
        is_internet_facing: Reachable from the internet
        is_crown_jewel: One of the organization's most valuable assets
        folder_id: Folder ID/name
        parent_assets: List of parent asset IDs/names (replaces existing)
        support_assets: List of support asset UUIDs (replaces existing)
        applied_controls: List of applied control IDs/names (replaces existing)
        vulnerabilities: List of vulnerability IDs/names (replaces existing)
        security_exceptions: List of security exception UUIDs (replaces existing)
        filtering_labels: List of label UUIDs (replaces existing)
        owner: List of owners as actor UUIDs, emails or names (replaces existing)
        dora_licenced_activity: DORA licensed activity code
        dora_criticality_assessment: DORA criticality assessment code
        dora_criticality_justification: DORA criticality justification text
        dora_discontinuing_impact: DORA discontinuing impact code
        sec_confidentiality: Confidentiality objective 0-4 (0=undefined,1=low,2=med,3=high,4=critical)
        sec_confidentiality_enabled: Enable/disable confidentiality objective
        sec_integrity: Integrity objective 0-4
        sec_integrity_enabled: Enable/disable integrity objective
        sec_availability: Availability objective 0-4
        sec_availability_enabled: Enable/disable availability objective
        dro_rto: Recovery Time Objective: seconds or duration ("90s", "30m", "2h", "1d", "1h30m"); 0 = not set
        dro_rpo: Recovery Point Objective: seconds or duration; 0 = not set
        dro_mtd: Maximum Tolerable Downtime: seconds or duration; 0 = not set
        asset_class: Asset class ID/name
        sec_proof: Proof (traceability) objective 0-4
        sec_proof_enabled: Enable/disable proof objective
        sec_authenticity: Authenticity objective 0-4
        sec_authenticity_enabled: Enable/disable authenticity objective
        sec_privacy: Privacy objective 0-4
        sec_privacy_enabled: Enable/disable privacy objective
        sec_safety: Safety objective 0-4
        sec_safety_enabled: Enable/disable safety objective
        cap_confidentiality: Actual confidentiality capability 0-4
        cap_confidentiality_enabled: Enable/disable confidentiality capability
        cap_integrity: Actual integrity capability 0-4
        cap_integrity_enabled: Enable/disable integrity capability
        cap_availability: Actual availability capability 0-4
        cap_availability_enabled: Enable/disable availability capability
        cap_proof: Actual proof capability 0-4
        cap_proof_enabled: Enable/disable proof capability
        cap_authenticity: Actual authenticity capability 0-4
        cap_authenticity_enabled: Enable/disable authenticity capability
        cap_privacy: Actual privacy capability 0-4
        cap_privacy_enabled: Enable/disable privacy capability
        cap_safety: Actual safety capability 0-4
        cap_safety_enabled: Enable/disable safety capability
        rcap_rto: Actual recovery time: seconds or duration; 0 = not set
        rcap_rpo: Actual recovery point: seconds or duration; 0 = not set
        rcap_mtd: Actual maximum downtime: seconds or duration; 0 = not set
    """
    try:
        from ..resolvers import resolve_vulnerability_id

        # Validate objectives first: a bad value sends nothing
        changes = _collect_asset_objective_changes(locals())

        # Resolve asset name to ID if needed
        resolved_asset_id = resolve_asset_id(asset_id)

        # Build update payload with only provided fields
        payload = {}

        if name is not None:
            payload["name"] = name
        if description is not None:
            payload["description"] = description
        if asset_type is not None:
            payload["type"] = asset_type
        if ref_id is not None:
            payload["ref_id"] = ref_id
        if observation is not None:
            payload["observation"] = observation
        if reference_link is not None:
            payload["reference_link"] = reference_link
        if is_business_function is not None:
            payload["is_business_function"] = is_business_function
        if is_internet_facing is not None:
            payload["is_internet_facing"] = is_internet_facing
        if is_crown_jewel is not None:
            payload["is_crown_jewel"] = is_crown_jewel
        if dora_licenced_activity is not None:
            payload["dora_licenced_activity"] = dora_licenced_activity
        if dora_criticality_assessment is not None:
            payload["dora_criticality_assessment"] = dora_criticality_assessment
        if dora_criticality_justification is not None:
            payload["dora_criticality_justification"] = dora_criticality_justification
        if dora_discontinuing_impact is not None:
            payload["dora_discontinuing_impact"] = dora_discontinuing_impact
        if folder_id is not None:
            payload["folder"] = resolve_folder_id(folder_id)
        if filtering_labels is not None:
            payload["filtering_labels"] = filtering_labels
        if owner is not None:
            payload["owner"] = resolve_actor_ids(owner)
        if security_exceptions is not None:
            payload["security_exceptions"] = security_exceptions
        if support_assets is not None:
            payload["support_assets"] = support_assets

        if asset_class is not None:
            payload["asset_class"] = resolve_asset_class_id(asset_class)

        if parent_assets is not None:
            resolved_parents = []
            for parent in parent_assets:
                resolved_parents.append(resolve_asset_id(parent))
            payload["parent_assets"] = resolved_parents

        if applied_controls is not None:
            resolved_controls = []
            for control in applied_controls:
                resolved_controls.append(resolve_applied_control_id(control))
            payload["applied_controls"] = resolved_controls

        if vulnerabilities is not None:
            resolved_vulns = []
            for vuln in vulnerabilities:
                resolved_vulns.append(resolve_vulnerability_id(vuln))
            payload["vulnerabilities"] = resolved_vulns

        warning = ""
        if changes:
            # /object/ returns the stored (write-format) objectives and type;
            # the detail endpoint only returns display lists.
            fetch_res = make_get_request(f"/assets/{resolved_asset_id}/object/")
            if fetch_res.status_code != 200:
                return (
                    "Error updating asset: could not read the stored asset "
                    f"({fetch_res.status_code} - {fetch_res.text}); nothing sent"
                )
            current_asset = fetch_res.json() or {}
            payload.update(_build_asset_objectives(changes, current_asset))
            warning = _ignored_fields_warning(
                changes, asset_type or current_asset.get("type")
            )

        if not payload:
            return "Error: No fields provided to update"

        res = make_patch_request(f"/assets/{resolved_asset_id}/", payload)

        if res.status_code == 200:
            asset = res.json()
            return (
                f"Updated Asset: {asset.get('name')} (ID: {asset.get('id')})" + warning
            )
        else:
            return f"Error updating asset: {res.status_code} - {res.text}"
    except Exception as e:
        return f"Error in update_asset: {str(e)}"


async def update_team(
    team_id: str,
    name: str = None,
    description: str = None,
    folder_id: str = None,
    team_email: str = None,
    leader: str = None,
    deputies: list[str] = None,
    members: list[str] = None,
) -> str:
    """Update team properties

    Args:
        team_id: Team ID/name
        name: New name
        description: New description
        folder_id: Folder ID/name
        team_email: Team contact email
        leader: Leader as User UUID, email or name ("" to remove the leader)
        deputies: List of deputies as User UUIDs, emails or names (replaces existing)
        members: List of members as User UUIDs, emails or names (replaces existing)
    """
    try:
        resolved_team_id = resolve_team_id(team_id)

        payload = {}

        if name is not None:
            payload["name"] = name
        if description is not None:
            payload["description"] = description
        if folder_id is not None:
            payload["folder"] = resolve_folder_id(folder_id)
        if team_email is not None:
            payload["team_email"] = team_email
        if leader is not None:
            payload["leader"] = resolve_user_id(leader) if leader else None
        if deputies is not None:
            payload["deputies"] = resolve_user_ids(deputies)
        if members is not None:
            payload["members"] = resolve_user_ids(members)

        if not payload:
            return "Error: No fields provided to update"

        res = make_patch_request(f"/teams/{resolved_team_id}/", payload)

        if res.status_code == 200:
            team = res.json()
            return f"Updated team: {team.get('name')} (ID: {team.get('id')})"
        else:
            return f"Error updating team: {res.status_code} - {res.text}"
    except Exception as e:
        return f"Error in update_team: {str(e)}"


async def update_document(
    document_id: str,
    name: str = None,
    description: str = None,
    content: str = None,
    template_used: str = None,
    locale: str = None,
) -> str:
    """Update a managed document's metadata and/or markdown content

    Args:
        document_id: Document ID or name
        name: New name
        description: New description
        content: New markdown content for the latest revision. Only works while
            that revision is a draft or has changes requested — once it has
            been submitted for review or published it is locked; call
            create_document_draft first to start a new editable revision
        template_used: Reference ID of a document template
        locale: Locale code, e.g. "en", "fr"
    """
    try:
        resolved_id = resolve_managed_document_id(document_id)

        payload = {}
        if name is not None:
            payload["name"] = name
        if description is not None:
            payload["description"] = description
        if template_used is not None:
            payload["template_used"] = template_used
        if locale is not None:
            payload["locale"] = locale

        results = []

        if payload:
            res = make_patch_request(f"/managed-documents/{resolved_id}/", payload)
            if res.status_code != 200:
                return f"Error updating document: {res.status_code} - {res.text}"
            document = res.json()
            label = document.get("display_name") or document.get("name")
            results.append(f"Updated document: {label} (ID: {document.get('id')})")

        if content is not None:
            revision, error = _get_latest_revision(resolved_id)
            if error:
                return "Error: " + "; ".join(results + [error])
            rev_res = make_patch_request(
                f"/document-revisions/{revision['id']}/", {"content": content}
            )
            if rev_res.status_code != 200:
                return "Error: " + "; ".join(
                    results
                    + [
                        f"Error updating document content: {rev_res.status_code} - "
                        f"{rev_res.text}"
                    ]
                )
            results.append(
                f"Updated content (revision {revision.get('version_number', '?')})"
            )

        if not results:
            return "Error: No fields provided to update"

        return "; ".join(results)
    except Exception as e:
        return f"Error in update_document: {str(e)}"


async def update_folder(
    folder_id: str,
    name: str = None,
    description: str = None,
) -> str:
    """Update a domain (folder) - only provided fields are updated

    Args:
        folder_id: Folder ID/name
        name: New name
        description: New description
    """
    try:
        resolved_id = resolve_folder_id(folder_id)

        payload = {}

        if name is not None:
            payload["name"] = name
        if description is not None:
            payload["description"] = description

        if not payload:
            return "Error: No fields provided to update"

        res = make_patch_request(f"/folders/{resolved_id}/", payload)

        if res.status_code == 200:
            folder = res.json()
            return f"Updated folder: {folder.get('name')} (ID: {folder.get('id')})"
        else:
            return f"Error updating folder: {res.status_code} - {res.text}"
    except Exception as e:
        return f"Error in update_folder: {str(e)}"


async def update_user(
    user_id: str,
    first_name: str = None,
    last_name: str = None,
    email: str = None,
) -> str:
    """Update a user - only provided fields are updated

    Args:
        user_id: User UUID, exact email or exact full/first/last name
        first_name: New first name
        last_name: New last name
        email: New email (login identifier, also used for SSO matching)
    """
    try:
        resolved_id = resolve_user_id(user_id)

        payload = {}

        if first_name is not None:
            payload["first_name"] = first_name
        if last_name is not None:
            payload["last_name"] = last_name
        if email is not None:
            payload["email"] = email

        if not payload:
            return "Error: No fields provided to update"

        res = make_patch_request(f"/users/{resolved_id}/", payload)

        if res.status_code == 200:
            user = res.json()
            return f"Updated user: {user.get('email')} (ID: {user.get('id')})"
        else:
            return f"Error updating user: {res.status_code} - {res.text}"
    except Exception as e:
        return f"Error in update_user: {str(e)}"


async def update_evidence(
    evidence_id: str,
    name: str = None,
    description: str = None,
    folder_id: str = None,
) -> str:
    """Update an evidence - only provided fields are updated

    Args:
        evidence_id: Evidence UUID or name
        name: New name
        description: New description
        folder_id: Folder ID/name to move the evidence to
    """
    try:
        resolved_id = resolve_evidence_id(evidence_id)

        payload = {}

        if name is not None:
            payload["name"] = name
        if description is not None:
            payload["description"] = description
        if folder_id is not None:
            payload["folder"] = resolve_folder_id(folder_id)

        if not payload:
            return "Error: No fields provided to update"

        res = make_patch_request(f"/evidences/{resolved_id}/", payload)

        if res.status_code == 200:
            evidence = res.json()
            return (
                f"Updated evidence: {evidence.get('name')} (ID: {evidence.get('id')})"
            )
        else:
            return f"Error updating evidence: {res.status_code} - {res.text}"
    except Exception as e:
        return f"Error in update_evidence: {str(e)}"


async def update_risk_scenario(
    risk_scenario_id: str,
    name: str = None,
    description: str = None,
    risk_assessment_id: str = None,
    inherent_proba: int = None,
    inherent_impact: int = None,
    current_proba: int = None,
    current_impact: int = None,
    residual_proba: int = None,
    residual_impact: int = None,
    treatment: str = None,
    strength_of_knowledge: int = None,
    justification: str = None,
    ref_id: str = None,
    assets: list[str] = None,
    threats: list[str] = None,
    applied_controls: list[str] = None,
    existing_applied_controls: list[str] = None,
    vulnerabilities: list[str] = None,
    qualifications: list[str] = None,
    owner: list[str] = None,
) -> str:
    """Update risk scenario properties and ratings

    Args:
        risk_scenario_id: Scenario ID/name
        name: New name
        description: New description
        risk_assessment_id: Risk assessment ID/name
        inherent_proba: Inherent probability index (from risk matrix)
        inherent_impact: Inherent impact index (from risk matrix)
        current_proba: Current probability index (from risk matrix)
        current_impact: Current impact index (from risk matrix)
        residual_proba: Residual probability index (from risk matrix)
        residual_impact: Residual impact index (from risk matrix)
        treatment: open | mitigate | accept | avoid | transfer | cancelled
        strength_of_knowledge: -1 to 2
        justification: Justification text
        ref_id: Reference ID
        assets: List of asset IDs/names (replaces existing)
        threats: List of threat IDs/names (replaces existing)
        applied_controls: List of planned control IDs/names (replaces existing)
        existing_applied_controls: List of existing control IDs/names (replaces existing)
        vulnerabilities: List of vulnerability IDs/names exploited by this scenario (replaces existing)
        qualifications: List of qualifications: letters C/I/A(D)/T(P)
            (confidentiality/integrity/availability/proof), names or UUIDs (replaces existing)
        owner: List of owners (users or teams) as actor UUIDs, emails or names
            (replaces existing). Use get_users/get_teams to find a name, or
            list_objects("actors") for the exact Actor UUID
    """
    try:
        # Resolve risk scenario name to ID if needed
        resolved_scenario_id = resolve_risk_scenario_id(risk_scenario_id)

        # Build update payload with only provided fields
        payload = {}

        if name is not None:
            payload["name"] = name
        if description is not None:
            payload["description"] = description
        if inherent_proba is not None:
            payload["inherent_proba"] = inherent_proba
        if inherent_impact is not None:
            payload["inherent_impact"] = inherent_impact
        if current_proba is not None:
            payload["current_proba"] = current_proba
        if current_impact is not None:
            payload["current_impact"] = current_impact
        if residual_proba is not None:
            payload["residual_proba"] = residual_proba
        if residual_impact is not None:
            payload["residual_impact"] = residual_impact
        if treatment is not None:
            payload["treatment"] = treatment
        if strength_of_knowledge is not None:
            payload["strength_of_knowledge"] = strength_of_knowledge
        if justification is not None:
            payload["justification"] = justification
        if ref_id is not None:
            payload["ref_id"] = ref_id

        # Resolve risk assessment name to ID if needed
        if risk_assessment_id is not None:
            resolved_assessment_id = resolve_risk_assessment_id(risk_assessment_id)
            payload["risk_assessment"] = resolved_assessment_id

        # Resolve asset names to IDs if provided
        if assets is not None:
            resolved_assets = []
            for asset in assets:
                resolved_asset_id = resolve_asset_id(asset)
                resolved_assets.append(resolved_asset_id)
            payload["assets"] = resolved_assets

        # Resolve threat names to IDs if provided
        if threats is not None:
            from ..client import make_get_request, get_paginated_results

            resolved_threats = []
            for threat in threats:
                if _is_uuid(threat):
                    resolved_threats.append(threat)
                else:
                    threat_res = make_get_request("/threats/", params={"name": threat})
                    if threat_res.status_code == 200:
                        threat_data = threat_res.json()
                        threat_results = get_paginated_results(threat_data)
                        if threat_results:
                            resolved_threats.append(threat_results[0]["id"])
                        else:
                            raise ValueError(f"Threat '{threat}' not found")
                    else:
                        raise ValueError(f"Failed to look up threat '{threat}'")
            payload["threats"] = resolved_threats

        # Resolve applied control names to IDs if provided
        if applied_controls is not None:
            resolved_controls = []
            for control in applied_controls:
                resolved_control_id = resolve_applied_control_id(control)
                resolved_controls.append(resolved_control_id)
            payload["applied_controls"] = resolved_controls

        # Resolve existing applied control names to IDs if provided
        if existing_applied_controls is not None:
            resolved_existing_controls = []
            for control in existing_applied_controls:
                resolved_control_id = resolve_applied_control_id(control)
                resolved_existing_controls.append(resolved_control_id)
            payload["existing_applied_controls"] = resolved_existing_controls

        # Resolve vulnerability names to IDs if provided
        if vulnerabilities is not None:
            from ..resolvers import resolve_vulnerability_id

            resolved_vulnerabilities = []
            for vuln in vulnerabilities:
                resolved_vulnerabilities.append(resolve_vulnerability_id(vuln))
            payload["vulnerabilities"] = resolved_vulnerabilities

        if qualifications is not None:
            payload["qualifications"] = resolve_qualification_ids(qualifications)

        if owner is not None:
            payload["owner"] = resolve_actor_ids(owner)

        if not payload:
            return "Error: No fields provided to update"

        res = make_patch_request(f"/risk-scenarios/{resolved_scenario_id}/", payload)

        if res.status_code == 200:
            scenario = res.json()
            return f"Updated Risk scenario: {scenario.get('name')} (ID: {scenario.get('id')})"
        else:
            return f"Error updating risk scenario: {res.status_code} - {res.text}"
    except Exception as e:
        return f"Error in update_risk_scenario: {str(e)}"


async def update_applied_control(
    control_id: str,
    name: str = None,
    description: str = None,
    status: str = None,
    priority: int = None,
    category: str = None,
    csf_function: str = None,
    effort: str = None,
    cost: dict = None,
    control_impact: int = None,
    eta: str = None,
    start_date: str = None,
    expiry_date: str = None,
    link: str = None,
    ref_id: str = None,
    owner: list[str] = None,
    reference_control: str = None,
    add_evidences: list[str] = None,
    assets: list[str] = None,
) -> str:
    """Update applied control properties

    Args:
        control_id: Control ID/name
        name: New name
        description: New description
        status: to_do | in_progress | on_hold | active | degraded | deprecated | --
        priority: 1-4 (1=P1, 4=P4)
        category: policy | process | technical | physical | procedure
        csf_function: identify | protect | detect | respond | recover | govern
        effort: XS | S | M | L | XL
        cost: is a JSON object composed by follwing keys :
            currency: € (euros),
            amortization_period (typically 1 year),
            build: One-time implementation costs
                fixed_cost: monetary amount,
                people_days: person-days effort
            run: Annual operational costs
                fixed_cost: monetary amount
                people_days: person-days effort
        control_impact: 1-5 (1=Very Low, 5=Very High)
        eta: ETA date YYYY-MM-DD
        start_date: Start date YYYY-MM-DD
        expiry_date: Expiry date YYYY-MM-DD
        link: External link (e.g. Jira URL)
        ref_id: Reference ID
        owner: List of owners as actor UUIDs, emails or names (replaces existing)
        reference_control: Reference control UUID, URN, ref_id or name
        assets: List of asset IDs/names (replaces existing)
        add_evidences: Evidence IDs/names to link; existing links are kept
    """
    try:
        # Resolve control name to ID if needed
        resolved_control_id = resolve_applied_control_id(control_id)

        # Build update payload with only provided fields
        payload = {}

        if name is not None:
            payload["name"] = name
        if description is not None:
            payload["description"] = description
        if status is not None:
            payload["status"] = _normalize_applied_control_status(status)
        if priority is not None:
            payload["priority"] = priority
        if category is not None:
            payload["category"] = category
        if csf_function is not None:
            payload["csf_function"] = csf_function
        if effort is not None:
            payload["effort"] = effort
        if cost is not None:
            payload["cost"] = cost
        if control_impact is not None:
            payload["control_impact"] = control_impact
        if eta is not None:
            payload["eta"] = eta
        if start_date is not None:
            payload["start_date"] = start_date
        if expiry_date is not None:
            payload["expiry_date"] = expiry_date
        if link is not None:
            payload["link"] = link
        if ref_id is not None:
            payload["ref_id"] = ref_id
        if owner is not None:
            payload["owner"] = resolve_actor_ids(owner)
        if reference_control is not None:
            payload["reference_control"] = resolve_reference_control_id(
                reference_control
            )
        if assets is not None:
            payload["assets"] = [resolve_asset_id(asset) for asset in assets]
        if add_evidences:
            ids, error = _with_added_evidences(
                f"/applied-controls/{resolved_control_id}/", add_evidences
            )
            if error:
                return error
            payload["evidences"] = ids

        if not payload:
            return "Error: No fields provided to update"

        res = make_patch_request(f"/applied-controls/{resolved_control_id}/", payload)

        if res.status_code == 200:
            control = res.json()
            return f"Updated Applied control: {control.get('name')} (ID: {control.get('id')})"
        else:
            return f"Error updating applied control: {res.status_code} - {res.text}"
    except Exception as e:
        return f"Error in update_applied_control: {str(e)}"


def _with_added_evidences(endpoint, evidences):
    """The object's evidence ids plus `evidences`, or (None, error). Refuses when
    some current links are hidden from the caller: rewriting the list drops them."""
    res = make_get_request(endpoint)
    if res.status_code != 200:
        return None, f"Error reading current evidences: {res.status_code}"
    current = res.json().get("evidences")
    if current is None or any(not e.get("id") for e in current):
        return None, (
            "Error: this object has evidences you cannot see; "
            "adding through the API would unlink them. Add the evidence in the UI."
        )
    ids = [e["id"] for e in current]
    for evidence in evidences:
        evidence_id = resolve_evidence_id(evidence)
        if evidence_id not in ids:
            ids.append(evidence_id)
    return ids, None


RISK_ASSESSMENT_STATUSES = ["planned", "in_progress", "in_review", "done", "deprecated"]


async def update_risk_assessment(
    risk_assessment_id: str,
    name: str = None,
    description: str = None,
    version: str = None,
    ref_id: str = None,
    status: str = None,
    risk_tolerance: NumberOrText = None,
    eta: str = None,
    due_date: str = None,
) -> str:
    """Update risk assessment properties

    Args:
        risk_assessment_id: Risk assessment ID/name
        name: New name
        description: New description
        version: Version string
        ref_id: Reference ID
        status: planned | in_progress | in_review | done | deprecated
        risk_tolerance: Risk level index of the assessment's matrix (-1 = unset),
            or a risk level name/abbreviation (e.g. "High")
        eta: ETA date YYYY-MM-DD
        due_date: Due date YYYY-MM-DD
    """
    try:
        resolved_assessment_id = resolve_risk_assessment_id(risk_assessment_id)

        payload = {}

        if name is not None:
            payload["name"] = name
        if description is not None:
            payload["description"] = description
        if version is not None:
            payload["version"] = version
        if ref_id is not None:
            payload["ref_id"] = ref_id
        if status is not None:
            if status not in RISK_ASSESSMENT_STATUSES:
                return f"Error: Invalid status '{status}'. Must be one of: {', '.join(RISK_ASSESSMENT_STATUSES)}"
            payload["status"] = status
        if eta is not None:
            payload["eta"] = eta
        if due_date is not None:
            payload["due_date"] = due_date

        if risk_tolerance is not None:
            matrix_id = None
            if (
                isinstance(risk_tolerance, str)
                and not risk_tolerance.strip().lstrip("-").isdigit()
            ):
                # a level name: resolve it against the assessment's own matrix
                ra_res = make_get_request(
                    f"/risk-assessments/{resolved_assessment_id}/"
                )
                if ra_res.status_code != 200:
                    return f"Error fetching risk assessment: {ra_res.status_code} - {ra_res.text}"
                matrix = ra_res.json().get("risk_matrix")
                matrix_id = matrix.get("id") if isinstance(matrix, dict) else matrix
            payload["risk_tolerance"] = resolve_risk_level_index(
                risk_tolerance, matrix_id
            )

        if not payload:
            return "Error: No fields provided to update"

        res = make_patch_request(
            f"/risk-assessments/{resolved_assessment_id}/", payload
        )

        if res.status_code == 200:
            assessment = res.json()
            return f"Updated Risk assessment: {assessment.get('name')} (ID: {assessment.get('id')})"
        else:
            return f"Error updating risk assessment: {res.status_code} - {res.text}"
    except Exception as e:
        return f"Error in update_risk_assessment: {str(e)}"


PERIMETER_LC_STATUSES = [
    "undefined",
    "in_design",
    "in_dev",
    "in_prod",
    "eol",
    "dropped",
]


async def update_perimeter(
    perimeter_id: str,
    name: str = None,
    description: str = None,
    ref_id: str = None,
    lc_status: str = None,
    default_assignee: list[str] = None,
) -> str:
    """Update perimeter properties (the folder cannot be changed)

    Args:
        perimeter_id: Perimeter ID/name
        name: New name (must not contain "/")
        description: New description
        ref_id: Reference ID
        lc_status: undefined | in_design | in_dev | in_prod | eol | dropped
        default_assignee: List of default assignees as actor UUIDs, emails or names (replaces existing)
    """
    try:
        resolved_perimeter_id = resolve_perimeter_id(perimeter_id)

        payload = {}

        if name is not None:
            if "/" in name:
                return "Error: Perimeter name must not contain '/'"
            payload["name"] = name
        if description is not None:
            payload["description"] = description
        if ref_id is not None:
            payload["ref_id"] = ref_id
        if lc_status is not None:
            if lc_status not in PERIMETER_LC_STATUSES:
                return f"Error: Invalid lc_status '{lc_status}'. Must be one of: {', '.join(PERIMETER_LC_STATUSES)}"
            payload["lc_status"] = lc_status
        if default_assignee is not None:
            payload["default_assignee"] = resolve_actor_ids(default_assignee)

        if not payload:
            return "Error: No fields provided to update"

        res = make_patch_request(f"/perimeters/{resolved_perimeter_id}/", payload)

        if res.status_code == 200:
            perimeter = res.json()
            return f"Updated Perimeter: {perimeter.get('name')} (ID: {perimeter.get('id')})"
        else:
            return f"Error updating perimeter: {res.status_code} - {res.text}"
    except Exception as e:
        return f"Error in update_perimeter: {str(e)}"


async def update_requirement_assessment(
    requirement_assessment_id: str,
    status: str = None,
    result: str = None,
    observation: str = None,
    score: int = None,
    documentation_score: int = None,
    target_score: float = None,
    is_scored: bool = None,
    eta: str = None,
    due_date: str = None,
    selected: bool = None,
    applied_controls: list[str] = None,
    add_evidences: list[str] = None,
) -> str:
    """Update requirement assessment in audit. Use get_requirement_assessments() to find IDs

    Args:
        requirement_assessment_id: Requirement assessment UUID
        status: to_do | in_progress | in_review | done
        result: not_assessed | partially_compliant | non_compliant | compliant | not_applicable
        observation: Observation text
        score: Implementation score value (int, within the assessment's min/max score)
        documentation_score: Documentation score value (int, within the assessment's min/max score)
        target_score: Target score value (float)
        is_scored: Scored assessment flag
        eta: ETA date YYYY-MM-DD
        due_date: Due date YYYY-MM-DD
        selected: Applicability flag
        applied_controls: List of applied control IDs/names to associate with this requirement assessment. Can be None to leave unchanged, or empty list to clear associations. Elements should be strings representing control identifiers.
        add_evidences: Evidence IDs/names to link; existing links are kept
    """
    try:
        # Validate UUID
        resolved_id = resolve_requirement_assessment_id(requirement_assessment_id)

        # Build update payload with only provided fields
        payload = {}

        if status is not None:
            payload["status"] = status
        if result is not None:
            payload["result"] = result
        if observation is not None:
            payload["observation"] = observation
        if score is not None:
            payload["score"] = score
        if documentation_score is not None:
            payload["documentation_score"] = documentation_score
        if target_score is not None:
            payload["target_score"] = target_score
        if is_scored is not None:
            payload["is_scored"] = is_scored
        if eta is not None:
            payload["eta"] = eta
        if due_date is not None:
            payload["due_date"] = due_date
        if selected is not None:
            payload["selected"] = selected
        if applied_controls is not None:
            resolved_controls = []
            for control in applied_controls:
                resolved_control_id = resolve_applied_control_id(control)
                resolved_controls.append(resolved_control_id)
            payload["applied_controls"] = resolved_controls
        if add_evidences:
            ids, error = _with_added_evidences(
                f"/requirement-assessments/{resolved_id}/", add_evidences
            )
            if error:
                return error
            payload["evidences"] = ids

        if not payload:
            return "Error: No fields provided to update"

        res = make_patch_request(f"/requirement-assessments/{resolved_id}/", payload)

        if res.status_code == 200:
            req_assessment = res.json()
            req_name = req_assessment.get("name", "N/A")
            return f"Updated Requirement assessment: {req_name} (ID: {req_assessment.get('id')})"
        else:
            return (
                f"Error updating requirement assessment: {res.status_code} - {res.text}"
            )
    except Exception as e:
        return f"Error in update_requirement_assessment: {str(e)}"


async def update_requirement_assessments(
    compliance_assessment_id: str,
    updates: list[dict],
) -> str:
    """Batch update requirement assessments of a compliance assessment. Each update targets a requirement by ref_id and sets its own fields. Ideal for importing audit results from files.

    Before calling, normalize result values to: not_assessed | partially_compliant | non_compliant | compliant | not_applicable.
    Common mappings: Yes/Oui/Conforme/Implemented/Met/Pass → compliant, No/Non/Non-conforme/Not implemented/Not met/Fail → non_compliant, Partial/In progress → partially_compliant, N/A → not_applicable.

    Args:
        compliance_assessment_id: Compliance assessment ID or name (required)
        updates: List of update objects. Each object must have "ref_id" (str) to identify the requirement, plus any fields to update: "result" (not_assessed|partially_compliant|non_compliant|compliant|not_applicable), "status" (to_do|in_progress|in_review|done), "observation" (str), "score" (int), "documentation_score" (int), "target_score" (float), "is_scored" (bool), "eta" (YYYY-MM-DD), "due_date" (YYYY-MM-DD), "selected" (bool).
    """
    try:
        if not updates:
            return "Error: No updates provided"

        # Resolve compliance assessment
        resolved_ca_id = resolve_compliance_assessment_id(compliance_assessment_id)

        # Fetch all requirement assessments for this compliance assessment once
        # max_items=None: this lookup drives a bulk write. A capped fetch would
        # not truncate output, it would silently report existing requirements as
        # "not found" and skip their updates.
        all_ras, error = fetch_all_results(
            "/requirement-assessments/",
            params={"compliance_assessment": resolved_ca_id},
            max_items=None,
        )
        if error:
            return f"Error fetching requirement assessments: {error}"

        # Build a case-insensitive lookup: ref_id (lowered) → RA id
        # The actual ref_id lives on the nested requirement object, not on the RA itself
        ref_id_to_ra = {}
        for ra in all_ras:
            req_obj = ra.get("requirement") or {}
            ref = req_obj.get("ref_id") if isinstance(req_obj, dict) else None
            if not ref:
                ref = ra.get("ref_id")
            if ref:
                ref_id_to_ra[ref.strip().lower()] = ra["id"]

        succeeded = []
        failed = []
        not_found = []

        for update in updates:
            ref_id = update.get("ref_id")
            if not ref_id:
                failed.append("Missing ref_id in update entry")
                continue

            ra_id = ref_id_to_ra.get(ref_id.strip().lower())
            if not ra_id:
                not_found.append(ref_id)
                continue

            # Build payload from allowed fields
            payload = {}
            for field in (
                "status",
                "result",
                "observation",
                "score",
                "documentation_score",
                "target_score",
                "is_scored",
                "eta",
                "due_date",
                "selected",
            ):
                if field in update and update[field] is not None:
                    payload[field] = update[field]

            if not payload:
                failed.append(f"{ref_id}: no fields to update")
                continue

            res = make_patch_request(f"/requirement-assessments/{ra_id}/", payload)
            if res.status_code == 200:
                succeeded.append(ref_id)
            else:
                failed.append(f"{ref_id}: {res.status_code} - {res.text}")

        # Build response
        total = len(updates)
        parts = [
            f"Processed {total} updates: {len(succeeded)} succeeded, {len(failed)} failed, {len(not_found)} not found"
        ]
        if not_found:
            parts.append(
                f"\nRef IDs not found in compliance assessment:\n"
                + ", ".join(not_found)
            )
        if failed:
            parts.append(f"\nFailed:\n" + "\n".join(f"  - {f}" for f in failed))

        return "\n".join(parts)
    except Exception as e:
        return f"Error in update_requirement_assessments: {str(e)}"


async def update_quantitative_risk_study(
    study_id: str,
    name: str = None,
    description: str = None,
    status: str = None,
    loss_threshold: float = None,
    risk_tolerance_point1_probability: float = None,
    risk_tolerance_point1_acceptable_loss: float = None,
    risk_tolerance_point2_probability: float = None,
    risk_tolerance_point2_acceptable_loss: float = None,
    observation: str = None,
) -> str:
    """Update quantitative risk study. Risk tolerance curve auto-regenerates when points modified

    Args:
        study_id: Study ID/name
        name: New name
        description: New description
        status: planned | in_progress | in_review | done | deprecated
        loss_threshold: Loss threshold (monetary)
        risk_tolerance_point1_probability: Point1 probability (0.0-1.0, e.g. 0.01=1%)
        risk_tolerance_point1_acceptable_loss: Point1 acceptable loss (monetary)
        risk_tolerance_point2_probability: Point2 probability (0.0-1.0, e.g. 0.001=0.1%)
        risk_tolerance_point2_acceptable_loss: Point2 acceptable loss (monetary)
        observation: Observation text
    """
    try:
        from ..resolvers import resolve_id_or_name

        # Resolve study name to ID if needed
        resolved_study_id = resolve_id_or_name(
            study_id, "/crq/quantitative-risk-studies/"
        )

        # First, get current study to preserve existing risk tolerance if partially updating
        get_res = make_get_request(
            f"/crq/quantitative-risk-studies/{resolved_study_id}/"
        )
        if get_res.status_code != 200:
            return f"Error fetching study: {get_res.status_code} - {get_res.text}"

        current_study = get_res.json()
        current_risk_tolerance = current_study.get("risk_tolerance") or {"points": {}}

        # Build update payload with only provided fields
        payload = {}

        if name is not None:
            payload["name"] = name
        if description is not None:
            payload["description"] = description
        if status is not None:
            payload["status"] = status
        if loss_threshold is not None:
            payload["loss_threshold"] = loss_threshold
        if observation is not None:
            payload["observation"] = observation

        # Handle risk_tolerance updates
        risk_tolerance_updated = False
        if any(
            [
                risk_tolerance_point1_probability is not None,
                risk_tolerance_point1_acceptable_loss is not None,
                risk_tolerance_point2_probability is not None,
                risk_tolerance_point2_acceptable_loss is not None,
            ]
        ):
            # Start with current risk_tolerance
            updated_risk_tolerance = current_risk_tolerance.copy()
            if "points" not in updated_risk_tolerance:
                updated_risk_tolerance["points"] = {}

            # Update point1 values if provided
            if (
                risk_tolerance_point1_probability is not None
                or risk_tolerance_point1_acceptable_loss is not None
            ):
                if "point1" not in updated_risk_tolerance["points"]:
                    updated_risk_tolerance["points"]["point1"] = {}

                if risk_tolerance_point1_probability is not None:
                    updated_risk_tolerance["points"]["point1"]["probability"] = (
                        risk_tolerance_point1_probability
                    )
                    risk_tolerance_updated = True
                if risk_tolerance_point1_acceptable_loss is not None:
                    updated_risk_tolerance["points"]["point1"]["acceptable_loss"] = (
                        risk_tolerance_point1_acceptable_loss
                    )
                    risk_tolerance_updated = True

            # Update point2 values if provided
            if (
                risk_tolerance_point2_probability is not None
                or risk_tolerance_point2_acceptable_loss is not None
            ):
                if "point2" not in updated_risk_tolerance["points"]:
                    updated_risk_tolerance["points"]["point2"] = {}

                if risk_tolerance_point2_probability is not None:
                    updated_risk_tolerance["points"]["point2"]["probability"] = (
                        risk_tolerance_point2_probability
                    )
                    risk_tolerance_updated = True
                if risk_tolerance_point2_acceptable_loss is not None:
                    updated_risk_tolerance["points"]["point2"]["acceptable_loss"] = (
                        risk_tolerance_point2_acceptable_loss
                    )
                    risk_tolerance_updated = True

            if risk_tolerance_updated:
                # Remove curve_data to force regeneration
                if "curve_data" in updated_risk_tolerance:
                    del updated_risk_tolerance["curve_data"]
                payload["risk_tolerance"] = updated_risk_tolerance

        if not payload:
            return "Error: No fields provided to update"

        res = make_patch_request(
            f"/crq/quantitative-risk-studies/{resolved_study_id}/", payload
        )

        if res.status_code == 200:
            study = res.json()
            return f"Updated Quantitative risk study: {study.get('name')} (ID: {study.get('id')})"
        else:
            return f"Error updating quantitative risk study: {res.status_code} - {res.text}"
    except Exception as e:
        return f"Error in update_quantitative_risk_study: {str(e)}"


async def update_quantitative_risk_scenario(
    scenario_id: str,
    name: str = None,
    description: str = None,
    status: str = None,
    priority: int = None,
    observation: str = None,
    assets: list[str] = None,
    threats: list[str] = None,
) -> str:
    """Update quantitative risk scenario

    Args:
        scenario_id: Scenario ID/name
        name: New name
        description: New description
        status: draft | open | mitigate | accept | transfer
        priority: 1-4 (1=P1, 4=P4)
        observation: Observation text
        assets: List of asset IDs/names (replaces existing)
        threats: List of threat IDs/names (replaces existing)
    """
    try:
        from ..resolvers import resolve_id_or_name, resolve_asset_id

        # Resolve scenario name to ID if needed
        resolved_scenario_id = resolve_id_or_name(
            scenario_id, "/crq/quantitative-risk-scenarios/"
        )

        # Build update payload with only provided fields
        payload = {}

        if name is not None:
            payload["name"] = name
        if description is not None:
            payload["description"] = description
        if status is not None:
            payload["status"] = status
        if priority is not None:
            payload["priority"] = priority
        if observation is not None:
            payload["observation"] = observation

        # Resolve asset names to IDs if provided
        if assets is not None:
            resolved_assets = []
            for asset in assets:
                resolved_asset_id = resolve_asset_id(asset)
                resolved_assets.append(resolved_asset_id)
            payload["assets"] = resolved_assets

        # Resolve threat names to IDs if provided
        if threats is not None:
            from ..client import make_get_request, get_paginated_results

            resolved_threats = []
            for threat in threats:
                if _is_uuid(threat):
                    resolved_threats.append(threat)
                else:
                    threat_res = make_get_request("/threats/", params={"name": threat})
                    if threat_res.status_code == 200:
                        threat_data = threat_res.json()
                        threat_results = get_paginated_results(threat_data)
                        if threat_results:
                            resolved_threats.append(threat_results[0]["id"])
                        else:
                            raise ValueError(f"Threat '{threat}' not found")
                    else:
                        raise ValueError(f"Failed to look up threat '{threat}'")
            payload["threats"] = resolved_threats

        if not payload:
            return "Error: No fields provided to update"

        res = make_patch_request(
            f"/crq/quantitative-risk-scenarios/{resolved_scenario_id}/", payload
        )

        if res.status_code == 200:
            scenario = res.json()
            return f"Updated Quantitative risk scenario: {scenario.get('name')} (ID: {scenario.get('id')})"
        else:
            return f"Error updating quantitative risk scenario: {res.status_code} - {res.text}"
    except Exception as e:
        return f"Error in update_quantitative_risk_scenario: {str(e)}"


async def update_quantitative_risk_hypothesis(
    hypothesis_id: str,
    name: str = None,
    description: str = None,
    probability: float = None,
    impact_lb: float = None,
    impact_ub: float = None,
    impact_distribution: str = None,
    is_selected: bool = None,
    observation: str = None,
    existing_applied_controls: list[str] = None,
    added_applied_controls: list[str] = None,
) -> str:
    """Update quantitative risk hypothesis

    Args:
        hypothesis_id: Hypothesis ID/name
        name: New name
        description: New description
        probability: Probability 0.0-1.0
        impact_lb: Impact lower bound
        impact_ub: Impact upper bound
        impact_distribution: Distribution model (e.g. LOGNORMAL-CI90)
        is_selected: Selected flag (for residual scenarios)
        observation: Observation text
        existing_applied_controls: List of existing control IDs/names (replaces existing)
        added_applied_controls: List of added control IDs/names (replaces existing)
    """
    try:
        from ..resolvers import resolve_id_or_name

        # Resolve hypothesis name to ID if needed
        resolved_hypothesis_id = resolve_id_or_name(
            hypothesis_id, "/crq/quantitative-risk-hypotheses/"
        )

        # First, get current hypothesis to preserve existing parameters
        get_res = make_get_request(
            f"/crq/quantitative-risk-hypotheses/{resolved_hypothesis_id}/"
        )
        if get_res.status_code != 200:
            return f"Error fetching hypothesis: {get_res.status_code} - {get_res.text}"

        current_hypothesis = get_res.json()
        current_parameters = current_hypothesis.get("parameters") or {}

        # Build update payload with only provided fields
        payload = {}

        if name is not None:
            payload["name"] = name
        if description is not None:
            payload["description"] = description
        if is_selected is not None:
            payload["is_selected"] = is_selected
        if observation is not None:
            payload["observation"] = observation

        # Handle parameters update
        parameters_updated = False
        updated_parameters = current_parameters.copy()

        if probability is not None:
            updated_parameters["probability"] = probability
            parameters_updated = True

        # Update impact if any impact field is provided
        if (
            impact_lb is not None
            or impact_ub is not None
            or impact_distribution is not None
        ):
            # Get current impact or initialize
            current_impact = updated_parameters.get("impact", {})

            if impact_lb is not None:
                current_impact["lb"] = impact_lb
                parameters_updated = True
            if impact_ub is not None:
                current_impact["ub"] = impact_ub
                parameters_updated = True
            if impact_distribution is not None:
                current_impact["distribution"] = impact_distribution
                parameters_updated = True

            updated_parameters["impact"] = current_impact

        if parameters_updated:
            payload["parameters"] = updated_parameters

        # Resolve existing applied control names to IDs if provided
        if existing_applied_controls is not None:
            from ..resolvers import resolve_applied_control_id

            resolved_existing = []
            for control in existing_applied_controls:
                resolved_control_id = resolve_applied_control_id(control)
                resolved_existing.append(resolved_control_id)
            payload["existing_applied_controls"] = resolved_existing

        # Resolve added applied control names to IDs if provided
        if added_applied_controls is not None:
            from ..resolvers import resolve_applied_control_id

            resolved_added = []
            for control in added_applied_controls:
                resolved_control_id = resolve_applied_control_id(control)
                resolved_added.append(resolved_control_id)
            payload["added_applied_controls"] = resolved_added

        if not payload:
            return "Error: No fields provided to update"

        res = make_patch_request(
            f"/crq/quantitative-risk-hypotheses/{resolved_hypothesis_id}/", payload
        )

        if res.status_code == 200:
            hypothesis = res.json()
            return f"Updated Quantitative risk hypothesis: {hypothesis.get('name')} (ID: {hypothesis.get('id')})"
        else:
            return f"Error updating quantitative risk hypothesis: {res.status_code} - {res.text}"
    except Exception as e:
        return f"Error in update_quantitative_risk_hypothesis: {str(e)}"


async def update_task_template(
    task_id: str,
    name: str = None,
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
    enabled: bool = None,
    link: str = None,
    folder_id: str = None,
    assigned_to: list[str] = None,
    assets: list[str] = None,
    vulnerabilities: list[str] = None,
    applied_controls: list[str] = None,
    compliance_assessments: list[str] = None,
    risk_assessments: list[str] = None,
    findings_assessment: list[str] = None,
) -> str:
    """Update task template properties

    Setting any schedule_* field replaces the whole schedule (not a partial
    merge) and makes the template recurrent automatically unless is_recurrent
    is passed explicitly.

    Args:
        task_id: Task template ID/name (required)
        name: Task template name
        description: Description
        status: Status
        observation: Observation text
        evidences: Array of evidence UUIDs
        task_date: Task date (YYYY-MM-DD)
        is_recurrent: Recurrent flag (defaults to True when a schedule is
            given)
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
        folder_id: Folder ID/name
        assigned_to: List of assignees as actor UUIDs, emails or names
        assets: List of asset IDs/names (resolved within folder_id when given; replaces existing)
        vulnerabilities: List of vulnerability IDs/names; replaces existing
        applied_controls: List of applied control IDs/names to associate with this task template. Can be None to leave unchanged, or empty list to clear associations. Elements should be strings representing control identifiers.
        compliance_assessments: Array of compliance assessment UUIDs
        risk_assessments: Array of risk assessment UUIDs
        findings_assessment: Array of finding assessment UUIDs
    """
    try:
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

        if schedule is not None and is_recurrent is None:
            is_recurrent = True

        # Build update payload with only provided fields
        payload = {}

        if name is not None:
            payload["name"] = name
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
        if is_recurrent is not None:
            payload["is_recurrent"] = is_recurrent
        if ref_id is not None:
            payload["ref_id"] = ref_id
        if schedule is not None:
            payload["schedule"] = schedule
        if enabled is not None:
            payload["enabled"] = enabled
        if link is not None:
            payload["link"] = link
        if assigned_to is not None:
            payload["assigned_to"] = resolve_actor_ids(assigned_to)
        # Resolve folder name to ID if provided
        resolved_folder_id = None
        if folder_id is not None:
            resolved_folder_id = resolve_folder_id(folder_id)
            payload["folder"] = resolved_folder_id

        if assets is not None:
            payload["assets"] = [
                resolve_asset_id(asset, folder_id=resolved_folder_id)
                for asset in assets
            ]
        if applied_controls is not None:
            resolved_controls = []
            for control in applied_controls:
                resolved_control_id = resolve_applied_control_id(control)
                resolved_controls.append(resolved_control_id)
            payload["applied_controls"] = resolved_controls
        if compliance_assessments is not None:
            payload["compliance_assessments"] = compliance_assessments
        if risk_assessments is not None:
            payload["risk_assessments"] = risk_assessments
        if findings_assessment is not None:
            payload["findings_assessment"] = findings_assessment
        if vulnerabilities is not None:
            payload["vulnerabilities"] = [
                resolve_vulnerability_id(v) for v in vulnerabilities
            ]

        if not payload:
            return "Error: No fields provided to update"

        # Resolve task name to ID if needed
        resolved_task_id = resolve_task_template_id(task_id)

        res = make_patch_request(f"/task-templates/{resolved_task_id}/", payload)

        if res.status_code == 200:
            task = res.json()
            return f"Updated task template: {task.get('name')} (ID: {task.get('id')})"
        else:
            return f"Error updating task template: {res.status_code} - {res.text}"
    except Exception as e:
        return f"Error in update_task_template: {str(e)}"


TASK_NODE_STATUSES = ["pending", "in_progress", "completed", "cancelled"]


async def update_task_node(
    task_node_id: str = None,
    task_template: str = None,
    due_date: str = None,
    status: str = None,
    observation: str = None,
) -> str:
    """Update one occurrence (TaskNode) of a recurring task template: its status
    and/or observation. observation is a plain text field with no size limit
    (backed by a TEXT column) - a full markdown review report fits fine.

    Identify the occurrence either directly by task_node_id (from
    get_task_nodes or list_objects("task_nodes")), or by task_template +
    due_date - e.g. "the January occurrence" of a monthly control.

    Args:
        task_node_id: Task node UUID
        task_template: Task template ID/name (used with due_date instead of task_node_id)
        due_date: Due date of the occurrence: exact YYYY-MM-DD, or YYYY-MM to
            match a whole month (must be unambiguous - exactly one occurrence)
        status: pending | in_progress | completed | cancelled
        observation: Observation text (markdown supported)
    """
    try:
        if task_node_id:
            if not _is_uuid(task_node_id):
                return f"Error: task_node_id must be a UUID, got '{task_node_id}'"
            resolved_id = task_node_id
        elif task_template and due_date:
            resolved_template_id = resolve_task_template_id(task_template)
            params = {"task_template": resolved_template_id}
            if len(due_date) == 7:
                year, month = due_date.split("-")
                params["due_date__year"] = year
                params["due_date__month"] = month
            else:
                params["due_date"] = due_date

            nodes, error = fetch_all_results("/task-nodes/", params=params)
            if error:
                return f"Error finding task occurrence: {error}"
            if not nodes:
                return (
                    f"Error: No task occurrence found for template "
                    f"'{task_template}' due {due_date}"
                )
            if len(nodes) > 1:
                dates = [n.get("due_date") for n in nodes]
                return (
                    f"Error: Ambiguous occurrence, found {len(nodes)} for "
                    f"{due_date}: {dates}. Pass an exact YYYY-MM-DD or task_node_id"
                )
            resolved_id = nodes[0]["id"]
        else:
            return "Error: Pass either task_node_id, or both task_template and due_date"

        payload = {}
        if status is not None:
            if status not in TASK_NODE_STATUSES:
                return f"Error: Invalid status '{status}'. Must be one of: {', '.join(TASK_NODE_STATUSES)}"
            payload["status"] = status
        if observation is not None:
            payload["observation"] = observation

        if not payload:
            return "Error: No fields provided to update"

        res = make_patch_request(f"/task-nodes/{resolved_id}/", payload)

        if res.status_code == 200:
            node = res.json()
            return (
                f"Updated task occurrence (ID: {node.get('id', resolved_id)}, "
                f"due {node.get('due_date', 'N/A')}): status={node.get('status')}"
            )
        else:
            return f"Error updating task occurrence: {res.status_code} - {res.text}"
    except Exception as e:
        return f"Error in update_task_node: {str(e)}"


async def delete_task_template(task_id: str) -> str:
    """Delete task template

    Args:
        task_id: Task template ID/name
    """
    try:
        # Resolve task name to ID if needed
        resolved_task_id = resolve_task_template_id(task_id)

        res = make_delete_request(f"/task-templates/{resolved_task_id}/")

        if res.status_code == 204:
            return f"Deleted task template (ID: {resolved_task_id})"
        else:
            return f"Error deleting task template: {res.status_code} - {res.text}"
    except Exception as e:
        return f"Error in delete_task_template: {str(e)}"


async def update_vulnerability(
    vulnerability_id: str,
    name: str = None,
    description: str = None,
    observation: str = None,
    owner: list[str] = None,
    ref_id: str = None,
    status: str = None,
    severity: int = None,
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
    """Partially update a vulnerability (only provided fields are updated)

    Args:
        vulnerability_id: Vulnerability UUID or name
        name: New name
        description: New description
        observation: How the vulnerability is handled (markdown)
        owner: List of owners as actor UUIDs, emails or names (replaces existing)
        ref_id: Reference ID (e.g. CVE identifier)
        status: -- | potential | exploitable | mitigated | fixed | not_exploitable | unaffected
        severity: -1 (undefined) | 0 (info) | 1 (low) | 2 (medium) | 3 (high) | 4 (critical)
        folder_id: Folder ID/name
        filtering_labels: List of label UUIDs
        applied_controls: List of applied control IDs/names
        assets: List of asset IDs/names
        security_exceptions: List of security exception UUIDs
        evidences: List of evidence IDs/names (replaces existing)
        incidents: List of incident IDs/names (replaces existing)
        task_templates: List of task IDs/names (replaces existing)
        security_advisories: List of security advisory UUIDs, ref_ids (e.g. 'CVE-2021-44228') or names (replaces existing)
        detected_at: Detection date (YYYY-MM-DD)
        published_date: Publication date of the advisory (YYYY-MM-DD)
        due_date: Due date (YYYY-MM-DD); computed from the SLA policy when left empty
        eta: Expected resolution date (YYYY-MM-DD)
        remediated_at: Remediation date (YYYY-MM-DD); kept whatever the status, and set to today when the status becomes resolved without one
    """
    try:
        from ..resolvers import (
            resolve_vulnerability_id,
            resolve_folder_id,
            resolve_asset_id,
            resolve_applied_control_id,
            resolve_evidence_id,
            resolve_incident_id,
            resolve_security_advisory_id,
            resolve_task_template_id,
        )

        resolved_id = resolve_vulnerability_id(vulnerability_id)

        payload = {}

        if name is not None:
            payload["name"] = name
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
        if folder_id is not None:
            payload["folder"] = resolve_folder_id(folder_id)
        if filtering_labels is not None:
            payload["filtering_labels"] = filtering_labels
        if applied_controls is not None:
            resolved_controls = [
                resolve_applied_control_id(c) for c in applied_controls
            ]
            payload["applied_controls"] = resolved_controls
        if assets is not None:
            resolved_assets = [resolve_asset_id(a) for a in assets]
            payload["assets"] = resolved_assets
        if security_exceptions is not None:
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

        if not payload:
            return "Error: No fields provided to update"

        res = make_patch_request(f"/vulnerabilities/{resolved_id}/", payload)

        if res.status_code == 200:
            vuln = res.json()
            return f"Updated vulnerability: {vuln.get('name')} (ID: {vuln.get('id')})"
        else:
            return f"Error updating vulnerability: {res.status_code} - {res.text}"
    except Exception as e:
        return f"Error in update_vulnerability: {str(e)}"


async def update_findings_assessment(
    findings_assessment_id: str,
    name: str = None,
    description: str = None,
    ref_id: str = None,
    version: str = None,
    category: str = None,
    status: str = None,
    folder_id: str = None,
    perimeter_id: str = None,
    compliance_assessment_id: str = None,
    authors: list[str] = None,
    reviewers: list[str] = None,
    start_date: str = None,
    reported_at: str = None,
    eta: str = None,
    due_date: str = None,
    objectives: str = None,
    budget: float = None,
    expenses: float = None,
    reference_link: str = None,
    observation: str = None,
    evidences: list[str] = None,
    filtering_labels: list[str] = None,
    is_locked: bool = None,
) -> str:
    """Partially update a findings assessment (findings binder; only provided fields are updated)

    Lists replace the existing set; pass an empty list to clear one, and an
    empty string to clear the perimeter, the audit or a date. The findings
    themselves are changed with create_finding and update_finding.
    A locked binder is refused by the backend, unless is_locked=false is given
    too; its error is returned as is.

    Args:
        findings_assessment_id: Findings assessment UUID or exact name (an ambiguous name is refused)
        name: New name
        description: New description
        ref_id: Reference ID
        version: Version
        category: -- | pentest | threat_hunting | red_teaming | audit | self_identified | posture | responsible_disclosure
        status: planned | in_progress | in_review | done | deprecated (moving to deprecated always locks the binder)
        folder_id: Folder ID/name (its findings move along; a binder with a perimeter cannot move to Global)
        perimeter_id: Perimeter ID/name (moves the binder and its findings to the perimeter's folder, whatever folder_id says)
        compliance_assessment_id: ID/name of the audit whose findings the binder captures
        authors: List of authors as actor UUIDs, emails or names (replaces existing)
        reviewers: List of reviewers as actor UUIDs, emails or names (replaces existing)
        start_date: Start date (YYYY-MM-DD)
        reported_at: Report date (YYYY-MM-DD)
        eta: Estimated completion date (YYYY-MM-DD)
        due_date: Due date (YYYY-MM-DD)
        objectives: Objectives
        budget: Budget (>= 0)
        expenses: Budget consumed so far (>= 0)
        reference_link: External URL (e.g. report, ticket)
        observation: Observation
        evidences: List of evidence IDs/names (replaces existing)
        filtering_labels: List of label UUIDs (replaces existing)
        is_locked: Lock (true) or unlock (false) the binder and its findings
    """
    try:
        from ..resolvers import resolve_findings_assessment_id

        payload = _findings_assessment_payload(
            name=name,
            description=description,
            ref_id=ref_id,
            version=version,
            category=category,
            status=status,
            folder_id=folder_id,
            perimeter_id=perimeter_id,
            compliance_assessment_id=compliance_assessment_id,
            authors=authors,
            reviewers=reviewers,
            start_date=start_date,
            reported_at=reported_at,
            eta=eta,
            due_date=due_date,
            objectives=objectives,
            budget=budget,
            expenses=expenses,
            reference_link=reference_link,
            observation=observation,
            evidences=evidences,
            filtering_labels=filtering_labels,
            is_locked=is_locked,
        )
        if not payload:
            return "Error: No fields provided to update"

        resolved_id = resolve_findings_assessment_id(findings_assessment_id)
        res = make_patch_request(f"/findings-assessments/{resolved_id}/", payload)

        if res.status_code == 200:
            binder = res.json()
            result = (
                f"Updated findings assessment: {binder.get('name')} "
                f"(ID: {binder.get('id')})"
            )
            # The perimeter's folder can win over the one asked for.
            folder = binder.get("folder")
            asked = payload.get("folder")
            if asked and folder and str(folder).lower() != asked.lower():
                result += (
                    "\nWarning: it was not moved to the folder asked for, because of "
                    f"its perimeter. It is in folder {folder}."
                )
            return result
        else:
            return f"Error updating findings assessment: {res.status_code} - {res.text}"
    except Exception as e:
        return f"Error in update_findings_assessment: {str(e)}"


async def delete_findings_assessment(findings_assessment_id: str) -> str:
    """Delete a findings assessment (findings binder) AND all the findings it contains

    Cannot be undone, and a locked binder is deleted too: confirm with the user
    first. To keep the history, set the status to deprecated instead.

    Args:
        findings_assessment_id: Findings assessment UUID. Names are refused: by the
            time of the call, a name could point to another one than the user confirmed
    """
    if not _is_uuid(findings_assessment_id):
        return (
            "Error: delete_findings_assessment needs the UUID, not a name. Find it "
            "with list_objects('findings_assessments') and confirm it with the user."
        )
    try:
        res = make_delete_request(f"/findings-assessments/{findings_assessment_id}/")

        if res.status_code == 204:
            return (
                "Deleted findings assessment and its findings "
                f"(ID: {findings_assessment_id})"
            )
        else:
            return f"Error deleting findings assessment: {res.status_code} - {res.text}"
    except Exception as e:
        return f"Error in delete_findings_assessment: {str(e)}"


async def update_finding(
    finding_id: str,
    name: str = None,
    severity: str = None,
    description: str = None,
    status: str = None,
    eta: str = None,
    evidences: list[str] = None,
    ref_id: str = None,
) -> str:
    """Partially update a finding (only provided fields are updated)

    No duplicate check on the name: like the app, two findings may share the
    same name in one binder. A finding of a locked binder is refused by the
    backend, whose error is returned as is.

    Args:
        finding_id: Finding UUID or exact name (an ambiguous name is refused)
        name: New name
        severity: undefined | info | low | medium | high | critical (case-insensitive)
        description: New description
        status: -- | identified | confirmed | dismissed | assigned | in_progress | mitigated | resolved | closed | deprecated
        eta: Expected resolution date (YYYY-MM-DD)
        evidences: List of evidence IDs/names (replaces existing)
        ref_id: Reference ID
    """
    if severity is not None and _severity_value(severity) is None:
        return _invalid_severity_error(severity)
    try:
        from ..resolvers import resolve_evidence_id, resolve_finding_id

        payload = {}
        if name is not None:
            payload["name"] = name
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

        if not payload:
            return "Error: No fields provided to update"

        resolved_id = resolve_finding_id(finding_id)
        res = make_patch_request(f"/findings/{resolved_id}/", payload)

        if res.status_code == 200:
            finding = res.json()
            return (
                f"Updated finding: {finding.get('name')} (ID: {finding.get('id')}, "
                f"severity: {_severity_label(finding.get('severity'))})"
            )
        else:
            return f"Error updating finding: {res.status_code} - {res.text}"
    except Exception as e:
        return f"Error in update_finding: {str(e)}"


async def delete_vulnerability(vulnerability_id: str) -> str:
    """Delete a vulnerability

    Args:
        vulnerability_id: Vulnerability UUID or name
    """
    try:
        from ..resolvers import resolve_vulnerability_id

        resolved_id = resolve_vulnerability_id(vulnerability_id)

        res = make_delete_request(f"/vulnerabilities/{resolved_id}/")

        if res.status_code == 204:
            return f"Deleted vulnerability (ID: {resolved_id})"
        else:
            return f"Error deleting vulnerability: {res.status_code} - {res.text}"
    except Exception as e:
        return f"Error in delete_vulnerability: {str(e)}"


async def update_security_advisory(
    advisory_id: str,
    ref_id: str = None,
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
) -> str:
    """Partially update a security advisory (only provided fields are updated)

    Prefer enrich_security_advisory to fill CVSS/EPSS/description from NVD/EUVD
    rather than typing them. Advisories loaded from a library are read-only;
    the backend error is returned as is.

    Args:
        advisory_id: Advisory UUID, ref_id (e.g. 'CVE-2021-44228') or exact name
        ref_id: New identifier
        name: New display name
        description: New description
        source: CVE | EUVD | GHSA | other
        aliases: List of {"source": "GHSA", "id": "GHSA-..."} objects (replaces existing)
        references: List of {"url": "https://...", "source": "..."} objects (replaces existing)
        published_date: Publication date (YYYY-MM-DD)
        cvss_base_score: CVSS base score, 0-10
        cvss_vector: CVSS vector string
        epss_score: EPSS score, 0-1
        epss_percentile: EPSS percentile, 0-1
        is_actively_exploited: Listed as actively exploited (e.g. CISA KEV)
        exploited_date_added: Date added to the exploited list (YYYY-MM-DD)
        folder_id: Folder ID/name
        filtering_labels: List of label UUIDs (replaces existing)
    """
    if source is not None:
        canonical = _advisory_source(source)
        if canonical is None:
            return _invalid_advisory_source_error(source)
        source = canonical
    if ref_id is not None:
        # The backend enrich action checks the identifier prefix case-sensitively.
        ref_id = canonical_advisory_ref(ref_id)
    invalid = _check_advisory_links(aliases, references)
    if invalid:
        return invalid
    try:
        from ..resolvers import resolve_security_advisory_id

        payload = {}
        for key, value in (
            ("ref_id", ref_id),
            ("name", name),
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

        if folder_id is not None:
            payload["folder"] = resolve_folder_id(folder_id)

        if not payload:
            return "Error: No fields provided to update"

        resolved_id = resolve_security_advisory_id(advisory_id)
        res = make_patch_request(f"/security-advisories/{resolved_id}/", payload)

        if res.status_code == 200:
            advisory = res.json()
            return (
                f"Updated security advisory: "
                f"{advisory.get('ref_id') or advisory.get('name')} (ID: {advisory.get('id')})"
            )
        else:
            return f"Error updating security advisory: {res.status_code} - {res.text}"
    except Exception as e:
        return f"Error in update_security_advisory: {str(e)}"


async def enrich_security_advisory(advisory_id: str) -> str:
    """Fill a security advisory from NVD (CVE- ids) or ENISA EUVD (EUVD- ids)

    Only empty fields are filled (EPSS is refreshed). Use this rather than
    typing CVSS/EPSS/description yourself.

    Args:
        advisory_id: Advisory UUID, ref_id (e.g. 'CVE-2021-44228') or exact name
    """
    try:
        from ..resolvers import resolve_security_advisory_id

        resolved_id = resolve_security_advisory_id(advisory_id)
        _, line = _enrich_advisory(resolved_id)
        return f"Security advisory {advisory_id} (ID: {resolved_id})\n{line}"
    except Exception as e:
        return f"Error in enrich_security_advisory: {str(e)}"


async def delete_security_advisory(advisory_id: str) -> str:
    """Delete a security advisory

    Args:
        advisory_id: Advisory UUID, ref_id (e.g. 'CVE-2021-44228') or exact name
    """
    try:
        from ..resolvers import resolve_security_advisory_id

        resolved_id = resolve_security_advisory_id(advisory_id)
        res = make_delete_request(f"/security-advisories/{resolved_id}/")

        if res.status_code == 204:
            return f"Deleted security advisory (ID: {resolved_id})"
        else:
            return f"Error deleting security advisory: {res.status_code} - {res.text}"
    except Exception as e:
        return f"Error in delete_security_advisory: {str(e)}"


async def update_incident(
    incident_id: str,
    name: str = None,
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
    """Partially update an incident (only provided fields are updated)

    Relation lists replace the existing set; pass an empty list to clear a relation.

    Args:
        incident_id: Incident UUID or name
        name: New name
        description: Description
        ref_id: Reference ID
        status: new | ongoing | resolved | closed | dismissed
        severity: 1 (critical) | 2 (major) | 3 (moderate) | 4 (minor) | 5 (low) | 6 (unknown)
        detection: internally_detected | externally_detected
        reported_at: Reported date/time (ISO 8601)
        occurred_at: Occurrence date/time (ISO 8601, must not be after reported_at)
        resolved_at: Resolution date/time (ISO 8601, must not be before occurred_at or reported_at)
        resolution: Resolution notes
        is_bcp_activated: Whether the business continuity plan was activated
        link: External link (e.g. ticket URL)
        folder_id: Folder ID/name
        threats: List of threat IDs/names (resolved within the incident's folder, then Global; replaces existing)
        owners: List of owners as actor UUIDs, emails or names (replaces existing)
        assets: List of asset IDs/names (resolved within the incident's folder, then Global; replaces existing)
        vulnerabilities: List of vulnerability IDs/names; replaces existing
        qualifications: List of qualifications: letters C/I/A/T, names or UUIDs (replaces existing)
        entities: List of third-party entity IDs/names (replaces existing)
        applied_controls: List of applied control IDs/names (resolved within the incident's folder, then Global; replaces existing)
        task_templates: List of tasks (task templates) to link, as IDs/names (resolved within the incident's folder, then Global; replaces existing)
        filtering_labels: List of label UUIDs (replaces existing)
    """
    try:
        resolved_id = resolve_incident_id(incident_id)

        payload = {}
        scope_folder = None
        if folder_id is not None:
            scope_folder = resolve_folder_id(folder_id)
            payload["folder"] = scope_folder
        elif threats or assets or applied_controls or task_templates:
            incident_res = make_get_request(f"/incidents/{resolved_id}/")
            if incident_res.status_code != 200:
                return (
                    f"Error updating incident: {incident_res.status_code} - "
                    f"{incident_res.text}"
                )
            folder = incident_res.json().get("folder")
            scope_folder = folder.get("id") if isinstance(folder, dict) else folder

        scalars = {
            "name": name,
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

        if threats is not None:
            payload["threats"] = [
                resolve_in_folder_or_global(resolve_threat_id, t, scope_folder)
                for t in threats
            ]
        if owners is not None:
            payload["owners"] = resolve_actor_ids(owners)
        if assets is not None:
            payload["assets"] = [
                resolve_in_folder_or_global(resolve_asset_id, a, scope_folder)
                for a in assets
            ]
        if qualifications is not None:
            payload["qualifications"] = resolve_qualification_ids(qualifications)
        if entities is not None:
            payload["entities"] = [resolve_entity_id(e) for e in entities]
        if applied_controls is not None:
            payload["applied_controls"] = [
                resolve_in_folder_or_global(resolve_applied_control_id, c, scope_folder)
                for c in applied_controls
            ]
        if task_templates is not None:
            payload["task_templates"] = [
                resolve_in_folder_or_global(resolve_task_template_id, t, scope_folder)
                for t in task_templates
            ]
        if filtering_labels is not None:
            payload["filtering_labels"] = filtering_labels
        if vulnerabilities is not None:
            payload["vulnerabilities"] = [
                resolve_vulnerability_id(v) for v in vulnerabilities
            ]

        if not payload:
            return "Error: No fields provided to update"

        res = make_patch_request(f"/incidents/{resolved_id}/", payload)

        if res.status_code == 200:
            incident = res.json()
            return (
                f"Updated incident: {incident.get('name')} (ID: {incident.get('id')})"
            )
        else:
            return f"Error updating incident: {res.status_code} - {res.text}"
    except Exception as e:
        return f"Error in update_incident: {str(e)}"


async def update_timeline_entry(
    timeline_entry_id: str,
    entry: str = None,
    entry_type: str = None,
    timestamp: str = None,
    observation: str = None,
    evidences: list[str] = None,
) -> str:
    """Partially update an incident timeline entry (only provided fields are updated)

    Only manual entries (detection, mitigation, observation, decision) can be modified;
    automatic severity/status change entries are read-only history.

    Args:
        timeline_entry_id: Timeline entry UUID (see list_objects("timeline_entries"))
        entry: Short entry text, max 200 characters
        entry_type: detection | mitigation | observation | decision
        timestamp: Date/time of the event (ISO 8601 with timezone, e.g. 2026-01-01T10:00:00Z; must not be in the future)
        observation: Detailed observation notes
        evidences: List of evidence UUIDs (replaces existing; empty list clears)
    """
    payload = {
        k: v
        for k, v in {
            "entry": entry,
            "entry_type": entry_type,
            "timestamp": timestamp,
            "observation": observation,
            "evidences": evidences,
        }.items()
        if v is not None
    }
    if not _is_uuid(timeline_entry_id):
        return "Error: timeline_entry_id must be a UUID"
    if not payload:
        return "Error: No fields provided to update"
    if entry_type is not None and entry_type not in MANUAL_TIMELINE_ENTRY_TYPES:
        return INVALID_TIMELINE_ENTRY_TYPE_ERROR
    try:
        endpoint = f"/timeline-entries/{timeline_entry_id}/"

        current = make_get_request(endpoint)
        if current.status_code != 200:
            return (
                f"Error updating timeline entry: {current.status_code} - {current.text}"
            )
        current_type = current.json().get("entry_type")
        if current_type not in MANUAL_TIMELINE_ENTRY_TYPES:
            return f"Error: cannot modify automatic timeline entry ({current_type})"

        res = make_patch_request(endpoint, payload)

        if res.status_code == 200:
            updated = res.json()
            return (
                f"Updated timeline entry: {updated.get('entry')} "
                f"(ID: {updated.get('id')})"
            )
        else:
            return f"Error updating timeline entry: {res.status_code} - {res.text}"
    except Exception as e:
        return f"Error in update_timeline_entry: {str(e)}"
