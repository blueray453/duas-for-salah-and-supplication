"""
fonts_check.py - the book uses exactly three typefaces; make a wrong or missing font a hard error.

    Arabic   -> Scheherazade New   (ScheherazadeNew-*.ttf)           CSS family "BookArabic"
    Bangla   -> Noto Sans Bengali  (NotoSansBengali-Variable*.ttf)   CSS family "BookBangla"
    English  -> Noto Sans          (NotoSans-Variable*.ttf)          CSS family "BookEnglish"

check_font_files()  before rendering: every font file exists and really is that family.
audit_pdf()         after rendering : every font embedded in the PDF is one of the three above.
                    A glyph that none of the three fonts has would be drawn from some system font by
                    the renderer; that shows up here as an unexpected font and fails the build.
"""
from pathlib import Path

EXPECTED = {
    "BookArabic": ("Scheherazade New", ["ScheherazadeNew-Regular.ttf", "ScheherazadeNew-Medium.ttf",
                                        "ScheherazadeNew-SemiBold.ttf", "ScheherazadeNew-Bold.ttf"]),
    "BookBangla": ("Noto Sans Bengali", ["NotoSansBengali-VariableFont_wdth,wght.ttf"]),
    "BookEnglish": ("Noto Sans", ["NotoSans-VariableFont_wdth,wght.ttf"]),
}


def check_font_files(fonts_dir):
    """-> list of problems (empty = fine)."""
    from fontTools.ttLib import TTFont
    problems = []
    for alias, (family, files) in EXPECTED.items():
        for name in files:
            path = Path(fonts_dir) / name
            if not path.exists():
                problems.append(f"{alias}: font file missing: {path}")
                continue
            try:
                names = TTFont(str(path), lazy=True)["name"]
                found = names.getDebugName(16) or names.getDebugName(1) or ""
            except Exception as e:                       # noqa: BLE001 - report, don't hide
                problems.append(f"{alias}: cannot read {path.name}: {e}")
                continue
            if found != family:
                problems.append(f"{alias}: {path.name} is '{found}', expected '{family}'")
    return problems


def pdf_font_names(pdf_path):
    """Names of all fonts embedded in the PDF, subset prefix removed."""
    from pypdf import PdfReader
    names = set()

    def walk_resources(res, seen):
        res = res.get_object() if res is not None else None
        if not res:
            return
        for f in (res.get("/Font") or {}).values():
            f = f.get_object()
            base = str(f.get("/BaseFont", ""))
            names.add(base.split("+", 1)[-1].lstrip("/"))
        for x in (res.get("/XObject") or {}).values():
            x = x.get_object()
            if id(x) not in seen and x.get("/Resources") is not None:
                seen.add(id(x))
                walk_resources(x["/Resources"], seen)

    for page in PdfReader(str(pdf_path)).pages:
        walk_resources(page.get("/Resources"), set())
    return names


def audit_pdf(pdf_path):
    """-> list of problems: embedded fonts that are not one of the three book fonts."""
    bad = sorted(n for n in pdf_font_names(pdf_path) if not any(n.startswith(a) for a in EXPECTED))
    return [f"unexpected font in the PDF: {n}" for n in bad]
