#!/usr/bin/env python3
"""
build.py - render a book (JSON or Markdown) into a PDF with WeasyPrint.

    python build.py                              # data/book.json -> output/book.pdf
    python build.py --data data/book.md          # Markdown input (detected by extension)
    python build.py --style bw                   # black & white print version -> output/book-bw.pdf
    python build.py --style both                 # colour AND black & white PDFs in one go
    python build.py --data data/book.md --to-json data/converted.json   # also export JSON
    python build.py --grid inline                # use the inline-block word grid
    python build.py --lang en                    # English only (hide Bangla)
    python build.py --data my.md --out my.pdf
    python build.py --keep-html                  # also save the intermediate HTML (debugging)
    python build.py --layout page                # one dua per page (default: duas flow on)
"""
import argparse
import json
from pathlib import Path

from jinja2 import Environment, FileSystemLoader, select_autoescape
from weasyprint import HTML
from weasyprint.text.fonts import FontConfiguration

import fonts_check
import layers
from md_parser import load_markdown, MarkdownBookError

ROOT = Path(__file__).resolve().parent
TEMPLATES = ROOT / "templates"
ASSETS = ROOT / "assets"

STYLES = {
    # name: (extra stylesheet or None, logo file, default output filename)
    "color": (None, "logo.svg", "book.pdf"),
    "bw":    ("style-bw.css", "logo-bw.svg", "book-bw.pdf"),
}


def load_data(path):
    """Load book data from a layers directory, .json or .md."""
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
    if suffix in (".md", ".markdown"):
        try:
            return load_markdown(p)
        except MarkdownBookError as e:
            raise SystemExit(f"error: {e}")
    raise SystemExit(f"error: unsupported data format '{suffix}' (use .json or .md)")


def normalize_dua(d):
    """Old samples (book.json / Markdown) keep words and translations on `lines`; map them to the
    layered model (arabic_lines / wbw / translations) so one template serves both."""
    if "arabic_lines" in d:
        return
    lines = d.get("lines", [])
    d["arabic_lines"] = [" ".join(w["ar"] for w in l["words"]) if l.get("words") else l.get("text", "")
                         for l in lines]
    d["wbw"] = [{k: v for k, v in l.items() if k in ("words", "phrase")} for l in lines if l.get("words")]
    tr = {}
    for l in lines:
        for lang, v in l.get("translation", {}).items():
            tr[lang] = (tr.get(lang, "") + " " + v).strip()
    if tr:
        d["translations"] = tr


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
        if out.get("en") and out["en"] == tr.get("en") and d.get("translation_credit", {}).get("en"):
            out["credit"] = d["translation_credit"]["en"]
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

    Data with `section` fields (e.g. from adoc_to_json.py) gets chapters / sub-chapters and
    a TOC made of those headings.  Data without them (Markdown samples) keeps the old
    behaviour: one TOC line per dua.
    """
    toc = []
    if not any(d.get("section") for d in duas):
        for i, d in enumerate(duas, 1):
            d["_id"], d["_num"], d["_heads"] = f"dua-{i}", f"1.{i}", []
            toc.append({"level": 1, "num": f"1.{i}", "title": d.get("title", ""), "id": d["_id"]})
        return toc

    sec_no = dua_no = 0
    last = (object(), object(), object())
    for i, d in enumerate(duas, 1):
        s, ss, sss = d.get("section"), d.get("subsection"), d.get("subsubsection")
        notes = {}
        for n in d.get("heading_notes", []):
            notes.setdefault(n["level"], []).append(n)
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
              chapter_start="page", translation_source="human", refs_mode="inline", wbw_style="table"):
    extra_css, logo_file, _ = STYLES[style]

    logo = ASSETS / logo_file
    if not logo.exists():                    # user removed the bw logo? fall back to the colour one
        print(f"warning: assets/{logo_file} not found, using assets/logo.svg")
        logo = ASSETS / "logo.svg"

    env = Environment(
        loader=FileSystemLoader(str(TEMPLATES)),
        autoescape=select_autoescape(["html"]),
    )
    for d in data["duas"]:
        normalize_dua(d)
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
        ref_appendix=ref_appendix,
        sources=data.get("sources"),
        credits=data.get("credits"),
        cover_image="../assets/cover.jpg" if (cover.exists() and style == "color") else None,
        about=data.get("about"),
        languages=languages,
        grid_class=f"grid-{grid}",
        style_name=style,
        extra_css=extra_css,   # linked AFTER style.css so it wins the cascade
        logo=f"../assets/{logo.name}",
    )

    out.parent.mkdir(parents=True, exist_ok=True)
    if keep_html:
        out.with_suffix(".html").write_text(html, encoding="utf-8")

    # base_url = templates/ so "style.css" and "../fonts/..." resolve correctly
    HTML(string=html, base_url=str(TEMPLATES) + "/").write_pdf(
        str(out), font_config=FontConfiguration()
    )
    problems = fonts_check.audit_pdf(out)
    if problems:
        raise SystemExit("error: " + "; ".join(problems) + f"\n(the PDF {out} was written but is not valid: "
                         "only Scheherazade New, Noto Sans Bengali and Noto Sans may be used)")
    print(f"wrote {out}  (style={style}, grid={grid}, languages={languages})")


def main():
    ap = argparse.ArgumentParser(description="Build the dua book PDF")
    ap.add_argument("--data", default=str(ROOT / "data" / "book.json"),
                    help="book data: a layers folder, .json or .md (default: data/book.json)")
    ap.add_argument("--out", help="output PDF (default: output/book.pdf, or output/book-bw.pdf for --style bw)")
    ap.add_argument("--style", choices=["color", "bw", "both"], default="color",
                    help="color (default), bw = black & white print version, both = build both")
    ap.add_argument("--to-json", metavar="FILE",
                    help="also write the loaded data as JSON (handy to convert Markdown -> JSON)")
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
    ap.add_argument("--lang", help="comma-separated translation languages, e.g. en or en,bn "
                                   "(default: the 'languages' list in the data file)")
    ap.add_argument("--keep-html", action="store_true")
    args = ap.parse_args()

    problems = fonts_check.check_font_files(ROOT / "fonts")
    if problems:
        raise SystemExit("error: font check failed:\n  " + "\n  ".join(problems))
    data = load_data(args.data)
    if args.to_json:
        Path(args.to_json).write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"wrote {args.to_json}")
    languages = args.lang.split(",") if args.lang else data.get("languages", ["en"])

    styles = ["color", "bw"] if args.style == "both" else [args.style]
    for style in styles:
        out = output_path(args.out, style, multiple=len(styles) > 1)
        build_one(data, languages, args.grid, style, out, args.keep_html, args.layout,
                  args.chapter_start, args.translation_source, args.references, args.wbw_style)


if __name__ == "__main__":
    main()
