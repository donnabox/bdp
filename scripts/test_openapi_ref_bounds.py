"""Regression tests for named field constraints in the reverse translator."""
import json
import runpy
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

reverse = runpy.run_path(str(Path(__file__).with_name("openapi-to-lumen.py")))
fields = reverse["inv_record_fields"]


class ReferenceBounds(unittest.TestCase):
    def render(self, inline=False, **attributes):
        schema = {"$ref": "#/components/schemas/Name", **attributes}
        return fields({"properties": {"author": schema}}, "Record", inline)

    def test_preserves_field_bounds_and_reference(self):
        self.assertEqual(self.render(maxLength=256, minLength=1),
                         "/// jsonschema = { maxLength = 256, minLength = 1 }\n  author?: Name")
        self.assertEqual(self.render(minimum=0, default=2),
                         "/// jsonschema = { minimum = 0 }\n  author?: Name = 2")
        self.assertEqual(self.render(), "author?: Name")

    def test_numeric_bounds_survive_lowering(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "bounds.lumen"
            bundle = Path(tmp) / "schema.json"
            for low, high in ((1e-7, 1e20), (-2, 0.1)):
                field = self.render(minimum=low, maximum=high)
                source.write_text("type Name is number\ntype Record {\n  " + field + "\n}\n")
                subprocess.run([sys.executable, "-B", Path(__file__).with_name("lumen-to-jsonschema.py"),
                                source, bundle], check=True)
                prop = json.loads(bundle.read_text())["$defs"]["Record"]["properties"]["author"]
                for key, expected in (("minimum", low), ("maximum", high)):
                    self.assertIn(type(prop[key]), (int, float))
                    self.assertEqual(prop[key], expected)

    def test_unrepresentable_fields_still_report_gaps(self):
        for attrs in (dict(minimum=False), dict(minimum=float("inf")),
                      dict(maximum=float("nan")), dict(maxLength=3, pattern="abc"),
                      dict(inline=True, minimum=1)):
            reverse["GAPS"].clear()
            self.assertEqual(self.render(**attrs), "author?: any")
            self.assertIn("Record.author", str(reverse["GAPS"]))


if __name__ == "__main__":
    unittest.main()
