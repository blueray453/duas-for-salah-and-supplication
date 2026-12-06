#!/usr/bin/env python3
"""Convert an AsciiDoc book into layered JSON for build.py.

    python adoc_to_json.py data/duas.adoc
    python adoc_to_json.py data/duas.adoc --merged data/duas.json

The syntax parser (adoc_parser.py) is intentionally separate from the project's
custom role/class interpretation (adoc_custom.py). Parsing is strict: no source
text is repaired, inferred, padded, merged, or silently discarded.
"""
import argparse
import json
import sys
from pathlib import Path

import layers
from adoc_parser import parse_file
from adoc_custom import ParseErrors, SOURCES, interpret_document, convert


def parse_adoc(path, errors):
    """Compatibility wrapper used by tests and scripts calling the converter."""
    document = parse_file(path)
    for diagnostic in document.diagnostics:
        errors.add(diagnostic.code, diagnostic.line, diagnostic.message)
    return interpret_document(document, errors)


def main() -> None:
    ap = argparse.ArgumentParser(description="Convert AsciiDoc to layered JSON for build.py")
    ap.add_argument("adoc", help="input .adoc or .asciidoc file")
    ap.add_argument("--layers", default="data/layers",
                    help="output directory for the Arabic + annotation layers (default data/layers)")
    ap.add_argument("--merged", help="also write everything as one merged JSON file")
    ap.add_argument("--quran-dir", default="data/quran",
                    help="folder with the Quran source JSON files")
    ap.add_argument("--quran-fill", action="store_true",
                    help="opt in to filling missing Quran English / word-by-word data")
    ap.add_argument("--title")
    ap.add_argument("--subtitle", default="")
    ap.add_argument("--tagline", default="Work in progress")
    ap.add_argument("--org", default="github.com/blueray453/duas-for-salah-and-supplication")
    args = ap.parse_args()

    errors = ParseErrors()
    book_title, entries = parse_adoc(args.adoc, errors)
    duas = convert(entries, errors)
    if errors:
        errors.write(args.layers)
        print("\n".join(errors.lines()[:40]))
        if len(errors) > 37:
            print(f"... {len(errors) - 37} more")
        print(f"\n{len(errors)} parse error(s). Nothing was auto-corrected and the layers were NOT written.\n"
              f"Full list with line numbers: {Path(args.layers) / 'parse-errors.txt'} (and .csv)")
        sys.exit(1)

    stale = [Path(args.layers) / name for name in ("parse-errors.txt", "parse-errors.csv")]
    for path in stale:
        path.unlink(missing_ok=True)

    title = args.title or book_title or "Dua Book"
    data = {
        "meta": {"title": title, "subtitle": args.subtitle, "tagline": args.tagline,
                 "running_title": title, "org": args.org, "lang": "en"},
        "languages": ["en", "bn"],
        "sources": SOURCES,
        "duas": duas,
        "about": {
            "heading": "About this book",
            "text": ("This is a work in progress. Disclaimer: I am not an Islamic scholar. "
                     "If you find any mistakes in the book, or want to include a dua that is "
                     "not mentioned here, please open an issue at:"),
            "links": [{"label": "GitHub",
                       "url": "https://github.com/blueray453/duas-for-salah-and-supplication"}],
        },
    }

    qstats = layers.enrich_with_quran(data, args.quran_dir, fill=args.quran_fill)
    credits = []
    if qstats["linked"]:
        credits.append("Arabic of the Quran duas is checked against the Imlaei script text of the Quran.")
    if qstats["filled"]:
        credits.append("English translation of Quran verses that had none: Sahih International.")
    if qstats["wbw_filled"]:
        credits.append("English word-by-word of Quran duas that had none: english-wbw-translation.json "
                       "(word and gloss per Quran word).")
    if credits:
        data["credits"] = credits

    layers.write_layers(data, args.layers)
    report = layers.write_report(args.layers)
    if args.merged:
        Path(args.merged).parent.mkdir(parents=True, exist_ok=True)
        Path(args.merged).write_text(json.dumps(layers.read_layers(args.layers), ensure_ascii=False,
                                                indent=2), encoding="utf-8")

    words = sum(len(item.get("words", [])) for dua in duas for item in dua["wbw"])
    print(f"wrote layers to {args.layers}: {len(duas)} duas, {words} word cells")
    print(f"Quran: {qstats['linked']} duas linked ({qstats['full']} full verses, {qstats['fragment']} "
          f"fragments, {qstats['mismatch']} mismatches), {qstats['filled']} English translations and "
          f"{qstats['wbw_filled']} word-by-word tables filled in from the Quran files"
          + ("" if args.quran_fill else " (--quran-fill not given: nothing was filled in)"))
    print("\n".join(report[report.index("Summary (number of duas affected)"):][:18]))


if __name__ == "__main__":
    main()
