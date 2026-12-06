#!/usr/bin/env python3
"""A small, source-preserving AsciiDoc block parser.

This module only recognizes document structure. It does not know about dua roles,
translation fields, Quran references, or any of the book's custom classes; those
belong in :mod:`adoc_custom`.

The parser deliberately does not repair malformed input. Every unclosed block,
stray delimiter, and unsupported preprocessor directive is returned as a
source-located diagnostic so callers can stop before generating JSON.

Supported core syntax includes document/section titles, document attributes,
block attribute lists and titles, paragraphs, unordered/ordered lists, comments,
open/example/sidebar/listing/literal/quote/passthrough blocks, tables as opaque
blocks, admonition-style attribute lists, and nested compound blocks.
"""
from __future__ import annotations

from dataclasses import dataclass, field
import re
from pathlib import Path
from typing import Any


_HEADING_RE = re.compile(r"^(={1,6})\s+(\S.*)$")
_DOC_TITLE_RE = re.compile(r"^=\s+(\S.*)$")
_DOC_ATTR_RE = re.compile(r"^:(!?)([\w.-]+)(!?):(?:\s*(.*))?$")
_ATTR_LIST_RE = re.compile(r"^\[(.*)\]$")
_BLOCK_TITLE_RE = re.compile(r"^\.(?!\.)((?:\S).*)$")
_ANCHOR_RE = re.compile(r"^\[\[([^,\]]+)(?:,([^\]]*))?\]\]$")
_LIST_ITEM_RE = re.compile(r"^(?P<indent>[ \t]*)(?P<marker>\*{1,5}|-{1,5}|\.{1,5}|[0-9]+[.)])\s+(?P<text>.*)$")
_DIRECTIVE_RE = re.compile(r"^(?:include|ifdef|ifndef|ifeval|endif)::")


@dataclass
class Diagnostic:
    code: str
    line: int
    message: str

    def as_dict(self) -> dict[str, Any]:
        return {"code": self.code, "line": self.line, "message": self.message}


@dataclass
class BlockAttributes:
    """Normalized AsciiDoc block attributes, retaining positional values."""
    positional: list[str] = field(default_factory=list)
    roles: list[str] = field(default_factory=list)
    options: list[str] = field(default_factory=list)
    named: dict[str, str] = field(default_factory=dict)
    block_id: str | None = None
    style: str | None = None

    def merge(self, other: "BlockAttributes") -> None:
        self.positional.extend(other.positional)
        self.roles.extend(role for role in other.roles if role not in self.roles)
        self.options.extend(option for option in other.options if option not in self.options)
        self.named.update(other.named)
        self.block_id = other.block_id or self.block_id
        self.style = other.style or self.style

    def as_dict(self) -> dict[str, Any]:
        return {
            "positional": list(self.positional),
            "roles": list(self.roles),
            "options": list(self.options),
            "named": dict(self.named),
            "id": self.block_id,
            "style": self.style,
        }


@dataclass
class Block:
    """One syntax node. `line` is always the 1-based source line."""
    kind: str
    line: int
    title: str | None = None
    attributes: BlockAttributes = field(default_factory=BlockAttributes)
    text: list[str] = field(default_factory=list)
    children: list["Block"] = field(default_factory=list)
    items: list[dict[str, Any]] = field(default_factory=list)
    level: int | None = None
    delimiter: str | None = None
    block_type: str | None = None
    closed: bool = True
    raw: str | None = None

    @property
    def text_value(self) -> str:
        return "\n".join(self.text)


@dataclass
class Document:
    source: str
    title: str | None = None
    attributes: dict[str, str | None] = field(default_factory=dict)
    blocks: list[Block] = field(default_factory=list)
    diagnostics: list[Diagnostic] = field(default_factory=list)


_DELIMITER_TYPES = {
    "--": "open",
    "****": "sidebar",
    "====": "example",
    "----": "listing",
    "....": "literal",
    "____": "quote",
    "++++": "passthrough",
    "////": "comment",
    "|===": "table",
    ",===": "table",
    ":===": "table",
    "!===": "table",
}


def _delimiter_type(line: str) -> str | None:
    s = line.strip()
    if s in _DELIMITER_TYPES:
        return _DELIMITER_TYPES[s]
    # AsciiDoc permits longer delimiter lines. The closing line must match the
    # opening line exactly; we retain the actual delimiter instead of normalizing.
    if re.fullmatch(r"-{4,}", s):
        return "listing"
    if re.fullmatch(r"\*{5,}", s):
        return "sidebar"
    if re.fullmatch(r"={5,}", s):
        return "example"
    if re.fullmatch(r"\.{5,}", s):
        return "literal"
    if re.fullmatch(r"_{5,}", s):
        return "quote"
    if re.fullmatch(r"\+{5,}", s):
        return "passthrough"
    if re.fullmatch(r"/{5,}", s):
        return "comment"
    return None


def _split_attr_list(raw: str) -> list[str]:
    """Split an attribute list on commas outside quotes and nested brackets."""
    parts: list[str] = []
    buf: list[str] = []
    quote: str | None = None
    depth = 0
    escaped = False
    for ch in raw:
        if escaped:
            buf.append(ch)
            escaped = False
            continue
        if ch == "\\":
            escaped = True
            buf.append(ch)
            continue
        if quote:
            if ch == quote:
                quote = None
            buf.append(ch)
            continue
        if ch in ('"', "'"):
            quote = ch
            buf.append(ch)
        elif ch == "[":
            depth += 1
            buf.append(ch)
        elif ch == "]":
            depth = max(0, depth - 1)
            buf.append(ch)
        elif ch == "," and depth == 0:
            parts.append("".join(buf).strip())
            buf = []
        else:
            buf.append(ch)
    if buf or raw:
        parts.append("".join(buf).strip())
    return [part for part in parts if part]


def parse_attribute_list(raw: str) -> BlockAttributes:
    """Parse common AsciiDoc block attribute forms without evaluating them."""
    attrs = BlockAttributes()
    for part in _split_attr_list(raw):
        if part.startswith(".") and len(part) > 1:
            attrs.roles.extend(r for r in part[1:].split(".") if r and r not in attrs.roles)
        elif part.startswith("#") and len(part) > 1:
            attrs.block_id = part[1:]
        elif part.startswith("%") and len(part) > 1:
            attrs.options.append(part[1:])
        elif "=" in part:
            key, value = part.split("=", 1)
            key, value = key.strip(), value.strip()
            if len(value) >= 2 and value[0] == value[-1] and value[0] in ('"', "'"):
                value = value[1:-1]
            attrs.named[key] = value
            if key == "role":
                attrs.roles.extend(r for r in re.split(r"[ ,]+", value) if r and r not in attrs.roles)
            elif key == "id":
                attrs.block_id = value
            elif key == "style":
                attrs.style = value
            elif key == "options":
                attrs.options.extend(r for r in re.split(r"[ ,]+", value) if r)
        else:
            value = part.strip("\"'")
            attrs.positional.append(value)
            if attrs.style is None:
                attrs.style = value
    return attrs


class _Parser:
    def __init__(self, text: str, source: str):
        # Keep blank lines and exact content; splitlines() handles LF and CRLF.
        self.lines = text.splitlines()
        self.source = source
        self.i = 0
        self.document = Document(source=source)
        self._top_level_content_seen = False

    def error(self, code: str, line: int, message: str) -> None:
        self.document.diagnostics.append(Diagnostic(code, line, message))

    def parse(self) -> Document:
        self.document.blocks = self._parse_blocks(stop_delimiter=None, nested=False)
        return self.document

    def _parse_blocks(self, stop_delimiter: str | None, nested: bool) -> list[Block]:
        out: list[Block] = []
        pending_title: str | None = None
        pending_attrs = BlockAttributes()
        pending_line: int | None = None

        def clear_pending(report_orphan: bool = False) -> tuple[str | None, BlockAttributes, int | None]:
            nonlocal pending_title, pending_attrs, pending_line
            title, attrs, line = pending_title, pending_attrs, pending_line
            if report_orphan:
                orphan_line = line or (self.i + 1)
                if title is not None:
                    self.error("ORPHAN_BLOCK_TITLE", orphan_line,
                               f"block title {title!r} is not attached to a block")
                if (attrs.positional or attrs.roles or attrs.options or attrs.named
                        or attrs.block_id or attrs.style):
                    self.error("ORPHAN_BLOCK_ATTRIBUTES", orphan_line,
                               "block attributes are not attached to a block")
            pending_title = None
            pending_attrs = BlockAttributes()
            pending_line = None
            return title, attrs, line

        while self.i < len(self.lines):
            raw = self.lines[self.i]
            stripped = raw.strip()
            line_no = self.i + 1

            if stop_delimiter is not None and stripped == stop_delimiter:
                clear_pending(report_orphan=True)
                self.i += 1
                return out

            if not stripped:
                self.i += 1
                continue

            # Single-line comments are discarded. Comment blocks are parsed below.
            if stripped.startswith("//") and stripped != "////" and not stripped.startswith("/////"):
                self.i += 1
                continue

            if stripped == "&&&&":
                title, attrs, meta_line = clear_pending()
                out.append(Block(kind="template_marker", line=line_no, title=title,
                                 attributes=attrs, raw="&&&&"))
                self.i += 1
                continue

            # Block metadata is stacked immediately above the block it configures.
            title_match = _BLOCK_TITLE_RE.match(stripped)
            if title_match:
                if pending_title is not None:
                    # The earlier title had no block; report it instead of guessing.
                    self.error("ORPHAN_BLOCK_TITLE", pending_line or line_no,
                               f"block title {pending_title!r} is not attached to a block")
                pending_title = title_match.group(1).strip()
                pending_line = line_no
                self.i += 1
                continue

            attr_match = _ATTR_LIST_RE.match(stripped)
            if attr_match:
                parsed = parse_attribute_list(attr_match.group(1))
                pending_attrs.merge(parsed)
                pending_line = pending_line or line_no
                self.i += 1
                continue

            anchor_match = _ANCHOR_RE.match(stripped)
            if anchor_match:
                pending_attrs.block_id = anchor_match.group(1)
                if anchor_match.group(2):
                    pending_attrs.named["reftext"] = anchor_match.group(2)
                pending_line = pending_line or line_no
                self.i += 1
                continue

            # Document title; section titles use two or more '=' characters.
            doc_title = _DOC_TITLE_RE.match(raw)
            heading = _HEADING_RE.match(raw)
            if doc_title and not nested and self.document.title is None and not self._top_level_content_seen:
                clear_pending(report_orphan=True)
                self.document.title = doc_title.group(1).strip()
                self.i += 1
                continue
            if heading:
                clear_pending(report_orphan=True)
                title, attrs, meta_line = None, BlockAttributes(), None
                level = len(heading.group(1)) - 1
                out.append(Block(kind="section", line=line_no, title=heading.group(2).strip(),
                                 attributes=attrs, level=level))
                self.i += 1
                if not nested:
                    self._top_level_content_seen = True
                continue

            # Document attributes are metadata, not content paragraphs.
            doc_attr = _DOC_ATTR_RE.match(stripped)
            if doc_attr and not pending_title and not pending_attrs.roles and not pending_attrs.positional:
                name = doc_attr.group(2)
                value = doc_attr.group(4)
                if doc_attr.group(1) or doc_attr.group(3):
                    self.document.attributes[name] = None
                else:
                    self.document.attributes[name] = value or ""
                self.i += 1
                continue

            # Preprocessor directives are retained as syntax nodes; evaluation is
            # intentionally outside this minimal parser.
            if _DIRECTIVE_RE.match(stripped):
                title, attrs, _ = clear_pending(report_orphan=True)
                self.error("UNSUPPORTED_DIRECTIVE", line_no,
                           "AsciiDoc preprocessing directives are not evaluated by this parser")
                out.append(Block(kind="directive", line=line_no, title=title,
                                 attributes=attrs, text=[raw]))
                self.i += 1
                continue

            delim_type = _delimiter_type(stripped)
            if delim_type:
                title, attrs, meta_line = clear_pending()
                block = self._parse_delimited(stripped, delim_type, line_no, title, attrs)
                if block is not None:
                    out.append(block)
                if not nested:
                    self._top_level_content_seen = True
                continue

            list_match = _LIST_ITEM_RE.match(raw)
            if list_match:
                title, attrs, meta_line = clear_pending()
                block = self._parse_list(title, attrs, line_no)
                out.append(block)
                if not nested:
                    self._top_level_content_seen = True
                continue

            # A horizontal rule is a structural block, not an ordinary paragraph.
            if stripped == "'''":
                title, attrs, _ = clear_pending()
                out.append(Block(kind="thematic_break", line=line_no, title=title, attributes=attrs,
                                 raw=stripped))
                self.i += 1
                continue

            title, attrs, meta_line = clear_pending()
            para = self._parse_paragraph(line_no, title, attrs)
            out.append(para)
            if not nested:
                self._top_level_content_seen = True

        clear_pending(report_orphan=True)
        return out

    def _parse_delimited(self, delimiter: str, block_type: str, line_no: int,
                         title: str | None, attrs: BlockAttributes) -> Block:
        self.i += 1  # opening delimiter
        if block_type in ("listing", "literal", "passthrough", "table"):
            content: list[str] = []
            while self.i < len(self.lines) and self.lines[self.i].strip() != delimiter:
                content.append(self.lines[self.i].rstrip())
                self.i += 1
            closed = self.i < len(self.lines)
            if closed:
                self.i += 1
            else:
                self.error("UNCLOSED_BLOCK", line_no,
                           f"{block_type} block opened with {delimiter!r} is never closed")
            return Block(kind="delimited", line=line_no, title=title, attributes=attrs,
                         text=content, delimiter=delimiter, block_type=block_type, closed=closed)

        if block_type == "comment":
            while self.i < len(self.lines) and self.lines[self.i].strip() != delimiter:
                self.i += 1
            closed = self.i < len(self.lines)
            if closed:
                self.i += 1
            else:
                self.error("UNCLOSED_COMMENT", line_no,
                           f"comment block opened with {delimiter!r} is never closed")
            # Comments are not part of the document tree.
            return None

        children = self._parse_blocks(stop_delimiter=delimiter, nested=True)
        closed = self.i > 0 and self.lines[self.i - 1].strip() == delimiter
        if not closed:
            self.error("UNCLOSED_BLOCK", line_no,
                       f"{block_type} block opened with {delimiter!r} is never closed")
        return Block(kind="delimited", line=line_no, title=title, attributes=attrs,
                     children=children, delimiter=delimiter, block_type=block_type, closed=closed)

    def _parse_list(self, title: str | None, attrs: BlockAttributes, line_no: int) -> Block:
        items: list[dict[str, Any]] = []
        stack: list[tuple[int, dict[str, Any]]] = []
        list_kind: str | None = None
        last_line = line_no

        while self.i < len(self.lines):
            raw = self.lines[self.i]
            match = _LIST_ITEM_RE.match(raw)
            if not match:
                break
            marker = match.group("marker")
            indent = len(match.group("indent").expandtabs(4))
            depth = indent + (len(marker) if not marker[0].isdigit() else 1)
            current_kind = "ordered" if marker[0].isdigit() or marker[0] == "." else "unordered"
            if list_kind is None:
                list_kind = current_kind
            elif current_kind != list_kind and depth == 0:
                break
            item = {
                "text": match.group("text").rstrip(),
                "marker": marker,
                "ordered": current_kind == "ordered",
                "children": [],
            }
            while stack and stack[-1][0] >= depth:
                stack.pop()
            if stack:
                stack[-1][1]["children"].append(item)
            else:
                items.append(item)
            stack.append((depth, item))
            last_line = self.i + 1
            self.i += 1

        return Block(kind="list", line=line_no, title=title, attributes=attrs,
                     items=items, raw=list_kind or "unordered")

    def _parse_paragraph(self, line_no: int, title: str | None, attrs: BlockAttributes) -> Block:
        content: list[str] = []
        while self.i < len(self.lines):
            raw = self.lines[self.i]
            stripped = raw.strip()
            if not stripped:
                break
            if stripped.startswith("//") and stripped != "////" and not stripped.startswith("/////"):
                self.i += 1
                continue
            if _HEADING_RE.match(raw) or _DELIMITER_TYPES.get(stripped) or _delimiter_type(stripped):
                break
            if _DOC_TITLE_RE.match(raw) and not content:
                break
            if _ATTR_LIST_RE.match(stripped):
                break
            if _BLOCK_TITLE_RE.match(stripped):
                break
            if _LIST_ITEM_RE.match(raw) and not content:
                break
            if _DOC_ATTR_RE.match(stripped) and not content and not attrs.roles:
                break
            if _DIRECTIVE_RE.match(stripped) and not content:
                break
            content.append(raw.rstrip())
            self.i += 1
        if not content:
            # Defensive progress guard; this should only be reachable for a
            # malformed construct that was not handled above.
            content.append(self.lines[self.i].rstrip())
            self.i += 1
        return Block(kind="paragraph", line=line_no, title=title, attributes=attrs, text=content)


def parse_asciidoc(text: str, source: str = "<string>") -> Document:
    """Parse AsciiDoc source text into a syntax tree and diagnostics."""
    return _Parser(text, source).parse()


def parse_file(path: str | Path) -> Document:
    """Read and parse an AsciiDoc file, retaining its path for diagnostics."""
    p = Path(path)
    return parse_asciidoc(p.read_text(encoding="utf-8"), str(p))
