"""Check current asbuilt HTTP metadata and refreshed fields against Beads v0.

Pass the raw internal/httpapi/spec/openapi.v0.yaml from the revision in
asbuilt.lumen.md. Requires PyYAML. The historical bridge fixture is separate.
"""
import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile

import yaml

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "specs/src/packages/asbuilt/asbuilt.lumen.md"
EXTRACT = ROOT / "specs/generated/packages/asbuilt.lumen"


def require(condition, message):
    if not condition:
        raise SystemExit(message)


def bindings(text):
    result = {}
    for block in re.findall(r"^---\n(openapi:\n.*?)^---$", text, re.M | re.S):
        entry = yaml.safe_load(block)["openapi"]
        name = entry["operationId"]
        require(name not in result, f"duplicate operation {name}")
        result[name] = entry
    return result


def run(script, *args):
    result = subprocess.run([sys.executable, "-B", ROOT / "scripts" / script, *args],
                            cwd=ROOT, capture_output=script == "openapi-to-lumen-v0.py")
    if result.returncode:
        if result.stderr:
            sys.stderr.buffer.write(result.stderr)
        result.check_returncode()


def main(path):
    raw = path.read_bytes()
    source = SOURCE.read_text()
    digest = hashlib.sha256(raw).hexdigest()
    require(f"sha256 `{digest}`" in source, f"unexpected OpenAPI digest {digest}")
    doc = yaml.safe_load(raw)
    with tempfile.TemporaryDirectory() as tmp:
        original = Path(tmp) / "v0.json"
        induced = Path(tmp) / "induced.md"
        bundle = Path(tmp) / "schema.json"
        original.write_text(json.dumps(doc))
        run("openapi-to-lumen-v0.py", original, induced)
        expected = bindings(induced.read_text())
        actual = bindings(source)
        require(len(expected) == 46 and expected == actual, "HTTP operation metadata drift")
        run("asbuilt-roundtrip.py", SOURCE, EXTRACT)
        functions = re.findall(r"^fn (\w+)\((.*?)\) ->", EXTRACT.read_text(), re.M | re.S)
        require(sorted(name for name, _ in functions) == sorted(actual), "callable drift")
        args = dict(functions)
        for name, declaration in (
            ("batchCloseIssues", "claim_next?: ClaimNextFilter"),
            ("listBlockingAnnotations", "/// jsonschema = { default = false }\n  is_blocked_column?: bool"),
            ("sweepIssues", "/// jsonschema = { default = true }\n  protect_live_dependents?: bool"),
        ):
            require(declaration in args[name], f"{name} argument drift")
        run("lumen-to-jsonschema.py", EXTRACT, bundle)
        defs = json.loads(bundle.read_text())["$defs"]

    schemas = doc["components"]["schemas"]
    require(schemas.keys() <= defs.keys(), "missing v0 component")
    filters = schemas["ClaimNextFilter"]["properties"]
    require(defs["ClaimNextFilter"]["properties"] == {
        k: {a: b for a, b in v.items() if a != "description"} for k, v in filters.items()
    }, "claim filter drift")
    for record, field in (("BatchCloseRequest", "claim_next"),
                          ("BatchCloseResponse", "claimed_next"),
                          ("IssuePatchBody", "closed_by_session"),
                          ("SweepRequest", "protect_live_dependents")):
        schema = schemas[record]["properties"][field]
        if "allOf" in schema:
            ref, = schema["allOf"]
            want = {"$ref": ref["$ref"].replace("#/components/schemas/", "#/$defs/")}
        else:
            want = {k: v for k, v in schema.items() if k != "description"}
        require(defs[record]["properties"][field] == want, f"{record}.{field} drift")
        require(field not in defs[record].get("required", []), f"{field} must be optional")
    print(f"{len(actual)} bindings, {len(schemas)} named components, {len(filters)} filter fields")


if __name__ == "__main__":
    main(Path(sys.argv[1]))
