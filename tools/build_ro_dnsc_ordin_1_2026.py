#!/usr/bin/env python3
"""Build the library of the Romanian NIS2 measures (DNSC Order No 1/2026).

The texts, levels and scale come from tools/excel/romania/ro-dnsc-ordin-1-2026.xlsx,
converted with convert_library_v2.py. This script adds what the v2 format can't hold:
the rules that check an audit against the target scores and the exclusion limits of
DNSC's self-assessment methodology (annex 2 to the order).

Usage:
    python tools/build_ro_dnsc_ordin_1_2026.py [--check]

--check writes nothing and fails if the library in the repository is out of date.
"""

import argparse
import contextlib
import io
import sys
import tempfile
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
SLUG = "ro-dnsc-ordin-1-2026"
SOURCE = ROOT / "tools/excel/romania" / f"{SLUG}.xlsx"
LIBRARY = ROOT / "backend/library/libraries" / f"{SLUG}.yaml"

# Group, rule prefix, names, target total score (art. 2(11)), target score of each key
# measure (art. 2(11)), which is also what an excluded control counts as (art. 4(3)),
# and how many controls can be excluded (art. 4(1)).
LEVELS = [
    ("B", "basic", "Bază", "Basic", 2.5, 2.5, 1),
    ("I", "important", "Important", "Important", 3.0, 3.0, 3),
    ("E", "essential", "Esențial", "Essential", 3.5, 3.0, 5),
]
# Art. 2(6)-(9): controls are averaged by subcategory, then by category.
METHOD = 'assessment.score_calculation_method == "average_of_averages"'


def level_rules(group, prefix, name_ro, name_en, total, target, limit):
    """One rule per condition of the level, then one that needs them all."""
    level, key_measures = f'groups["{group}"]', f'groups["{group}K"]'
    essential = group == "E"

    def number(value, separator="."):
        return f"{value:g}".replace(".", separator)

    conditions = {
        # Art. 2(2): both scores of every applicable control. The averages count an empty
        # documentation score as 1, so they can't tell it from a 1 that was entered. Done
        # is the auditor's word that a control is assessed: a new audit gives them all an
        # implementation score of 1. N/A is left out of the averages when the audit
        # doesn't count it at its target. The documentation score is -1 when the audit
        # hides it.
        "complete": (
            f"{level}.done_count == {level}.total_count"
            f" && {level}.missing_score_count == 0"
            f" && {level}.scored_count == {level}.total_count"
            f" && {level}.documentation_score >= 1.0",
            "toate controalele au starea „Finalizat” și intră în calcul, iar cele"
            " aplicabile au ambele scoruri completate",
            'every control has the status "Done" and counts in the averages, and'
            " applicable ones have both scores filled in",
        ),
        "maturity": (
            f"{METHOD} && {level}.maturity_score >= {total}",
            f"scorul total este de cel puțin {number(total, ',')}, cu metoda"
            " „Media mediilor”",
            f"total score of at least {number(total)}, with the"
            ' "Average of averages" method',
        ),
        "key_measures": (
            f"{key_measures}.min_maturity_score >= {target}",
            f"fiecare măsură-cheie are cel puțin {number(target, ',')}",
            f"every key measure at {number(target)} or more",
        ),
    }
    if essential:
        conditions["categories"] = (
            f"{METHOD} && sections.all(s, sections[s].depth != 2"
            f" || sections[s].maturity_score >= {target})",
            f"fiecare categorie are cel puțin {number(target, ',')}",
            f"every category at {number(target)} or more",
        )
    # N/A counts as the audit's target score, which is editable and is that of the
    # highest level when the audit covers several.
    conditions["exclusions"] = (
        f"{level}.not_applicable_count <= {limit}"
        f" && {key_measures}.not_applicable_count == 0"
        + (f' && groups["{group}G"].not_applicable_count == 0' if essential else "")
        + f" && ({level}.not_applicable_count == 0"
        f" || (assessment.anchor_na_to_target && assessment.target_score == {target}))",
        (
            "cel mult 1 excludere, socotită cu "
            if limit == 1
            else f"cel mult {limit} excluderi, socotite cu "
        )
        + f"{number(target, ',')}, niciuna la o măsură-cheie"
        + (" sau la un aspect de management" if essential else ""),
        f"at most {limit} exclusion{'s' if limit > 1 else ''}, counted as "
        f"{number(target)}, none on a key measure"
        + (" or management aspect" if essential else ""),
    )
    conditions["criteria_met"] = (
        " && ".join(f'"{prefix}_{name}" in computed_outcomes' for name in conditions),
        "scorurile-țintă și limitele de excludere din metodologia DNSC sunt respectate",
        "target scores and exclusion limits of the DNSC methodology met",
    )
    return [
        {
            "ref_id": f"{prefix}_{name}",
            "implementation_groups": [group],
            "expression": expression,
            "annotation": f"{name_ro}: {text_ro}",
            "translations": {"en": {"annotation": f"{name_en}: {text_en}"}},
        }
        for name, (expression, text_ro, text_en) in conditions.items()
    ]


def build() -> str:
    # Use the actual converter even on checkouts without Git symlink support.
    sys.path.insert(0, str(ROOT / "backend" / "scripts"))
    try:
        from convert_library_v2 import create_library
    finally:
        sys.path.pop(0)

    with tempfile.TemporaryDirectory() as folder:
        converted = Path(folder) / "library.yaml"
        with contextlib.redirect_stdout(io.StringIO()):
            create_library(str(SOURCE), str(converted))
        library = yaml.safe_load(converted.read_text(encoding="utf-8"))
    library["labels"].sort()  # the converter reads them as a set
    (framework,) = library["objects"]["frameworks"]
    nodes = framework.pop("requirement_nodes")
    framework["outcomes_definition"] = [
        rule for level in LEVELS for rule in level_rules(*level)
    ]
    framework["requirement_nodes"] = nodes
    return yaml.dump(library, sort_keys=False)  # the converter's own format


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--check", action="store_true", help="compare, don't write")
    check = parser.parse_args().check
    content = build()
    if not check:
        LIBRARY.write_text(content, encoding="utf-8")
        print(f"Written: {LIBRARY.relative_to(ROOT)}")
    elif LIBRARY.read_text(encoding="utf-8") == content:
        print(f"Up to date: {LIBRARY.relative_to(ROOT)}")
    else:
        sys.exit(f"Out of date: {LIBRARY.relative_to(ROOT)}. Run without --check.")


if __name__ == "__main__":
    main()
