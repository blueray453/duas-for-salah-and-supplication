"""Round trip: adoc -> merged data -> layer files -> merged data must be identical.
Uses tests/fixtures/clean.adoc (a clean slice of duas.adoc), because the strict parser refuses a file with errors."""
import sys, tempfile
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import adoc_to_json as a2j
import layers

errors = a2j.ParseErrors()
_, entries = a2j.parse_adoc(ROOT / "tests" / "fixtures" / "clean.adoc", errors)
duas = a2j.convert(entries, errors)
assert not errors, errors.lines()
assert duas, "fixture produced no duas"
data = {"meta": {"title": "t"}, "languages": ["en", "bn"], "sources": a2j.SOURCES, "duas": duas, "about": {}}
with tempfile.TemporaryDirectory() as tmp:
    layers.write_layers(data, tmp)
    back = layers.read_layers(tmp)
assert len(back["duas"]) == len(duas)
for x, y in zip(duas, back["duas"]):
    for k, v in x.items():
        assert y.get(k) == v, (x["id"], k, v, y.get(k))
print("layer round-trip OK:", len(duas), "duas")
