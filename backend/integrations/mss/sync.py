"""MonServiceSécurisé → CISO Assistant, as a proposal to review.

A service is linked to an asset by a SyncMapping. `preview` fetches the service
and lists, field by field, where MSS differs from the asset's audit, risk
assessment and homologation; nothing is written. `apply` writes the rows the
reviewer kept. The mapping remembers the MSS value of every row it proposed
(`snapshot`): a row declined once comes back only when MSS changes it again,
and a row accepted then edited here is flagged before MSS overwrites it.
Field mapping: docs/mss_api_mapping.md."""

from datetime import date

from django.contrib.contenttypes.models import ContentType
from django.db import transaction
from django.utils import timezone

from integrations.models import SyncEvent, SyncMapping

FRAMEWORK_URN = "urn:intuitem:risk:framework:anssi-mss-v2"
MATRIX_URN = "urn:intuitem:risk:matrix:risk-matrix-4x4-ebios-rm"
THREAT_URN = "urn:intuitem:risk:threat:anssi-mss-v2:v{}"

# MSS measure status → (result, status).
MEASURE_STATUS = {
    "fait": ("compliant", "done"),
    "enCours": ("partially_compliant", "in_progress"),
    "aLancer": ("non_compliant", "to_do"),
    "nonFait": ("non_compliant", "done"),
}
# Positions 1–4 are the 4×4 matrix's 0–3; 0 (not concerned, implausible) is unrated.
SEVERITY = ["nonConcerne", "minime", "significatif", "grave", "critique"]
LIKELIHOOD = [
    "invraisemblable",
    "peuVraisemblable",
    "vraisemblable",
    "tresVraisemblable",
    "quasiCertain",
]
NEEDS_GROUPS = {
    "basiques": ["B-I", "B-R"],
    "moderes": ["M-I", "M-R"],
    "avances": ["A-I", "A-R"],
}
NEEDS_CATEGORY = {
    "basiques": "accreditation_simplified",
    "moderes": "accreditation_elaborated",
    "avances": "accreditation_advanced",
}
DECISION_STATUS = {
    "activee": "accredited",
    "bientotExpiree": "accredited",
    "expiree": "obsolete",
}
DURATION_MONTHS = {"sixMois": 6, "unAn": 12, "deuxAns": 24, "troisAns": 36}


def _level(scale: list[str], name: str | None) -> int | None:
    return scale.index(name) - 1 if name in scale else None


def _text(value) -> str | None:
    return value or None


def _iso(value) -> str | None:
    return value.isoformat() if isinstance(value, date) else value


def link(configuration, service_id: str, asset) -> SyncMapping:
    mapping, _ = SyncMapping.objects.get_or_create(
        configuration=configuration,
        content_type=ContentType.objects.get_for_model(asset),
        local_object_id=asset.pk,
        defaults={"remote_id": service_id, "folder": asset.folder},
    )
    if mapping.remote_id != service_id:
        mapping.remote_id = service_id
        mapping.remote_data = {}
        mapping.save(update_fields=["remote_id", "remote_data"])
    return mapping


def mapping_for(asset) -> SyncMapping | None:
    return (
        SyncMapping.objects.filter(
            content_type=ContentType.objects.get_for_model(asset),
            local_object_id=asset.pk,
            configuration__provider__name="mss",
        )
        .select_related("configuration")
        .first()
    )


def targets(mapping, asset):
    """The risk assessment, audit and homologation this link keeps: the ones it
    wrote before, else the asset's living service, else none yet."""
    from core.models import ComplianceAssessment, RiskAssessment
    from core.quick_form_risk_targets import living_service
    from pmbok.models import Accreditation

    data = mapping.remote_data or {}
    living_assessment, living_audit = living_service(asset)
    assessment = (
        RiskAssessment.objects.filter(pk=data.get("risk_assessment")).first()
        or living_assessment
    )
    audit = (
        ComplianceAssessment.objects.filter(pk=data.get("audit")).first()
        or living_audit
    )
    cycle = Accreditation.objects.filter(pk=data.get("accreditation")).first()
    return assessment, audit, cycle


def _rows(bundle, assessment, audit, cycle) -> list[dict]:
    """Every field MSS sets, with its value here and in MSS."""
    rows = []

    def row(key, group, label, field, current, proposed):
        # Empty in MSS says nothing: it never clears what is filled in here.
        if proposed is None:
            return
        rows.append(
            {
                "key": key,
                "group": group,
                "label": label,
                "field": field,
                "current": current,
                "proposed": proposed,
            }
        )

    needs = bundle["service"].get("besoinsSecurite")
    if needs in NEEDS_GROUPS:
        row(
            "audit:groups",
            "audit",
            "",
            "implementation_groups",
            sorted(audit.selected_implementation_groups or []) if audit else None,
            NEEDS_GROUPS[needs],
        )

    current_measures = (
        {
            ra.requirement.ref_id: ra
            for ra in audit.requirement_assessments.select_related("requirement")
        }
        if audit
        else {}
    )
    for measure in bundle["mesures"].get("donnees", []):
        if measure.get("origine") == "utilisateur":
            continue
        ref_id = measure["id"]
        here = current_measures.get(ref_id)
        result, status = MEASURE_STATUS.get(measure.get("statut"), (None, None))
        for field, proposed, current in (
            ("result", result, here.result if here else "not_assessed"),
            ("status", status, here.status if here else "to_do"),
            (
                "due_date",
                measure.get("echeance"),
                _iso(here.due_date) if here else None,
            ),
            (
                "observation",
                _text(measure.get("modalites")),
                _text(here.observation) if here else None,
            ),
        ):
            row(f"mesure:{ref_id}:{field}", "measure", ref_id, field, current, proposed)

    current_scenarios = (
        {s.ref_id: s for s in assessment.risk_scenarios.all()} if assessment else {}
    )
    for risk in bundle["risques"]:
        ref_id = risk["id"]
        here = current_scenarios.get(ref_id)
        for field, proposed, current in (
            ("name", risk.get("intitule"), here.name if here else None),
            (
                "current_impact",
                _level(SEVERITY, risk.get("niveauGravite")),
                here.current_impact if here else None,
            ),
            (
                "current_proba",
                _level(LIKELIHOOD, risk.get("niveauVraisemblance")),
                here.current_proba if here else None,
            ),
            (
                "justification",
                _text(risk.get("commentaire")),
                _text(here.justification) if here else None,
            ),
            # Not concerned: the risk does not apply to the service.
            (
                "treatment",
                "cancelled" if risk.get("niveauGravite") == SEVERITY[0] else None,
                here.treatment if here else None,
            ),
        ):
            row(f"risque:{ref_id}:{field}", "risk", ref_id, field, current, proposed)

    decision = bundle.get("homologation")
    if decision:
        # A new decision in MSS is a new cycle here, not an edit of the last one.
        same = cycle is not None and _iso(cycle.commission_date) in (
            None,
            decision.get("dateDecision"),
        )
        here = cycle if same else None
        for field, proposed, current in (
            (
                "status",
                DECISION_STATUS.get(decision.get("statut")),
                here.status.name if here and here.status else None,
            ),
            (
                "category",
                NEEDS_CATEGORY.get(needs),
                here.category.name if here and here.category else None,
            ),
            (
                "commission_date",
                decision.get("dateDecision"),
                _iso(here.commission_date) if here else None,
            ),
            (
                "duration_months",
                DURATION_MONTHS.get(decision.get("dureeValidite")),
                here.duration_months if here else None,
            ),
            (
                "expiry_date",
                decision.get("dateEcheance"),
                _iso(here.expiry_date) if here else None,
            ),
        ):
            row(f"homologation:{field}", "homologation", "", field, current, proposed)
    return rows


def preview(mapping, asset, client) -> dict:
    """What syncing would change, kept on the mapping until applied."""
    bundle = client.get_remote_object(mapping.remote_id)
    assessment, audit, cycle = targets(mapping, asset)
    snapshot = (mapping.remote_data or {}).get("snapshot", {})
    proposals, in_sync = [], []
    for row in _rows(bundle, assessment, audit, cycle):
        seen = snapshot.get(row["key"])
        if row["proposed"] == row["current"]:
            in_sync.append([row["key"], row["proposed"]])
            continue
        if seen and not seen["applied"] and seen["value"] == row["proposed"]:
            continue  # declined, and MSS has not changed it since
        row["changed_here"] = bool(seen and seen["applied"])
        proposals.append(row)
    skipped = sum(
        1
        for m in bundle["mesures"].get("donnees", [])
        if m.get("origine") == "utilisateur"
    )
    data = dict(mapping.remote_data or {})
    data.update(
        {
            "service": bundle["service"],
            "indice_cyber": bundle["indice_cyber"],
            "measures_summary": bundle["mesures"].get("synthese"),
            "skipped_measures": skipped,
            "pending": {
                "fetched_at": timezone.now().isoformat(),
                "rows": proposals,
                "in_sync": in_sync,
            },
        }
    )
    mapping.remote_data = data
    mapping.save(update_fields=["remote_data"])
    return {
        "service": bundle["service"],
        "indice_cyber": bundle["indice_cyber"],
        "skipped_measures": skipped,
        "fetched_at": data["pending"]["fetched_at"],
        "rows": proposals,
    }


def _audit_name(framework, asset) -> str:
    from core.models import ComplianceAssessment

    name = f"{framework.name} · {asset.name}"[:200]
    if ComplianceAssessment.objects.filter(name=name, folder=asset.folder).exists():
        name = f"{framework.name} · {asset.name} · MonServiceSécurisé"[:200]
    return name


def apply(mapping, asset, keys) -> dict:
    """Write the pending rows whose keys were kept. Returns what was written."""
    from core.models import (
        ComplianceAssessment,
        Framework,
        RiskAssessment,
        RiskMatrix,
        RiskScenario,
        Terminology,
        Threat,
    )
    from pmbok.models import Accreditation

    data = dict(mapping.remote_data or {})
    pending = data.get("pending")
    if not pending:
        raise LookupError("nothingToApply")
    keys = set(keys)
    chosen = [r for r in pending["rows"] if r["key"] in keys]
    assessment, audit, cycle = targets(mapping, asset)

    with transaction.atomic():
        if any(r["group"] == "risk" for r in chosen) and assessment is None:
            assessment = RiskAssessment.objects.create(
                name=f"MonServiceSécurisé · {asset.name}"[:200],
                folder=asset.folder,
                risk_matrix=RiskMatrix.objects.get(urn=MATRIX_URN),
            )
        if any(r["group"] in ("audit", "measure") for r in chosen) and audit is None:
            framework = Framework.objects.get(urn=FRAMEWORK_URN)
            groups = next(
                (r["proposed"] for r in pending["rows"] if r["key"] == "audit:groups"),
                [],
            )
            audit = ComplianceAssessment.objects.create(
                name=_audit_name(framework, asset),
                framework=framework,
                folder=asset.folder,
                selected_implementation_groups=groups,
            )
            audit.create_requirement_assessments()
            audit.assets.add(asset)

        measures = (
            {
                ra.requirement.ref_id: ra
                for ra in audit.requirement_assessments.select_related("requirement")
            }
            if audit
            else {}
        )
        scenarios = (
            {s.ref_id: s for s in assessment.risk_scenarios.all()} if assessment else {}
        )
        homologation = {}
        for r in chosen:
            if r["group"] == "audit":
                audit.selected_implementation_groups = r["proposed"]
                audit.save(update_fields=["selected_implementation_groups"])
            elif r["group"] == "measure" and r["label"] in measures:
                ra = measures[r["label"]]
                setattr(ra, r["field"], r["proposed"])
                ra.save(update_fields=[r["field"]])
            elif r["group"] == "risk":
                scenario = scenarios.get(r["label"])
                if scenario is None:
                    scenario = RiskScenario.objects.create(
                        risk_assessment=assessment,
                        ref_id=r["label"],
                        name=next(
                            (
                                p["proposed"]
                                for p in pending["rows"]
                                if p["key"] == f"risque:{r['label']}:name"
                            ),
                            r["label"],
                        )[:200],
                    )
                    number = r["label"][1:]
                    if r["label"].startswith("R") and number.isdigit():
                        scenario.threats.set(
                            Threat.objects.filter(urn=THREAT_URN.format(number))
                        )
                    scenario.assets.add(asset)
                    scenarios[r["label"]] = scenario
                setattr(scenario, r["field"], r["proposed"])
                scenario.save()
            elif r["group"] == "homologation":
                homologation[r["field"]] = r["proposed"]

        if homologation:
            terms = {
                "status": Terminology.FieldPath.ACCREDITATION_STATUS,
                "category": Terminology.FieldPath.ACCREDITATION_CATEGORY,
            }
            values = {
                field: Terminology.objects.get(field_path=terms[field], name=value)
                if field in terms
                else value
                for field, value in homologation.items()
                if value is not None or field not in terms
            }
            decided = homologation.get("commission_date")
            if cycle is None or (
                decided
                and cycle.commission_date
                and _iso(cycle.commission_date) != decided
            ):
                values.setdefault(
                    "status",
                    Terminology.objects.get(
                        field_path=terms["status"], name="accredited"
                    ),
                )
                cycle = Accreditation.objects.create(
                    name=f"Homologation · {asset.name} · {(decided or str(timezone.localdate()))[:4]}"[
                        :200
                    ],
                    folder=asset.folder,
                    asset=asset,
                    **values,
                )
            else:
                for field, value in values.items():
                    setattr(cycle, field, value)
                cycle.save()

        snapshot = dict(data.get("snapshot", {}))
        for r in pending["rows"]:
            snapshot[r["key"]] = {"value": r["proposed"], "applied": r["key"] in keys}
        for key, value in pending.get("in_sync", []):
            snapshot[key] = {"value": value, "applied": True}
        data.update(
            {
                "snapshot": snapshot,
                "pending": None,
                "risk_assessment": str(assessment.pk) if assessment else None,
                "audit": str(audit.pk) if audit else None,
                "accreditation": str(cycle.pk) if cycle else None,
            }
        )
        mapping.remote_data = data
        mapping.sync_status = SyncMapping.SyncStatus.SYNCED
        mapping.last_sync_direction = SyncMapping.SyncDirection.PULL
        mapping.save()
        SyncEvent.objects.create(
            mapping=mapping,
            direction=SyncMapping.SyncDirection.PULL,
            changes={
                "applied": [r["key"] for r in chosen],
                "declined": [r["key"] for r in pending["rows"] if r["key"] not in keys],
            },
            triggered_by=SyncEvent.TriggeredBy.USER,
        )
    return {"applied": len(chosen), "declined": len(pending["rows"]) - len(chosen)}
