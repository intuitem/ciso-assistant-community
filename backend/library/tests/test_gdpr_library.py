"""Library regressions. Run: python -m unittest discover -s . -p test_gdpr_library.py"""

from pathlib import Path
import unittest
import yaml

LIBRARY = Path(__file__).resolve().parents[1] / "libraries" / "gdpr.yaml"


class TestGdpr(unittest.TestCase):
    def test_right_to_object_is_assessable(self):
        library = yaml.safe_load(LIBRARY.read_text(encoding="utf-8"))
        nodes = library["objects"]["frameworks"][0]["requirement_nodes"]
        assessable = {node.get("ref_id"): node["assessable"] for node in nodes}
        for paragraph in ("21.1", "21.2", "21.3", "21.4", "21.5", "21.6"):
            with self.subTest(paragraph=paragraph):
                self.assertTrue(assessable[paragraph])


if __name__ == "__main__":
    unittest.main()
