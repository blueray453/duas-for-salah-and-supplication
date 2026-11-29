"""Round trip: adoc -> merged data -> layer files -> merged data must be identical."""
import sys, tempfile
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import adoc_to_json as a2j
import layers

_, entries = a2j.parse_adoc(ROOT / "data" / "duas.adoc")
duas, skipped = a2j.convert(entries)
data = {"meta": {"title": "t"}, "languages": ["en", "bn"], "sources": a2j.SOURCES, "duas": duas, "skipped": skipped, "about": {}}
with tempfile.TemporaryDirectory() as tmp:
    layers.write_layers(data, tmp)
    back = layers.read_layers(tmp)
assert len(back["duas"]) == len(duas)
for x, y in zip(duas, back["duas"]):
    for k, v in x.items():
        assert y.get(k) == v, (x["id"], k, v, y.get(k))
print("layer round-trip OK:", len(duas), "duas")
