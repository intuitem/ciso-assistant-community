"""Generate the Québec RGMSI to ITSP.10.033 mapping workbook.

The Québec « Référentiel gouvernemental des mesures de sécurité de
l'information » adapts ITSP.10.033 and keeps its identifiers. Each measure or
enhancement is paired with the ITSP.10.033 item of the same identifier. The
relationship, read from the referential to ITSP.10.033, comes from the two
French statements:

- equal: same statement once typography and list labels are set aside, and
  Québec adds nothing;
- superset: same statement, to which Québec adds statements (« Énoncés
  (Québec) ») or sets the values of parameters (« Paramètres »);
- intersect when an added statement is another way to comply, not one more
  obligation (ALTERNATIVES);
- anything else was read by a person and is listed in REVIEWED: equal for a
  rewording, subset when the referential leaves out part of the ITSP.10.033
  statement, intersect when it names other laws or authorities, or when it is
  stricter on one item and looser on another.

Families are not mapped. The script fails when REVIEWED no longer matches the
libraries, so a library update cannot silently change the mapping.
"""

import argparse
import re
import unicodedata
from collections import Counter
from pathlib import Path

import yaml
from openpyxl import Workbook


# ========= CONFIG =========
SCRIPT_DIR = Path(__file__).resolve().parent
LIBRARIES_DIR = SCRIPT_DIR.parents[3] / "backend" / "library" / "libraries"
SOURCE_YAML = LIBRARIES_DIR / "qc-rgmsi.yaml"
TARGET_YAML = LIBRARIES_DIR / "itsp.10.033.yaml"
OUTPUT_XLSX = SCRIPT_DIR.parent / "mapping-qc-rgmsi-and-itsp.10.033.xlsx"
PACKAGER = "intuitem"
# ==========================

EQUAL = "equal"
SUPERSET = "superset"
SUBSET = "subset"
INTERSECT = "intersect"

SYNTACTIC = "syntactic"
SEMANTIC = "semantic"

# Headings of the Québec sections in a description of the referential.
ADDED_STATEMENTS = "Énoncés (Québec) :"
PARAMETERS = "Paramètres :"
# "a.", "a.1.", "A.1.a.", "aaQC.", "(a)", "1.", bullets.
ITEM_LABEL_RE = re.compile(
    r"^(?:[A-Za-z]{1,2}(?:QC)?\.(?:\d+\.)*(?:[a-z]\.)?|\([a-z]+\)|\d+\.|[•\-–])\s+"
)

ADDED_STATEMENTS_NOTE = "Québec adds statements."
PARAMETERS_NOTE = "Québec sets the values of parameters."
GENERIC = "Generic wording for the Government of Canada terms."
QUEBEC_LAW = "Québec names its own legislation or authority."

# Statements that differ from ITSP.10.033, read one by one:
# ref_id: (relationship of the statement itself, note)
REVIEWED = {
    # Rewordings.
    "AC-03(03)": (EQUAL, "Mandatory for non-discretionary access control."),
    "AC-03(04)": (EQUAL, "The French ITSP.10.033 says non-discretionary by mistake."),
    "AC-03(15)": (EQUAL, "Mandatory for non-discretionary access control."),
    "AC-20(03)": (EQUAL, ""),
    "AC-21(401)": (EQUAL, GENERIC),
    "CM-05(01)": (EQUAL, ""),
    "CM-08(09)": (EQUAL, ""),
    "CP-01": (EQUAL, ""),
    "CP-02(08)": (EQUAL, ""),
    "IA-02(12)": (EQUAL, GENERIC),
    "IA-05(02)": (EQUAL, ""),
    "IA-06": (EQUAL, ""),
    "IA-08(01)": (EQUAL, GENERIC),
    "IR-01": (EQUAL, ""),
    "IR-04(14)": (EQUAL, ""),
    "PM-01": (EQUAL, GENERIC),
    "PM-04": (EQUAL, GENERIC),
    "PM-07": (EQUAL, GENERIC),
    "PM-09": (EQUAL, GENERIC),
    "PM-11": (EQUAL, GENERIC),
    "PM-18": (EQUAL, GENERIC),
    "PS-01": (EQUAL, ""),
    "RA-01(400)": (EQUAL, GENERIC),
    "SI-02": (EQUAL, ""),
    "SI-04": (EQUAL, GENERIC),
    # The referential leaves out part of the ITSP.10.033 statement.
    "CP-08(01)": (SUBSET, "Québec leaves out the request through ISED."),
    "PL-04(01)": (
        SUBSET,
        (
            "Québec restricts the posting of organizational information through "
            "social media, not the use of social media itself."
        ),
    ),
    "PM-20": (
        SUBSET,
        "Québec leaves out Info Source and the Annual Report to Parliament.",
    ),
    "PM-27": (SUBSET, "Québec leaves out the reporting to Parliament and TBS."),
    "PS-05(400)": (SUBSET, "Québec leaves out the TBS Standard on Security Screening."),
    "PS-07": (SUBSET, "Québec leaves out the TBS standard and directive."),
    "PT-06": (SUBSET, "Québec leaves out the TBS directive and Info Source."),
    "PT-06(02)": (SUBSET, "Québec leaves out section 18 of the Privacy Act."),
    # Other laws or authorities.
    "AC-08": (INTERSECT, QUEBEC_LAW),
    "IA-08(02)": (
        INTERSECT,
        "Québec refers to its digital identity assurance rules, not to ITSP.30.031.",
    ),
    "PM-21": (INTERSECT, QUEBEC_LAW),
    "PT-03": (
        INTERSECT,
        QUEBEC_LAW + " It leaves out informing the OPC and TBS.",
    ),
    "PT-05": (INTERSECT, QUEBEC_LAW),
    "PT-07(02)": (INTERSECT, QUEBEC_LAW),
    "SA-04(11)": (INTERSECT, QUEBEC_LAW),
    # Stricter on one item, looser on another.
    "SA-04(06)": (
        INTERSECT,
        (
            "Québec leaves out the cyber security-enabled IT products that "
            "ITSP.10.033 also allows, and the approvals by the Cyber Centre."
        ),
    ),
    "SC-401": (
        INTERSECT,
        (
            "Québec leaves out the exceptions CSE may approve for speakerphones "
            "(C.5), and the prior approval by CSE of answering devices (C.7)."
        ),
    ),
}

# Added statements that are another way to comply, not one more obligation:
# meeting the referential then no longer implies meeting ITSP.10.033.
ALTERNATIVES = {
    "AC-09(03)": (
        "Québec allows notifications sent to the citizen in place of the "
        "notice at logon."
    ),
}


def load_library(path: Path) -> tuple[dict, dict]:
    with open(path, encoding="utf-8") as file:
        library = yaml.safe_load(file)
    objects = library["objects"]
    return library, objects.get("framework") or objects["frameworks"][0]


def statement_key(text: str) -> str:
    """What two French statements share when they only differ by their
    typography and their list labels."""
    key = ""
    for line in text.split("\n"):
        line = ITEM_LABEL_RE.sub("", line.strip())
        line = unicodedata.normalize("NFKC", line).replace("œ", "oe").lower()
        key += re.sub(r"[\W_]+", "", line)
    return key


def split_description(description: str) -> tuple[str, bool, bool]:
    """Statement of a measure, whether Québec adds statements, whether it sets
    parameters."""
    statement, _, rest = description.partition(f"\n\n{ADDED_STATEMENTS}\n")
    added = bool(rest)
    statement, _, parameters = statement.partition(f"\n\n{PARAMETERS}\n")
    return statement, added, bool(parameters) or f"\n\n{PARAMETERS}\n" in rest


def combine(relationship: str, added: bool, parameters: bool) -> str:
    """Relationship of the measure, from the one of its statement and what
    Québec adds to it."""
    if not (added or parameters):
        return relationship
    return {EQUAL: SUPERSET, SUPERSET: SUPERSET}.get(relationship, INTERSECT)


def build_mappings(source_framework: dict, target_framework: dict):
    target_nodes = {
        node["ref_id"]: node
        for node in target_framework["requirement_nodes"]
        if node.get("assessable")
    }
    mappings, skipped, unsettled, alternatives = [], Counter(), set(), set()

    for source in source_framework["requirement_nodes"]:
        ref_id = source["ref_id"]
        if not source["assessable"]:
            skipped["family"] += 1
            continue
        target = target_nodes.get(ref_id)
        if target is None:
            raise ValueError(f"{ref_id} is not an assessable ITSP.10.033 item")

        statement, added, parameters = split_description(source["description"])
        notes = []
        if statement_key(statement) == statement_key(
            target["translations"]["fr"]["description"]
        ):
            relationship = EQUAL
            rationale = SEMANTIC if added or parameters else SYNTACTIC
        else:
            unsettled.add(ref_id)
            relationship, note = REVIEWED.get(ref_id, (None, ""))
            rationale = SEMANTIC
            if note:
                notes.append(note)
        relationship = combine(relationship, added, parameters)
        if ref_id in ALTERNATIVES:
            if not added:
                raise ValueError(f"{ref_id} no longer adds a statement")
            alternatives.add(ref_id)
            relationship = INTERSECT
            notes.append(ALTERNATIVES[ref_id])
        elif added:
            notes.append(ADDED_STATEMENTS_NOTE)
        if parameters:
            notes.append(PARAMETERS_NOTE)
        mappings.append(
            (
                source["urn"],
                target["urn"],
                relationship,
                rationale,
                " ".join(notes),
            )
        )

    if unsettled != set(REVIEWED):
        raise ValueError(
            "REVIEWED is out of date, "
            f"to review: {sorted(unsettled - set(REVIEWED))}, "
            f"now identical: {sorted(set(REVIEWED) - unsettled)}"
        )
    if alternatives != set(ALTERNATIVES):
        raise ValueError(f"Not in the referential: {set(ALTERNATIVES) - alternatives}")
    return mappings, skipped


def node_base_urn(framework: dict) -> str:
    return framework["requirement_nodes"][0]["urn"].rsplit(":", 1)[0]


def write_reference_sheet(workbook: Workbook, title: str, framework: dict) -> None:
    sheet = workbook.create_sheet(title)
    sheet.append(["node_id", "assessable", "urn", "ref_id", "name", "description"])
    for node in framework["requirement_nodes"]:
        sheet.append(
            [
                node["urn"].rsplit(":", 1)[1] if node["assessable"] else "",
                node["assessable"],
                node["urn"],
                node.get("ref_id"),
                node.get("name"),
                node.get("description"),
            ]
        )


def build_excel(output_xlsx: Path = OUTPUT_XLSX) -> Path:
    source_library, source_framework = load_library(SOURCE_YAML)
    target_library, target_framework = load_library(TARGET_YAML)
    mappings, skipped = build_mappings(source_framework, target_framework)

    source_urn = source_framework["urn"]
    target_urn = target_framework["urn"]
    ref_id = f"mapping-{source_urn.split(':')[-1]}-and-{target_urn.split(':')[-1]}"
    name = f"{source_framework['ref_id']} <-> {target_framework['ref_id']}"
    source_name = source_framework["translations"]["en"]["name"]
    description = f"Mapping between {source_name} and {target_framework['name']}"

    workbook = Workbook()
    workbook.remove(workbook.active)

    sheet = workbook.create_sheet("library_meta")
    for row in (
        ("type", "library"),
        ("urn", f"urn:{PACKAGER}:risk:library:{ref_id}"),
        ("version", "1"),
        ("locale", "en"),
        ("ref_id", ref_id),
        ("name", name),
        ("description", description),
        ("copyright", PACKAGER),
        ("provider", PACKAGER),
        ("packager", PACKAGER),
        ("dependencies", f"{source_library['urn']}, {target_library['urn']}"),
    ):
        sheet.append(row)

    sheet = workbook.create_sheet("mappings_meta")
    for row in (
        ("type", "requirement_mapping_set"),
        ("urn", f"urn:{PACKAGER}:risk:req_mapping_set:{ref_id}"),
        ("ref_id", ref_id),
        ("name", name),
        ("description", description),
        ("source_framework_urn", source_urn),
        ("target_framework_urn", target_urn),
        ("source_node_base_urn", node_base_urn(source_framework)),
        ("target_node_base_urn", node_base_urn(target_framework)),
    ):
        sheet.append(row)

    sheet = workbook.create_sheet("mappings_content")
    sheet.append(
        [
            "source_node_id",
            "target_node_id",
            "relationship",
            "rationale",
            "strength_of_relationship",
            "annotation",
        ]
    )
    for source_node_urn, target_node_urn, relationship, rationale, note in mappings:
        sheet.append(
            [
                source_node_urn.rsplit(":", 1)[1],
                target_node_urn.rsplit(":", 1)[1],
                relationship,
                rationale,
                None,
                note or None,
            ]
        )

    sheet = workbook.create_sheet("guidelines")
    for row in (
        ("source_node_id", "use the last segment of the source URN"),
        ("target_node_id", "use the last segment of the target URN"),
        ("relationships", "use one of the following values"),
        ("", "subset"),
        ("", "intersect"),
        ("", "equal"),
        ("", "superset"),
        ("", "not_related"),
        ("rationale", "use one of the following values (or leave empty)"),
        ("", "syntactic"),
        ("", "semantic"),
        ("", "functional"),
        ("strength_of_relationship", "use an integer or empty value"),
    ):
        sheet.append(row)

    write_reference_sheet(workbook, "source", source_framework)
    write_reference_sheet(workbook, "target", target_framework)
    workbook.save(output_xlsx)

    relationships = Counter(mapping[2] for mapping in mappings)
    print(f"{len(mappings)} mappings: {dict(relationships.most_common())}")
    print(f"Not mapped: {dict(skipped)}")
    return output_xlsx


def main():
    parser = argparse.ArgumentParser(
        description="Generate the Québec RGMSI to ITSP.10.033 mapping Excel."
    )
    parser.add_argument(
        "-o",
        "--output",
        type=Path,
        default=OUTPUT_XLSX,
        help=f"Output Excel file path (default: {OUTPUT_XLSX.name})",
    )
    args = parser.parse_args()
    print(f'✅ Export complete: "{build_excel(args.output)}"')


if __name__ == "__main__":
    main()
