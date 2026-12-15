"""Library regressions. Run: python -m unittest discover -s . -p test_cra_manufacturers_library.py"""

from pathlib import Path
import unittest
import yaml

LIBRARY = Path(__file__).resolve().parents[1] / "libraries" / "cra-regulation-manufacturers.yaml"


class TestCraManufacturers(unittest.TestCase):
    def setUp(self):
        library = yaml.safe_load(LIBRARY.read_text(encoding="utf-8"))
        nodes = library["objects"]["frameworks"][0]["requirement_nodes"]
        self.assessable = {node["ref_id"]: node["assessable"] for node in nodes}

    def test_every_paragraph_is_present(self):
        expected = {f"13.{n}" for n in range(1, 26)} | {f"14.{n}" for n in range(1, 11)}
        self.assertLessEqual(expected, self.assessable.keys())

    def test_only_duties_of_the_manufacturer_are_assessable(self):
        for paragraph in ("13.1", "13.8", "13.23", "14.1", "14.2.a", "14.4.c", "14.8"):
            self.assertTrue(self.assessable[paragraph], paragraph)
        for paragraph in ("13.24", "13.25", "14.5", "14.6", "14.9", "14.10"):
            self.assertFalse(self.assessable[paragraph], paragraph)


if __name__ == "__main__":
    unittest.main()
