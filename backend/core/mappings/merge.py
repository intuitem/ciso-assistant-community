"""Pure merge logic for the "map from an audit" feature.

HTTP-agnostic: these helpers take ComplianceAssessment instances plus the
mapping engine's output and return plain dicts. The DRF endpoints that drive
them live in ``core.views`` (``ComplianceAssessmentViewSet.map_from`` /
``map_from_preview``); the multi-hop / weakest-link coverage computation lives
in ``core.mappings.engine``.
"""

from core.mappings.engine import join_observations, observation_parts

# Default ("no information") value for each scalar RequirementAssessment field a
# merge can carry. A source field equal to its default carries no information,
# so it never overwrites a real value on the target.
SCALAR_DEFAULTS = {
    "result": "not_assessed",
    "status": "to_do",
    "score": None,
    "is_scored": False,
    "documentation_score": None,
}


def is_full_coverage(source_ra, same_framework, origin_fw_id):
    """Does the source audit's own data fully cover this target requirement?

    Same framework is always a full 1:1 copy. Cross-framework looks only at
    the path *origins* (the source audit's requirements); intermediate
    frameworks are transit points the user has no data for, even when they
    fully cover the target. Coverage is weakest-link (computed by the engine).
    """
    if same_framework:
        return True
    src_ras = source_ra.get("mapping_inference", {}).get(
        "source_requirement_assessments", {}
    )
    return any(
        v.get("coverage") == "full"
        for v in src_ras.values()
        if (v.get("source_framework") or {}).get("id") == origin_fw_id
    )


def merge_requirement(
    current,
    source_ra,
    *,
    is_full_coverage,
    same_framework,
    allowed_scalars=None,
    observation_allowed=True,
):
    """Merge one source RA into one target RA, in memory.

    Returns (merged_fields, field_changes, m2m_added):
    - merged_fields: values to write on the target
    - field_changes: before/after pairs for the preview diff
    - m2m_added: count of genuinely-new M2M links, by field

    *allowed_scalars*, when given, restricts the scalar fields that may
    flow — only fields visible on both source and target should be offered.
    """
    merged_fields = {}
    field_changes = {}

    # Full coverage copies from source; partial coverage only fills a target
    # still at its default. Either way, only a meaningful source value flows.
    for field, default in SCALAR_DEFAULTS.items():
        if allowed_scalars is not None and field not in allowed_scalars:
            continue
        current_val = current.get(field)
        engine_val = source_ra.get(field)
        engine_is_meaningful = engine_val is not None and engine_val != default
        target_is_default = current_val is None or current_val == default
        if engine_is_meaningful and (is_full_coverage or target_is_default):
            merged_fields[field] = engine_val
            if engine_val != current_val:
                field_changes[field] = {"current": current_val, "new": engine_val}

    current_obs = current.get("observation") or ""
    engine_obs = source_ra.get("observation") or ""
    known = {part.strip() for part in observation_parts(current_obs)}
    new_parts = []
    for part in observation_parts(engine_obs):
        if part.strip() not in known:
            known.add(part.strip())
            new_parts.append(part)
    if observation_allowed and new_parts:
        merged = join_observations(([current_obs] if current_obs else []) + new_parts)
        merged_fields["observation"] = merged
        field_changes["observation"] = {
            "current": current_obs or None,
            "new": merged,
        }

    # M2M: applied_controls flow for every coverage type; evidences and
    # security_exceptions only on full coverage (or same framework).
    m2m_added = {}
    m2m_fields = ["applied_controls"]
    if is_full_coverage or same_framework:
        m2m_fields += ["evidences", "security_exceptions"]
    for m2m_field in m2m_fields:
        new_ids = set(source_ra.get(m2m_field, [])) - set(current.get(m2m_field, []))
        if new_ids:
            m2m_added[m2m_field] = len(new_ids)

    # Carry the new mapping_inference (cross-framework only) so the RA is
    # included in merged_target -- this is what gates the M2M apply step.
    if not same_framework and source_ra.get("mapping_inference"):
        merged_fields["mapping_inference"] = source_ra["mapping_inference"]

    return merged_fields, field_changes, m2m_added


def map_from_sources(urn, source_ra, same_framework):
    """Source requirement(s) feeding a target, for the preview display.
    Carries urns; labels are resolved by the caller via safe_display_str."""
    if same_framework:
        return [{"urn": urn, "str": source_ra.get("name"), "coverage": "full"}]
    src_sras = source_ra.get("mapping_inference", {}).get(
        "source_requirement_assessments", {}
    )
    return [
        {
            "urn": s.get("urn"),
            "str": s.get("str"),
            "coverage": s.get("coverage"),
            "framework": (s.get("source_framework") or {}).get("name"),
        }
        for s in src_sras.values()
    ]


def rescaled_to_target(audit_results, target_audit):
    """Same-framework results carried onto the target audit's scale.

    Requirements with their own scale share it across both audits and are
    left as they are.
    """
    from core.models import RequirementNode, rescale_score

    source_range = (audit_results.get("min_score"), audit_results.get("max_score"))
    target_range = (target_audit.min_score, target_audit.max_score)
    if source_range == target_range or None in (*source_range, *target_range):
        return audit_results
    own_scale = set(
        RequirementNode.objects.filter(framework=target_audit.framework)
        .exclude(min_score__isnull=True, max_score__isnull=True)
        .values_list("urn", flat=True)
    )
    converted = {}
    for urn, ra in audit_results["requirement_assessments"].items():
        ra = dict(ra)
        if urn not in own_scale:
            for field in ("score", "documentation_score"):
                if ra.get(field) is not None:
                    ra[field] = rescale_score(ra[field], source_range, target_range)
        converted[urn] = ra
    return {
        **audit_results,
        "min_score": target_range[0],
        "max_score": target_range[1],
        "requirement_assessments": converted,
    }


def compute_map_from_merge(target_audit, source_audit, user):
    """
    Compute the merge of source audit data into a target audit, leaving out the
    linked objects `user` cannot view.

    Returns (mapped_results, merged_target, merge_details, target_data,
    used_mapping_sets) where:
    - mapped_results: raw engine output (for M2M IDs)
    - merged_target: dict of {urn: merged_fields} for scalar updates
    - merge_details: list of per-RA merge info for preview/apply. Each entry
      carries a "meaningful" flag that is True only when the user-visible
      state actually changes (scalar/observation change or new M2M links) --
      a refreshed mapping_inference alone does not count.
    - target_data: load_audit_fields(target_audit), reused by the caller for
      IG-correct denominators and current/projected distributions.
    - used_mapping_sets: the mapping sets the results came through, in order,
      empty when both audits are on the same framework. The caller leaves out
      the ones the user cannot read.
    Returns five None when no mapping path exists.
    """
    from core.mappings.engine import MappingEngine
    from core.views import get_mapping_max_depth

    engine = MappingEngine()

    source_urn = source_audit.framework.urn
    dest_urn = target_audit.framework.urn
    origin_fw_id = str(source_audit.framework_id)

    audit_from_results = engine.load_audit_fields(source_audit, user)

    same_framework = source_audit.framework_id == target_audit.framework_id
    target_range = (target_audit.min_score, target_audit.max_score)

    mapping_path = []
    if same_framework:
        mapped_results = rescaled_to_target(audit_from_results, target_audit)
    else:
        max_depth = get_mapping_max_depth()
        mapped_results, mapping_path = engine.best_mapping_inferences(
            audit_from_results,
            source_urn,
            dest_urn,
            max_depth,
            target_range=target_range,
            target_urns=engine.assessable_urns(target_audit.framework),
        )

    if not mapped_results or not mapped_results.get("requirement_assessments"):
        return None, None, None, None, None

    target_data = engine.load_audit_fields(target_audit)
    target_ras = target_data.get("requirement_assessments", {})

    # Only merge fields visible on both audits: the source must expose
    # the data and the target must accept it.
    allowed_scalars = {
        f
        for f in SCALAR_DEFAULTS
        if source_audit._auditor_visible(f) and target_audit._auditor_visible(f)
    }
    observation_allowed = source_audit._auditor_visible(
        "observation"
    ) and target_audit._auditor_visible("observation")

    merged_target = {}
    merge_details = []

    for urn, source_ra in mapped_results["requirement_assessments"].items():
        current = target_ras.get(urn)
        if current is None:
            continue

        is_full = is_full_coverage(source_ra, same_framework, origin_fw_id)
        merged_fields, field_changes, m2m_added = merge_requirement(
            current,
            source_ra,
            is_full_coverage=is_full,
            same_framework=same_framework,
            allowed_scalars=allowed_scalars,
            observation_allowed=observation_allowed,
        )
        meaningful = bool(field_changes) or bool(m2m_added)
        if not (merged_fields or meaningful):
            continue

        merged_target[urn] = merged_fields
        merge_details.append(
            {
                "urn": urn,
                "name": current.get("name", ""),
                "coverage": "full" if is_full else "partial",
                "field_changes": field_changes,
                "m2m_added": m2m_added,
                "sources": map_from_sources(urn, source_ra, same_framework),
                "meaningful": meaningful,
            }
        )

    return (
        mapped_results,
        merged_target,
        merge_details,
        target_data,
        engine.used_mapping_sets(mapping_path),
    )
