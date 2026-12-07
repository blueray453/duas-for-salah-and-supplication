# Dua Book Builder

Builds a PDF with WeasyPrint from JSON layers generated from an AsciiDoc source file.
The source remains AsciiDoc; it is parsed directly and is never converted through Markdown.
The default build input is `output/layers/`.

## Build

```bash
python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements.txt

python adoc_to_json.py duas.adoc
python build.py
python build.py --references compact
python build.py --style bw
python build.py --arabic-font lateef
python build.py --no-wbw
python build.py --no-en-translation
python build.py --no-bn-translation
```

`adoc_to_json.py` writes the parsed book to `output/layers/`, along with `validation-report.txt` and `missing.csv`.
`build.py` uses `output/layers/` by default, so running `python adoc_to_json.py duas.adoc` followed by `python build.py` builds the PDF from the latest AsciiDoc source. It also accepts an explicit layers directory or a merged JSON file through `--data`. It does not accept Markdown.

WeasyPrint needs the Pango library:

- Linux: usually present; otherwise install `libpango-1.0-0` and `libpangoft2-1.0-0`.
- macOS: `brew install pango`.
- Windows: see the [WeasyPrint installation guide](https://doc.courtbouillon.org/weasyprint/stable/first_steps.html); WSL is the simplest route.

## Parser layout

The syntax parser and the book's custom classes are separate:

| File | Responsibility |
|---|---|
| `adoc_parser.py` | AsciiDoc document structure, block metadata, sections, paragraphs, lists, delimited blocks, and source-line diagnostics |
| `adoc_custom.py` | Project-specific classes such as `[.reference]`, `[.arabic-text]`, `[.word-by-word]`, and translation roles |
| `adoc_to_json.py` | CLI that connects the parser, custom classes, validation, and layer output |
| `layers.py` | Reads and writes the normalized JSON layers |
| `build.py` | Loads layers/JSON and renders the PDF |

The parser is intentionally small and source-preserving. It recognizes the AsciiDoc structures used by the book and common standard blocks: document and section titles, attribute entries, block titles, block attribute lists, paragraphs, lists, open blocks (`--`), sidebars (`****`), example/admonition blocks (`====`), listing blocks (`----`), literal blocks (`....`), quote blocks (`____`), passthrough blocks (`++++`), comment blocks (`////`), and table delimiters (`|===`). Nested compound blocks are parsed as child nodes.

Inline text is retained as written; the parser does not run Asciidoctor substitutions, evaluate conditional directives, or expand `include::` directives. Those unsupported preprocessor directives are reported instead of being silently ignored. This is a structural parser for the source-to-JSON pipeline, not a full HTML/DocBook AsciiDoc renderer.

## Custom roles

A dua is expressed using the project's semantic roles:

```asciidoc
[.reference]
Quran 1:1

[.arabic-text]
--
الْحَمْدُ لِلَّهِ رَبِّ الْعَالَمِينَ
--

[.word-by-word]
--
الْحَمْدُ – সমস্ত প্রশংসা – Praise
لِلَّهِ – আল্লাহর জন্য – to Allah
--

[.translation-english]
--
All praise is due to Allah.
--
```

Supported roles:

| Role | Meaning |
|---|---|
| `reference` | Sources, labels, grading, commentary, and links |
| `arabic-text` | Arabic text; non-Arabic lines and `NOTE:` lines become inline notes |
| `word-by-word` | Arabic rows with optional transliteration, Bangla, and English glosses |
| `transliteration` | Full transliteration |
| `translation-bangla` | Human Bangla translation |
| `translation-english` | Human English translation |
| `translation-computer-generated-bangla` | Machine Bangla translation, retained but not printed by default |
| `translation-computer-generated-english` | Machine English translation, retained but not printed by default |

The `&&&&` marker remains a project-specific template-region fence. Content between a matching pair is skipped intentionally; an unmatched marker is a parse error.

## Sidebars

Sidebars use standard AsciiDoc syntax. The title is a block title, not a project-specific class:

```asciidoc
.Optional Sidebar Title
****
A paragraph inside the sidebar.

* First item
* Second item
****
```

The parser retains the title, paragraphs, and list items as structured content. The converter attaches a sidebar before the first dua in a section to that section heading, and the PDF template renders it as a bordered sidebar. The same parser also recognizes `[sidebar]` on a contiguous paragraph.

## Strict parsing: nothing is auto-corrected

The pipeline never repairs, guesses, pads, merges, or silently drops malformed input. Any syntax or semantic parse error is written to `output/layers/parse-errors.txt` and `parse-errors.csv`; the layer files are not written and the command exits with status 1. Fix the source and run the converter again.

Common semantic errors include:

| Code | Meaning |
|---|---|
| `MISSING_ARABIC_TEXT` | Word-by-word content exists but there is no `[.arabic-text]` content; Arabic is not reconstructed from the word rows |
| `ENTRY_WITHOUT_ARABIC` | A `[.reference]` entry has neither Arabic text nor word-by-word content |
| `DUPLICATE_BLOCK` | The same custom role appears twice in one dua; blocks are not merged |
| `TWO_NOTES_AT_SAME_PLACE` | Two notes occur without an Arabic line between them |
| `CONSECUTIVE_REFERENCE_BLOCKS` | A reference block follows another reference block without dua content between them |
| `UNKNOWN_ROLE` | A role name is not in the custom role map |
| `BLOCK_OUTSIDE_ENTRY` | A custom content role appears before a reference entry under the current heading |
| `STRAY_TEXT` | Text belongs to no recognized block |
| `UNCLOSED_BLOCK` | A delimited AsciiDoc block has no matching closing delimiter |
| `UNCLOSED_TEMPLATE_REGION` | A project `&&&&` template region has no closing marker |

Syntax diagnostics also report unsupported preprocessor directives and orphaned block metadata with source line numbers. Errors do not trigger recovery or automatic correction.

Missing *content* that does not require a guess (for example, no Bangla translation or missing English glosses) is recorded in `validation-report.txt` / `missing.csv` and does not stop the build.

## What appears in the book

A dua can contain a reference, Arabic text, word-by-word translation, Bangla translation, English translation, transliteration, and notes. Empty sections are omitted. Human translations are printed by default; computer-generated translations remain in JSON and can be selected with `--translation-source auto|machine`.

References can be placed:

| `--references` | Under each dua | Back of book |
|---|---|---|
| `inline` (default) | Full references | — |
| `compact` | Sources and short labels | Longer grading/comments/links |
| `end` | No reference block | Full references appendix |

The word-by-word section is a table by default. `--wbw-style chips` uses boxed word cells.


## Heading appearance

The colour and black-and-white styles use the same clean heading hierarchy. Chapter, dua, contents, and back-matter headings do not have decorative underlines or rules beneath them; spacing, type size, and muted colour (or black in monochrome output) provide the hierarchy. The small title-page ornament is retained. Functional separators within tables and source lists remain; contents grouping uses spacing rather than horizontal rules.

## Hiding optional sections

All content sections are shown by default. Use these switches to make a simpler reading or print edition; they affect presentation only and never delete or modify the source or JSON-layer data:

| Option | What it hides | What remains visible |
|---|---|---|
| `--no-wbw` (alias `--hide-wbw`) | The complete Word-by-Word Translation section, including its table/chips, phrase rows, and notes | Main Arabic text, full Bangla and English translations, references, transliteration, and other notes |
| `--no-en-translation` (aliases `--no-english-translation`, `--hide-english-translation`, `--no-en`) | The full English Translation paragraph under each dua | English word-by-word glosses, English phrase glosses, and other English annotations |
| `--no-bn-translation` (aliases `--no-bangla-translation`, `--hide-bangla-translation`, `--no-bn`) | The full Bangla Translation paragraph under each dua | Bangla word-by-word glosses, Bangla phrase glosses, and other Bangla annotations |

The English and Bangla switches are independent of `--no-wbw`: for example, `--no-wbw --no-en-translation` hides both the word-by-word section and the full English translation, while leaving the full Bangla translation visible. The shorter `--no-en` and `--no-bn` spellings are aliases for the full-translation switches; they do not remove those languages from the word-by-word table. Use `--lang` to choose which languages appear in full translations, word-by-word glosses, phrase glosses, and other language-filtered content.

Examples:

```bash
# Hide only the word-by-word section
python build.py --no-wbw

# Keep word-by-word English and Bangla glosses, but omit the full English translation
python build.py --no-en-translation

# Keep the full English translation and omit the full Bangla translation
python build.py --no-bn-translation

# A compact black-and-white edition with no word-by-word section or full English translation
python build.py --style bw --no-wbw --no-en-translation

# Generate colour and black-and-white editions with the same section choices
python build.py --style both --no-wbw --no-en-translation
```

These options work with both `--style color` and `--style bw`, and also with `--style both`. The black-and-white stylesheet remains responsible for monochrome page styling; section switches only decide whether a section is included in the HTML.

## Layered dataset

Arabic text is stored once; annotations refer to it using stable keys.

| File | Content |
|---|---|
| `arabic.json` | Full Arabic text per dua |
| `arabic-lines.json` | Arabic text, line by line |
| `arabic-words.json` | Arabic word/phrase cells |
| `structure.json` | Metadata, headings, order, source type, sidebar/heading content, and AsciiDoc line numbers |
| `annotations/wbw-en.json`, `wbw-bn.json`, `wbw-translit.json` | Word glosses and transliteration |
| `annotations/phrase-en.json`, `phrase-bn.json` | Phrase meanings |
| `annotations/inline-notes.json`, `wbw-notes.json` | Notes anchored to Arabic lines or word groups |
| `annotations/translation-*.json` | Human and machine translations |
| `annotations/transliteration.json`, `notes.json`, `references.json` | Dua-level annotations |

## Build options

| Option | Effect |
|---|---|
| `--data PATH` | Layers directory or JSON file |
| `--arabic-font noto-naskh\|lateef\|scheherazade` | Arabic font (default `noto-naskh`) |
| `--out FILE` | PDF output path |
| `--style color\|bw\|both` | Colour, black-and-white, or both |
| `--grid flex\|inline` | Word-grid layout |
| `--layout flow\|page` | Flow duas or start every dua on a new page |
| `--chapter-start page\|recto` | Start chapters on a new page or next right-hand page |
| `--lang en,bn` | Select displayed languages for full translations, word-by-word glosses, phrase glosses, and language-filtered annotations |
| `--no-wbw` | Hide the complete word-by-word section |
| `--no-en-translation` | Hide only the full English translation paragraph |
| `--no-bn-translation` | Hide only the full Bangla translation paragraph |
| `--references inline\|compact\|end` | Reference placement |
| `--translation-source human\|auto\|machine` | Select translation source |
| `--wbw-style table\|chips` | Word-by-word layout |
| `--keep-html` | Save intermediate HTML beside the PDF |

## Arabic fonts

`--arabic-font` selects the font for all Arabic text. Font files live in `fonts/`; to add another, put the file there and add an entry to `ARABIC_FONTS` in `build.py`.

| Value | Font |
|---|---|
| `noto-naskh` (default) | Noto Naskh Arabic (variable) |
| `lateef` | Lateef Regular + Bold |
| `scheherazade` | Scheherazade New |

## Tests

```bash
python tests/test_adoc_parser.py
python tests/test_strict_parser.py
python tests/test_layers.py
```
