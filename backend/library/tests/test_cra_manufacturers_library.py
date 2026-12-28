"""Library regressions. Run: python -m unittest discover -s . -p test_cra_manufacturers_library.py"""

from pathlib import Path
import unittest
import yaml

LIBRARIES = Path(__file__).resolve().parents[1] / "libraries"
LIBRARY = LIBRARIES / "cra-regulation-manufacturers.yaml"

# Only a heading: the duties are in its points.
SPLIT = {"14.2", "14.4"}
# Definitions and powers of the Commission.
NO_DUTY = {"13.24", "14.5", "14.9", "14.10"}


class TestCraManufacturers(unittest.TestCase):
    def test_every_duty_is_assessable_and_nothing_else(self):
        library = yaml.safe_load(LIBRARY.read_text(encoding="utf-8"))
        nodes = library["objects"]["frameworks"][0]["requirement_nodes"]
        paragraphs = {f"13.{n}" for n in range(1, 26)} | {
            f"14.{n}" for n in range(1, 11)
        }
        reports = {f"{paragraph}.{point}" for paragraph in SPLIT for point in "abc"}
        self.assertEqual(
            {node["ref_id"] for node in nodes if node["assessable"]},
            (paragraphs - SPLIT - NO_DUTY) | reports,
        )
        self.assertLessEqual(paragraphs, {node["ref_id"] for node in nodes})


if __name__ == "__main__":
    unittest.main()
