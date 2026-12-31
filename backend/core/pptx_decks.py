"""Data of the PowerPoint decks: report payloads shaped for slides."""

import json
from collections import Counter
from datetime import date, timezone, tzinfo
from pathlib import Path

from django.db.models import Prefetch

from .generators import (
    _CLOSED_FINDING_STATUSES,
    _RA_DERIVED_KEYS,
    DocxRenderCrash,
    DocxRenderTimeout,
    _all_readable,
    _date_str,
    _report_time_context,
)
from .markdown_utils import render_markdown_as_text
from .pptx_render import (
    PptxFileRejected,
    PptxTemplateError,
    render_pptx,
    render_pptx_bounded,
)

TEMPLATES = Path(__file__).resolve().parent / "templates" / "core"

# Slides are read by a committee: the deck names the most important rows and
# counts the rest. Custom templates also get the full lists.
DECK_TOP = 10

# Deck data keeps the same keys whatever the settings: what is withheld or
# missing is None (or empty), so a template checked at upload against the bare
# sample cannot fail later on a key that is not there.
NOT_RATED = {"name": "--", "value": -1, "hexcolor": "#A9A9A9"}

# The deck is authored per locale, like the PDF; these are its data labels.
_DECK_LABELS = {
    "en": {
        "inherent": "Inherent risk",
        "current": "Current risk",
        "residual": "Residual risk",
        "probabilityISO": "Likelihood",
        "probabilityEBIOS": "Likelihood",
        "impactISO": "Impact",
        "impactEBIOS": "Severity",
        "treatment": {
            "open": "Open",
            "mitigate": "Mitigate",
            "accept": "Accept",
            "avoid": "Avoid",
            "transfer": "Transfer",
            "cancelled": "Cancelled",
        },
        "status": {
            "--": "Undefined",
            "to_do": "To do",
            "in_progress": "In progress",
            "on_hold": "On hold",
            "active": "Active",
            "degraded": "Degraded",
            "deprecated": "Deprecated",
        },
        "category": {
            "policy": "Policy",
            "process": "Process",
            "technical": "Technical",
            "physical": "Physical",
            "procedure": "Procedure",
        },
        "effort": {
            "XS": "Extra-small",
            "S": "Small",
            "M": "Medium",
            "L": "Large",
            "XL": "Extra-large",
        },
        "scenarios": "Scenarios",
        "not_rated": "Not rated",
        "requirements": "Requirements",
        "result": {
            "compliant": "Compliant",
            "partially_compliant": "Partially compliant",
            "non_compliant": "Non-compliant",
            "not_applicable": "Not applicable",
            "not_assessed": "Not assessed",
        },
        "layer": {
            "implementation_score": "Implementation",
            "documentation_score": "Documentation",
            "maturity_score": "Maturity",
        },
        "findings": "Findings",
        "severity": {
            "critical": "Critical",
            "high": "High",
            "medium": "Medium",
            "low": "Low",
            "info": "Info",
            "undefined": "Undefined",
        },
        "finding_status": {
            "--": "Undefined",
            "identified": "Identified",
            "confirmed": "Confirmed",
            "assigned": "Assigned",
            "in_progress": "In progress",
            "mitigated": "Mitigated",
            "resolved": "Resolved",
            "dismissed": "Dismissed",
            "closed": "Closed",
            "deprecated": "Deprecated",
        },
        "risk_origin": {},
        "stages": ["Reconnaissance", "Initial Access", "Discovery", "Exploitation"],
        "operator": {"AND": "AND", "OR": "OR"},
        "no_category": "No category",
        "current_ecosystem": "Current",
        "residual_ecosystem": "Residual",
    },
    "fr": {
        "inherent": "Risque inhérent",
        "current": "Risque courant",
        "residual": "Risque résiduel",
        "probabilityISO": "Vraisemblance",
        "probabilityEBIOS": "Vraisemblance",
        "impactISO": "Conséquence",
        "impactEBIOS": "Gravité",
        "treatment": {
            "open": "Ouvert",
            "mitigate": "Atténuer",
            "accept": "Accepter",
            "avoid": "Éviter",
            "transfer": "Transférer",
            "cancelled": "Annulé",
        },
        "status": {
            "--": "Non défini",
            "to_do": "À faire",
            "in_progress": "En cours",
            "on_hold": "En attente",
            "active": "Actif",
            "degraded": "Dégradé",
            "deprecated": "Déprécié",
        },
        "category": {
            "policy": "Politique",
            "process": "Processus",
            "technical": "Technique",
            "physical": "Physique",
            "procedure": "Procédure",
        },
        "effort": {
            "XS": "Très petit",
            "S": "Petit",
            "M": "Moyen",
            "L": "Grand",
            "XL": "Très grand",
        },
        "scenarios": "Scénarios",
        "not_rated": "Non évalué",
        "requirements": "Exigences",
        "result": {
            "compliant": "Conforme",
            "partially_compliant": "Partiellement conforme",
            "non_compliant": "Non conforme",
            "not_applicable": "Non applicable",
            "not_assessed": "Non évalué",
        },
        "layer": {
            "implementation_score": "Implémentation",
            "documentation_score": "Documentation",
            "maturity_score": "Maturité",
        },
        "findings": "Constats",
        "severity": {
            "critical": "Critique",
            "high": "Élevée",
            "medium": "Moyenne",
            "low": "Faible",
            "info": "Information",
            "undefined": "Non définie",
        },
        "finding_status": {
            "--": "Non défini",
            "identified": "Identifié",
            "confirmed": "Confirmé",
            "assigned": "Assigné",
            "in_progress": "En cours",
            "mitigated": "Atténué",
            "resolved": "Résolu",
            "dismissed": "Écarté",
            "closed": "Clos",
            "deprecated": "Déprécié",
        },
        "risk_origin": {
            "state": "État",
            "organized_crime": "Crime organisé",
            "terrorist": "Terroriste",
            "activist": "Activiste",
            "competitor": "Concurrent",
            "amateur": "Amateur",
            "avenger": "Vengeur",
            "pathological": "Pathologique",
            "other": "Autre",
        },
        "stages": ["Connaître", "Rentrer", "Trouver", "Exploiter"],
        "operator": {"AND": "ET", "OR": "OU"},
        "no_category": "Sans catégorie",
        "current_ecosystem": "Actuel",
        "residual_ecosystem": "Résiduel",
    },
}


def deck_language(lang: str | None) -> str:
    """The language the decks are authored in that serves `lang` best."""
    code = (lang or "en").split("-")[0].lower()
    return code if code in _DECK_LABELS else "en"


def render_deck(name, lang, context):
    """The default deck `name` in `lang`, a `deck_language`."""
    template = TEMPLATES / f"{name}_deck_template_{lang}.pptx"
    return render_pptx(template.read_bytes(), context)


# Contexts of a deck with everything in it, and of one with the least it can have.
SAMPLES = Path(__file__).resolve().parent / "pptx_samples"


def check_deck_override(name, source):
    """Render a custom deck on sample data, so a broken one is refused at upload
    and not found out on a real export."""
    for variant in ("full", "bare"):
        sample = json.loads((SAMPLES / f"{name}_{variant}.json").read_text())
        try:
            render_pptx_bounded(source, sample)
        except PptxTemplateError as e:
            if variant == "bare":
                raise PptxTemplateError("optionalData", e.message, e.slide) from e
            raise


def deck_failure(error):
    """What to answer when a custom deck fails: codes of fixed lists and a slide
    number, never the text of the error."""
    if isinstance(error, PptxFileRejected):
        return {"error": "pptxTemplateRejected", "reasons": error.reasons}
    if isinstance(error, PptxTemplateError):
        return {
            "error": "pptxTemplateInvalid",
            "problem": error.code,
            "slide": error.slide,
        }
    if isinstance(error, (DocxRenderTimeout, DocxRenderCrash)):
        return {"error": "pptxTemplateTooHeavy"}
    return {"error": "pptxTemplateFailed"}


def deck_chart(categories, series, colors=(), scale=None):
    """Data for `{{ chart(...) }}`, see `core.pptx_render`."""
    return {
        "scale": scale,
        "categories": list(categories),
        "series": series,
        "colors": list(colors),
        "alt": "; ".join(
            f"{name}: "
            + ", ".join(f"{c} {v}" for c, v in zip(categories, values, strict=True))
            for name, values in series.items()
        ),
    }


def _without(payload, *keys):
    """Custom templates rely on what a deck gets: leave out what only PDFs use."""
    return {key: value for key, value in payload.items() if key not in keys}


_CONTROL_DONE = ("active", "deprecated")


def with_mitigated_risks(controls, scenarios):
    """`controls` with those of the risk `scenarios` each is a treatment of."""
    return controls.prefetch_related(
        Prefetch(
            "risk_scenarios",
            queryset=scenarios.order_by("ref_id"),
            to_attr="mitigated",
        )
    )


def _control_rows(controls, labels, readable):
    """What is left to do first, soonest first, with the risks they mitigate when
    the controls come from `with_mitigated_risks`."""
    return [
        {
            "ref_id": control.ref_id or "",
            "name": control.name or "-",
            "owner": ", ".join(str(a) for a in control.owner.all() if readable(a))
            or "-",
            "status_key": control.status or "--",
            "status": labels["status"].get(control.status or "--", "-"),
            "eta": _date_str(control.eta),
            "category_key": control.category or "",
            "category": labels["category"].get(control.category, "-"),
            "priority": control.get_priority_display() or "-",
            "effort": labels["effort"].get(control.effort, "-"),
            "risks": [
                scenario.ref_id for scenario in getattr(control, "mitigated", [])
            ],
        }
        for control in sorted(
            controls,
            key=lambda c: (
                c.status in _CONTROL_DONE,
                c.eta is None,
                c.eta or date.max,
                c.name,
            ),
        )
    ]


def _controls_left(rows):
    return sum(row["status_key"] not in _CONTROL_DONE for row in rows)


def risk_deck_context(payload, controls, lang="en", readable=_all_readable):
    """`risk_assessment_context` output shaped for slides, with the treatment
    `controls`. `lang` is a `deck_language`."""
    labels = _DECK_LABELS[lang]
    scenarios = [
        {
            "inherent": NOT_RATED,
            **row,
            "treatment": labels["treatment"].get(row["treatment_key"], "-"),
        }
        for row in payload["scenarios"]
    ]
    levels = payload["risk_levels"]
    keys = [view["key"] for view in payload["matrix_views"]]

    ranks = {value: level["name"] for value, level in enumerate(levels)}
    # A column of its own, or the chart would not add up to the scenarios.
    if any(row[key]["value"] < 0 for key in keys for row in scenarios):
        ranks[-1] = labels["not_rated"]

    def per_level(key):
        counts = Counter(row[key]["value"] for row in scenarios)
        return [counts[value] for value in ranks]

    counted = Counter(row["treatment_key"] for row in scenarios)
    treatments = {
        name: counted[key] for key, name in labels["treatment"].items() if counted[key]
    }
    standard = payload["label_standard"]
    matrices = [
        {
            **view,
            "title": labels[view["key"]],
            "x_title": labels[view["x_type"] + standard],
            "y_title": labels[view["y_type"] + standard],
            "alt": f"{labels[view['key']]}: "
            + ", ".join(
                f"{row[view['key']]['name']} ({row['ref_id']})" for row in scenarios
            ),
        }
        for view in payload["matrix_views"]
    ]
    rows = _control_rows(controls, labels, readable)
    return {
        **_without(
            payload,
            "matrix_views",
        ),
        "scenarios": scenarios,
        "top_scenarios": sorted(
            scenarios, key=lambda row: (-row["current"]["value"], row["ref_id"])
        )[:DECK_TOP],
        "controls": rows,
        "top_controls": rows[:DECK_TOP],
        "figures": {
            "scenarios": len(scenarios),
            "untreated": sum(row["treatment_key"] == "open" for row in scenarios),
            "controls": len(rows),
            "controls_left": _controls_left(rows),
        },
        "matrices": matrices,
        "charts": {
            "levels": deck_chart(
                ranks.values(),
                {labels[key]: per_level(key) for key in keys},
            ),
            "treatments": deck_chart(
                treatments, {labels["scenarios"]: list(treatments.values())}
            ),
        },
    }


_RESULT_COLORS = {
    "compliant": "#86efac",
    "partially_compliant": "#fde047",
    "non_compliant": "#f87171",
    "not_applicable": "#94a3b8",
    "not_assessed": "#e2e8f0",
}

# More bars than this cannot be read on a slide.
DECK_CATEGORIES = 12


def _shorten(text, length):
    return text if len(text) <= length else text[: length - 1].rstrip() + "…"


def audit_deck_context(payload, controls, progress, lang="en", readable=_all_readable):
    """`audit_context_for_typst` payload shaped for slides, with the `controls`
    of the audit. What the payload withholds stays out of the slides too."""
    labels = _DECK_LABELS[lang]
    results, categories = payload.get("req"), payload.get("category_results") or []
    hidden = set(payload["hidden_fields"])
    withheld = hidden | {key for f in hidden for key in _RA_DERIVED_KEYS.get(f, ())}
    requirements = [
        {**dict.fromkeys(withheld), **row} for row in payload["requirement_assessments"]
    ]

    def compliance(counts):
        """Share of the applicable requirements that comply, if any applies."""
        applicable = sum(counts.values()) - counts.get("not_applicable", 0)
        return counts.get("compliant", 0) / applicable if applicable else None

    def distance(category):
        share = compliance(category["counts"])
        return 1 if share is None else share

    # The categories furthest from compliance, in the order of the framework.
    categories = [c for c in categories if c["counts"]]
    kept = sorted(range(len(categories)), key=lambda i: distance(categories[i]))
    shown = [categories[i] for i in sorted(kept[:DECK_CATEGORIES])]

    overall = (
        compliance({key: results[key] for key in labels["result"]}) if results else None
    )
    gaps = [
        {
            **row,
            # On one line: descriptions hold lists, which would stretch the table.
            "name": " ".join(
                (row["name"] if row["name"] != "-" else row["description"]).split()
            ),
            "level": {
                "name": labels["result"][row["result_key"]],
                "hexcolor": _RESULT_COLORS[row["result_key"]],
            },
        }
        for key in ("non_compliant", "partially_compliant")
        for row in requirements
        if row.get("result_key") == key
    ]
    rows = (
        []
        if "applied_controls" in payload["hidden_fields"]
        else _control_rows(controls, labels, readable)
    )
    left = [row for row in rows if row["status_key"] not in _CONTROL_DONE]

    charts = {"results": None, "categories": None, "scores": None}
    if results and results["total"]:
        charts["results"] = deck_chart(
            labels["result"].values(),
            {labels["requirements"]: [results[key] for key in labels["result"]]},
            _RESULT_COLORS.values(),
        )
        # With a single category the chart above says it all.
        if len(shown) > 1:
            charts["categories"] = deck_chart(
                [_shorten(category["name"], 45) for category in shown],
                {
                    label: [category["counts"].get(key, 0) for category in shown]
                    for key, label in labels["result"].items()
                },
                _RESULT_COLORS.values(),
            )
    scored = [
        entry
        for entry in (payload.get("category_scores") or {}).values()
        if entry["scored_count"] and not entry["nothing_applicable"]
    ]
    # A radar needs three axes to enclose anything.
    if len(scored) > 2:
        framework = payload["audit"]["framework"]
        charts["scores"] = deck_chart(
            [_shorten(entry["name"], 30) for entry in scored],
            {
                labels["layer"][layer]: [entry[layer] for entry in scored]
                for layer in payload["score_layers"]
            },
            scale=(framework["min_score"] or 0, framework["max_score"] or 100),
        )

    return {
        **_without(
            payload,
            "profile",
            "sections",
            "counterparty",
            "drifts_per_domain",
            "category_results",
            "p1_controls",
            "full_controls",
            "ac_count",
        ),
        "req": results,
        "category_scores": payload.get("category_scores") or {},
        "overall_scores": payload.get("overall_scores"),
        "requirement_assessments": requirements,
        "gaps": gaps,
        "top_gaps": gaps[:DECK_TOP],
        "controls": rows,
        "controls_to_do": left,
        "top_controls": left[:DECK_TOP],
        "shown_categories": shown,
        "categories": categories,
        "figures": {
            "requirements": payload["ra_count"],
            "progress": progress,
            "compliance": None if overall is None else round(100 * overall),
            "gaps": len(gaps),
            "controls": len(rows),
            "controls_left": len(left),
        },
        "charts": charts,
    }


_SEVERITY_COLORS = {
    "critical": "#b91c1c",
    "high": "#f97316",
    "medium": "#eab308",
    "low": "#3b82f6",
    "info": "#94a3b8",
    "undefined": "#cbd5e1",
}

# A critical finding gets a slide of its own, up to this many.
DECK_CRITICAL = 5


def findings_deck_context(payload, lang="en"):
    """`findings_assessment_context` output shaped for slides."""
    labels = _DECK_LABELS[lang]
    findings = [
        {
            **row,
            # Slides show plain text, findings are written in Markdown.
            **{
                key: render_markdown_as_text(row[key])
                for key in ("description", "observation", "recommendation")
            },
            "severity": {
                "name": labels["severity"][row["severity_key"]],
                "hexcolor": _SEVERITY_COLORS[row["severity_key"]],
            },
            "status": labels["finding_status"].get(row["status_key"], "-"),
        }
        for group in payload["groups"]
        for row in group["findings"]
    ]
    # Groups come worst first; within one, what is due soonest. Dates are ISO
    # strings, "-" when missing.
    order = list(labels["severity"])
    still_open = sorted(
        (row for row in findings if row["status_key"] not in _CLOSED_FINDING_STATUSES),
        key=lambda row: (
            order.index(row["severity_key"]),
            row["due_date"] == "-",
            row["due_date"],
            row["ref_id"],
        ),
    )
    critical = [row for row in still_open if row["severity_key"] == "critical"]
    severities = [row for row in payload["severity_rows"] if row["count"]]
    statuses = Counter(row["status_key"] for row in findings)
    shown = [key for key in labels["finding_status"] if statuses[key]]
    return {
        **_without(
            payload,
            "metrics",
            "severity_rows",
            "groups",
        ),
        "findings": findings,
        "open_findings": still_open,
        "top_findings": still_open[:DECK_TOP],
        "critical_findings": critical,
        "top_critical": critical[:DECK_CRITICAL],
        "figures": {
            **payload["metrics"],
            "open_important": sum(
                row["severity_key"] in ("critical", "high") for row in still_open
            ),
        },
        "charts": {
            "severities": deck_chart(
                [labels["severity"][row["key"]] for row in severities],
                {labels["findings"]: [row["count"] for row in severities]},
                [_SEVERITY_COLORS[row["key"]] for row in severities],
            ),
            "statuses": deck_chart(
                [labels["finding_status"][key] for key in shown],
                {labels["findings"]: [statuses[key] for key in shown]},
            ),
        },
    }


# Cyber reliability (maturity x trust) from its lower bound, as in the app's radar.
_RELIABILITY_COLORS = ((7, "#8A8B8A"), (5, "#BAD9EA"), (3, "#DE8898"), (0, "#E73E51"))
_ZONE_COLORS = {"green": "#00ADA8", "yellow": "#F8EA47", "red": "#E73E51"}

# Distance between two steps of a stage in the graph editor, and above the first.
_STEP_GAP, _STEP_TOP = 90, 60


def _criticality(stakeholder, when):
    """Threat level of a stakeholder: exposure over cyber reliability."""
    dependency, penetration, maturity, trust = (
        stakeholder[f"{when}_{key}"]
        for key in ("dependency", "penetration", "maturity", "trust")
    )
    reliability = maturity * trust
    return dependency * penetration / reliability if reliability else 0


def _radars(stakeholders, settings, labels):
    """The ecosystem, current then residual: the closer to the centre, the more
    critical. `stakeholders` come worst first; those the slide names are numbered."""
    worst = max(
        (
            _criticality(row, when)
            for row in stakeholders
            for when in ("current", "residual")
        ),
        default=0,
    )
    limit = max(settings.get("ebios_radar_max") or 6, worst) + 0.5

    def radius(criticality):
        return max(0, 1 - criticality / limit)

    categories = sorted({row["category"] for row in stakeholders})
    width = 360 / max(len(categories), 1)
    angles = {}
    for index, category in enumerate(categories):
        rows = [row for row in stakeholders if row["category"] == category]
        # Equal criticalities are at the same distance: keep them apart.
        for rank, row in enumerate(rows[::2] + rows[1::2]):
            # Spread over 80% of the sector, one alone in its middle.
            share = rank / (len(rows) - 1) - 0.5 if len(rows) > 1 else 0
            angles[row["number"]] = (index + 0.5 + share * 0.8) * width

    def radar(when):
        points = []
        for row in stakeholders:
            reliability = row[f"{when}_maturity"] * row[f"{when}_trust"]
            exposure = row[f"{when}_dependency"] * row[f"{when}_penetration"]
            number = row["number"]
            points.append(
                {
                    "name": row["name"],
                    "label": str(number) if number <= DECK_CATEGORIES else "",
                    "radius": radius(_criticality(row, when)),
                    "angle": angles[number],
                    "size": exposure / 16,
                    "color": next(
                        (c for low, c in _RELIABILITY_COLORS if reliability > low),
                        _RELIABILITY_COLORS[-1][1],
                    ),
                }
            )
        title = labels[f"{when}_ecosystem"]
        return {
            "key": when,
            "title": title,
            "sectors": [
                {"name": name, "start": i * width, "middle": (i + 0.5) * width}
                for i, name in enumerate(categories)
            ],
            "zones": [
                {"radius": radius(value), "color": color}
                for zone, color in _ZONE_COLORS.items()
                if (value := settings.get(f"ebios_radar_{zone}_zone_radius"))
                is not None
                and value < limit
            ],
            # The worst are drawn last, over the others.
            "points": points[::-1],
            "alt": f"{title}: "
            + ", ".join(
                f"{row['name']} ({row[f'{when}_criticality']})" for row in stakeholders
            ),
        }

    return [radar("current"), radar("residual")]


def _kill_chain(mode, critical, labels):
    """The attack graph of an operating mode. Steps keep their stage and the height
    they have in the editor; inside a stage, what follows goes to the right, so
    every arrow reads from left to right."""
    graph = mode["graph"]
    actions = {action["id"]: action for action in graph["elementary_actions"]}
    steps = {str(step["id"]): step for step in graph["kill_chain_steps"]}
    stage_of = {
        key: actions[str(step["elementary_action"]["id"])]["attack_stage"]
        for key, step in steps.items()
    }
    before = {
        key: [a for a in (str(item["id"]) for item in step["antecedents"]) if a != key]
        for key, step in steps.items()
    }

    lanes = dict.fromkeys(steps, 0)
    # One round per step settles any graph, and stops on one that loops.
    for _ in steps:
        for key in steps:
            same = [lanes[a] for a in before[key] if stage_of[a] == stage_of[key]]
            lanes[key] = min(max(same, default=-1) + 1, len(steps) - 1)
    # Number the lanes in use: those of a loop would leave empty ones.
    used = [
        sorted({lanes[key] for key in steps if stage_of[key] == stage}) or [0]
        for stage in range(len(labels["stages"]))
    ]

    # Counted over the whole graph, left to right.
    position = {
        key: sum(map(len, used[: stage_of[key]]))
        + used[stage_of[key]].index(lanes[key])
        for key in steps
    }
    # Arrows that skip a lane need room there, or they would cross its boxes.
    passing = Counter(
        lane
        for antecedent, lane in {
            (antecedent, lane)
            for key in steps
            for antecedent in before[key]
            for lane in range(position[antecedent] + 1, position[key])
        }
    )

    columns = mode.get("graph_columns") or {}
    placed = any(step["position_x"] or step["position_y"] for step in steps.values())
    height, rank = {}, Counter()

    def reading_order(key):
        # Next to what comes before, for fewer arrows to cross.
        tops = [height[a] for a in before[key] if a in height]
        return sum(tops) / len(tops) if tops else 0

    in_order = (
        key
        for lane in sorted(set(position.values()))
        for key in sorted((k for k in steps if position[k] == lane), key=reading_order)
    )
    for key in in_order:
        step, stage = steps[key], stage_of[key]
        lane = position[key]
        if step["position_x"] or step["position_y"]:
            top = (columns.get(str(stage)) or {}).get("y") or 0
            height[key] = top + step["position_y"]
        elif placed:
            height[key] = _STEP_TOP + rank["stage", stage] * _STEP_GAP
        else:
            lane_size = list(position.values()).count(lane) + passing[lane]
            height[key] = (rank[lane] - (lane_size - 1) / 2) * _STEP_GAP
        rank["stage", stage] += 1
        rank[lane] += 1

    order = {key: index for index, key in enumerate(steps)}
    names = {
        key: actions[str(step["elementary_action"]["id"])]["name"]
        for key, step in steps.items()
    }
    return {
        "stages": [
            {"name": name, "lanes": len(lane)}
            for name, lane in zip(labels["stages"], used)
        ],
        "nodes": [
            {
                "name": names[key],
                "stage": stage_of[key],
                "lane": used[stage_of[key]].index(lanes[key]),
                "y": height[key],
                "is_highlighted": step["is_highlighted"] or key in critical,
                "operator": labels["operator"][step["logic_operator"] or "OR"]
                if len(before[key]) > 1
                else "",
            }
            for key, step in steps.items()
        ],
        "edges": [
            {
                "source": order[antecedent],
                "target": order[key],
                "skips": position[key] - position[antecedent] > 1,
            }
            for key in steps
            for antecedent in before[key]
        ],
        "alt": "; ".join(
            f"{labels['stages'][stage_of[key]]}: {names[key]}"
            + (
                f" (← {', '.join(names[a] for a in before[key])})"
                if before[key]
                else ""
            )
            for key in sorted(steps, key=position.get)
        ),
    }


def ebios_deck_context(
    payload,
    risk,
    controls,
    settings,
    lang="en",
    readable=_all_readable,
    tz: tzinfo = timezone.utc,
):
    """The report of an EBIOS RM study shaped for slides, with the `controls` on
    its ecosystem and its risks. `risk` is the `risk_deck_context` of its last risk
    assessment, if any, and `settings` the general ones."""
    labels = _DECK_LABELS[lang]

    def level(value):
        rated = value.get("value", -1) >= 0
        return {
            "name": value["name"] if rated else labels["not_rated"],
            "hexcolor": value.get("hexcolor") or "#f9fafb",
            "value": value.get("value", -1),
        }

    def names(items):
        # What the reader may not view comes as an empty dict.
        return [item["str"] for item in items if item.get("str")]

    def stakeholder_names(items):
        # "Entity (category)", where a built-in category can be a key.
        for name in names(items):
            entity, bracket, category = name.rpartition(" (")
            yield entity + bracket + category.replace("_", " ")

    def label(name):
        # Custom terms are stored as typed, built-in ones as keys.
        return labels["risk_origin"].get(name.lower(), name.replace("_", " "))

    def scale(value):
        return "-" if value == "undefined" else value

    study = payload["study"]
    feared_events = [
        {
            "ref_id": row["ref_id"] or "",
            "name": row["name"],
            "description": render_markdown_as_text(row["description"] or ""),
            "gravity": level(row["gravity"]),
            "assets": names(row["assets"]),
            "qualifications": names(row["qualifications"]),
        }
        for row in payload["feared_events"]
    ]
    feared_names = {str(row["id"]): row["name"] for row in payload["feared_events"]}
    couples = [
        {
            "risk_origin": label(row["risk_origin"]),
            "target_objective": row["target_objective"],
            **{
                key: scale(row[key])
                for key in ("motivation", "resources", "activity", "pertinence")
            },
            "pertinence_level": row["pertinence_level"],
            "feared_events": [
                feared_names[str(item["id"])]
                for item in row["feared_events"]
                if str(item.get("id")) in feared_names
            ],
            "justification": render_markdown_as_text(row["justification"] or ""),
        }
        for row in payload["ro_to_couples"]
    ]

    stakeholders = sorted(
        (
            {
                "name": row["entity"].get("str") or "-",
                "category": (row["category"] or labels["no_category"]).replace(
                    "_", " "
                ),
                "controls": [control["name"] for control in row["applied_controls"]],
                **{
                    f"{when}_{key}": row[f"{when}_{key}"]
                    for when in ("current", "residual")
                    for key in (
                        *("dependency", "penetration", "maturity", "trust"),
                        "criticality",
                    )
                },
            }
            for row in payload["stakeholders"]
        ),
        key=lambda row: (-_criticality(row, "current"), row["name"]),
    )
    for number, row in enumerate(stakeholders, 1):
        row["number"] = number

    likelihoods = {
        str(row["attack_path"].get("id")): row["likelihood"]
        for row in payload["operational_scenarios"]
        if row["is_selected"]
    }
    paths = {}
    for row in payload["attack_paths"]:
        paths.setdefault(str(row["strategic_scenario"].get("id")), []).append(
            {
                "ref_id": row["ref_id"] or "",
                "name": row["name"],
                "stakeholders": list(stakeholder_names(row["stakeholders"])),
                "likelihood": level(likelihoods.get(str(row["id"]), {})),
            }
        )

    def events(row):
        """The feared event a strategic scenario focuses on, else all of them."""
        focus = str((row["focused_feared_event"] or {}).get("id"))
        linked = row["feared_events"]
        return [
            {"ref_id": event["ref_id"] or "", "name": event["name"]}
            for event in [e for e in linked if e["id"] == focus]
            or [e for e in linked if e["is_selected"]]
        ]

    selected = {str(row["id"]): row for row in payload["ro_to_couples"]}
    strategic = [
        {
            "ref_id": row["ref_id"] or "",
            "name": row["name"],
            "description": render_markdown_as_text(row["description"] or ""),
            "risk_origin": label(couple["risk_origin"]),
            "target_objective": couple["target_objective"],
            "gravity": level(row["gravity"]),
            "feared_events": events(row),
            "attack_paths": paths.get(str(row["id"]), []),
        }
        for row in payload["strategic_scenarios"]
        if (couple := selected.get(str(row["ro_to_couple"].get("id"))))
    ]

    refs = {str(row["id"]): row["ref_id"] for row in payload["strategic_scenarios"]}
    operational, modes = [], []
    # Stable: equal risks keep the order of the report, by gravity then likelihood.
    for row in sorted(
        (row for row in payload["operational_scenarios"] if row["is_selected"]),
        key=lambda row: -row["risk_level"].get("value", -1),
    ):
        path = row["attack_path"]
        parent = row["strategic_scenario"] or {}
        scenario = {
            # Attack paths are numbered within their strategic scenario.
            "ref_id": " ".join(
                filter(None, (refs.get(str(parent.get("id"))), row["ref_id"]))
            ),
            "name": path.get("name") or row["str"],
            "strategic_scenario": parent.get("name", ""),
            "gravity": level(row["gravity"]),
            "likelihood": level(row["likelihood"]),
            "risk": level(row["risk_level"]),
            "threats": names(row["threats"]),
            "operating_modes": [],
        }
        operational.append(scenario)
        likely = row["most_likely_operating_mode"] or {}
        critical = {str(step["id"]) for step in likely.get("critical_steps", [])}
        for mode in sorted(
            (
                mode
                for mode in payload["operating_modes"]
                if str(mode["operational_scenario"].get("id")) == str(row["id"])
            ),
            key=lambda mode: -mode["likelihood"]["value"],
        ):
            scenario["operating_modes"].append(mode["name"])
            if "graph" in mode:
                modes.append(
                    {
                        "ref_id": mode["ref_id"] or "",
                        "name": mode["name"],
                        "description": render_markdown_as_text(
                            mode["description"] or ""
                        ),
                        "likelihood": level(mode["likelihood"]),
                        "scenario": scenario["name"],
                        "scenario_ref_id": scenario["ref_id"],
                        "kill_chain": _kill_chain(mode, critical, labels),
                    }
                )

    rows = _control_rows(controls, labels, readable)
    return {
        **_report_time_context(tz),
        "id": study["id"],
        "study": {
            **{key: study[key] or "" for key in ("name", "ref_id", "version")},
            **{
                key: render_markdown_as_text(study[key] or "")
                for key in (
                    *("description", "objectives", "observation"),
                    "constraints_hypotheses",
                )
            },
            "folder": study["folder"].get("str", ""),
            "reference_entity": (study["reference_entity"] or {}).get("str", ""),
            "matrix": (study["risk_matrix"] or {}).get("str", ""),
            "status_key": study["status"] or "",
            "authors": names(study["authors"]),
            "reviewers": names(study["reviewers"]),
        },
        "primary_assets": names(a for a in study["assets"] if a.get("type") == "PR"),
        "supporting_assets": names(a for a in study["assets"] if a.get("type") == "SP"),
        "audits": [
            {key: row[key] for key in ("name", "framework", "progress")}
            for row in payload["compliance_assessments"]
        ],
        "feared_events": feared_events,
        "top_feared_events": feared_events[:DECK_TOP],
        "ro_to_couples": couples,
        "top_ro_to_couples": couples[:DECK_TOP],
        "stakeholders": stakeholders,
        "top_stakeholders": stakeholders[:DECK_CATEGORIES],
        "radars": _radars(stakeholders, settings, labels),
        "strategic_scenarios": strategic,
        "top_strategic_scenarios": strategic[:DECK_TOP],
        "operational_scenarios": operational,
        "top_operational_scenarios": operational[:DECK_TOP],
        "operating_modes": modes,
        "top_operating_modes": modes[:DECK_TOP],
        "risk": risk
        and _without(
            risk,
            *("date", "generated_at", "timezone", "selection"),
            *("controls", "top_controls", "figures"),
        ),
        "controls": rows,
        "top_controls": rows[:DECK_TOP],
        "figures": {
            "feared_events": len(feared_events),
            "ro_to_couples": len(couples),
            "stakeholders": len(stakeholders),
            "strategic_scenarios": len(strategic),
            "operational_scenarios": len(operational),
            "risks": risk["figures"]["scenarios"] if risk else 0,
            "controls": len(rows),
            "controls_left": _controls_left(rows),
        },
    }
