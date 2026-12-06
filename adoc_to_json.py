#!/usr/bin/env python3
"""
adoc_to_json.py - convert duas.adoc into the JSON that build.py reads.

    python adoc_to_json.py data/duas.adoc                 # -> data/layers/  (Arabic + annotations)
    python adoc_to_json.py data/duas.adoc --merged data/duas.json   # also one merged JSON file

Then:  python build.py --data data/layers

Strict parsing: NOTHING is auto-corrected.  Whatever the parser cannot take as written (a missing
[.arabic-text] block, an unknown [.role], text that belongs to no block, an unclosed '--', ...) is
collected as a parse error with its adoc line number.  If there is any, the errors are printed and
written to data/layers/parse-errors.txt / .csv, the layers are NOT written and the exit code is 1.
Fix duas.adoc and run again.
"""
import argparse
import json
import sys
import re
import unicodedata
from collections import OrderedDict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import layers                                            # noqa: E402

ROLE_RE = re.compile(r"^\[\.([\w-]+)\]$")
ATTR_RE = re.compile(r"^:!?[\w-]+!?:(\s.*)?$")                 # :doctype: book
HEADING_RE = re.compile(r"^(={2,4})\s+(.*\S)\s*$")
QURAN_REF_RE = re.compile(r"^Quran\s+(\d+:\d+(?:-\d+)?)\s*$")
SEP_RE = re.compile(r"\s+[–—-]\s+")                 # en dash, em dash or hyphen, spaced
TRANSLIT_RE = re.compile(r"^(.*?)\s*\(([^()]*[A-Za-zāīūḥṣḍṭẓ][^()]*)\)\s*$")
BENGALI_RE = re.compile(r"[\u0980-\u09FF]")
ARABIC_RE = re.compile(r"[\u0600-\u06FF\u0750-\u077F]")
URL_RE = re.compile(r"https?://[^\s<>\"]+")

# Same list as abbreviation-replacer.js
SOURCES = OrderedDict([
    ("AAM", "Al-Adab Al-Mufrad"),
    ("BM", "Bulugh al-Maram"),
    ("HM", "Hisn al-Muslim"),
    ("JT", "Jami` at-Tirmidhi"),
    ("MA", "Musnad Ahmad"),
    ("MAM", "Mishkat al-Masabih"),
    ("RAS", "Riyad as-Salihin"),
    ("SAB", "Sahih al-Bukhari"),
    ("SAN", "Sunan an-Nasa'i"),
    ("SD", "Sunan Abi Dawud"),
    ("SIM", "Sunan Ibn Majah"),
    ("SM", "Sahih Muslim"),
])
SUFFIXES = {"T": "Tahajjud", "N": "Nafl Prayer"}
ABBR_ALT = "|".join(sorted(SOURCES, key=len, reverse=True))
ABBR_FULL_RE = re.compile(rf"^({ABBR_ALT})\s+(\S+?)(?:\s*\(([TN])\))?$")
ABBR_LEAD_RE = re.compile(rf"^({ABBR_ALT})\s+(.*)$")
NAME_TO_ABBR = {v: k for k, v in SOURCES.items()}
NAME_NUM_RE = re.compile(r"^(.+?)\s+(\d+[a-z]?)$")

FIELD_MAP = {
    "arabic-text": "arabic",
    "word-by-word": "word_by_word",
    "transliteration": "transliteration",
    "translation-bangla": "bn",
    "translation-english": "en",
    "translation-computer-generated-bangla": "bn_machine",
    "translation-computer-generated-english": "en_machine",
}


KNOWN_ROLES = set(FIELD_MAP) | {"reference"}


# --------------------------------------------------------------------------- errors
class ParseErrors(list):
    """Problems found while parsing.  Nothing is corrected; every problem is listed instead."""

    def add(self, code, line, message, section=None, subsection=None):
        self.append({"code": code, "line": line, "message": message,
                     "section": section or "", "subsection": subsection or ""})

    def lines(self):
        out = [f"PARSE ERRORS: {len(self)}  (nothing was auto-corrected; fix duas.adoc and run again)",
               "=" * 78, ""]
        counts = {}
        for e in self:
            counts[e["code"]] = counts.get(e["code"], 0) + 1
        out += [f"  {n:4d}  {code}" for code, n in sorted(counts.items())] + [""]
        for e in sorted(self, key=lambda e: (e["line"] or 0, e["code"])):
            where = e["section"] + (f" > {e['subsection']}" if e["subsection"] else "")
            out.append(f"duas.adoc line {e['line']}: [{e['code']}] {e['message']}"
                       + (f"   ({where})" if where else ""))
        return out

    def write(self, layer_dir):
        import csv, io
        d = Path(layer_dir)
        d.mkdir(parents=True, exist_ok=True)
        (d / "parse-errors.txt").write_text("\n".join(self.lines()) + "\n", encoding="utf-8")
        buf = io.StringIO()
        w = csv.writer(buf)
        w.writerow(["adoc_line", "code", "chapter", "sub_chapter", "message"])
        for e in sorted(self, key=lambda e: (e["line"] or 0, e["code"])):
            w.writerow([e["line"], e["code"], e["section"], e["subsection"], e["message"]])
        (d / "parse-errors.csv").write_text("\ufeff" + buf.getvalue(), encoding="utf-8")


# --------------------------------------------------------------------------- helpers
def expand_abbr(text):
    """'SIM 878' -> 'Sunan Ibn Majah 878' (only when a number follows) and '(T)' / '(N)'."""
    text = re.sub(rf"\b({ABBR_ALT})(?=\s+\d)", lambda m: SOURCES[m.group(1)], text)
    return re.sub(r"\((T|N)\)", lambda m: f"({SUFFIXES[m.group(1)]})", text)


def lang_of(text):
    return "bn" if BENGALI_RE.search(text) else "en"


def extract_urls(text):
    """Return (text_without_urls, [urls])."""
    urls = [u.rstrip(".,;:)”’'") for u in URL_RE.findall(text)]
    rest = URL_RE.sub("", text)
    rest = re.sub(r"\s{2,}", " ", rest).strip(" \t-–|:;,")
    return rest, urls


def new_entry(section, subsection, subsubsection):
    return {"section": section, "subsection": subsection, "subsubsection": subsubsection,
            "references": [], "labels": [], "notes": [], "heading_notes": [],
            "arabic_items": [], "word_groups": [], "transliteration": "", "line": 0, "seen": set(),
            "bn": "", "en": "", "bn_machine": "", "en_machine": ""}


def read_block(lines, i):
    """Read the block that follows a [.role] tag.

    Returns (block_lines, next_index, first, closed).  `first` is the 0-based index of the first
    content line, so block_lines[k] is adoc line first + 1 + k.  closed is False when a '--' block
    runs to the end of the file without its closing '--'.
    """
    n = len(lines)
    while i < n and not lines[i].strip():
        i += 1
    if i < n and lines[i].strip() == "--":
        i += 1
        first = i
        out = []
        while i < n and lines[i].strip() != "--":
            out.append(lines[i].rstrip())
            i += 1
        return out, i + 1, first, i < n
    first = i
    out = []
    while i < n and lines[i].strip():
        if ROLE_RE.match(lines[i].strip()) or HEADING_RE.match(lines[i]):
            break
        out.append(lines[i].rstrip())
        i += 1
    return out, i, first, True


# --------------------------------------------------------------------------- word-by-word
def parse_word_line(line):
    """'ar – bn – en'  or  'ar (translit) – bn'  ->  dict(ar, [tr], [bn], [en])."""
    parts = SEP_RE.split(line.strip(), maxsplit=2)
    ar = parts[0].strip()
    word = {}
    m = TRANSLIT_RE.match(ar)
    if m:
        ar = m.group(1).strip()
        word["tr"] = m.group(2).strip()
    word = {"ar": ar, **word}
    if len(parts) > 1 and parts[1].strip():
        word["bn"] = parts[1].strip()
    if len(parts) > 2 and parts[2].strip():
        word["en"] = parts[2].strip()
    return word


def group_to_lines(rows):
    """One blank-line-separated group of rows -> list of grid lines.

    Two layouts exist in the source:
      * every row is a word/phrase with its own English   -> one grid line
      * single words (with transliteration, Bangla only) followed by a *phrase row*
        that carries the English meaning of those words    -> grid + phrase meaning
    """
    lines, plain, pending = [], [], []

    def flush_plain():
        nonlocal plain
        if plain:
            lines.append({"words": plain})
            plain = []

    for w in rows:
        if "en" not in w and "tr" in w:             # single word waiting for its phrase row
            pending.append(w)
        elif pending and "en" in w:                  # phrase row closes the pending words
            flush_plain()
            phrase = {k: w[k] for k in ("bn", "en") if k in w}
            lines.append({"words": pending, "phrase": phrase})
            pending = []
        else:
            if pending:                              # pending words that never got a phrase row
                plain.extend(pending)
                pending = []
            plain.append(w)
    plain.extend(pending)
    flush_plain()
    return lines


def parse_adoc(path, errors):
    """-> (book_title, entries).  Problems are appended to `errors` (a ParseErrors); the parser never
    repairs, guesses or silently drops anything."""
    lines = Path(path).read_text(encoding="utf-8").split("\n")
    entries, entry = [], None
    section = subsection = subsubsection = None
    book_title = None
    heading_level = 2
    pending_heading_notes = []
    template_open = None                      # line of the opening &&&& while inside a template region
    stray_runs = []                           # runs of text that belongs to no block
    i, n = 0, len(lines)

    def err(code, line, message):
        errors.add(code, line, message, section, subsection)

    def has_content(e):
        return any(e[k] for k in ("arabic_items", "word_groups", "transliteration",
                                  "bn", "en", "bn_machine", "en_machine"))

    while i < n:
        raw, s = lines[i], lines[i].strip()
        if s == "&&&&":                       # &&&& ... &&&& fences a template region that is not data
            template_open = None if template_open else i + 1
            i += 1
            continue
        if template_open or not s or s.startswith("//") or ATTR_RE.match(s):
            i += 1
            continue
        if s == "--":
            err("STRAY_DELIMITER", i + 1, "'--' that does not belong to any [.role] block")
            i += 1
            continue
        if s.startswith("= ") and not s.startswith("=="):
            book_title = s[2:].strip()
            i += 1
            continue
        h = HEADING_RE.match(raw)
        if h:
            level, title = len(h.group(1)) - 1, h.group(2)       # == -> 1, === -> 2, ==== -> 3
            if level == 1:
                section, subsection, subsubsection = title, None, None
            elif level == 2:
                subsection, subsubsection = title, None
            else:
                subsubsection = title
            heading_level = level
            entry = None
            pending_heading_notes = []
            i += 1
            continue
        m = ROLE_RE.match(s)
        if m:
            role = m.group(1)
            tag_line = i + 1                                   # 1-based line of the [.role] tag
            block, i, first, closed = read_block(lines, i + 1)
            if not closed:
                err("UNCLOSED_BLOCK", first, f"[.{role}] block opened with '--' is never closed")
            ln = lambda k: first + 1 + k                       # adoc line of block[k]   # noqa: E731
            if role not in KNOWN_ROLES:
                err("UNKNOWN_ROLE", tag_line, f"[.{role}] is not a known role; its content is not used")
                continue
            if role == "reference":
                if entry is not None and not has_content(entry):
                    err("CONSECUTIVE_REFERENCE_BLOCKS", tag_line,
                        "[.reference] follows another [.reference] with no dua content in between "
                        f"(previous one at line {entry['line']})")
                if entry is None or has_content(entry):
                    entry = new_entry(section, subsection, subsubsection)
                    entry["line"] = tag_line
                    entry["heading_notes"] = pending_heading_notes
                    pending_heading_notes = []
                    entries.append(entry)
                for k, l in enumerate(block):
                    t = l.strip()
                    if not t:
                        continue
                    if t.startswith("NOTE:"):
                        entry["notes"].append(t[5:].strip())
                    elif t.startswith(".") and not t.startswith(". "):
                        entry["labels"].append(t[1:].strip())
                    else:
                        entry["references"].append(t)
                continue
            if entry is None:
                if any(b.strip() for b in block):
                    err("BLOCK_OUTSIDE_ENTRY", tag_line,
                        f"[.{role}] has content but no [.reference] before it under this heading; "
                        "the content belongs to no dua")
                continue
            if any(b.strip() for b in block):                  # the same block twice in one dua
                if role in entry["seen"]:
                    err("DUPLICATE_BLOCK", tag_line,
                        f"[.{role}] appears twice in the dua that starts at line {entry['line']}; "
                        "the blocks are not merged")
                entry["seen"].add(role)
            if role == "arabic-text":
                # Arabic lines; an English line / NOTE between them is a note that stays where it is
                for k, b in enumerate(block):
                    s2 = b.strip()
                    if not s2:
                        continue
                    if s2.startswith("NOTE:"):
                        entry["arabic_items"].append({"note": s2[5:].strip(), "line": ln(k)})
                    elif not ARABIC_RE.search(s2):
                        entry["arabic_items"].append({"note": s2, "line": ln(k)})
                    else:
                        entry["arabic_items"].append({"ar": s2, "line": ln(k)})
            elif role == "word-by-word":
                group = []
                for k, b in enumerate(block):
                    s2 = b.strip()
                    if not s2:
                        if group:
                            entry["word_groups"].append(group)
                            group = []
                    elif s2.startswith("NOTE:") or not ARABIC_RE.search(s2):
                        if group:                  # an English line / NOTE between rows is a note that stays there
                            entry["word_groups"].append(group)
                            group = []
                        entry["word_groups"].append({"note": s2[5:].strip() if s2.startswith("NOTE:") else s2})
                    else:
                        group.append(parse_word_line(b))
                if group:
                    entry["word_groups"].append(group)
            else:
                field = FIELD_MAP[role]
                content = []
                for b in block:
                    if b.strip().startswith("NOTE:"):
                        entry["notes"].append(b.strip()[5:].strip())
                    else:
                        content.append(b)
                text = "\n".join(b for b in content if b.strip()).strip()
                if text:
                    entry[field] = text
            continue
        if s.startswith("NOTE:"):
            note = s[5:].strip()
            if entry is not None:
                entry["notes"].append(note)
            else:                                  # note under a heading, before its first dua
                pending_heading_notes.append({"level": heading_level, "text": note})
            i += 1
            continue
        run = stray_runs[-1] if stray_runs else None
        if run and run["ctx"] == (section, subsection) and all(not x.strip() for x in lines[run["end"]:i]):
            run["end"], run["count"] = i + 1, run["count"] + 1          # same run, blank lines in between
        else:
            stray_runs.append({"start": i + 1, "end": i + 1, "count": 1, "first": s[:70],
                               "ctx": (section, subsection)})
        i += 1
    for r in stray_runs:
        where = f"lines {r['start']}-{r['end']}" if r["end"] != r["start"] else f"line {r['start']}"
        errors.add("STRAY_TEXT", r["start"],
                   f"{r['count']} line(s) of text ({where}) belong to no block and are not used; "
                   f"starts with {r['first']!r}", *r["ctx"])
    if template_open:
        err("UNCLOSED_TEMPLATE_REGION", template_open, "&&&& opened here is never closed; "
            "everything after it was skipped")
    return book_title, entries


# --------------------------------------------------------------------------- references
def build_reference(e):
    """Turn raw reference/label/note lines into a structured reference block."""
    sources = OrderedDict()       # abbr or 'Quran' -> {"name", "abbr", "numbers"}
    other, comments, links = [], [], []

    def add_source(key, name, number):
        s = sources.setdefault(key, {"name": name, "abbr": key, "numbers": []})
        if number not in s["numbers"]:
            s["numbers"].append(number)

    for raw in e["references"]:
        text, urls = extract_urls(raw)
        links.extend(urls)
        if not text:
            continue
        mq = QURAN_REF_RE.match(text)
        ma = ABBR_FULL_RE.match(text)
        if mq:
            add_source("Quran", "Quran", mq.group(1))
        elif ma:
            number = ma.group(2) + (f" ({SUFFIXES[ma.group(3)]})" if ma.group(3) else "")
            add_source(ma.group(1), SOURCES[ma.group(1)], number)
        elif NAME_NUM_RE.match(text) and NAME_NUM_RE.match(text).group(1) in NAME_TO_ABBR:
            nm = NAME_NUM_RE.match(text)               # full book name + number, e.g. "Musnad Ahmad 23355"
            add_source(NAME_TO_ABBR[nm.group(1)], nm.group(1), nm.group(2))
        else:
            ml = ABBR_LEAD_RE.match(text)
            if ml:                                     # abbreviation followed by free text
                text = f"{SOURCES[ml.group(1)]} {ml.group(2)}"
            text = re.sub(r"\((T|N)\)", lambda m: f"({SUFFIXES[m.group(1)]})", text)
            if len(text) > 90 or (len(text) > 50 and text.endswith(".")):
                text = expand_abbr(text)
                comments.append({"text": text, "lang": lang_of(text)})
            else:
                other.append(text)

    labels = []
    for lab in e["labels"]:
        text, urls = extract_urls(expand_abbr(lab))
        links.extend(urls)
        if text:
            labels.append({"text": text, "lang": lang_of(text)})

    notes = {}
    for note in e["notes"]:
        text, urls = extract_urls(expand_abbr(note))
        links.extend(urls)
        if text:
            notes.setdefault(lang_of(text), []).append(text)

    seen, uniq_links = set(), []
    for u in links:
        if u not in seen:
            seen.add(u)
            uniq_links.append(u)

    ref = {"labels": labels, "sources": list(sources.values()), "other": other,
           "comments": comments, "links": uniq_links}
    ref = {k: v for k, v in ref.items() if v}
    return ref, notes


# --------------------------------------------------------------------------- conversion
def note_obj(text):
    text, _ = extract_urls(expand_abbr(text))
    return {"text": text, "lang": lang_of(text)}


def build_dua_content(e, errors):
    """Arabic lines (+ inline notes) and word-by-word items of one entry."""
    def err(code, line, message):
        errors.add(code, line, message, e["section"], e["subsection"])

    lines, notes = [], {}
    for it in e["arabic_items"]:
        if "ar" in it:
            lines.append(it["ar"])
        else:                                   # note after the Arabic line written so far
            key = str(len(lines))
            if key in notes:                    # two notes at the same place: NOT merged
                err("TWO_NOTES_AT_SAME_PLACE", it["line"],
                    "a second note in [.arabic-text] with no Arabic line between it and the previous note")
            else:
                notes[key] = note_obj(it["note"])
    wbw = []
    for g in e["word_groups"]:
        if isinstance(g, dict):
            wbw.append({"note": note_obj(g["note"])})
        else:
            wbw.extend(group_to_lines(g))
    if not lines:                               # NOT rebuilt from the word rows: report it
        if wbw:
            err("MISSING_ARABIC_TEXT", e["line"],
                "the dua has word-by-word rows but no [.arabic-text] content; the Arabic text is not "
                "rebuilt from the word rows")
        else:
            err("ENTRY_WITHOUT_ARABIC", e["line"],
                "no Arabic text and no word-by-word at all: " + "; ".join(e["references"] + e["labels"][:1])[:90])
    return lines, notes, wbw


def convert(entries, errors):
    duas = []
    for e in entries:
        lines, anotes, wbw = build_dua_content(e, errors)
        ref, notes = build_reference(e)
        if not lines:                           # already reported; nothing is guessed to replace it
            continue
        quran_only = bool(ref.get("sources")) and all(s["abbr"] == "Quran" for s in ref["sources"]) \
            and not ref.get("other")
        dua = {"id": f"d{len(duas) + 1:03d}",
               "section": e["section"], "subsection": e["subsection"],
               "subsubsection": e["subsubsection"],
               "source_type": "quran" if quran_only else "hadith",
               "adoc_line": e["line"]}
        if e["heading_notes"]:
            dua["heading_notes"] = [{"level": h["level"], "text": extract_urls(expand_abbr(h["text"]))[0],
                                     "lang": lang_of(h["text"])} for h in e["heading_notes"]]
            for h in e["heading_notes"]:                      # keep their links with the dua
                ref.setdefault("links", []).extend(u for u in extract_urls(h["text"])[1]
                                                   if u not in ref.get("links", []))
        if notes:
            dua["intro"] = notes
        dua["arabic"] = "\n".join(lines)
        dua["arabic_lines"] = lines
        if anotes:
            dua["arabic_notes"] = anotes
        dua["wbw"] = wbw
        tr = {k: e[k] for k in ("en", "bn", "en_machine", "bn_machine") if e[k]}
        if tr:
            dua["translations"] = tr
        if e["transliteration"]:
            dua["transliteration"] = e["transliteration"]
        if ref:
            dua["reference"] = ref
        duas.append(dua)
    return duas


def main():
    ap = argparse.ArgumentParser(description="Convert duas.adoc to layered JSON for build.py")
    ap.add_argument("adoc", help="input .adoc file")
    ap.add_argument("--layers", default="data/layers",
                    help="output directory for the Arabic + annotation layers (default data/layers)")
    ap.add_argument("--merged", help="also write everything as one merged JSON file")
    ap.add_argument("--quran-dir", default="data/quran",
                    help="folder with imlaei-script-ayah-by-ayah.json and en-sahih-international-simple.json")
    ap.add_argument("--quran-fill", action="store_true",
                    help="OFF by default.  Fill a missing English translation (Sahih International) and a "
                         "missing word-by-word from the Quran files.  Without it nothing is filled in; the "
                         "gaps are only reported.")
    ap.add_argument("--title")
    ap.add_argument("--subtitle", default="")
    ap.add_argument("--tagline", default="Work in progress")
    ap.add_argument("--org", default="github.com/blueray453/duas-for-salah-and-supplication")
    args = ap.parse_args()

    errors = ParseErrors()
    book_title, entries = parse_adoc(args.adoc, errors)
    duas = convert(entries, errors)
    if errors:
        errors.write(args.layers)               # marks the layers folder as invalid for build.py
        print("\n".join(errors.lines()[:40]))
        if len(errors) > 37:
            print(f"... {len(errors) - 37} more")
        print(f"\n{len(errors)} parse error(s). Nothing was auto-corrected and the layers were NOT written.\n"
              f"Full list with line numbers: {Path(args.layers) / 'parse-errors.txt'} (and .csv)")
        sys.exit(1)
    stale = [Path(args.layers) / f for f in ("parse-errors.txt", "parse-errors.csv")]
    for f in stale:
        f.unlink(missing_ok=True)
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
    words = sum(len(it.get("words", [])) for d in duas for it in d["wbw"])
    print(f"wrote layers to {args.layers}: {len(duas)} duas, {words} word cells")
    print(f"Quran: {qstats['linked']} duas linked ({qstats['full']} full verses, {qstats['fragment']} "
          f"fragments, {qstats['mismatch']} mismatches), {qstats['filled']} English translations and "
          f"{qstats['wbw_filled']} word-by-word tables filled in from the Quran files"
          + ("" if args.quran_fill else " (--quran-fill not given: nothing was filled in)"))
    print("\n".join(report[report.index('Summary (number of duas affected)'):][:18]))


if __name__ == "__main__":
    main()
