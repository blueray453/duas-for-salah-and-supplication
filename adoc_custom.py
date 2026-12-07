#!/usr/bin/env python3
"""Project-specific classes and conversion from parsed AsciiDoc to dua JSON."""

import re
from collections import OrderedDict, defaultdict
from pathlib import Path

import layers

QURAN_REF_RE = re.compile(r"^Quran\s+(\d+:\d+(?:-\d+)?)\s*$")
SEP_RE = re.compile(r"\s+[–—-]\s+")  # en dash, em dash or hyphen, spaced
TRANSLIT_RE = re.compile(r"^(.*?)\s*\(([^()]*[A-Za-zāīūḥṣḍṭẓ][^()]*)\)\s*$")
BENGALI_RE = re.compile(r"[\u0980-\u09FF]")
ARABIC_RE = re.compile(r"[\u0600-\u06FF\u0750-\u077F]")
URL_RE = re.compile(r"https?://[^\s<>\"]+")

# Same list as abbreviation-replacer.js
SOURCES = OrderedDict([
    ("AAM", "Al-Adab Al-Mufrad"),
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
        self.append({
            "code": code,
            "line": line,
            "message": message,
            "section": section or "",
            "subsection": subsection or ""
        })

    def lines(self):
        out = [f"PARSE ERRORS: {len(self)}  (nothing was auto-corrected; fix duas.adoc and run again)", "=" * 78, ""]
        counts = {}
        for e in self:
            counts[e["code"]] = counts.get(e["code"], 0) + 1
        out += [f"  {n:4d}  {code}" for code, n in sorted(counts.items())] + [""]
        for e in sorted(self, key=lambda e: (e["line"] or 0, e["code"])):
            where = e["section"] + (f" > {e['subsection']}" if e["subsection"] else "")
            out.append(f"duas.adoc line {e['line']}: [{e['code']}] {e['message']}" +
                       (f"   ({where})" if where else ""))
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
    rest = re.sub(r"\s{2,}", " ", rest).strip()
    if urls:  # only trim leftover separators where a URL was cut out
        rest = rest.strip(" \t-–|:;,")
    return rest, urls

def new_entry(section, subsection, subsubsection):
    return {
        "section": section,
        "subsection": subsection,
        "subsubsection": subsubsection,
        "references": [],
        "labels": [],
        "notes": [],
        "heading_notes": [],
        "heading_content": [],
        "arabic_items": [],
        "word_groups": [],
        "transliteration": "",
        "line": 0,
        "seen": set(),
        "bn": "",
        "en": "",
        "bn_machine": "",
        "en_machine": ""
    }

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
        if "en" not in w and "tr" in w:  # single word waiting for its phrase row
            pending.append(w)
        elif pending and "en" in w:  # phrase row closes the pending words
            flush_plain()
            phrase = {k: w[k] for k in ("bn", "en") if k in w}
            lines.append({"words": pending, "phrase": phrase})
            pending = []
        else:
            if pending:  # pending words that never got a phrase row
                plain.extend(pending)
                pending = []
            plain.append(w)
    plain.extend(pending)
    flush_plain()
    return lines

def _iter_content_groups(node):
    """Yield (block title, lines, first source line) from a role-bearing node."""
    if node.kind == "paragraph":
        yield node.title, list(node.text), node.line
        return
    if node.kind == "list":
        for item_index, item in enumerate(node.items):
            yield None, [item["text"]], node.line + item_index
            for child_index, child in enumerate(item.get("children", [])):
                yield None, [child["text"]], node.line + item_index + child_index + 1
        return
    if node.kind == "delimited":
        if node.text:
            # Verbatim-style blocks keep blank lines as explicit group boundaries.
            chunks, current, first_line = [], [], node.line + 1
            for offset, line in enumerate(node.text):
                if not line.strip():
                    if current:
                        chunks.append((current, first_line))
                        current = []
                else:
                    if not current:
                        first_line = node.line + 1 + offset
                    current.append(line)
            if current:
                chunks.append((current, first_line))
            for chunk, chunk_line in chunks:
                yield None, chunk, chunk_line
        for child in node.children:
            yield from _iter_content_groups(child)

def _node_text(node):
    """Flatten text from a compound AsciiDoc block without interpreting inline markup."""
    if node.kind == "paragraph":
        return "\n".join(node.text).strip()
    if node.kind == "list":
        return "\n".join(item["text"] for item in node.items).strip()
    if node.text:
        return "\n".join(node.text).strip()
    return "\n\n".join(text for child in node.children if (text := _node_text(child)))

def _note_paragraphs(node):
    """Body of a NOTE block as a list of paragraphs. Blank-line paragraph breaks are kept;
    each list item becomes its own paragraph with a bullet / number."""
    out = []

    def walk(n):
        if n.kind == "paragraph":
            out.append(" ".join(t.strip() for t in n.text).strip())
        elif n.kind == "list":
            for i, item in enumerate(n.items, 1):
                mark = f"{i}." if n.raw == "ordered" else "\u2022"
                out.append(f"{mark} {item['text'].strip()}")
        elif n.children:
            for c in n.children:
                walk(c)
        elif n.text:
            out.append(" ".join(t.strip() for t in n.text).strip())

    walk(node)
    return [t for t in out if t]

def _renderable_block(node):
    """Convert a small set of ordinary AsciiDoc blocks into JSON-ready content."""
    if node.kind == "paragraph":
        paragraph = {"type": "paragraph", "text": "\n".join(node.text).strip()}
        if node.attributes.style == "sidebar" or "sidebar" in node.attributes.roles:
            return {"type": "sidebar", "title": node.title or "", "blocks": [paragraph]}
        return paragraph
    if node.kind == "list":
        return {
            "type": "list",
            "ordered": node.raw == "ordered",
            "items": [_renderable_list_item(item) for item in node.items],
        }
    if node.kind == "delimited":
        if node.block_type == "sidebar" or node.attributes.style == "sidebar" \
                or "sidebar" in node.attributes.roles:
            return {
                "type": "sidebar",
                "title": node.title or "",
                "blocks": [_renderable_block(child) for child in node.children]
            }
        if node.block_type == "example" and node.attributes.style in {
                "NOTE", "TIP", "IMPORTANT", "WARNING", "CAUTION"
        }:
            return {
                "type": "admonition",
                "style": node.attributes.style,
                "title": node.title or "",
                "text": _node_text(node),
                "paragraphs": _note_paragraphs(node)
            }
        if node.block_type in {"open", "quote", "example"}:
            return {
                "type": node.block_type,
                "title": node.title or "",
                "blocks": [_renderable_block(child) for child in node.children]
            }
        if node.text:
            return {"type": "paragraph", "text": "\n".join(node.text).strip()}
    if node.kind == "thematic_break":
        return {"type": "thematic_break"}
    if node.kind == "directive":
        return {"type": "paragraph", "text": "\n".join(node.text)}
    return {"type": "paragraph", "text": _node_text(node)}

def _renderable_list_item(item):
    return {"text": item["text"], "children": [_renderable_list_item(child) for child in item.get("children", [])]}

def interpret_document(document, errors):
    """Interpret syntax-tree nodes using this project's custom AsciiDoc classes.

    Standard AsciiDoc syntax is handled in adoc_parser.py. This function knows
    only the project's [.reference], [.arabic-text], [.word-by-word], translation,
    and transliteration roles plus the book's &&&& template-region convention.
    """
    entries, entry = [], None
    section = subsection = subsubsection = None
    heading_level = 1
    pending_heading_notes = []
    pending_heading_content = []
    template_open = None
    stray_nodes = []

    def err(code, line, message):
        errors.add(code, line, message, section, subsection)

    def has_content(e):
        return any(e[k]
                   for k in ("arabic_items", "word_groups", "transliteration", "bn", "en", "bn_machine", "en_machine"))

    def add_stray(node):
        text = _node_text(node)
        if node.title:
            text = f".{node.title}\n{text}".strip()
        if not text:
            return
        stray_nodes.append({
            "line": node.line,
            "last_line": node.line + max(0,
                                         len(text.splitlines()) - 1),
            "text": text,
            "first": text.splitlines()[0][:70]
        })

    for node in document.blocks:
        if node.kind == "directive":
            # The syntax parser has already reported this unsupported construct.
            # Do not duplicate its diagnostic as project-level stray text.
            continue
        if node.kind == "template_marker":
            if template_open is None:
                template_open = node.line
            else:
                template_open = None
            continue
        if template_open is not None:
            continue

        if node.kind == "section":
            if node.level == 1:
                section, subsection, subsubsection = node.title, None, None
            elif node.level == 2:
                subsection, subsubsection = node.title, None
            else:
                subsubsection = node.title
            heading_level = node.level or 1
            entry = None
            pending_heading_notes = []
            pending_heading_content = []
            continue

        roles = node.attributes.roles
        role = roles[0] if roles else None
        if role:
            tag_line = node.line
            groups = list(_iter_content_groups(node))
            nonempty = any(any(line.strip() for line in lines) or title for title, lines, _ in groups)
            if role not in KNOWN_ROLES:
                err("UNKNOWN_ROLE", tag_line, f"[.{role}] is not a known role; its content is not used")
                continue

            if role == "reference":
                if entry is not None and not has_content(entry):
                    err(
                        "CONSECUTIVE_REFERENCE_BLOCKS", tag_line,
                        "[.reference] follows another [.reference] with no dua content in between "
                        f"(previous one at line {entry['line']})")
                if entry is None or has_content(entry):
                    entry = new_entry(section, subsection, subsubsection)
                    entry["line"] = tag_line
                    entry["heading_notes"] = pending_heading_notes
                    entry["heading_content"] = pending_heading_content
                    pending_heading_notes = []
                    pending_heading_content = []
                    entries.append(entry)
                for title, block_lines, first_line in groups:
                    if title:
                        entry["labels"].append(title)
                    for raw_line in block_lines:
                        t = raw_line.strip()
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
                if nonempty:
                    err(
                        "BLOCK_OUTSIDE_ENTRY", tag_line,
                        f"[.{role}] has content but no [.reference] before it under this heading; "
                        "the content belongs to no dua")
                continue

            if nonempty:
                if role in entry["seen"]:
                    err(
                        "DUPLICATE_BLOCK", tag_line,
                        f"[.{role}] appears twice in the dua that starts at line {entry['line']}; "
                        "the blocks are not merged")
                entry["seen"].add(role)

            if role == "arabic-text":
                for title, block_lines, first_line in groups:
                    if title:
                        entry["arabic_items"].append({"note": title, "line": tag_line})
                    for offset, raw_line in enumerate(block_lines):
                        t = raw_line.strip()
                        if not t:
                            continue
                        line_no = first_line + offset
                        if t.startswith("NOTE:"):
                            entry["arabic_items"].append({"note": t[5:].strip(), "line": line_no})
                        elif not ARABIC_RE.search(t):
                            entry["arabic_items"].append({"note": t, "line": line_no})
                        else:
                            entry["arabic_items"].append({"ar": t, "line": line_no})
            elif role == "word-by-word":
                for title, block_lines, first_line in groups:
                    if title:
                        entry["word_groups"].append({"note": title})
                    group = []
                    for raw_line in block_lines:
                        t = raw_line.strip()
                        if not t:
                            continue
                        if t.startswith("NOTE:") or not ARABIC_RE.search(t):
                            if group:
                                entry["word_groups"].append(group)
                                group = []
                            entry["word_groups"].append({"note": t[5:].strip() if t.startswith("NOTE:") else t})
                        else:
                            group.append(parse_word_line(raw_line))
                    if group:
                        entry["word_groups"].append(group)
            else:
                field = FIELD_MAP[role]
                content = []
                for title, block_lines, first_line in groups:
                    if title:
                        content.append(title)
                    for raw_line in block_lines:
                        if raw_line.strip().startswith("NOTE:"):
                            entry["notes"].append(raw_line.strip()[5:].strip())
                        elif raw_line.strip():
                            content.append(raw_line.strip())
                text = "\n".join(content).strip()
                if text:
                    entry[field] = text
            continue

        # A standard AsciiDoc NOTE/TIP/etc block is not a custom role. Preserve
        # NOTE as a dua note; other admonitions remain visible heading content.
        if node.kind == "delimited" and node.block_type == "example" \
                and node.attributes.style in {"NOTE", "TIP", "IMPORTANT", "WARNING", "CAUTION"}:
            body = _node_text(node)
            if entry is not None and body:
                entry["notes"].extend(_note_paragraphs(node))
            elif body:
                pending_heading_content.append({"level": heading_level, "block": _renderable_block(node)})
            continue

        is_sidebar = ((node.kind == "delimited" and node.block_type == "sidebar")
                      or (node.kind == "paragraph" and
                          (node.attributes.style == "sidebar" or "sidebar" in node.attributes.roles)))
        if is_sidebar:
            if section is not None:
                pending_heading_content.append({"level": heading_level, "block": _renderable_block(node)})
            else:
                add_stray(node)
            continue

        if node.kind == "paragraph":
            text = "\n".join(node.text).strip()
            if text.startswith("NOTE:") and "\n" not in text:
                note = text[5:].strip()
                if entry is not None:
                    entry["notes"].append(note)
                else:
                    pending_heading_notes.append({"level": heading_level, "text": note})
                continue

        if node.kind in {"attribute", "thematic_break"}:
            continue
        if node.kind == "paragraph" and not _node_text(node):
            continue
        add_stray(node)

    if template_open is not None:
        err("UNCLOSED_TEMPLATE_REGION", template_open,
            "&&&& opened here is never closed; everything after it was skipped")

    # Preserve the old strict behaviour: contiguous stray paragraphs are one error.
    merged = []
    for item in stray_nodes:
        if merged and item["line"] <= merged[-1]["last_line"] + 2:
            merged[-1]["last_line"] = item["last_line"]
            merged[-1]["text"] += "\n" + item["text"]
        else:
            merged.append(dict(item))
    for item in merged:
        where = (f"lines {item['line']}-{item['last_line']}"
                 if item["last_line"] != item["line"] else f"line {item['line']}")
        errors.add("STRAY_TEXT", item["line"],
                   f"text ({where}) belongs to no block and is not used; starts with {item['first']!r}", section,
                   subsection)

    return document.title, entries

def parse_adoc(path, errors):
    """Compatibility wrapper: parse source syntax, then interpret the project's roles."""
    from adoc_parser import parse_file
    document = parse_file(path)
    for diagnostic in document.diagnostics:
        errors.add(diagnostic.code, diagnostic.line, diagnostic.message)
    return interpret_document(document, errors)

# --------------------------------------------------------------------------- references
def build_reference(e):
    """Turn raw reference/label/note lines into a structured reference block."""
    sources = OrderedDict()  # abbr or 'Quran' -> {"name", "abbr", "numbers"}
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
            nm = NAME_NUM_RE.match(text)  # full book name + number, e.g. "Musnad Ahmad 23355"
            add_source(NAME_TO_ABBR[nm.group(1)], nm.group(1), nm.group(2))
        else:
            ml = ABBR_LEAD_RE.match(text)
            if ml:  # abbreviation followed by free text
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

    ref = {
        "labels": labels,
        "sources": list(sources.values()),
        "other": other,
        "comments": comments,
        "links": uniq_links
    }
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
        else:  # note after the Arabic line written so far
            key = str(len(lines))
            if key in notes:  # two notes at the same place: NOT merged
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
    if not lines:  # NOT rebuilt from the word rows: report it
        if wbw:
            err(
                "MISSING_ARABIC_TEXT", e["line"],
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
        if not lines:  # already reported; nothing is guessed to replace it
            continue
        quran_only = bool(ref.get("sources")) and all(s["abbr"] == "Quran" for s in ref["sources"]) \
            and not ref.get("other")
        dua = {
            "id": f"d{len(duas) + 1:03d}",
            "section": e["section"],
            "subsection": e["subsection"],
            "subsubsection": e["subsubsection"],
            "source_type": "quran" if quran_only else "hadith",
            "adoc_line": e["line"]
        }
        if e["heading_notes"]:
            dua["heading_notes"] = [{
                "level": h["level"],
                "text": extract_urls(expand_abbr(h["text"]))[0],
                "lang": lang_of(h["text"])
            } for h in e["heading_notes"]]
            for h in e["heading_notes"]:  # keep their links with the dua
                ref.setdefault("links",
                               []).extend(u for u in extract_urls(h["text"])[1] if u not in ref.get("links", []))
        if e.get("heading_content"):
            dua["heading_content"] = e["heading_content"]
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
