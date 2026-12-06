"""Run:  python tests/test_parser.py
Checks that data/book.md parses to exactly the same data as data/book.json."""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from md_parser import parse_markdown  # noqa: E402

md, warnings, errors = parse_markdown((ROOT / "data" / "book.md").read_text(encoding="utf-8"), "book.md")
js = json.loads((ROOT / "data" / "book.json").read_text(encoding="utf-8"))
js.pop("_note", None)

assert not warnings and not errors, f"unexpected: {warnings} {errors}"
assert md["meta"] == js["meta"], "meta differs"
assert md["languages"] == js["languages"], "languages differ"
assert md["duas"] == js["duas"], "duas differ"
assert md["about"] == js["about"], "about differs"

bad, w, e = parse_markdown("---\ntitle: t\nlanguages: [en, bn]\n---\n## A\n| x | y |\n|---|---|\n| one |\n")
assert any("NOT padded or trimmed" in m for m in e), "misaligned table must be an error, not padded"
assert "en" not in bad["duas"][0]["lines"][0]["words"][0], "misaligned row must not be partly applied"
print("all parser tests passed")
