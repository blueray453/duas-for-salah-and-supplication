#!/usr/bin/env python3
"""Render layered data or JSON into a PDF with WeasyPrint.

    python build.py                            # output/layers -> output/book.pdf
    python build.py --data output/layers       # layered data created from AsciiDoc
    python build.py --style bw                 # black & white print version
    python build.py --style both               # colour and black & white PDFs
    python build.py --arabic-font lateef       # noto-naskh (default) | lateef | scheherazade
    python build.py --keep-html                # also save intermediate HTML for debugging
    python build.py --layout page              # one dua per page
"""
import argparse
import json
from pathlib import Path

from jinja2 import Environment, FileSystemLoader, select_autoescape
from weasyprint import HTML

import layers

ROOT = Path(__file__).resolve().parent
TEMPLATES = ROOT / "templates"
ASSETS = ROOT / "assets"

# Arabic fonts selectable with --arabic-font: name -> [(file in fonts/, CSS font-weight)]
ARABIC_FONTS = {
    "noto-naskh":   [("NotoNaskhArabic-VariableFont_wght.ttf", "400 700")],      # default
    "lateef":       [("Lateef-Regular.ttf", "400"), ("Lateef-Bold.ttf", "700")],
    "scheherazade": [("ScheherazadeNew-Regular.ttf", "400"), ("ScheherazadeNew-Medium.ttf", "500"),
                     ("ScheherazadeNew-SemiBold.ttf", "600"), ("ScheherazadeNew-Bold.ttf", "700")],
}
DEFAULT_ARABIC_FONT = "noto-naskh"


def arabic_font_css(name):
    """@font-face rules that bind the chosen font to the 'BookArabic' family used by style.css."""
    rules = []
    for filename, weight in ARABIC_FONTS[name]:
        if not (ROOT / "fonts" / filename).exists():
            raise SystemExit(f"error: font file fonts/{filename} (for --arabic-font {name}) not found")
        rules.append(f'@font-face {{ font-family: "BookArabic"; src: url("../fonts/{filename}"); '
                     f'font-weight: {weight}; }}')
    return "\n".join(rules)


STYLES = {
    # name: (extra stylesheet or None, logo file, default output filename)
    "color": (None, "logo.svg", "book.pdf"),
    "bw":    ("style-bw.css", "logo-bw.svg", "book-bw.pdf"),
}


def load_data(path):
    """Load book data from a layers directory or JSON file."""
    p = Path(path)
    if not p.exists():
        raise SystemExit(f"error: data file not found: {p}")
    if p.is_dir():                                   # layered dataset (Arabic + annotations)
        if (p / "parse-errors.txt").exists():
            raise SystemExit(f"error: {p / 'parse-errors.txt'} exists: the last adoc_to_json.py run found "
                             "parse errors, so these layers are not trustworthy. Fix duas.adoc, run "
                             "adoc_to_json.py again, then build.")
        return layers.read_layers(p)
    suffix = p.suffix.lower()
    if suffix == ".json":
        return json.loads(p.read_text(encoding="utf-8"))
    raise SystemExit(f"error: unsupported data format '{suffix}' (use .json or a layers directory)")


def apply_translations(duas, source):
    """Pick what is printed as Bangla / English translation of each dua.

    human   (default) = original translations only; computer-generated ones stay in the json
    auto              = original first, computer-generated as fallback
    machine           = computer-generated first
    """
    for d in duas:
        tr = d.get("translations", {})
        out = {}
        for lang in ("en", "bn"):
            human, machine = tr.get(lang, ""), tr.get(lang + "_machine", "")
            v = human if source == "human" else (machine or human) if source == "machine" else (human or machine)
            if v:
                out[lang] = v
        d["_tr"] = out


def ref_split(r, mode, languages):
    """(short, more): what stays under the dua and what goes to the references appendix."""
    if not isinstance(r, dict):
        return None, None
    if mode == "inline":
        return r, None
    short = {"sources": r.get("sources", []), "other": r.get("other", []),
             "labels": [l for l in r.get("labels", []) if len(l["text"]) <= 70]}
    more = {k: v for k, v in (("labels", [l for l in r.get("labels", []) if len(l["text"]) > 70]),
                              ("comments", r.get("comments", [])), ("links", r.get("links", []))) if v}
    if mode == "end":
        return None, r
    return short, (more or None)


def build_structure(duas):
    """Add numbering and headings to the duas and return the table of contents.

    Chapters / sub-chapters come from the AsciiDoc headings, and the TOC is made of those headings.
    """
    toc = []
    sec_no = dua_no = 0
    last = (object(), object(), object())
    for i, d in enumerate(duas, 1):
        s, ss, sss = d.get("section"), d.get("subsection"), d.get("subsubsection")
        notes = {}
        content = {}
        for n in d.get("heading_notes", []):
            notes.setdefault(n["level"], []).append(n)
        for item in d.get("heading_content", []):
            content.setdefault(item["level"], []).append(item["block"])
        heads = []
        if s != last[0]:
            sec_no += 1
            dua_no = 0
            last = (s, object(), object())
            heads.append({"level": 1, "title": s, "id": f"sec-{sec_no}", "num": str(sec_no)})
        if ss and ss != last[1]:
            last = (last[0], ss, object())
            heads.append({"level": 2, "title": ss, "id": f"sub-{i}", "num": ""})
        if sss and sss != last[2]:
            last = (last[0], last[1], sss)
            heads.append({"level": 3, "title": sss, "id": f"subsub-{i}", "num": ""})
        for h in heads:
            h["notes"] = notes.get(h["level"], [])
            h["content"] = content.get(h["level"], [])
            toc.append({k: h[k] for k in ("level", "num", "title", "id")})
        dua_no += 1
        d["_id"], d["_heads"] = f"dua-{i}", heads
        d["_num"] = f"{sec_no}.{dua_no}"
    return toc


def output_path(out_arg, style, multiple):
    """Work out where a given style's PDF goes."""
    default_name = STYLES[style][2]
    if not out_arg:
        return ROOT / "output" / default_name
    out = Path(out_arg)
    if multiple and style == "bw":          # --style both with --out x.pdf -> x.pdf + x-bw.pdf
        return out.with_name(out.stem + "-bw" + (out.suffix or ".pdf"))
    return out


def build_one(data, languages, grid, style, out, keep_html, layout="flow",
              chapter_start="page", translation_source="human", refs_mode="inline", wbw_style="table",
              show_wbw=True, show_english_translation=True, show_bangla_translation=True, arabic_font=DEFAULT_ARABIC_FONT):
    extra_css, logo_file, _ = STYLES[style]

    logo = ASSETS / logo_file
    if not logo.exists():                    # user removed the bw logo? fall back to the colour one
        print(f"warning: assets/{logo_file} not found, using assets/logo.svg")
        logo = ASSETS / "logo.svg"

    env = Environment(
        loader=FileSystemLoader(str(TEMPLATES)),
        autoescape=select_autoescape(["html"]),
    )
    apply_translations(data["duas"], translation_source)
    toc = build_structure(data["duas"])
    ref_appendix, chapters = [], {}
    for d in data["duas"]:
        if isinstance(d.get("reference"), dict):
            _, more = ref_split(d["reference"], refs_mode, languages)
            if more and refs_mode != "inline":
                title = d.get("section") or "References"
                if title not in chapters:
                    chapters[title] = {"title": title, "entries": []}
                    ref_appendix.append(chapters[title])
                chapters[title]["entries"].append({"id": d["_id"], "num": d["_num"], "ref": more})
    cover = ASSETS / "cover.jpg"
    html = env.get_template("book.html").render(
        meta=data["meta"],
        duas=data["duas"],
        toc=toc,
        layout=layout,
        chapter_start=chapter_start,
        refs_mode=refs_mode,
        wbw_style=wbw_style,
        show_wbw=show_wbw,
        show_english_translation=show_english_translation,
        show_bangla_translation=show_bangla_translation,
        ref_appendix=ref_appendix,
        sources=data.get("sources"),
        cover_image="../assets/cover.jpg" if (cover.exists() and style == "color") else None,
        about=data.get("about"),
        languages=languages,
        grid_class=f"grid-{grid}",
        style_name=style,
        arabic_font_css=arabic_font_css(arabic_font),
        extra_css=extra_css,   # linked AFTER style.css so it wins the cascade
        logo=f"../assets/{logo.name}",
    )

    out.parent.mkdir(parents=True, exist_ok=True)
    if keep_html:
        out.with_suffix(".html").write_text(html, encoding="utf-8")

    # base_url = templates/ so "style.css" and "../fonts/..." resolve correctly
    HTML(string=html, base_url=str(TEMPLATES) + "/").write_pdf(str(out))
    visible = ["Arabic"]
    if show_wbw:
        visible.append("WBW")
    if show_bangla_translation and "bn" in languages:
        visible.append("Bangla translation")
    if show_english_translation and "en" in languages:
        visible.append("English translation")
    print(f"wrote {out}  (style={style}, grid={grid}, languages={languages}, "
          f"sections={', '.join(visible)})")


def main():
    ap = argparse.ArgumentParser(description="Build the dua book PDF")
    ap.add_argument("--data", default=str(ROOT / "output" / "layers"),
                    help="book data: a layers folder or .json file (default: output/layers; run adoc_to_json.py first)")
    ap.add_argument("--out", help="output PDF (default: output/book.pdf, or output/book-bw.pdf for --style bw)")
    ap.add_argument("--style", choices=["color", "bw", "both"], default="color",
                    help="color (default), bw = black & white print version, both = build both")
    ap.add_argument("--grid", choices=["flex", "inline"], default="inline",
                    help="word-grid layout: inline (default, breaks cleanly across pages) or flex")
    ap.add_argument("--layout", choices=["flow", "page"], default="flow",
                    help="flow (default) = duas follow each other inside a chapter; "
                         "page = every dua starts on a new page")
    ap.add_argument("--chapter-start", choices=["page", "recto"], default="page",
                    help="page (default) = a chapter starts on a new page; "
                         "recto = on the next right-hand page (blank pages are inserted)")
    ap.add_argument("--translation-source", choices=["human", "auto", "machine"], default="human",
                    help="human (default) = original translations only, computer-generated ones are kept "
                         "in the json but not printed; auto = computer-generated as fallback; "
                         "machine = computer-generated first")
    ap.add_argument("--references", choices=["inline", "compact", "end"], default="inline",
                    help="inline (default) = full reference block above every dua; compact = one short line "
                         "above the dua, grading / comments / links in a References appendix; "
                         "end = every reference in the appendix at the back of the book")
    ap.add_argument("--wbw-style", choices=["table", "chips"], default="table",
                    help="word-by-word as a table (default) or as boxed word cells")
    ap.add_argument("--no-wbw", "--hide-wbw", dest="show_wbw", action="store_false",
                    help="hide the complete word-by-word section")
    ap.add_argument("--no-en-translation", "--no-english-translation", "--hide-english-translation", "--no-en",
                    dest="show_english_translation", action="store_false",
                    help="hide the full English translation paragraph (word-by-word English glosses are unchanged)")
    ap.add_argument("--no-bn-translation", "--no-bangla-translation", "--hide-bangla-translation", "--no-bn",
                    dest="show_bangla_translation", action="store_false",
                    help="hide the full Bangla translation paragraph (word-by-word Bangla glosses are unchanged)")
    ap.add_argument("--lang", help="comma-separated display languages, e.g. en or en,bn; applies to full "
                                   "translations, word-by-word glosses, and language-filtered annotations "
                                   "(default: the 'languages' list in the data file)")
    ap.add_argument("--arabic-font", choices=sorted(ARABIC_FONTS), default=DEFAULT_ARABIC_FONT,
                    help=f"font for all Arabic text (default: {DEFAULT_ARABIC_FONT})")
    ap.add_argument("--keep-html", action="store_true")
    args = ap.parse_args()

    data = load_data(args.data)
    print(f"using data from {Path(args.data).resolve()}")
    languages = args.lang.split(",") if args.lang else data.get("languages", ["en"])

    styles = ["color", "bw"] if args.style == "both" else [args.style]
    for style in styles:
        out = output_path(args.out, style, multiple=len(styles) > 1)
        build_one(data, languages, args.grid, style, out, args.keep_html, args.layout,
                  args.chapter_start, args.translation_source, args.references, args.wbw_style,
                  args.show_wbw, args.show_english_translation, args.show_bangla_translation,
                  arabic_font=args.arabic_font)


if __name__ == "__main__":
    main()
