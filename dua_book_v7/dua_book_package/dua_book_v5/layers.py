"""
layers.py - the layered dataset: ONE Arabic layer + separate annotation layers.

Layout of a layers directory (modelled on the Quran sample files):

    arabic.json              {"d001": {"id": "d001", "text": "<full Arabic>"}}           ARABIC ONLY
    arabic-lines.json        {"d001:1": {"id": "d001:1", "dua": "d001", "text": ...}}    ARABIC ONLY
    arabic-words.json        {"d001:1:1": {"location": "d001:1:1", "text": ...}}         ARABIC ONLY
    structure.json           book meta + outline (sections, order, source type, quran keys)
    annotations/
        wbw-en.json  wbw-bn.json  wbw-translit.json    key = word location  d001:1:1
        phrase-en.json  phrase-bn.json                 key = line           d001:1
        translation-en.json  translation-bn.json
        translation-en-machine.json  translation-bn-machine.json
        transliteration.json                           key = dua id         d001
        notes.json  references.json

Keys follow the Quran files: dua:line:word  <->  surah:ayah:word.
Annotation values are {"t": "..."} just like en-sahih-international-simple.json.
"""
import json
import re
import unicodedata
from pathlib import Path

ANNOT = "annotations"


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


# --------------------------------------------------------------------------- split
def write_layers(data, out_dir):
    """Write a merged dataset (list of duas with ids) as layer files."""
    out = Path(out_dir)
    arabic, a_lines, a_words = {}, {}, {}
    ann = {k: {} for k in ("wbw-en", "wbw-bn", "wbw-translit", "phrase-en", "phrase-bn",
                           "translation-en", "translation-bn", "translation-en-machine",
                           "translation-bn-machine", "transliteration", "notes", "references")}
    outline = []

    for d in data["duas"]:
        did = d["id"]
        line_texts = []
        for li, line in enumerate(d["lines"], 1):
            lkey = f"{did}:{li}"
            if line.get("words"):
                for wi, w in enumerate(line["words"], 1):
                    wkey = f"{did}:{li}:{wi}"
                    a_words[wkey] = {"location": wkey, "text": w["ar"]}
                    for fld, layer in (("en", "wbw-en"), ("bn", "wbw-bn"), ("tr", "wbw-translit")):
                        if w.get(fld):
                            ann[layer][wkey] = {"t": w[fld]}
                text = " ".join(w["ar"] for w in line["words"])
            else:
                text = line.get("text", "")
            line_texts.append(text)
            a_lines[lkey] = {"id": lkey, "dua": did, "text": text}
            for lang in ("en", "bn"):
                if line.get("phrase", {}).get(lang):
                    ann[f"phrase-{lang}"][lkey] = {"t": line["phrase"][lang]}
            if line.get("translation"):                    # legacy data that carries translations on lines
                for lang in ("en", "bn"):
                    if line["translation"].get(lang):
                        ann[f"translation-{lang}"][did] = {"t": line["translation"][lang]}
        arabic[did] = {"id": did, "text": d.get("arabic") or "\n".join(line_texts)}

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
        for k in ("heading_notes", "quran", "title"):
            if d.get(k):
                item[k] = d[k]
        item["lines"] = len(d["lines"])
        outline.append(item)

    _dump(out / "arabic.json", arabic)
    _dump(out / "arabic-lines.json", a_lines)
    _dump(out / "arabic-words.json", a_words)
    for name, obj in ann.items():
        _dump(out / ANNOT / f"{name}.json", obj)
    structure = {k: data[k] for k in ("meta", "languages", "sources", "about") if k in data}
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
    trans = {"en": A("translation-en"), "bn": A("translation-bn"),
             "en_machine": A("translation-en-machine"), "bn_machine": A("translation-bn-machine")}
    translit, notes, refs = A("transliteration"), A("notes"), A("references")

    duas = []
    for item in st["duas"]:
        did = item["id"]
        dua = {k: v for k, v in item.items() if k != "lines"}
        dua["arabic"] = arabic.get(did, {}).get("text", "")
        lines = []
        for li in range(1, item["lines"] + 1):
            lkey = f"{did}:{li}"
            words = []
            wi = 1
            while f"{lkey}:{wi}" in a_words:
                wkey = f"{lkey}:{wi}"
                w = {"ar": a_words[wkey]["text"]}
                for fld in ("tr", "bn", "en"):
                    if wkey in wbw[fld]:
                        w[fld] = wbw[fld][wkey]["t"]
                words.append(w)
                wi += 1
            line = {"words": words} if words else {"text": a_lines.get(lkey, {}).get("text", "")}
            ph = {lang: phrase[lang][lkey]["t"] for lang in ("en", "bn") if lkey in phrase[lang]}
            if ph:
                line["phrase"] = ph
            line["translation"] = {}
            lines.append(line)
        dua["lines"] = lines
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


def enrich_with_quran(data, quran_dir):
    """Link Quran duas to verse keys, verify their Arabic, fill missing English (full verses only)."""
    qd = Path(quran_dir)
    ayah = _load(qd / "imlaei-script-ayah-by-ayah.json")
    en = _load(qd / "en-sahih-international-simple.json")
    if not ayah:
        return {"linked": 0, "full": 0, "fragment": 0, "mismatch": 0, "filled": 0}
    stats = {"linked": 0, "full": 0, "fragment": 0, "mismatch": 0, "filled": 0}
    for d in data["duas"]:
        keys = [k for k in quran_keys(d) if k in ayah]
        if not keys:
            continue
        full = "".join(norm_arabic(ayah[k]["text"]) for k in keys)
        mine = norm_arabic(d.get("arabic") or "".join(
            w["ar"] for l in d["lines"] for w in l.get("words", [])))
        match = "full" if mine == full else "fragment" if mine and mine in full else "mismatch"
        d["quran"] = {"keys": keys, "match": match}
        stats["linked"] += 1
        stats[match] += 1
        tr = d.setdefault("translations", {})
        if match == "full" and not tr.get("en") and en:
            tr["en"] = " ".join(en[k]["t"] for k in keys if k in en)
            d["translation_credit"] = {"en": "Sahih International"}
            stats["filled"] += 1
    return stats


# --------------------------------------------------------------------------- validation
def validate(layer_dir):
    """Return a list of human-readable report lines."""
    d = Path(layer_dir)
    st = _load(d / "structure.json")
    arabic = _load(d / "arabic.json", {})
    a_words = _load(d / "arabic-words.json", {})
    a_lines = _load(d / "arabic-lines.json", {})
    rep, ok = [], True
    ids = {x["id"] for x in st["duas"]}

    # 1. every annotation key must resolve to an Arabic item
    for f in sorted((d / ANNOT).glob("*.json")):
        keys = _load(f, {})
        if f.stem.startswith("wbw"):
            known = a_words
        elif f.stem.startswith("phrase"):
            known = a_lines
        else:
            known = {i: 1 for i in ids}
        orphans = [k for k in keys if k not in known]
        if orphans:
            ok = False
            rep.append(f"ORPHAN  {f.name}: {len(orphans)} keys without Arabic, e.g. {orphans[:3]}")
    if ok:
        rep.append("OK  every annotation key resolves to an Arabic item")

    # 2. coverage
    def have(name):
        return set(_load(d / ANNOT / f"{name}.json", {}))
    en = have("translation-en") | have("translation-en-machine")
    bn = have("translation-bn") | have("translation-bn-machine")
    wbw_duas = {k.split(":")[0] for k in a_words}
    rep.append(f"INFO  {len(ids)} duas: {len(wbw_duas)} with word-by-word, "
               f"{len(en & ids)} with English, {len(bn & ids)} with Bangla translation")
    missing_en = sorted(ids - en)
    rep.append(f"TODO  {len(missing_en)} duas without any English translation: {', '.join(missing_en[:40])}"
               + (" ..." if len(missing_en) > 40 else ""))

    # 3. word rows must rebuild the Arabic text of the dua
    mism = []
    for did in sorted(wbw_duas):
        words = "".join(norm_arabic(v["text"]) for k, v in a_words.items() if k.startswith(did + ":"))
        txt = norm_arabic(arabic.get(did, {}).get("text", ""))
        if txt and words and txt not in words and words not in txt:
            mism.append(did)
    rep.append(f"CHECK {len(mism)} duas where the word rows do not match the Arabic text: "
               f"{', '.join(mism)}" if mism else "OK  word rows match the Arabic text of every dua")

    # 4. Quran verification
    bad = [x["id"] for x in st["duas"] if x.get("quran", {}).get("match") == "mismatch"]
    linked = [x for x in st["duas"] if x.get("quran")]
    full = sum(1 for x in linked if x["quran"]["match"] == "full")
    frag = sum(1 for x in linked if x["quran"]["match"] == "fragment")
    rep.append(f"INFO  Quran: {len(linked)} duas linked to verses ({full} full verses, {frag} fragments)")
    if bad:
        rep.append(f"CHECK {len(bad)} Quran duas whose Arabic is not inside the cited verse(s): {', '.join(bad)}")
    return rep
