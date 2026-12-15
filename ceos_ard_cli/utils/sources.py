"""Where the texts of a document come from, for the attributes that the template puts around them, see docs/html.md."""

import itertools
import re
import secrets
from pathlib import Path

from jinja2 import pass_context

from .files import fix_path

# Only the template knows the token of the running process, so the content can't set the attributes, see sanitize.lua
TOKEN = secrets.token_hex(8)
TOKEN_VARIABLE = "CEOS_ARD_TOKEN"
TOKEN_ATTRIBUTE = "ceos-ard"
MARKER = "r"
# The token in a document: content took the template's text after it, which a check of the documents finds
TOKEN_IN_TEXT = "The text ends in an unfinished element, e.g. a comment, that takes the text after it"
# Characters that could end a span early or make pandoc read its brackets as something else, e.g. a link
UNSAFE_IN_SPAN = re.compile(r"[\[\]`\\<>{}$@]|^\^|\n[ \t]*\n")
# The fields whose texts are tracked through the `replace` and `append` of a PFS and the parts of a requirement
TEXT_FIELDS = ("title", "description", "notes")
# A text that would continue a list or code block of the text before it, so both stay one text
CONTINUATION = re.compile(r"(?:[ \t]|[-*+:~][ \t]|\(?[0-9A-Za-z#]{1,9}[.)][ \t])")
# Would start a block at the beginning of a line, which brackets around it would turn into text
BLOCK_START = re.compile(r"\s*(?:[-*+:~][ \t]|\(?[0-9A-Za-z#]{1,9}[.)](?:[ \t]|$)|[#>|<%]|```|~~~|\[\^)")
# The start of a list item and the spaces after its marker
LIST_ITEM = re.compile(r"( {0,3})([-*+]|[0-9]{1,9}([.)]))([ \t]+)(?=\S)")
CODE_FENCE = re.compile(r" {0,3}(`{3,}|~{3,})")


def pointer(*keys) -> str:
    return "".join("/" + str(key).replace("~", "~0").replace("/", "~1") for key in keys)


def origin(file: str, path: str = "") -> dict:
    return {"file": fix_path(file), "pointer": path}


def child(source: dict, *keys) -> dict:
    return origin(source["file"], source["pointer"] + pointer(*keys))


def field_sources(value, source: dict) -> list | None:
    """The sources of a field: one segment for a text, one source per item for a list of texts."""
    if isinstance(value, str):
        return [{"text": value, **source}]
    if isinstance(value, list) and all(isinstance(item, str) for item in value):
        return [child(source, index) for index in range(len(value))]
    return None


def with_sources(block: dict, source: dict) -> dict:
    """A copy of a building block or requirement part whose texts all come from `source`, with their sources."""
    block = dict(block)
    sources = {}
    for key in TEXT_FIELDS:
        if key in block and (found := field_sources(block[key], child(source, key))) is not None:
            sources[key] = found
    if sources:
        block["sources"] = sources
    parts = block.get("requirements")
    if isinstance(parts, dict):
        block["requirements"] = {
            key: with_sources(part, child(source, "requirements", key)) if isinstance(part, dict) else part
            for key, part in parts.items()
        }
    return block


def set_sources(block: dict, key, value, source: dict | None):
    """Records that `block[key]` is set to `value` from `source`, returns the value to store."""
    if source is None:
        return value
    if isinstance(value, dict):
        return with_sources(value, source)
    if key in TEXT_FIELDS:
        sources = dict(block.get("sources") or {})
        found = field_sources(value, source)
        if found is None:
            sources.pop(key, None)
        else:
            sources[key] = found
        block["sources"] = sources
    return value


def append_sources(block: dict, key, value, source: dict | None, separator: str = ""):
    """Records that `value` from `source` was appended to the text or list `block[key]`."""
    if source is None or key not in TEXT_FIELDS or key not in (block.get("sources") or {}):
        return
    sources = dict(block["sources"])
    current = list(sources[key])
    if isinstance(value, list):
        current += field_sources(value, source) or []
    elif separator == "\n":
        # The list items continue the list of the text before it, so they become items of that text
        last = current[-1]
        items = [*last.get("items", []), {"text": value, **source}]
        current[-1] = {**last, "text": last["text"] + separator + value, "items": items}
    else:
        current.append({"text": value, **source})
    sources[key] = current
    block["sources"] = sources


def part_sources(requirement: dict, key) -> dict:
    """The sources of a part of a requirement."""
    part = requirement["requirements"][key]
    if "sources" in part or not requirement.get("filepath"):
        return part.get("sources") or {}
    return with_sources(part, origin(requirement["filepath"], pointer("requirements", key))).get("sources") or {}


def join_sources(target: dict, joined: bool, part: dict, sources: dict):
    """Adds the sources of a part to the threshold or goal part it's merged into."""
    merged = target.setdefault("sources", {"description": [], "notes": []})
    description = sources.get("description") or []
    merged["description"] = (merged["description"] if joined else []) + description
    count = len(part.get("notes") or [])
    notes = sources.get("notes")
    if notes is None or len(notes) != count:
        notes = [None] * count
    merged["notes"] = merged["notes"] + notes


def escape(value) -> str:
    return str(value).replace("\\", "\\\\").replace('"', '\\"')


def nested_sources(markdown: str) -> bool:
    """Whether sources.lua needs to look below the top level of the document, which takes a while: for footnotes,
    the document history and marked list items or definitions that start with a heading."""
    if "[^" in markdown or "{.changelog" in markdown:
        return True
    return re.search(rf'{TOKEN_ATTRIBUTE}="{TOKEN} {MARKER}"\}}\n[ \t]*:::\n[ \t]*#', markdown) is not None


def marker(attributes: str) -> str:
    """The attributes for an empty div or span that sanitize.lua turns into a wrapper of the elements after it."""
    return attributes.replace(f'{TOKEN_ATTRIBUTE}="{TOKEN}"', f'{TOKEN_ATTRIBUTE}="{TOKEN} {MARKER}"')


@pass_context
def inline(context, text, attributes: str, line_start: bool = False) -> str:
    """The text with a span around it, in the read-only document. A text that could break the span has none."""
    text = "" if text is None else str(text)
    if context.get("editable") or "data-source" not in attributes or not text.strip() or UNSAFE_IN_SPAN.search(text):
        return text
    if line_start and BLOCK_START.match(text):
        return text
    return f"[{text}]{attributes}"


class _Lines:
    """What pandoc makes of the lines so far, as far as the list items of the next line depend on it."""

    def __init__(self):
        self.fence = None
        self.comment = False
        self.run = None
        self.blank = True

    def add(self, line: str):
        fence = CODE_FENCE.match(line)
        if self.fence:
            if fence and fence.group(1)[0] == self.fence[0] and len(fence.group(1)) >= len(self.fence):
                self.fence = None if not line[fence.end() :].strip() else self.fence
        elif self.comment:
            self.comment = "-->" not in line
        elif fence:
            self.fence = fence.group(1)
        elif "<!--" in line:
            self.comment = "-->" not in line[line.index("<!--") :]
        self.blank = not line.strip()
        if self.blank:
            self.run = None
        elif self.run is None:
            self.run = LIST_ITEM.match(line) or False

    def item(self, line: str, indentation: str):
        """The list item that the line starts: after a blank line, or in a list of the same kind, not in code."""
        item = LIST_ITEM.match(line)
        if not item or item.group(1) != indentation or self.fence or self.comment:
            return None
        if self.blank:
            return item
        run = self.run
        same = (
            run and run.group(1) == indentation and (run.group(3) or run.group(2)) == (item.group(3) or item.group(2))
        )
        return item if same else None


def _width(text: str) -> int:
    """The columns of a text at the start of a line, with tabs to the next stop of 4."""
    column = 0
    for character in text:
        column = (column // 4 + 1) * 4 if character == "\t" else column + 1
    return column


def mark_list_items(text: str, attributes: str, before: str = "") -> tuple[str, str] | None:
    """The list items at the start of a text, each with a marker at its start, after the text `before` (with its
    separator), and the rest of the text after the list. None if pandoc may not read the text like this, e.g. as
    it continues a paragraph, or if text after the items doesn't start after a blank line."""
    lines = _Lines()
    for line in before.split("\n")[:-1]:
        lines.add(line)
    first = LIST_ITEM.match(text)
    if not first or not lines.item(text, first.group(1)):
        return None
    result = []
    all_lines = text.split("\n")
    column = 0
    for index, line in enumerate(all_lines):
        item = lines.item(line, first.group(1))
        stripped = line.lstrip(" \t")
        if item:
            column = _width(item.group(0))
            result += [
                item.group(0) + "::: " + marker(attributes),
                " " * column + ":::",
                " " * column + line[item.end() :],
            ]
        elif not stripped or lines.fence or lines.comment or _width(line[: len(line) - len(stripped)]) >= column:
            # Blank, in code or a comment of the item, or indented like the text of the item
            result.append(line)
        elif not lines.blank and not BLOCK_START.match(line):
            # A lazy continuation of the item's paragraph
            result.append(line)
        elif lines.blank:
            while result and not result[-1].strip():
                result.pop()
            return "\n".join(result), "\n".join(all_lines[index:])
        else:
            return None
        lines.add(line)
    return "\n".join(result), ""


class Sources:
    """The functions of the template that create the attributes, for one input folder."""

    def __init__(self, input_dir: Path):
        self.input_dir = Path(input_dir).resolve()
        self._files = {}
        self._ids = itertools.count(1)
        self._open = []

    def globals(self) -> dict:
        return {
            "wrapper": self.wrapper,
            "source": self.source,
            "sources": self.sources,
            "open": self.open,
            "close": self.close,
            "marker": marker,
            "inline": inline,
            "heading": self.heading,
        }

    @pass_context
    def heading(self, context, template_inlines: int, kind: str = "-", target=None, field: str = "", braces=False):
        """The attribute of a heading in the read-only document: how many of its first inlines the template writes
        (e.g. the edit marker and the number), what it starts (`c`ategory, re`q`uirement, `p:threshold`/`p:goal`)
        and the source of the rest, its title. sources.lua turns it into the divs and the span, see docs/html.md."""
        if context.get("editable"):
            return ""
        value = None
        if target:
            attributes = self.source(target, field)
            found = re.search(r'data-source="((?:[^"\\]|\\.)*)"', attributes)
            value = found.group(1) if found else None
        mark = f'{TOKEN_ATTRIBUTE}="{TOKEN} h {template_inlines} {kind} {value or "-"}"'
        return f" {{{mark}}}" if braces else f" {mark}"

    def wrapper(self, **attributes) -> str:
        """The attributes of a wrapper, e.g. wrapper(part="goal") for data-part="goal"."""
        source = attributes.get("source")
        if source is not None:
            file, _, path = str(source).partition("#")
            attributes["source"] = self._value(origin(file, path)) if file else None
        values = [f'data-{name}="{escape(value)}"' for name, value in attributes.items() if value is not None]
        return "{" + " ".join([*values, f'{TOKEN_ATTRIBUTE}="{TOKEN}"']) + "}"

    def open(self, attributes: str, file: str | None = None) -> str:
        """The attributes for the start of a div that `close` ends: its number and the number of the div around it,
        which sanitize.lua checks. `file` is where the texts in a div without data-source come from, for problems."""
        parent = self._open[-1] if self._open else 0
        number = next(self._ids)
        self._open.append(number)
        owner = self._relative(file) if file else None
        value = f"{TOKEN} {number} {parent}" + (f" {escape(owner)}" if owner else "")
        return attributes.replace(f'{TOKEN_ATTRIBUTE}="{TOKEN}"', f'{TOKEN_ATTRIBUTE}="{value}"')

    def close(self) -> str:
        """The end of the div that `open` started last, before its closing `:::`."""
        self._open.pop()
        return ""

    def source(self, target, field: str = "") -> str:
        """The attributes for a file and a pointer, or for a field of a building block."""
        if not target or isinstance(target, str):
            return self._attributes(origin(target, field) if target else None)
        tracked = (target.get("sources") or {}).get(field) if field else None
        if tracked is None:
            return self._attributes(self._default(target, *([field] if field else [])))
        # A text of several segments has no single source
        return self._attributes(tracked[0] if len(tracked) == 1 and isinstance(target.get(field), str) else None)

    def sources(self, target: dict, field: str) -> list[tuple[str, str]]:
        """The texts of a field with their attributes: the segments of a text or the items of a list of texts."""
        value = target.get(field)
        tracked = (target.get("sources") or {}).get(field)
        if isinstance(value, list):
            if tracked is None or len(tracked) != len(value):
                tracked = [self._default(target, field, index) for index in range(len(value))]
            return [(item, self._attributes(source)) for item, source in zip(value, tracked, strict=True)]
        value = value or ""
        if tracked is None:
            return [(value, self._attributes(self._default(target, field)))]
        if len(tracked) == 1 and "items" not in tracked[0]:
            return [(value, self._attributes(tracked[0]))]
        if "\n\n".join(s["text"] for s in tracked).strip("\n") != value.strip("\n"):
            return [(value, self._attributes(None))]
        merged = []
        for segment in tracked:
            if not segment["text"].strip():
                continue
            # Texts that mix fields without a marker for each have no source rather than a wrong one
            pieces = self._with_items(segment) or [(segment["text"], None)]
            text, source = pieces[0]
            if merged and CONTINUATION.match(segment["text"].lstrip("\n")):
                # It continues the list or code block of the text before it, so its list items get markers
                items = None
                if "items" not in segment:
                    items = mark_list_items(text.lstrip("\n"), self._attributes(source), merged[-1][0] + "\n\n")
                if items is not None:
                    merged[-1] = (merged[-1][0] + "\n\n" + items[0], merged[-1][1])
                    if items[1].strip():
                        merged.append((items[1], source))
                else:
                    previous = merged[-1][1]
                    same = source and previous and self._value(source) == self._value(previous)
                    merged[-1] = (merged[-1][0] + "\n\n" + text, previous if same else None)
                merged += pieces[1:]
            else:
                merged += pieces
        return [(text, self._attributes(source)) for text, source in merged]

    def _with_items(self, segment: dict) -> list[tuple[str, dict]] | None:
        """The text of a segment with markers for the list items that a PFS appended to it, and the text after them
        as a text of its own; None if they don't match the text or pandoc may not read them as list items."""
        text = segment["text"]
        items = segment.get("items", [])
        for item in reversed(items):
            if not text.endswith("\n" + item["text"]):
                return None
            text = text[: -len(item["text"]) - 1]
        result = text
        for index, item in enumerate(items):
            marked = mark_list_items(item["text"], self._attributes(item), text + "\n")
            if marked is None or (marked[1].strip() and index < len(items) - 1):
                return None
            text += "\n" + item["text"]
            result += "\n" + marked[0]
            if marked[1].strip():
                return [(result, segment), (marked[1], item)]
        return [(result, segment)]

    def _default(self, target: dict, *keys) -> dict | None:
        return origin(target["filepath"], pointer(*keys)) if target.get("filepath") else None

    def _value(self, source: dict | None) -> str | None:
        file = self._relative(source["file"]) if source else None
        if file is None:
            return None
        return file + (f"#{source['pointer']}" if source["pointer"] else "")

    def _attributes(self, source: dict | None) -> str:
        value = self._value(source)
        values = [f'data-source="{escape(value)}"'] if value else []
        return "{" + " ".join([*values, f'{TOKEN_ATTRIBUTE}="{TOKEN}"']) + "}"

    def _relative(self, file: str) -> str | None:
        """The path of a file of the input folder relative to it, None for other files."""
        if file in self._files:
            return self._files[file]
        path = Path(file)
        try:
            path = (path if path.is_absolute() else self.input_dir / path).resolve()
            found = fix_path(path.relative_to(self.input_dir)) if path.is_file() else None
        except (OSError, ValueError):
            found = None
        # Only files that exist are remembered, as they don't disappear while a document is generated
        if found is not None:
            self._files[file] = found
        return found
