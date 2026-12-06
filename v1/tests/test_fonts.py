"""Run: python tests/test_fonts.py  - font files are the right families and the CSS maps them correctly."""
import re
import sys
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import fonts_check

problems = fonts_check.check_font_files(ROOT / "fonts")
assert not problems, problems

css = (ROOT / "templates" / "style.css").read_text(encoding="utf-8")
faces = re.findall(r'@font-face\s*\{\s*font-family:\s*"(\w+)";\s*src:\s*url\("\.\./fonts/([^"]+)"\)', css)
assert faces, "no @font-face found"
for alias, file in faces:
    assert alias in fonts_check.EXPECTED, f"unexpected font family in CSS: {alias}"
    assert file in fonts_check.EXPECTED[alias][1], f"{alias} points at {file}"
assert {a for a, _ in faces} == set(fonts_check.EXPECTED), "one of the three fonts has no @font-face"
for bad in ("Amiri", "Poppins", "NotoSerif", "BookSerif", "BookSans", "BookQuran"):
    assert bad not in css, f"old font reference left in style.css: {bad}"
assert not re.search(r"font[^;{]*\b(serif|sans-serif|monospace)\b\s*[;}]", css.replace("/*", "\n/*")), \
    "a generic font fallback is used"
print("font tests passed")
