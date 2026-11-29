"""
layers.py - the layered dataset: ONE Arabic layer + separate annotation layers.

    arabic.json              {"d001": {"id": "d001", "text": "<full Arabic>"}}              ARABIC ONLY
    arabic-lines.json        {"d001:2": {"id": "d001:2", "dua": "d001", "text": ...}}       ARABIC ONLY  (the dua text, line by line)
    arabic-words.json        {"d001:1:3": {"location": "d001:1:3", "text": ...}}            ARABIC ONLY  (word-by-word cells: dua:group:word)
    structure.json           book meta + outline (sections, order, source type, quran keys, adoc line numbers)
    annotations/
        wbw-en.json  wbw-bn.json  wbw-translit.json    key = word cell     d001:1:3
        phrase-en.json  phrase-bn.json                 key = word group    d001:1
        wbw-notes.json                                 key = d001:G        note shown AFTER group G (0 = before the first)
        inline-notes.json                              key = d001:L        note shown AFTER Arabic line L (0 = before the first)
        translation-en.json  translation-bn.json
        translation-en-machine.json  translation-bn-machine.json   (kept in json, not printed by default)
        transliteration.json  notes.json  references.json          key = dua id

Keys follow the Quran files: dua:group:word  <->  surah:ayah:word.
"""
import csv
import io
import json
import re
import unicodedata
from collections import defaultdict
from pathlib import Path

ANNOT = "annotations"
WBW_SOURCE = "english-wbw-translation.json"
ANN_FILES = ("wbw-en", "wbw-bn", "wbw-translit", "phrase-en", "phrase-bn", "wbw-notes", "inline-notes",
             "translation-en", "translation-bn", "translation-en-machine", "translation-bn-machine",
             "transliteration", "notes", "references")


# --------------------------------------------------------------------------- helpers
def norm_arabic(s):
    """Skeleton of an Arabic string (no diacritics / punctuation, letter variants unified)."""
    s = unicodedata.normalize("NFKD", s or "")
    s = "".join(c for c in s if not unicodedata.category(c).startswith("M")).replace("ـ", "")
    for a in "أإآٱ":
        s = s.replace(a, "ا")
    s = s.replace("ى", "ي").replace("ة", "ه").replace("ؤ", "و").replace("ئ", "ي")
    return re.sub(r"[^\u0621-\u064A]", "", s)


def _dump(path, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=1), encoding="utf-8")


def _load(path, default=None):
    path = Path(path)
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else default


def dua_numbers(duas):
    """Book numbers ('4.12') exactly as build.py prints them: chapter . running number."""
    out, sec_no, n, last = [], 0, 0, object()
    for d in duas:
        if d.get("section") != last:
            sec_no += 1
            n = 0
            last = d.get("section")
        n += 1
        out.append(f"{sec_no}.{n}")
    return out


def wbw_groups(d):
    return [it for it in d.get("wbw", []) if "words" in it]


# --------------------------------------------------------------------------- split
def write_layers(data, out_dir):
    """Write a merged dataset (list of duas with ids) as layer files."""
    out = Path(out_dir)
    arabic, a_lines, a_words = {}, {}, {}
    ann = {k: {} for k in ANN_FILES}
    outline = []

    for d in data["duas"]:
        did = d["id"]
        arabic[did] = {"id": did, "text": d["arabic"]}
        for li, text in enumerate(d["arabic_lines"], 1):
            a_lines[f"{did}:{li}"] = {"id": f"{did}:{li}", "dua": did, "text": text}
        for li, note in d.get("arabic_notes", {}).items():
            ann["inline-notes"][f"{did}:{li}"] = {"t": note["text"], "lang": note["lang"]}

        g = 0
        for item in d["wbw"]:
            if "note" in item:
                ann["wbw-notes"][f"{did}:{g}"] = {"t": item["note"]["text"], "lang": item["note"]["lang"]}
                continue
            g += 1
            for wi, w in enumerate(item["words"], 1):
                wkey = f"{did}:{g}:{wi}"
                a_words[wkey] = {"location": wkey, "text": w["ar"]}
                for fld, layer in (("en", "wbw-en"), ("bn", "wbw-bn"), ("tr", "wbw-translit")):
                    if w.get(fld):
                        ann[layer][wkey] = {"t": w[fld]}
            for lang in ("en", "bn"):
                if item.get("phrase", {}).get(lang):
                    ann[f"phrase-{lang}"][f"{did}:{g}"] = {"t": item["phrase"][lang]}

        for key, layer in (("en", "translation-en"), ("bn", "translation-bn"),
                           ("en_machine", "translation-en-machine"),
                           ("bn_machine", "translation-bn-machine")):
            v = d.get("translations", {}).get(key)
            if v:
                ann[layer][did] = {"t": v}
        credit = d.get("translation_credit", {})
        if "en" in credit and did in ann["translation-en"]:
            ann["translation-en"][did]["source"] = credit["en"]
        if d.get("transliteration"):
            ann["transliteration"][did] = {"t": d["transliteration"]}
        if d.get("intro"):
            ann["notes"][did] = d["intro"]
        if d.get("reference"):
            ann["references"][did] = d["reference"]

        item = {k: d.get(k) for k in ("id", "section", "subsection", "subsubsection", "source_type")}
        for k in ("heading_notes", "quran", "adoc_line", "wbw_source"):
            if d.get(k):
                item[k] = d[k]
        item["arabic_lines"] = len(d["arabic_lines"])
        item["groups"] = g
        outline.append(item)

    _dump(out / "arabic.json", arabic)
    _dump(out / "arabic-lines.json", a_lines)
    _dump(out / "arabic-words.json", a_words)
    for name, obj in ann.items():
        _dump(out / ANNOT / f"{name}.json", obj)
    structure = {k: data[k] for k in ("meta", "languages", "sources", "about", "skipped", "credits") if k in data}
    structure["duas"] = outline
    _dump(out / "structure.json", structure)


# --------------------------------------------------------------------------- merge
def read_layers(layer_dir):
    """Merge a layers directory back into the dataset build.py renders."""
    d = Path(layer_dir)
    st = _load(d / "structure.json")
    arabic = _load(d / "arabic.json", {})
    a_lines = _load(d / "arabic-lines.json", {})
    a_words = _load(d / "arabic-words.json", {})
    A = lambda n: _load(d / ANNOT / f"{n}.json", {})            # noqa: E731
    wbw = {"en": A("wbw-en"), "bn": A("wbw-bn"), "tr": A("wbw-translit")}
    phrase = {"en": A("phrase-en"), "bn": A("phrase-bn")}
    wnotes, inotes = A("wbw-notes"), A("inline-notes")
    trans = {"en": A("translation-en"), "bn": A("translation-bn"),
             "en_machine": A("translation-en-machine"), "bn_machine": A("translation-bn-machine")}
    translit, notes, refs = A("transliteration"), A("notes"), A("references")

    duas = []
    for item in st["duas"]:
        did = item["id"]
        dua = {k: v for k, v in item.items() if k not in ("arabic_lines", "groups")}
        dua["arabic"] = arabic.get(did, {}).get("text", "")
        dua["arabic_lines"] = [a_lines[f"{did}:{i}"]["text"] for i in range(1, item["arabic_lines"] + 1)]
        an = {}
        for li in range(0, item["arabic_lines"] + 1):
            n = inotes.get(f"{did}:{li}")
            if n:
                an[str(li)] = {"text": n["t"], "lang": n["lang"]}
        if an:
            dua["arabic_notes"] = an

        items = []

        def add_note(g):
            n = wnotes.get(f"{did}:{g}")
            if n:
                items.append({"note": {"text": n["t"], "lang": n["lang"]}})
        add_note(0)
        for g in range(1, item["groups"] + 1):
            words, wi = [], 1
            while f"{did}:{g}:{wi}" in a_words:
                wkey = f"{did}:{g}:{wi}"
                w = {"ar": a_words[wkey]["text"]}
                for fld in ("tr", "bn", "en"):
                    if wkey in wbw[fld]:
                        w[fld] = wbw[fld][wkey]["t"]
                words.append(w)
                wi += 1
            it = {"words": words}
            ph = {lang: phrase[lang][f"{did}:{g}"]["t"] for lang in ("en", "bn") if f"{did}:{g}" in phrase[lang]}
            if ph:
                it["phrase"] = ph
            items.append(it)
            add_note(g)
        dua["wbw"] = items

        tr = {k: trans[k][did]["t"] for k in trans if did in trans[k]}
        if tr:
            dua["translations"] = tr
        if did in trans["en"] and trans["en"][did].get("source"):
            dua["translation_credit"] = {"en": trans["en"][did]["source"]}
        if did in translit:
            dua["transliteration"] = translit[did]["t"]
        if did in notes:
            dua["intro"] = notes[did]
        if did in refs:
            dua["reference"] = refs[did]
        duas.append(dua)
    st["duas"] = duas
    return st


# --------------------------------------------------------------------------- Quran
def quran_keys(dua):
    """Verse keys cited by a dua: 'Quran 2:127' / 'Quran 37:180-182' -> ['37:180', ...]."""
    keys = []
    for s in dua.get("reference", {}).get("sources", []):
        if s.get("abbr") != "Quran":
            continue
        for num in s["numbers"]:
            m = re.match(r"^(\d+):(\d+)(?:-(\d+))?$", num)
            if m:
                sura, a, b = m.group(1), int(m.group(2)), int(m.group(3) or m.group(2))
                keys += [f"{sura}:{k}" for k in range(a, b + 1)]
    return keys


def _clean_gloss(g):
    """Context quotes of the source verse make no sense once a fragment is lifted out of it."""
    if g.count('"') % 2:
        g = g.replace('"', "")
    if g.count("“") != g.count("”"):
        g = g.replace("“", "").replace("”", "")
    return re.sub(r"\s{2,}", " ", g).strip()


def _find_span(seq, target):
    for i in range(len(seq)):
        acc = ""
        for j in range(i, len(seq)):
            acc += seq[j][2]
            if acc == target:
                return i, j
            if len(acc) >= len(target) or not target.startswith(acc):
                break
    return None


def enrich_with_quran(data, quran_dir):
    """Link Quran duas to verse keys, verify their Arabic, fill missing English (full verses only)
    and missing word-by-word (word level, from imlaei-wbw.json + english-wbw-translation.json)."""
    qd = Path(quran_dir)
    ayah = _load(qd / "imlaei-script-ayah-by-ayah.json")
    en = _load(qd / "en-sahih-international-simple.json")
    imlaei = _load(qd / "imlaei-wbw.json")
    en_wbw = _load(qd / WBW_SOURCE)
    stats = {"linked": 0, "full": 0, "fragment": 0, "mismatch": 0, "filled": 0, "wbw_filled": 0}
    if not ayah:
        return stats
    by_ayah = defaultdict(list)
    for k, v in (imlaei or {}).items():
        s, a, w = k.split(":")
        by_ayah[f"{s}:{a}"].append((int(w), k, v["text"]))
    for a in by_ayah:
        by_ayah[a].sort()

    for d in data["duas"]:
        keys = [k for k in quran_keys(d) if k in ayah]
        if not keys:
            continue
        full = "".join(norm_arabic(ayah[k]["text"]) for k in keys)
        mine = norm_arabic(d["arabic"])
        match = "full" if mine == full else "fragment" if mine and mine in full else "mismatch"
        d["quran"] = {"keys": keys, "match": match}
        stats["linked"] += 1
        stats[match] += 1
        tr = d.setdefault("translations", {})
        if match == "full" and not tr.get("en") and en:
            tr["en"] = " ".join(en[k]["t"] for k in keys if k in en)
            d["translation_credit"] = {"en": "Sahih International"}
            stats["filled"] += 1

        if not wbw_groups(d) and imlaei and en_wbw and match != "mismatch":
            seq = [(loc, t, norm_arabic(t)) for k in keys for _, loc, t in by_ayah[k] if norm_arabic(t)]
            span = _find_span(seq, mine)
            if span:
                per_ayah = defaultdict(list)
                for loc, t, _ in seq[span[0]:span[1] + 1]:
                    per_ayah[loc.rsplit(":", 1)[0]].append({"ar": t, "en": _clean_gloss(en_wbw.get(loc, ""))})
                groups = [{"words": [{kk: vv for kk, vv in w.items() if vv} for w in per_ayah[k]]}
                          for k in keys if per_ayah.get(k)]
                if groups:
                    d["wbw"] = groups + [n for n in d["wbw"] if "note" in n]
                    d["wbw_source"] = WBW_SOURCE
                    stats["wbw_filled"] += 1
    return stats


# --------------------------------------------------------------------------- report
def make_report(layer_dir):
    """Check the layers; return (text_lines, csv_rows).  Everything that is missing is listed."""
    d = Path(layer_dir)
    data = read_layers(d)
    duas = data["duas"]
    nums = dua_numbers(duas)
    rows = []          # (dua_id, number, chapter, sub-chapter, adoc_line, issue, detail)

    def add(dua, num, issue, detail=""):
        rows.append((dua["id"], num, dua.get("section") or "", dua.get("subsection") or "",
                     dua.get("adoc_line", ""), issue, detail))

    # annotation keys must resolve to Arabic
    orphans = []
    a_words = _load(d / "arabic-words.json", {})
    a_lines = _load(d / "arabic-lines.json", {})
    groups = {k.rsplit(":", 1)[0] for k in a_words}
    ids = {x["id"] for x in duas}
    for f in sorted((d / ANNOT).glob("*.json")):
        keys = _load(f, {})
        if f.stem.startswith("wbw-") and f.stem != "wbw-notes":
            known = a_words
        elif f.stem.startswith("phrase"):
            known = groups
        elif f.stem == "inline-notes":
            known = set(a_lines) | {f"{i}:0" for i in ids}
        elif f.stem == "wbw-notes":
            known = groups | {f"{i}:0" for i in ids}
        else:
            known = ids
        bad = [k for k in keys if k not in known]
        if bad:
            orphans.append(f"{f.name}: {len(bad)} keys without Arabic, e.g. {bad[:3]}")

    for d_, num in zip(duas, nums):
        tr = d_.get("translations", {})
        ref = d_.get("reference", {})
        gs = wbw_groups(d_)
        if not (ref.get("sources") or ref.get("other")):
            if ref.get("comments"):
                add(d_, num, "REFERENCE_TEXT_ONLY", "only a free-text citation, no book + number: "
                    + ref["comments"][0]["text"][:70])
            else:
                add(d_, num, "NO_REFERENCE", "no source at all")
        if not gs:
            add(d_, num, "NO_WBW", "no word-by-word")
        else:
            cells = [w for g in gs if "phrase" not in g for w in g["words"]]
            no_en = [w["ar"] for w in cells if not w.get("en")]
            no_bn = [w["ar"] for w in cells if not w.get("bn")]
            if no_en and not d_.get("wbw_source"):
                add(d_, num, "WBW_NO_ENGLISH", f"{len(no_en)} of {len(cells)} cells: {' | '.join(no_en[:4])}")
            if no_bn and not d_.get("wbw_source"):
                add(d_, num, "WBW_NO_BANGLA", f"{len(no_bn)} of {len(cells)} cells: {' | '.join(no_bn[:4])}")
            txt = norm_arabic(d_["arabic"])
            words = "".join(norm_arabic(w["ar"]) for g in gs for w in g["words"])
            if txt and words and txt not in words and words not in txt:
                add(d_, num, "WBW_ARABIC_MISMATCH", "word rows do not rebuild the Arabic text")
        if d_.get("wbw_source"):
            add(d_, num, "AUTO_FILLED_WBW", f"English word-by-word from {d_['wbw_source']}; no Bangla (please review)")
        for lang, name in (("bn", "BANGLA"), ("en", "ENGLISH")):
            if not tr.get(lang):
                machine = " (a computer-generated one exists, it is not printed)" if tr.get(lang + "_machine") else ""
                add(d_, num, f"NO_{name}_TRANSLATION", f"no original {name.title()} translation{machine}")
        if d_.get("translation_credit", {}).get("en"):
            add(d_, num, "AUTO_FILLED_ENGLISH", f"English = {d_['translation_credit']['en']} (please review)")
        if d_.get("quran", {}).get("match") == "mismatch":
            add(d_, num, "QURAN_MISMATCH", f"Arabic is not inside {', '.join(d_['quran']['keys'][:3])}")
    for s in data.get("skipped", []):
        rows.append(("", "", s.get("section") or "", s.get("subsection") or "", s.get("adoc_line", ""),
                     "SKIPPED_NO_ARABIC", "left out of the book, no Arabic text: " + "; ".join(s.get("references", []))[:110]))

    by_issue = defaultdict(list)
    for r in rows:
        by_issue[r[5]].append(r)
    desc = {
        "SKIPPED_NO_ARABIC": "entries left out of the book (no Arabic text)",
        "NO_REFERENCE": "duas without any source",
        "REFERENCE_TEXT_ONLY": "duas whose reference is free text only (no book + number)",
        "NO_WBW": "duas without word-by-word",
        "AUTO_FILLED_WBW": "word-by-word filled from the Quran word file (no Bangla)",
        "WBW_NO_ENGLISH": "duas with word-by-word cells lacking English",
        "WBW_NO_BANGLA": "duas with word-by-word cells lacking Bangla",
        "WBW_ARABIC_MISMATCH": "word rows that do not rebuild the Arabic text",
        "NO_BANGLA_TRANSLATION": "duas without a Bangla translation (nothing printed)",
        "NO_ENGLISH_TRANSLATION": "duas without an original English translation (nothing printed)",
        "AUTO_FILLED_ENGLISH": "English filled from Sahih International",
        "QURAN_MISMATCH": "Quran duas whose Arabic is not inside the cited verse",
    }
    lines = ["DUA BOOK - DATA REPORT", "=" * 60, "",
             f"{len(duas)} duas in the book, {sum(1 for x in duas if wbw_groups(x))} with word-by-word.", "",
             "Annotation keys vs Arabic: " + ("OK, every key resolves to Arabic" if not orphans else "PROBLEMS")]
    lines += [f"  ORPHAN {o}" for o in orphans]
    lines += ["", "Summary (number of duas affected)", "-" * 60]
    for k in desc:
        lines.append(f"  {len(by_issue.get(k, [])):4d}  {k:24s} {desc[k]}")
    lines += ["", "Details: book number, dua id, chapter > sub-chapter, line in duas.adoc", "-" * 60]
    for k in desc:
        items = by_issue.get(k, [])
        if not items:
            continue
        lines += ["", f"[{k}] {desc[k]}"]
        for dua_id, num, sec, sub, line, _, detail in items:
            where = sec + (f" > {sub}" if sub else "")
            lines.append(f"  {num or '-':6s} {dua_id or '-':5s} {where}  (adoc line {line})  {detail}")
    return lines, rows


def write_report(layer_dir):
    lines, rows = make_report(layer_dir)
    out = Path(layer_dir)
    (out / "validation-report.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["dua_id", "book_number", "chapter", "sub_chapter", "adoc_line", "issue", "detail"])
    w.writerows(rows)
    (out / "missing.csv").write_text("\ufeff" + buf.getvalue(), encoding="utf-8")
    return lines
