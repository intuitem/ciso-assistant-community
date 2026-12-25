"""Privacy (GDPR register) write tools: processings and the records they carry.

Reading goes through list_objects / get_object / count_objects.
"""

from ..client import make_patch_request, make_post_request
from ..resolvers import (
    resolve_actor_ids,
    resolve_entity_id,
    resolve_folder_id,
    resolve_privacy_record_id,
    resolve_processing_id,
    resolve_terminology_ids,
)
from ..utils.response_formatter import (
    error_response,
    http_error_response,
    success_response,
)

NATURE = "processing.nature"
CATEGORY = "personal_data.category"


def _key(value: str) -> str:
    """The API's form of a choice: "Legal obligation" -> privacy_legal_obligation.
    Whether it exists is left to the backend."""
    key = value.strip().lower().replace(" ", "_").replace("-", "_")
    return key if not key or key.startswith("privacy_") else f"privacy_{key}"


def _category_id(category: str) -> str:
    return resolve_terminology_ids([category], CATEGORY)[0]


def _given(**fields) -> dict:
    return {name: value for name, value in fields.items() if value is not None}


def _answer(
    res, tool: str, verb: str, label: str, next_action: str, note: str = ""
) -> str:
    if res.status_code not in (200, 201):
        return http_error_response(res.status_code, res.text)
    record = res.json()
    name = f": {record['name']}" if record.get("name") else ""
    return success_response(
        f"{verb} {label}{name} (ID: {record.get('id')}){note}", tool, next_action
    )


def _failure(error: Exception) -> str:
    # a reference that does not resolve can be corrected; anything else cannot
    fixable = isinstance(error, ValueError)
    return error_response(
        "Invalid Input" if fixable else "Internal Error",
        str(error),
        "Correct the value, or ask the user"
        if fixable
        else "Report this error to the user",
        retry_allowed=fixable,
    )


def _nothing_to_update() -> str:
    return error_response(
        "Invalid Input",
        "No fields provided to update",
        "Pass at least one field to change",
        retry_allowed=True,
    )


def _controllers_note(res, controllers) -> str:
    """The backend drops the controllers of a processing whose role is controller."""
    if (
        controllers
        and res.status_code in (200, 201)
        and not res.json().get("controllers")
    ):
        return (
            "\nNot saved: controllers. They only apply to the joint_controller "
            "and data_processor roles"
        )
    return ""


def _dpia_note(res, payload: dict) -> str:
    """The backend clears the DPIA requirement of a processing that becomes a
    data processor's, and does not restore it if the role is changed back."""
    if payload.get("role") == "privacy_data_processor" and res.status_code == 200:
        return (
            "\nTell the user: a data processor needs no DPIA of its own, so any DPIA "
            "requirement on this processing was cleared. Changing the role back does "
            "not restore it: it has to be set again in the app"
        )
    return ""


async def create_processing(
    name: str,
    folder_id: str,
    description: str = None,
    ref_id: str = None,
    role: str = None,
    nature: list[str] = None,
    controllers: list[str] = None,
    assigned_to: list[str] = None,
    information_channel: str = None,
    usage_channel: str = None,
) -> str:
    """Create a processing (GDPR record of processing activities), as a draft

    Then add its purposes, personal data and data subjects with
    create_purpose, create_personal_data and create_data_subject.

    Args:
        name: Processing name, unique in its domain (required)
        folder_id: Domain ID/name (required)
        description: Description
        ref_id: Reference ID (generated when omitted, if the instance does so)
        role: controller | joint_controller | data_processor (default: controller)
        nature: Operations performed, by name, e.g. ["Collection", "Storage"] (visible processing.nature terminologies). Never creates one
        controllers: Entity IDs/names. The co-controllers of a joint_controller, or the clients of a data_processor; not kept for the controller role
        assigned_to: Users or teams in charge, by email, name or actor ID
        information_channel: How data subjects are informed
        usage_channel: How the data is collected or used
    """
    try:
        payload = {
            "name": name,
            "folder": resolve_folder_id(folder_id),
            **_given(
                description=description,
                ref_id=ref_id,
                information_channel=information_channel,
                usage_channel=usage_channel,
            ),
        }
        if role is not None:
            payload["role"] = _key(role)
        if nature is not None:
            payload["nature"] = resolve_terminology_ids(nature, NATURE)
        if controllers is not None:
            payload["controllers"] = [resolve_entity_id(e) for e in controllers]
        if assigned_to is not None:
            payload["assigned_to"] = resolve_actor_ids(assigned_to)

        res = make_post_request("/privacy/processings/", payload)
        return _answer(
            res,
            "create_processing",
            "Created draft",
            "processing",
            "Add its purposes, personal data and data subjects, using this ID",
            _controllers_note(res, controllers),
        )
    except Exception as e:
        return _failure(e)


async def update_processing(
    processing_id: str,
    name: str = None,
    description: str = None,
    ref_id: str = None,
    status: str = None,
    role: str = None,
    nature: list[str] = None,
    controllers: list[str] = None,
    assigned_to: list[str] = None,
    information_channel: str = None,
    usage_channel: str = None,
) -> str:
    """Update a processing (only provided fields are changed)

    Args:
        processing_id: Processing ID, exact name or ref_id (an ambiguous one is refused)
        name: New name
        description: New description
        ref_id: New reference ID
        status: draft | in_review | approved | deprecated. Set approved only when the user asks for it
        role: controller | joint_controller | data_processor. Changing it to controller clears the controllers; changing it to data_processor clears the DPIA requirement, and changing it back does not restore it
        nature: Operations performed, by name (replaces existing). Never creates one
        controllers: Entity IDs/names (replaces existing); not kept for the controller role
        assigned_to: Users or teams in charge, by email, name or actor ID (replaces existing)
        information_channel: How data subjects are informed
        usage_channel: How the data is collected or used
    """
    try:
        payload = _given(
            name=name,
            description=description,
            ref_id=ref_id,
            information_channel=information_channel,
            usage_channel=usage_channel,
        )
        if status is not None:
            payload["status"] = _key(status)
        if role is not None:
            payload["role"] = _key(role)
        if nature is not None:
            payload["nature"] = resolve_terminology_ids(nature, NATURE)
        if controllers is not None:
            payload["controllers"] = [resolve_entity_id(e) for e in controllers]
        if assigned_to is not None:
            payload["assigned_to"] = resolve_actor_ids(assigned_to)
        if not payload:
            return _nothing_to_update()

        processing = resolve_processing_id(processing_id)
        res = make_patch_request(f"/privacy/processings/{processing}/", payload)
        return _answer(
            res,
            "update_processing",
            "Updated",
            "processing",
            "Processing updated",
            _controllers_note(res, controllers) + _dpia_note(res, payload),
        )
    except Exception as e:
        return _failure(e)


async def create_purpose(
    processing_id: str,
    legal_basis: str,
    name: str = None,
    description: str = None,
    article_9_condition: str = None,
) -> str:
    """Add a purpose to a processing, with its GDPR legal basis

    Args:
        processing_id: Processing ID, exact name or ref_id (required)
        legal_basis: Art. 6 basis (required): consent | contract | legal_obligation | vital_interests | public_interest | legitimate_interests. Ask the user when it is not known: never guess it
        name: What the data is used for, e.g. "Pay salaries"
        description: Description
        article_9_condition: For special categories of data, the Art. 9 condition: explicit_consent | employment_social_security | vital_interests_incapacity | nonprofit_organization | public_data | legal_claims | substantial_public_interest | preventive_medicine | public_health | archiving_research
    """
    try:
        payload = {
            "processing": resolve_processing_id(processing_id),
            "legal_basis": _key(legal_basis),
            **_given(name=name, description=description),
        }
        if article_9_condition is not None:
            payload["article_9_condition"] = _key(article_9_condition)

        res = make_post_request("/privacy/purposes/", payload)
        return _answer(
            res,
            "create_purpose",
            "Created",
            "purpose",
            "Add the next purpose, or the personal data and data subjects",
        )
    except Exception as e:
        return _failure(e)


async def update_purpose(
    purpose_id: str,
    legal_basis: str = None,
    name: str = None,
    description: str = None,
    article_9_condition: str = None,
) -> str:
    """Update a purpose of a processing (only provided fields are changed)

    Args:
        purpose_id: Purpose ID, from list_objects("purposes", {"processing": <processing ID>})
        legal_basis: consent | contract | legal_obligation | vital_interests | public_interest | legitimate_interests
        name: New name
        description: New description
        article_9_condition: explicit_consent | employment_social_security | vital_interests_incapacity | nonprofit_organization | public_data | legal_claims | substantial_public_interest | preventive_medicine | public_health | archiving_research. "" clears it
    """
    try:
        payload = _given(name=name, description=description)
        if legal_basis is not None:
            payload["legal_basis"] = _key(legal_basis)
        if article_9_condition is not None:
            payload["article_9_condition"] = _key(article_9_condition)
        if not payload:
            return _nothing_to_update()

        purpose = resolve_privacy_record_id(purpose_id)
        res = make_patch_request(f"/privacy/purposes/{purpose}/", payload)
        return _answer(res, "update_purpose", "Updated", "purpose", "Purpose updated")
    except Exception as e:
        return _failure(e)


async def create_personal_data(
    processing_id: str,
    category: str,
    name: str = None,
    description: str = None,
    retention: str = None,
    deletion_policy: str = None,
    is_sensitive: bool = None,
) -> str:
    """Add a category of personal data to a processing. One call per category

    Args:
        processing_id: Processing ID, exact name or ref_id (required)
        category: Category by name, e.g. "Email Address" (required): a visible personal_data.category terminology. An unknown one is refused with the list of valid ones. Never creates one
        name: More precise name, e.g. "Work email"
        description: Description
        retention: How long it is kept, in plain text, e.g. "5 years after the contract ends"
        deletion_policy: automatic_deletion | anonymization | manual_review_deletion | user_requested_deletion | legal_regulatory_hold | partial_deletion
        is_sensitive: Marks it as sensitive. Always true for GDPR special categories and criminal records
    """
    try:
        payload = {
            "processing": resolve_processing_id(processing_id),
            "category": _category_id(category),
            **_given(
                name=name,
                description=description,
                retention=retention,
                is_sensitive=is_sensitive,
            ),
        }
        if deletion_policy is not None:
            payload["deletion_policy"] = _key(deletion_policy)

        res = make_post_request("/privacy/personal-data/", payload)
        return _answer(
            res,
            "create_personal_data",
            "Created",
            "personal data",
            "Add the next category, or the data subjects",
        )
    except Exception as e:
        return _failure(e)


async def update_personal_data(
    personal_data_id: str,
    category: str = None,
    name: str = None,
    description: str = None,
    retention: str = None,
    deletion_policy: str = None,
    is_sensitive: bool = None,
) -> str:
    """Update personal data of a processing (only provided fields are changed)

    Args:
        personal_data_id: Personal data ID, from list_objects("personal_data", {"processing": <processing ID>})
        category: Category by name, e.g. "Email Address". Never creates one
        name: New name
        description: New description
        retention: How long it is kept, in plain text
        deletion_policy: automatic_deletion | anonymization | manual_review_deletion | user_requested_deletion | legal_regulatory_hold | partial_deletion. "" clears it
        is_sensitive: Marks it as sensitive. Always true for GDPR special categories and criminal records
    """
    try:
        payload = _given(
            name=name,
            description=description,
            retention=retention,
            is_sensitive=is_sensitive,
        )
        if category is not None:
            payload["category"] = _category_id(category)
        if deletion_policy is not None:
            payload["deletion_policy"] = _key(deletion_policy)
        if not payload:
            return _nothing_to_update()

        personal_data = resolve_privacy_record_id(personal_data_id)
        res = make_patch_request(f"/privacy/personal-data/{personal_data}/", payload)
        return _answer(
            res,
            "update_personal_data",
            "Updated",
            "personal data",
            "Personal data updated",
        )
    except Exception as e:
        return _failure(e)


async def create_data_subject(
    processing_id: str,
    category: str,
    name: str = None,
    description: str = None,
) -> str:
    """Add a category of data subjects (the people concerned) to a processing

    Args:
        processing_id: Processing ID, exact name or ref_id (required)
        category: customer | prospect | employee | job_applicant | contractor | business_partner | user | visitor | minor | vulnerable | public | other (required)
        name: More precise name, e.g. "Seasonal workers". A category, never the name of a person
        description: Description
    """
    try:
        payload = {
            "processing": resolve_processing_id(processing_id),
            "category": _key(category),
            **_given(name=name, description=description),
        }
        res = make_post_request("/privacy/data-subjects/", payload)
        return _answer(
            res,
            "create_data_subject",
            "Created",
            "data subject",
            "Add the next category of data subjects, if any",
        )
    except Exception as e:
        return _failure(e)


async def update_data_subject(
    data_subject_id: str,
    category: str = None,
    name: str = None,
    description: str = None,
) -> str:
    """Update a category of data subjects (only provided fields are changed)

    Args:
        data_subject_id: Data subject ID, from list_objects("data_subjects", {"processing": <processing ID>})
        category: customer | prospect | employee | job_applicant | contractor | business_partner | user | visitor | minor | vulnerable | public | other
        name: New name. A category, never the name of a person
        description: New description
    """
    try:
        payload = _given(name=name, description=description)
        if category is not None:
            payload["category"] = _key(category)
        if not payload:
            return _nothing_to_update()

        data_subject = resolve_privacy_record_id(data_subject_id)
        res = make_patch_request(f"/privacy/data-subjects/{data_subject}/", payload)
        return _answer(
            res,
            "update_data_subject",
            "Updated",
            "data subject",
            "Data subject updated",
        )
    except Exception as e:
        return _failure(e)
