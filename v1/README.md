# Dua Book Builder (WeasyPrint)

Builds a PDF with a cover, table of contents (real page numbers), running header/footer,
page-number badges and a right-to-left **word-by-word grid** (Arabic on top, meaning below).

Content comes from **JSON or Markdown** (your choice, same result). Layout lives in `templates/`.

```
data/book.json ─┐
                ├─►  build.py  ─►  output/book.pdf
data/book.md  ──┘      (md_parser.py reads Markdown)
```

## Run it

```bash
python -m venv .venv
source .venv/bin/activate            # Windows: .venv\Scripts\activate
pip install -r requirements.txt

python build.py                          # JSON (default)  -> output/book.pdf
python build.py --data data/book.md      # Markdown        -> output/book.pdf
python build.py --style bw               # black & white   -> output/book-bw.pdf
python build.py --style both             # colour + B&W in one go
```

WeasyPrint needs the Pango library:
* Linux: usually present. Otherwise `sudo apt install libpango-1.0-0 libpangoft2-1.0-0`
* macOS: `brew install pango`
* Windows: see https://doc.courtbouillon.org/weasyprint/stable/first_steps.html (WSL is the easiest route)

All fonts are bundled in `fonts/`; nothing needs installing system-wide.

## From `duas.adoc` to PDF

```bash
pip install -r requirements.txt
python adoc_to_json.py data/duas.adoc                       # 1. adoc -> data/layers/ + report (strict, see below)
python build.py --data data/layers                          # 2. layers -> output/book.pdf
python build.py --data data/layers --references compact     #    references moved to the back of the book
python build.py --data data/layers --style bw               #    black & white for printing
```

The ready-made PDFs from the last build are in the zip next to this folder, so you only need to run the
code after you change `duas.adoc` or the layers.

### Strict parsing: nothing is auto-corrected

`adoc_to_json.py` never repairs, guesses or silently drops anything. Whatever it cannot take as written is a
**parse error**, listed with its `duas.adoc` line number. If there is at least one, the errors are printed and
written to `data/layers/parse-errors.txt` and `parse-errors.csv`, the layers are **not** written, the exit
code is 1, and `build.py` refuses to build from that layers folder until a clean run removes the file.

| code | meaning |
|---|---|
| `MISSING_ARABIC_TEXT` | the dua has word-by-word rows but no `[.arabic-text]` text (the text is **not** rebuilt from the word rows) |
| `ENTRY_WITHOUT_ARABIC` | a `[.reference]` entry with no Arabic at all (it is **not** silently left out of the book) |
| `DUPLICATE_BLOCK` | the same `[.role]` appears twice in one dua (the blocks are **not** merged) |
| `TWO_NOTES_AT_SAME_PLACE` | two notes with no Arabic line between them in `[.arabic-text]` (they are **not** joined) |
| `CONSECUTIVE_REFERENCE_BLOCKS` | a `[.reference]` right after another one with no dua content between (they are **not** merged into one dua) |
| `UNKNOWN_ROLE` | e.g. a typo such as `[.translation-englsh]`; its content would otherwise vanish |
| `BLOCK_OUTSIDE_ENTRY` | a block with content that comes before any `[.reference]` under its heading |
| `STRAY_TEXT` | text that belongs to no block (consecutive lines are reported as one run) |
| `STRAY_DELIMITER`, `UNCLOSED_BLOCK`, `UNCLOSED_TEMPLATE_REGION` | broken `--` / `&&&&` structure |

`&&&& ... &&&&` fences a template region that is skipped on purpose. Fill-ins from the Quran files
(English translation, word-by-word) are **off** unless you pass `--quran-fill`; without it those gaps only show up
in `validation-report.txt`. The Markdown reader is strict in the same way: a gloss row whose cell count differs from
the Arabic row is an error, not padded or trimmed.

Missing *content* that does not need a guess (no Bangla translation, word rows without English, ...) is still
listed in `validation-report.txt` / `missing.csv`, and does not stop the build.

### What one dua looks like in the book

1. **Reference** (above the dua; see `--references` below)
2. **The dua**: Arabic only. An English note that sits between Arabic lines in the adoc (`NOTE:` or a plain
   English line inside `[.arabic-text]`) stays exactly there.
3. **Word-by-Word Translation**: its own section, a table (English | Bangla | Arabic, transliteration under
   the Arabic, phrase meanings and notes as full-width rows). `--wbw-style chips` brings back boxed word cells.
4. **Bangla Translation**
5. **English Translation**
6. **Note** (always last)

Computer-generated translations stay in the json (`translation-*-machine.json`) but are not printed
(`--translation-source auto|machine` prints them). A section that has no data is simply left out and listed in
the report.

### References: three ways

| `--references` | under every dua | back of the book |
|---|---|---|
| `inline` (default) | full block: grading / context, sources, commentary, links | - |
| `compact` | one short line (sources + short labels) | **References** appendix: grading, commentary and links, with dua number and page |
| `end` | nothing | **References** appendix with everything |

### The report: what is missing

`python adoc_to_json.py` writes `data/layers/validation-report.txt` (summary + details) and
`data/layers/missing.csv` (open in Excel): one row per problem with book number, dua id, chapter,
sub-chapter and **the line in duas.adoc**. It lists duas without
reference / word-by-word / Bangla / English, word cells without a gloss, word rows that do not rebuild the
Arabic text, Quran duas whose Arabic is not inside the cited verse, and (with `--quran-fill`) everything that was
filled in from the Quran files (so you can review it).

### The layered dataset (`data/layers/`)

Arabic lives in **one place only**; everything else is an annotation that points at it by key
(same idea as the Quran files: `surah:ayah:word` -> `dua:group:word`).

| file | key | content |
|---|---|---|
| `arabic.json` | `d001` | full Arabic text of the dua (**Arabic only**) |
| `arabic-lines.json` | `d001:2` | the dua text, line by line (**Arabic only**) |
| `arabic-words.json` | `d001:1:5` | word / phrase cells of the word-by-word table (**Arabic only**) |
| `structure.json` | | book meta, outline, order, source type, Quran verse keys, adoc line numbers |
| `annotations/wbw-en.json`, `wbw-bn.json`, `wbw-translit.json` | word key | gloss / transliteration |
| `annotations/phrase-en.json`, `phrase-bn.json` | `d001:1` | meaning of a phrase row |
| `annotations/inline-notes.json` | `d001:2` | note shown after Arabic line 2 (0 = before the first line) |
| `annotations/wbw-notes.json` | `d001:3` | note shown after word-by-word group 3 |
| `annotations/translation-en.json`, `translation-bn.json` | dua id | translations (`{"t": "..."}`) |
| `annotations/translation-*-machine.json` | dua id | computer-generated, not printed |
| `annotations/transliteration.json`, `notes.json`, `references.json` | dua id | |

`python adoc_to_json.py` also reads the Quran files in `data/quran/`:
`imlaei-script-ayah-by-ayah.json`, `imlaei-wbw.json`, `en-sahih-international-simple.json`,
`english-wbw-translation.json`. Duas that cite `Quran s:a` are linked to verse keys and checked against the
Imlaei text; only with `--quran-fill`: full-verse duas without English get Sahih International, and Quran duas without
word-by-word get it from `imlaei-wbw.json` + `english-wbw-translation.json` (word level, English only, flagged in the report).

### Pages

* Facing pages, page number at the outer top corner, running head, nothing in the footer.
* Order: cover - blank - title page - about - contents (roman numerals) - chapters (1, 2, 3 ...) -
  references appendix (if used) - sources and abbreviations.
* A chapter starts on a new page (`--chapter-start recto` = right-hand page only).
* `--layout page` puts every dua on its own page.

## Options

| Command | What it does |
|---|---|
| `--data FILE` | Input file. `.json` or `.md`, detected by extension |
| `--out FILE` | Output PDF path (default `output/book.pdf`, or `output/book-bw.pdf` for `--style bw`) |
| `--style color\|bw\|both` | `color` (default), `bw` = black & white print version, `both` = build both. With `both --out x.pdf` you get `x.pdf` and `x-bw.pdf` |
| `--to-json FILE` | Also save the loaded data as JSON (convert Markdown to JSON) |
| `--grid inline` | Use the inline-block word grid instead of flexbox (same look, most predictable) |
| `--lang en` | Show only these translation languages, e.g. `en` or `en,bn` |
| `--layout flow\|page` | `flow` (default): duas follow each other inside a chapter. `page`: one dua per page |
| `--keep-html` | Also save the intermediate HTML next to the PDF (debugging only) |

## Markdown format

```markdown
---
title: Dua in the Morning & Evening
subtitle: Word by Word
tagline: Supplication from Quran and Authentic Hadith
org: Your Organisation
languages: [en, bn]
---

## Bismillah

> Intro text shown in a note box.
> bn: Bangla version of the intro.

| بِسْمِ | ٱللَّهِ | ٱلرَّحْمَـٰنِ | ٱلرَّحِيمِ |
|---|---|---|---|
| In the name | of Allah | the Most Gracious | the Most Merciful |
| নামে | আল্লাহর | পরম করুণাময় | অসীম দয়ালু |

en: Translation of the line above.
bn: Bangla translation.

ref: Quran 1:1

# About Your Organisation
Paragraph text.
- Website: https://example.org
note: FOR FREE DISTRIBUTION ONLY | NOT FOR SALE
```

| In Markdown | Becomes |
|---|---|
| Front matter between `---` lines | Book metadata: `title`, `subtitle`, `tagline`, `running_title`, `org`, `lang`, `languages` |
| `## Heading` | One dua: its own page, auto-numbered 1.1, 1.2, ... |
| `>` lines | Intro note box. `bn:` (any declared language) lines inside add other languages |
| A table | One word grid. **Row 1 = Arabic words** (reading order), **next rows = glosses**, in the order of `languages` |
| `en:` / `bn:` lines after a table | Translation of the table above them |
| `ref:` | Reference line |
| `# Heading` (single `#`) | The About page. `- Label: url` lines become links, `note:` is the footer note |
| `<!-- comment -->` | Ignored |

Rules and tips:
* **Column order is reading order.** First column = first word. Some editors display Arabic cells
  right to left, which can look reversed; the PDF preview is the real check.
* A dua can have several table + translation blocks one after another.
* Every gloss row needs the **same number of cells** as the Arabic row. If not, you get an error with the
  file and line number; nothing is padded or trimmed.
* Warnings are printed for anything the parser ignores (stray text, translation before a table,
  empty sections, ...). Fatal problems (unclosed front matter, no `##` sections, a row with the wrong number of cells) stop the build.
* Don't put a `|` character inside a table cell.

## JSON format (`data/book.json`)

```json
{
  "meta":      { "title": "...", "subtitle": "...", "tagline": "...",
                 "running_title": "header text", "org": "footer text", "lang": "en" },
  "languages": ["en", "bn"],
  "duas": [
    {
      "title": "Morning Dua",
      "intro": { "en": "optional note box", "bn": "..." },
      "lines": [
        {
          "words": [ { "ar": "ٱللَّهُمَّ", "en": "O Allah", "bn": "হে আল্লাহ" } ],
          "translation": { "en": "full translation of this line", "bn": "..." }
        }
      ],
      "reference": "Sunan at-Tirmidhi 3391"
    }
  ],
  "about": { "heading": "...", "text": "...", "links": [ { "label": "Website", "url": "https://..." } ],
             "footer_note": "..." }
}
```

Add another language (for example `"ur"`) by adding its key to the words/translations and to
`"languages"`, then add a font and `.tr-ur` / `.g-ur` rules in `templates/style.css`.
In Markdown, add it to `languages: [...]` and add one gloss row per language.

## Black & white print style

`python build.py --style bw` makes a version designed for mono printers, not just a greyscale
conversion of the colour one:

* pure black text on white paper (no brown, no tints)
* no tinted fills: note boxes are outlined with a thick left bar, because light fills print as dirty halftone dots
* solid black hairlines instead of light-grey ones, which break up when printed
* outlined page-number badges instead of solid blocks, and a line-art cover instead of a full-page
  gradient. In the sample this cut total ink use by about 60%, almost all of it from the cover.
* uses `assets/logo-bw.svg` (a black version of the logo) in the footer and on the cover

Tips: it's still a vector PDF, so print at **100% / Actual size**; choose the printer's greyscale or
black-only mode if you want to be sure no colour toner is used. Replace **both** `assets/logo.svg`
and `assets/logo-bw.svg` with your own logo. The B&W rules live in `templates/style-bw.css`
(it is loaded after `style.css`, so anything in it overrides the colour style).

## Customising the look

* `templates/style.css`: the palette is sampled from `assets/cover.jpg` and lives in the variables at the
  top (`--ink`, `--accent`, `--leaf`, `--sage`, `--line`, `--tint`, `--paper`).
* `assets/logo.svg` and `assets/logo-bw.svg`: replace with your own logo (colour and black versions).
* The cover artwork is a placeholder SVG inside `templates/book.html`. Replace it with your own.

## Project layout

```
build.py            entry point (loads JSON or Markdown, renders, writes the PDF, checks the fonts)
fonts_check.py      font file check before rendering + embedded-font audit of the PDF
md_parser.py        Markdown -> data converter
data/book.json      sample data (JSON)
data/book.md        the same sample data (Markdown)
templates/          book.html (Jinja2 structure), style.css (colour look), style-bw.css (B&W overrides)
fonts/ assets/      bundled fonts and the logo
tests/              python tests/test_parser.py   (checks book.md == book.json)
                    python tests/test_strict_parser.py  (every parse error code fires, nothing is corrected)
                    python tests/test_layers.py   (adoc -> layers round trip on tests/fixtures/clean.adoc)
                    python tests/test_fonts.py
output/             generated PDFs go here
```

### Extra JSON fields used by the adoc data

`section`, `subsection`, `subsubsection` on a dua (chapter structure), `source_type` (`quran` / `hadith`),
`heading_notes`, `transliteration`; on a line: `text` (plain Arabic instead of a word grid) and `phrase`
(`{"en": ..., "bn": ...}` meaning of the words above it); on a word: `tr` (transliteration);
and `reference` as an object:

```json
"reference": {
  "labels":   [{"text": "Weak", "lang": "en"}],
  "sources":  [{"name": "Sahih al-Bukhari", "abbr": "SAB", "numbers": ["7499", "1120"]}],
  "other":    ["Muwatta Malik Book 51, Hadith 1743 (No Grade)"],
  "comments": [{"text": "...", "lang": "en"}],
  "links":    ["https://..."]
}
```

A plain string `"reference": "Quran 1:1"` still works (used by the Markdown samples).

## Important: the sample data

The sample duas are **layout samples only**. Verify every Arabic text, word gloss, translation and
reference against a trusted source (and have a knowledgeable person proofread) before publishing.

## Fonts (all open licence, bundled in `fonts/`)

The book uses exactly three typefaces:

| Script | Font | Files | CSS family |
|---|---|---|---|
| Arabic | **Scheherazade New** | `ScheherazadeNew-Regular / Medium / SemiBold / Bold.ttf` | `BookArabic` |
| Bangla | **Noto Sans Bengali** | `NotoSansBengali-VariableFont_wdth,wght.ttf` | `BookBangla` |
| English / Latin | **Noto Sans** | `NotoSans-VariableFont_wdth,wght.ttf` | `BookEnglish` |

There is no generic fallback (`serif`, `sans-serif`) in the CSS on purpose. `build.py` checks the font files before
rendering and audits the finished PDF; if anything other than these three fonts is embedded (for example a
character none of them has, which the renderer would otherwise draw from a system font) the build fails and names
the font. `python tests/test_fonts.py` checks the files and the CSS mapping. There is no italic file for Noto Sans,
so italic text is a slanted version of the regular face; add `NotoSans-Italic[...].ttf` and a second `@font-face`
if you want a true italic.
