"""Guards shipped mappings against rows that point at no requirement."""

from functools import cache
from pathlib import Path

import pytest

from core.utils import yaml_safe_load

LIBRARIES = Path(__file__).resolve().parents[1] / "libraries"
MAPPINGS = sorted(
    path.name
    for path in LIBRARIES.glob("*.yaml")
    if "requirement_mappings:" in path.read_text(encoding="utf-8")
)


@cache
def objects(name):
    return yaml_safe_load((LIBRARIES / name).read_text(encoding="utf-8"))["objects"]


@pytest.fixture(scope="module")
def framework_files():
    """Framework URN -> file, read from the text so only needed files are parsed."""
    files = {}
    for path in LIBRARIES.glob("*.yaml"):
        for line in path.read_text(encoding="utf-8").splitlines():
            key, _, value = line.strip().removeprefix("- ").partition(": ")
            if key == "urn" and ":risk:framework:" in value:
                files[value.strip("\"'")] = path.name
    return files


def requirement_urns(name, framework_urn):
    content = objects(name)
    frameworks = content.get("frameworks") or [content["framework"]]
    return {
        node["urn"]
        for framework in frameworks
        if framework["urn"] == framework_urn
        for node in framework["requirement_nodes"]
    }


@pytest.mark.parametrize("name", MAPPINGS)
def test_every_mapped_urn_is_a_framework_node(name, framework_files):
    content = objects(name)
    mapping_sets = content.get("requirement_mapping_sets") or [
        content["requirement_mapping_set"]
    ]
    for mapping_set in mapping_sets:
        for side in ("source", "target"):
            framework_urn = mapping_set[f"{side}_framework_urn"]
            if framework_urn not in framework_files:
                continue  # not shipped, e.g. CIS Controls
            mapped = {
                row[f"{side}_requirement_urn"]
                for row in mapping_set["requirement_mappings"]
            }
            known = requirement_urns(framework_files[framework_urn], framework_urn)
            assert not mapped - known, f"{mapping_set['urn']} ({side})"
