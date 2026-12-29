from core.helpers import soa_additional_rows, soa_columns, soa_markdown, soa_rows


def test_soa_rows_flattens_assessable_nodes_in_order_and_localizes():
    tree = {
        "a5": {
            "ref_id": "A.5",
            "name": "Organizational controls",
            "assessable": False,
            "children": {
                "a51": {
                    "ref_id": "A.5.1",
                    "name": "Policies for information security",
                    "description": "Define",
                    "assessable": True,
                    "ra_id": "ra-1",
                    "selected": True,
                    "observation": "Required by the ISMS scope",
                    "result": "partially_compliant",
                    "applied_controls": [
                        {"ref_id": "POL-1", "name": "ISP", "status": "active"},
                        {"ref_id": "", "name": "No status", "status": "--"},
                    ],
                    "risk_scenarios": [{"name": "Ransomware"}],
                    "children": {},
                },
                "a52": {
                    "ref_id": "A.5.2",
                    "name": "Roles",
                    "assessable": True,
                    "ra_id": "ra-2",
                    "selected": True,  # N/A result wins, as on the SoA page
                    "observation": "",
                    "result": "not_applicable",
                    "applied_controls": [],
                    "risk_scenarios": [],
                    "children": {},
                },
            },
        }
    }
    rows = soa_rows(tree, "fr")
    # Exactly the page's columns
    assert list(rows[0]) == [
        "Réf.",
        "Mesure de référence",
        "Applicable",
        "Justification",
        "Implémentation",
    ]
    assert [r["Réf."] for r in rows] == ["A.5.1", "A.5.2"]
    assert rows[0]["Mesure de référence"] == "Policies for information security\nDefine"
    assert rows[0]["Applicable"] == "Oui"
    assert rows[0]["Implémentation"] == "POL-1 ISP (Actif)\nNo status"
    assert rows[1]["Applicable"] == "Non"
    assert soa_rows(tree, "xx")[0]["Reference"] == "A.5.1"  # unknown locale -> English
    assert soa_rows(tree, "de")[0]["Umsetzung"].startswith("POL-1 ISP (Aktiv)")
    assert soa_rows(tree, "hu")[0]["Megvalósítás"].startswith("POL-1 ISP (Aktív)")

    no_controls = soa_rows(tree, "en", include_controls=False)[0]
    assert "Implementation" not in no_controls
    assert list(rows[0]) == soa_columns("fr")
    assert list(no_controls) == soa_columns("en", include_controls=False)


def test_soa_additional_rows():
    control = {
        "name": "EDR",
        "ref_id": "",
        "status": "active",
        "observation": "Treats ransomware",
        "reference_control": None,
        "risk_scenarios": [{"name": "Ransomware"}],
    }
    assert soa_additional_rows([control]) == [
        {
            "Reference": "",
            "Reference control": "",
            "Justification": "Treats ransomware",
            "Risk coverage": 1,
            "Implementation": "EDR (Active)",
        }
    ]


def test_soa_markdown_escapes_cells():
    rows = [{"Ref": "A.1", "Justification": "a | b\r\nc"}]
    md = soa_markdown(rows, "SoA: X", {"Framework": "ISO", "Perimeter": ""})
    assert md.startswith("# SoA: X\n\n- **Framework**: ISO\n")
    assert "Perimeter" not in md
    assert "| Ref | Justification |\n|---|---|\n| A.1 | a \\| b<br>c |\n" in md
    assert r"| a\\\|b |" in soa_markdown([{"N": r"a\|b"}], "X", {})
    assert "##" not in soa_markdown(rows, "X", {}, {"Extra": []})
    assert "\n\n## Extra\n\n| N |\n|---|\n| 0 |\n" in soa_markdown(
        rows, "X", {}, {"Extra": [{"N": 0}]}
    )
