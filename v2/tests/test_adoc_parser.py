"""Core AsciiDoc syntax tests. Run with: python tests/test_adoc_parser.py"""
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from adoc_parser import parse_asciidoc


source = """= Test book
:doctype: book

== Chapter

.Optional Sidebar Title
****
A leading paragraph.

* first item
* second item

[NOTE]
====
A nested admonition.
====
****

[.arabic-text]
--
الْحَمْدُ لِلَّهِ
--

[.arabic-text]
Direct paragraph content.
"""

doc = parse_asciidoc(source, "sidebar-test.adoc")
assert doc.title == "Test book"
assert doc.attributes["doctype"] == "book"
assert not doc.diagnostics, doc.diagnostics

sidebar = next(block for block in doc.blocks
               if block.kind == "delimited" and block.block_type == "sidebar")
assert sidebar.title == "Optional Sidebar Title"
assert sidebar.closed
assert sidebar.children[0].kind == "paragraph"
assert sidebar.children[1].kind == "list"
assert len(sidebar.children[1].items) == 2
assert sidebar.children[2].attributes.style == "NOTE"
assert sidebar.children[2].block_type == "example"

role_blocks = [block for block in doc.blocks if "arabic-text" in block.attributes.roles]
assert len(role_blocks) == 2
assert role_blocks[0].kind == "delimited" and role_blocks[0].delimiter == "--"
assert role_blocks[1].kind == "paragraph"

# Malformed input is retained as malformed and reported; the parser does not add a closer.
bad = parse_asciidoc("== Chapter\n\n.Title\n****\nContent without a closing delimiter\n", "bad.adoc")
assert any(d.code == "UNCLOSED_BLOCK" and d.line == 4 for d in bad.diagnostics), bad.diagnostics
bad_sidebar = next(block for block in bad.blocks if block.kind == "delimited")
assert bad_sidebar.closed is False
assert bad_sidebar.children[0].text == ["Content without a closing delimiter"]

# Preprocessor directives are not evaluated or silently passed through.
directive = parse_asciidoc("include::other.adoc[]\n", "include.adoc")
assert any(d.code == "UNSUPPORTED_DIRECTIVE" and d.line == 1
           for d in directive.diagnostics), directive.diagnostics

# Metadata without a following block is reported instead of being attached by guesswork.
orphan = parse_asciidoc(".Unattached title\n", "orphan.adoc")
assert any(d.code == "ORPHAN_BLOCK_TITLE" and d.line == 1
           for d in orphan.diagnostics), orphan.diagnostics
ellipsis = parse_asciidoc("...this is a paragraph continuation\n", "ellipsis.adoc")
assert not ellipsis.diagnostics and ellipsis.blocks[0].kind == "paragraph"
non_adoc_hr = parse_asciidoc("---\n", "not-a-delimiter.adoc")
assert not non_adoc_hr.diagnostics and non_adoc_hr.blocks[0].kind == "paragraph"

# End-to-end check: the titled sidebar survives project-role conversion and layers.
import tempfile
import layers
from adoc_custom import ParseErrors, interpret_document, convert

sidebar_source = """= Sidebar fixture
== Chapter
.Optional Sidebar Title
****
A leading paragraph.

* first item
* second item
****
[.reference]
SM 1
[.arabic-text]
--
الْحَمْدُ لِلَّهِ
--
"""
sidebar_doc = parse_asciidoc(sidebar_source, "sidebar-roundtrip.adoc")
sidebar_errors = ParseErrors()
for diagnostic in sidebar_doc.diagnostics:
    sidebar_errors.add(diagnostic.code, diagnostic.line, diagnostic.message)
_, sidebar_entries = interpret_document(sidebar_doc, sidebar_errors)
sidebar_duas = convert(sidebar_entries, sidebar_errors)
assert not sidebar_errors, sidebar_errors.lines()
content = sidebar_duas[0]["heading_content"]
assert content[0]["block"]["title"] == "Optional Sidebar Title"
assert len(content[0]["block"]["blocks"][1]["items"]) == 2
with tempfile.TemporaryDirectory() as tmp:
    layers.write_layers({"meta": {"title": "Sidebar"}, "languages": ["en", "bn"],
                         "sources": [], "about": {}, "duas": sidebar_duas}, tmp)
    roundtrip = layers.read_layers(tmp)
assert roundtrip["duas"][0]["heading_content"] == content

print("AsciiDoc syntax parser tests passed")
