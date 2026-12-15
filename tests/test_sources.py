"""Tests for the attributes that tell where the texts of the HTML documents come from, see docs/html.md."""

import base64
import copy
import re
import shutil
import subprocess
import zipfile
from html.parser import HTMLParser

import pytest

from ceos_ard_cli import toolchain
from ceos_ard_cli.changelog import make_entries
from ceos_ard_cli.compile import read_data, render_markdown
from ceos_ard_cli.generate import generate, run_pandoc
from ceos_ard_cli.problems import Problem, content_problem
from ceos_ard_cli.utils import files, yaml
from ceos_ard_cli.utils.sources import TOKEN, TOKEN_IN_TEXT, TOKEN_VARIABLE, Sources, inline, mark_list_items, marker
from ceos_ard_cli.utils.template import read_template
from ceos_ard_cli.validate import check_content

needs_pandoc = pytest.mark.skipif(
    not (shutil.which("pandoc") and shutil.which("pandoc-crossref")), reason="needs pandoc and pandoc-crossref"
)

ATTRIBUTES = ("data-source", "data-category", "data-requirement", "data-part")
WRAPPER = f'ceos-ard="{TOKEN}"'
MARKER = f'ceos-ard="{TOKEN} r"'

CONTENT = {
    "sections/requirement-categories/general.yaml": "title: General\ndescription: Category text.\n",
    "requirements/a.yaml": (
        "id: a\ntitle: Title A\ndescription: Requirement text.\nrequirements:\n"
        "  one:\n    description: Part one.\n"
        "  two:\n    description: Part two.\n    notes:\n      - Note 1.\n      - Note 2.\n"
        "  goal:\n    description: Goal text.\n    optional: true\n"
    ),
    "requirements/b.yaml": (
        "id: b\ntitle: Title B\nrequirements:\n"
        "  image:\n    description: Base text.\n    notes:\n      - Base note.\n"
        "  goal:\n    description: '- base item'\n    optional: true\n"
    ),
    "glossary/term.yaml": "term: Term\ndescription: Definition.\n",
    "glossary/loose.yaml": "term: Loose\ndescription: |-\n  First paragraph.\n\n  Second paragraph.\n",
    "sections/introduction/intro.yaml": "title: Intro\ndescription: Intro text.\n",
    "sections/annexes/annex.yaml": "title: Annex\ndescription: Annex text.\n",
    "sections/document/status.md": "## Status\n\nStatus text.\n",
    "pfs/X/document.yaml": (
        "title: X Title\nversion: 1.0.0\ntype: Optical\napplies_to: Applies text.\nbackground: Background text.\n"
        "authors:\n  - Jane Doe\nintroduction:\n  - intro\n"
        "requirements:\n"
        "  - category:\n      ref: general\n      append:\n        description: Appended category text.\n"
        "    requirements:\n"
        "      - a\n"
        "      - ref: b\n"
        "        replace:\n          title: Replaced title\n"
        "        append:\n          requirements:\n"
        "            image:\n              description: Appended part text.\n              notes:\n"
        "                - Appended note.\n"
        "            goal:\n              description: '- appended item'\n"
        "glossary:\n  - term\n  - loose\nreferences:\nannexes:\n  - annex\nchanges:\n"
    ),
}

PFS = "pfs/X/document.yaml"
# The logo of the template, a transparent pixel
PNG = "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNkYAAAAAYAAjCB0C8AAAAASUVORK5CYII="


def write(path, content):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
    return path


def workspace(folder):
    logo = folder / "assets" / "CEOS_logo_colour_black_text_right.png"
    logo.parent.mkdir(parents=True, exist_ok=True)
    logo.write_bytes(base64.b64decode(PNG))
    for name, content in CONTENT.items():
        write(folder / name, content)
    return folder


class Elements(HTMLParser):
    """The elements with the attributes of docs/html.md: (tag, attributes, text)."""

    VOID = {"meta", "link", "br", "hr", "img", "input", "col", "source"}

    def __init__(self, html):
        super().__init__(convert_charrefs=True)
        self.stack = []
        self.found = []
        self.feed(html)

    def handle_starttag(self, tag, attrs):
        if tag not in self.VOID:
            self.stack.append((tag, dict(attrs), []))

    def handle_endtag(self, tag):
        if tag in self.VOID:
            return
        while self.stack:
            name, attrs, parts = self.stack.pop()
            text = "".join(parts)
            if self.stack:
                self.stack[-1][2].append(text)
            if any(key in attrs for key in ATTRIBUTES):
                self.found.append((name, attrs, " ".join(text.split())))
            if name == tag:
                break

    def handle_data(self, data):
        if self.stack:
            self.stack[-1][2].append(data)

    def sources(self):
        return [(tag, attrs["data-source"], text) for tag, attrs, text in self.found if "data-source" in attrs]

    def texts(self, source):
        return [text for _, value, text in self.sources() if value == source]


@pytest.fixture(scope="module")
def built(tmp_path_factory):
    folder = workspace(tmp_path_factory.mktemp("sources"))
    with pytest.MonkeyPatch.context() as patch:
        patch.setenv(toolchain.SKIP_CHECK, "1")
        generate("X", folder / "out" / "X", folder, self_contained=False, no_pdf=True)
    html = (folder / "out" / "X.html").read_text(encoding="utf-8")
    return folder, html, Elements(html)


@needs_pandoc
class TestAttributes:
    @pytest.mark.parametrize(
        ("source", "texts"),
        [
            ("sections/document/status.md", ["Status", "Status text."]),
            (f"{PFS}#/authors", ["Jane Doe"]),
            (f"{PFS}#/applies_to", ["Applies text."]),
            (f"{PFS}#/background", ["Background text."]),
            ("glossary/term.yaml#/term", ["Term"]),
            ("glossary/term.yaml#/description", ["Definition."]),
            ("sections/introduction/intro.yaml#/title", ["Intro"]),
            ("sections/introduction/intro.yaml#/description", ["Intro text."]),
            ("sections/annexes/annex.yaml#/title", ["Annex"]),
            ("sections/annexes/annex.yaml#/description", ["Annex text."]),
            ("sections/requirement-categories/general.yaml#/title", ["General"]),
            ("sections/requirement-categories/general.yaml#/description", ["Category text."]),
            ("requirements/a.yaml#/title", ["Title A"]),
            ("requirements/a.yaml#/description", ["Requirement text."]),
        ],
    )
    def test_texts_name_their_file_and_field(self, built, source, texts):
        _, _, elements = built
        assert elements.texts(source) == texts

    def test_paths_are_relative_to_the_input_folder(self, built):
        _, _, elements = built
        for _, source, _ in elements.sources():
            assert re.fullmatch(r"(sections|requirements|glossary|pfs)/[\w/.-]+(#(/[\w~.-]+)+)?", source), source

    def test_joined_parts_keep_their_own_fields(self, built):
        _, _, elements = built
        assert elements.texts("requirements/a.yaml#/requirements/one/description") == ["Part one."]
        assert elements.texts("requirements/a.yaml#/requirements/two/description") == ["Part two."]
        assert elements.texts("requirements/a.yaml#/requirements/two/notes/0") == ["Note 1."]
        assert elements.texts("requirements/a.yaml#/requirements/two/notes/1") == ["Note 2."]
        assert elements.texts("requirements/a.yaml#/requirements/goal/description") == ["Goal text."]

    def test_texts_of_the_pfs_point_into_the_pfs_document(self, built):
        _, _, elements = built
        block = f"{PFS}#/requirements/0"
        assert elements.texts(f"{block}/category/append/description") == ["Appended category text."]
        assert elements.texts(f"{block}/requirements/1/replace/title") == ["Replaced title"]
        assert elements.texts("requirements/b.yaml#/requirements/image/description") == ["Base text."]
        part = f"{block}/requirements/1/append/requirements/image"
        assert elements.texts(f"{part}/description") == ["Appended part text."]
        assert elements.texts("requirements/b.yaml#/requirements/image/notes/0") == ["Base note."]
        assert elements.texts(f"{part}/notes/0") == ["Appended note."]
        assert elements.texts("requirements/b.yaml#/title") == []

    def test_list_items_that_a_pfs_appends_point_into_the_pfs_document(self, built):
        _, html, elements = built
        appended = f"{PFS}#/requirements/0/requirements/1/append/requirements/goal/description"
        assert elements.texts("requirements/b.yaml#/requirements/goal/description") == ["base item appended item"]
        assert elements.texts(appended) == ["appended item"]
        assert re.search(rf'<li>base item</li>\s*<li><div\sdata-source="{re.escape(appended)}">', html)

    def test_categories_requirements_and_parts(self, built):
        _, html, elements = built
        structure = [
            (tag, key, attrs[key]) for tag, attrs, _ in elements.found for key in ATTRIBUTES[1:] if key in attrs
        ]
        assert sorted(structure) == [
            ("div", "data-category", "general"),
            ("div", "data-part", "goal"),
            ("div", "data-part", "goal"),
            ("div", "data-part", "threshold"),
            ("div", "data-part", "threshold"),
            ("div", "data-requirement", "general-a"),
            ("div", "data-requirement", "general-b"),
        ]
        requirement = re.search(r'<div data-requirement="general-a">.*?<div data-requirement', html, re.S).group(0)
        assert re.search(r'<h4[^>]*\sid="sec:general-a"', requirement)
        assert "Identifier:" in requirement

    def test_headings_keep_their_ids(self, built):
        _, html, _ = built
        assert "<section" not in html
        assert re.search(r'<h3[^>]*\sid="sec:general"', html)

    def test_tight_texts_stay_tight(self, built):
        _, html, _ = built
        assert re.search(r'<dd>\s*<div data-source="glossary/term.yaml#/description">\s*Definition.\s*</div>', html)
        assert re.search(r'<div data-source="glossary/loose.yaml#/description">\s*<p>First paragraph.</p>', html)
        notes = r'<li><div data-source="requirements/a.yaml#/requirements/two/notes/0">\s*Note 1.\s*</div></li>'
        assert re.search(notes, html)

    def test_internal_attributes_never_reach_the_documents(self, built):
        folder, html, _ = built
        markdown = (folder / "out" / "X.md").read_text(encoding="utf-8")
        assert TOKEN in markdown
        assert TOKEN not in html
        assert "ceos-ard=" not in html
        with zipfile.ZipFile(folder / "out" / "X.docx") as docx:
            for name in docx.namelist():
                content = docx.read(name)
                assert TOKEN.encode() not in content
                assert b"data-source" not in content

    def test_combined_documents_name_the_pfs_of_their_fields(self, tmp_path):
        folder = workspace(tmp_path)
        document = CONTENT[PFS].replace("X Title", "Y Title").replace("Applies text.", "Other text.")
        write(folder / "pfs" / "Y" / "document.yaml", document)
        data = read_data(["X", "Y"], folder)
        assert data["pfs_file"] is None
        assert data["pfs_files"] == {
            "X Title": files.fix_path((folder / PFS).resolve()),
            "Y Title": files.fix_path((folder / "pfs/Y/document.yaml").resolve()),
        }
        with pytest.MonkeyPatch.context() as patch:
            patch.setenv(toolchain.SKIP_CHECK, "1")
            generate(["X", "Y"], folder / "out" / "XY", folder, self_contained=False, no_pdf=True, no_docx=True)
        elements = Elements((folder / "out" / "XY.html").read_text(encoding="utf-8"))
        assert elements.texts("pfs/Y/document.yaml#/applies_to") == ["Y Title: Other text."]
        assert elements.texts("pfs/Y/document.yaml#/title") == ["Y Title", "Y Title"]
        assert elements.texts("pfs/Y/document.yaml#/background") == ["Background text."]


def test_the_editable_markdown_for_word_has_no_attributes(tmp_path):
    workspace(tmp_path)
    data = read_data(["X"], tmp_path, warn=False)
    editable = render_markdown(copy.deepcopy(data), True, tmp_path)
    read_only = render_markdown(data, False, tmp_path)
    assert TOKEN in read_only
    assert "ceos-ard" not in editable
    assert "data-source" not in editable
    assert "1. Note 1.\n2. Note 2.\n" in editable
    assert "Loose\n\n:   First paragraph.\n\n    Second paragraph.\n" in editable


@needs_pandoc
def test_word_documents_are_generated_without_the_token(tmp_path, monkeypatch):
    calls = []
    original = subprocess.run

    def run(cmd, *args, **kwargs):
        calls.append((cmd[cmd.index("-t") + 1], kwargs["env"].get(TOKEN_VARIABLE), "sources.lua" in " ".join(cmd)))
        return original(cmd, *args, **kwargs)

    workspace(tmp_path)
    monkeypatch.setenv(toolchain.SKIP_CHECK, "1")
    monkeypatch.setattr(subprocess, "run", run)
    generate("X", tmp_path / "out" / "X", tmp_path, self_contained=False, no_pdf=True)

    # The HTML first, so that problems are found with the sources of the texts
    assert calls == [("html", TOKEN, True), ("docx", None, False)]
    assert TOKEN in (tmp_path / "out" / "X.md").read_text(encoding="utf-8")


@needs_pandoc
def test_footnotes_and_bibliography_entries_name_their_files(tmp_path):
    write(tmp_path / "templates" / "template.html", "$body$")
    write(
        tmp_path / "out" / "doc.md",
        f"---\nnocite: '@*'\n---\n\n::: {{data-source=\"requirements/a.yaml#/description\" {WRAPPER}}}\n"
        f'Text.[^1]\n\n[^1]: Footnote.\n\n:::\n\n## References {{ceos-ard="{TOKEN} h 0 - -"}}\n\n::: {{#refs}}\n:::\n',
    )
    write(tmp_path / "out" / "doc.bib", "@misc{smith2020, title={A}}\n@misc{other, title={B}}\n")
    write(tmp_path / "references" / "smith2020.bib", "@misc{smith2020, title={A}}\n")

    run_pandoc(tmp_path / "out" / "doc", "html", tmp_path, self_contained=False)

    html = (tmp_path / "out" / "doc.html").read_text(encoding="utf-8")
    assert Elements(html).texts("requirements/a.yaml#/description") == ["Text.1", "Footnote."]
    assert re.search(r'<div id="ref-smith2020"[^>]*\sdata-source="references/smith2020.bib"', html)
    # No file has the name of the key
    assert re.search(r'<div id="ref-other"[^>]*>', html).group(0).find("data-source") == -1


@pytest.mark.skipif(not shutil.which("pandoc"), reason="needs pandoc")
class TestSafety:
    @pytest.fixture
    def folder(self, tmp_path):
        write(tmp_path / "requirements" / "a.yaml", "")
        write(tmp_path / "requirements" / "b.yaml", "")
        return tmp_path

    @pytest.mark.parametrize(
        ("markdown", "refused"),
        [
            ('::: {data-source="requirements/a.yaml"}\nx\n:::', ["data-source"]),
            ("[x]{data-part=goal}", ["data-part"]),
            ("::: {data-category=c}\nx\n:::", ["data-category"]),
            ("[x]{data-requirement=r}", ["data-requirement"]),
            ("## Title {data-source=a.yaml}", ["data-source"]),
            ('[x]{data-source=a.yaml ceos-ard="0123456789abcdef0123456789abcdef"}', ["ceos-ard", "data-source"]),
            ('[]{data-source=a.yaml ceos-ard="guess rest"}x', ["ceos-ard", "data-source"]),
            ("::: {ceos-ard=x}\nx\n:::", ["ceos-ard"]),
        ],
    )
    def test_content_cant_set_the_attributes(self, folder, markdown, refused):
        assert check_content(markdown, folder) == [f"The attribute '{name}' is not allowed" for name in refused]

    @pytest.mark.parametrize(
        "mark", ['ceos-ard="h 3 q general-a"', 'ceos-ard="0123456789abcdef h 3 q x"', f'ceos-ard="{TOKEN}x h 0 c -"']
    )
    def test_content_cant_mark_headings(self, folder, mark):
        markdown = f'::: {{data-source="requirements/a.yaml" {WRAPPER}}}\n#### Title {{#sec:x {mark}}}\n\n:::\n'
        assert check_content(markdown, folder) == ["requirements/a.yaml: The attribute 'ceos-ard' is not allowed"]

    def test_problems_in_a_title_belong_to_its_file(self, folder):
        markdown = (
            f'::: {{data-source="requirements/b.yaml" {WRAPPER}}}\nText.\n\n:::\n\n'
            f"#### <!-- edit:requirements/b.yaml -->`1.` A [x]{{style=x}} "
            f'{{#sec:x ceos-ard="{TOKEN} h 3 q requirements/a.yaml#/title"}}\n'
        )
        assert check_content(markdown, folder) == ["requirements/a.yaml: The attribute 'style' is not allowed"]

    def test_the_template_can(self, folder):
        markdown = (
            f'::: {{data-part="goal" {WRAPPER}}}\n[]{{data-source="requirements/a.yaml#/title" {MARKER}}}Title\n\n'
            f"1. ::: {{data-source=requirements/b.yaml {MARKER}}}\n   :::\n   Note.\n\n:::\n"
        )
        assert check_content(markdown, folder) == []

    def test_text_that_takes_the_template_after_it_is_refused(self, folder):
        markdown = (
            f'::: {{data-source="requirements/a.yaml#/description" {WRAPPER}}}\nText <!-- open\n\n:::\n\n'
            f'::: {{data-source="requirements/b.yaml#/description" {WRAPPER}}}\nText.\n\n:::\n\n'
            "## <!-- edit:requirements/b.yaml -->Title\n"
        )
        assert check_content(markdown, folder) == [
            "requirements/a.yaml: The text ends in an unfinished element, e.g. a comment, that takes the text after it"
        ]


@pytest.mark.skipif(not shutil.which("pandoc"), reason="needs pandoc")
class TestStructure:
    """Content with `:::` lines that don't match, which would move the texts of the template into other elements."""

    def problems(self, folder, **texts):
        workspace(folder)
        for name, (old, new) in texts.items():
            path = folder / "requirements" / f"{name}.yaml"
            path.write_text(path.read_text(encoding="utf-8").replace(old, new), encoding="utf-8")
        data = read_data(["X"], folder, warn=False)
        return check_content(render_markdown(data, False, folder), folder)

    def test_a_div_that_isnt_ended(self, tmp_path):
        problems = self.problems(tmp_path, a=("Part one.", "|-\n      Part one.\n\n      ::: x\n\n      More."))
        assert problems == ["requirements/a.yaml: The text has a div (:::) that it doesn't end"]

    def test_an_end_without_a_div(self, tmp_path):
        problems = self.problems(tmp_path, a=("Part one.", "|-\n      Part one.\n\n      :::\n\n      More."))
        assert problems == ["requirements/a.yaml: The text has a ::: that ends a div that it didn't start"]

    def test_a_div_that_another_text_ends(self, tmp_path):
        problems = self.problems(
            tmp_path,
            a=("Part one.", "|-\n      Part one.\n\n      ::: x"),
            b=("Base text.", "|-\n      Base text.\n\n      :::"),
        )
        assert problems == ["requirements/a.yaml: The text has a div (:::) that it doesn't end"]

    def test_divs_that_match(self, tmp_path):
        assert (
            self.problems(tmp_path, a=("Part one.", "|-\n      Part one.\n\n      ::: {.note}\n      x\n      :::"))
            == []
        )

    def test_a_div_that_starts_after_an_end_without_a_div(self, tmp_path):
        problems = self.problems(
            tmp_path, a=("Part one.", "|-\n      Part one.\n\n      :::\n\n      ::: {.x}\n      y")
        )
        assert problems == ["requirements/a.yaml: The text has a ::: that ends a div that it didn't start"]

    def test_an_end_in_a_note_is_text_as_without_the_attributes(self, tmp_path):
        assert self.problems(tmp_path, a=("- Note 1.", "- |-\n        Note 1.\n        :::")) == []

    @pytest.mark.parametrize("boundary", ["# Heading", "---", "&#12;"])
    def test_an_end_with_more_text_before_a_div(self, tmp_path, boundary):
        text = f"|-\n      Part one.\n\n      :::\n\n      {boundary}\n\n      More\n\n      ::: {{.x}}\n      Y"
        assert self.problems(tmp_path, a=("Part one.", text)) == [
            "requirements/a.yaml: The text has a ::: that ends a div that it didn't start"
        ]

    @pytest.mark.parametrize("title", ['A "quoted" title', "A back\\\\slash\\\\"])
    def test_titles_with_characters_of_attributes(self, tmp_path, title):
        assert self.problems(tmp_path, a=("title: Title A", f"title: '{title}'")) == []

    @pytest.mark.parametrize(
        ("text", "message"),
        [
            ("Data.\n\n  ::: {.x}\n  more", "The text has a div (:::) that it doesn't end"),
            ("Data.\n\n  :::\n\n  more", "The text has a ::: that ends a div that it didn't start"),
        ],
    )
    def test_applies_to(self, tmp_path, text, message):
        workspace(tmp_path)
        document = tmp_path / PFS
        document.write_text(
            document.read_text(encoding="utf-8").replace("applies_to: Applies text.", f"applies_to: |-\n  {text}"),
            encoding="utf-8",
        )
        data = read_data(["X"], tmp_path, warn=False)
        assert check_content(render_markdown(data, False, tmp_path), tmp_path) == [f"{PFS}: {message}"]

    def test_the_token_in_a_text_is_refused(self, tmp_path):
        # Found in the document that pandoc writes, not by a filter, which would take longer
        markdown = f'::: {{data-source="a.yaml" {WRAPPER}}}\nText with {TOKEN}.\n\n:::\n'
        assert check_content(markdown, tmp_path) == [TOKEN_IN_TEXT]

    @needs_pandoc
    def test_the_token_in_the_html_is_refused(self, tmp_path):
        write(tmp_path / "out" / "doc.md", f'::: {{data-source="a.yaml" {WRAPPER}}}\nText with {TOKEN}.\n\n:::\n')
        write(tmp_path / "out" / "doc.bib", "")
        with pytest.raises(ValueError, match="html file failed: The text ends in an unfinished element"):
            run_pandoc(tmp_path / "out" / "doc", "html", tmp_path, self_contained=False)

    def test_problems_in_appended_list_items_belong_to_the_pfs(self, tmp_path):
        workspace(tmp_path)
        document = tmp_path / PFS
        document.write_text(
            document.read_text(encoding="utf-8").replace("'- appended item'", "'- [x](htps://x)'"), encoding="utf-8"
        )
        data = read_data(["X"], tmp_path, warn=False)
        assert check_content(render_markdown(data, False, tmp_path), tmp_path) == [
            f"{PFS}: Links must use one of the schemes http, https, mailto, ftp, ftps, sftp, s3, found 'htps://x'"
        ]


def block(*lines, indentation=16):
    """A YAML block scalar of the lines, at the indentation of the appended descriptions in CONTENT."""
    return "|-" + "".join("\n" + (" " * indentation + line if line else "") for line in lines)


@needs_pandoc
class TestAppendedListItems:
    """List items that a PFS appends with a single line break, see deep_append."""

    def build(self, folder, old, new):
        workspace(folder)
        document = folder / PFS
        document.write_text(document.read_text(encoding="utf-8").replace(old, new), encoding="utf-8")
        with pytest.MonkeyPatch.context() as patch:
            patch.setenv(toolchain.SKIP_CHECK, "1")
            generate("X", folder / "out" / "X", folder, self_contained=False, no_pdf=True)
        html = (folder / "out" / "X.html").read_text(encoding="utf-8")
        assert "ceos-ard=" not in html
        with zipfile.ZipFile(folder / "out" / "X.docx") as docx:
            assert TOKEN.encode() not in docx.read("word/document.xml")
        return html, Elements(html)

    def test_a_category_text_without_a_source_keeps_the_structure(self, tmp_path):
        appended = "|2-\n              indented code\n\n          # A heading\n\n          More."
        html, elements = self.build(tmp_path, "description: Appended category text.", f"description: {appended}")
        category = next(text for _, attrs, text in elements.found if attrs.get("data-category") == "general")
        assert "A heading More." in category and "Title A" in category and "Replaced title" in category

    @pytest.mark.parametrize(
        ("appended", "inside"),
        [
            # A text without a source, with a line and a heading, which aren't the template's
            (block("- added", "", "---", "", "Text after the line."), "Text after the line."),
            (block("- added", "", "# A heading", "", "More."), "A heading More."),
            # A div of the content in a text without a source
            (block("- added", "", "::: {.note}", "A div.", ":::"), "A div."),
        ],
    )
    def test_texts_without_a_source_keep_the_structure(self, tmp_path, appended, inside):
        html, elements = self.build(tmp_path, "description: Appended part text.", f"description: {appended}")
        requirement = next(text for _, attrs, text in elements.found if attrs.get("data-requirement") == "general-b")
        threshold = requirement.split("Goal requirements:")[0]
        assert inside in threshold
        assert "Goal requirements:" in requirement
        category = next(text for _, attrs, text in elements.found if attrs.get("data-category") == "general")
        assert "Title A" in category and "Replaced title" in category
        assert elements.texts("requirements/b.yaml#/requirements/image/description") == []

    @pytest.mark.parametrize("marker", ["-", "*"])
    def test_that_continue_a_paragraph_mix_the_texts_without_a_source(self, tmp_path, marker):
        html, elements = self.build(tmp_path, "description: Appended part text.", f"description: '{marker} added'")
        assert f"<p>Base text. {marker} added</p>" in html
        assert elements.texts("requirements/b.yaml#/requirements/image/description") == []
        assert "Base text." not in " ".join(text for _, _, text in elements.sources())

    def test_with_text_after_them(self, tmp_path):
        appended = f"{PFS}#/requirements/0/requirements/1/append/requirements/goal/description"
        html, elements = self.build(
            tmp_path,
            "description: '- appended item'",
            "description: |-\n                - appended item\n\n                ```\n                - in code\n"
            "                ```",
        )
        assert elements.texts(appended) == ["appended item", "- in code"]
        assert re.search(r"<pre><code>- in code</code></pre>", html)


@needs_pandoc
def test_lists_of_joined_parts_with_code(tmp_path):
    workspace(tmp_path)
    path = tmp_path / "requirements" / "a.yaml"
    path.write_text(
        path.read_text(encoding="utf-8")
        .replace("Part one.", "'- first item'")
        .replace("Part two.", "|-\n      - second item\n\n      ```\n      - in code\n      ```"),
        encoding="utf-8",
    )
    with pytest.MonkeyPatch.context() as patch:
        patch.setenv(toolchain.SKIP_CHECK, "1")
        generate("X", tmp_path / "out" / "X", tmp_path, self_contained=False, no_pdf=True, no_docx=True)
    html = (tmp_path / "out" / "X.html").read_text(encoding="utf-8")
    elements = Elements(html)
    assert "ceos-ard=" not in html
    assert elements.texts("requirements/a.yaml#/requirements/one/description") == ["first item second item"]
    assert elements.texts("requirements/a.yaml#/requirements/two/description") == ["second item", "- in code"]


@needs_pandoc
def test_bibliography_entries_have_no_source_without_wrappers(tmp_path):
    write(tmp_path / "templates" / "template.html", "$body$")
    write(tmp_path / "out" / "doc.md", "---\nnocite: '@*'\n---\n\n::: {#refs}\n:::\n")
    write(tmp_path / "out" / "doc.bib", "@misc{smith2020, title={A}}\n")

    run_pandoc(tmp_path / "out" / "doc", "html", tmp_path, self_contained=False)

    html = (tmp_path / "out" / "doc.html").read_text(encoding="utf-8")
    assert 'id="ref-smith2020"' in html
    assert "data-source" not in html


@pytest.mark.skipif(not shutil.which("pandoc"), reason="needs pandoc")
class TestProblems:
    @pytest.fixture
    def folder(self, tmp_path):
        write(tmp_path / "requirements" / "a.yaml", "")
        write(tmp_path / "requirements" / "b.yaml", "")
        return tmp_path

    def wrapped(self, content):
        return (
            "<!-- edit:requirements/b.yaml -->\n\n[t]{style=t}\n\n"
            f'::: {{data-source="requirements/a.yaml#/description" {WRAPPER}}}\n{content}\n\n:::\n'
        )

    def test_belong_to_the_file_of_the_innermost_wrapper(self, folder):
        markdown = (
            f"::: {{data-part=goal {WRAPPER}}}\n"
            f"::: {{data-source=requirements/a.yaml#/description {WRAPPER}}}\n[x]{{style=x}} [y](htps://y)\n\n:::\n\n"
            f"1. ::: {{data-source=requirements/b.yaml#/notes/0 {MARKER}}}\n   :::\n   [z]{{lang=z}}\n\n:::\n"
        )
        assert check_content(markdown, folder) == [
            "requirements/a.yaml: The attribute 'style' is not allowed",
            "requirements/b.yaml: The attribute 'lang' is not allowed",
            "requirements/a.yaml: Links must use one of the schemes http, https, mailto, ftp, ftps, sftp, s3, "
            "found 'htps://y'",
        ]

    def test_outside_of_wrappers_belong_to_the_templates_of_the_workspace(self, folder):
        write(folder / "templates" / "template.md", "# Template\n")
        assert check_content(self.wrapped("[x]{style=x}"), folder) == [
            "templates/template.md: The attribute 'style' is not allowed",
            "requirements/a.yaml: The attribute 'style' is not allowed",
        ]

    def test_outside_of_wrappers_belong_to_the_pfs_with_the_built_in_template(self, folder):
        assert check_content(self.wrapped("[x]{style=x}"), folder) == [
            "The attribute 'style' is not allowed",
            "requirements/a.yaml: The attribute 'style' is not allowed",
        ]

    def test_templates_without_wrappers_use_the_edit_markers(self, folder):
        write(folder / "templates" / "template.md", "# Template\n")
        markdown = (
            "<!-- edit:requirements/b.yaml -->\n\n[t]{style=t}\n\n::: {data-source=requirements/a.yaml}\nx\n:::\n"
        )
        assert check_content(markdown, folder) == [
            "requirements/b.yaml: The attribute 'style' is not allowed",
            "requirements/b.yaml: The attribute 'data-source' is not allowed",
        ]

    def test_name_the_template_file(self, folder):
        write(folder / "templates" / "template.md", "# Template\n")
        assert content_problem("templates/template.md: Broken", folder, "X") == Problem(
            file="templates/template.md", message="Broken"
        )


class TestHelpers:
    def test_wrapper_escapes_its_values(self, tmp_path):
        assert Sources(tmp_path).wrapper(part='a"b\\c') == f'{{data-part="a\\"b\\\\c" {WRAPPER}}}'

    def test_files_outside_of_the_input_folder_have_no_source(self, tmp_path):
        write(tmp_path / "outside.yaml", "")
        write(tmp_path / "in" / "a.yaml", "")
        sources = Sources(tmp_path / "in")
        assert sources.source("a.yaml", "/title") == f'{{data-source="a.yaml#/title" {WRAPPER}}}'
        assert sources.source(str(tmp_path / "outside.yaml"), "/title") == f"{{{WRAPPER}}}"
        assert sources.source("missing.yaml") == f"{{{WRAPPER}}}"
        assert sources.wrapper(source="a.yaml#/title") == f'{{data-source="a.yaml#/title" {WRAPPER}}}'
        assert sources.wrapper(source="../outside.yaml#/title") == f"{{{WRAPPER}}}"
        assert sources.wrapper(source="missing.yaml", part="goal") == f'{{data-part="goal" {WRAPPER}}}'

    def test_open_and_close_number_the_wrappers(self, tmp_path):
        sources = Sources(tmp_path)
        write(tmp_path / "pfs.yaml", "")
        outer = sources.open(sources.wrapper(part="goal"))
        inner = sources.open(sources.wrapper(), "pfs.yaml")
        number = re.search(rf'ceos-ard="{TOKEN} (\d+) 0"', outer).group(1)
        assert inner == f'{{ceos-ard="{TOKEN} {int(number) + 1} {number} pfs.yaml"}}'
        assert sources.close() == ""
        assert sources.close() == ""
        assert sources.open(sources.wrapper()) == f'{{ceos-ard="{TOKEN} {int(number) + 2} 0"}}'
        sources.close()

    def test_list_items_get_markers_at_the_indentation_of_their_text(self):
        attributes = f'{{data-source="a.yaml" {WRAPPER}}}'
        marked = f'{{data-source="a.yaml" {MARKER}}}'
        assert mark_list_items("-\tOne\n-\tTwo\n    - nested", attributes) == (
            f"-\t::: {marked}\n    :::\n    One\n-\t::: {marked}\n    :::\n    Two\n    - nested",
            "",
        )
        assert mark_list_items("10.  Ten", attributes) == (f"10.  ::: {marked}\n     :::\n     Ten", "")
        assert mark_list_items("Not a list", attributes) is None

    @pytest.mark.parametrize(
        ("before", "text", "expected"),
        [
            # A paragraph continues on the line of the item
            ("Base text.\n", "- added", None),
            ("Base text.\n", "* added", None),
            # The list of the text before it continues
            ("- base\n", "- added", ("- ::: {m}\n  :::\n  added", "")),
            ("Text:\n\n- base\n", "- added", ("- ::: {m}\n  :::\n  added", "")),
            ("1. base\n", "- added", None),
            # Code and comments
            ("```\n", "- added", None),
            ("<!-- a\n", "- added", None),
            (
                "- base\n",
                "- added\n\n  ```\n  - in code\n  ```",
                ("- ::: {m}\n  :::\n  added\n\n  ```\n  - in code\n  ```", ""),
            ),
            # Text after the items
            ("- base\n", "- added\n\n```\n- in code\n```", ("- ::: {m}\n  :::\n  added", "```\n- in code\n```")),
            ("- base\n", "- added\nlazy text", ("- ::: {m}\n  :::\n  added\nlazy text", "")),
            ("- base\n", "- added\n1. other list", None),
            ("", "- one\n\nText.\n\n- two", ("- ::: {m}\n  :::\n  one", "Text.\n\n- two")),
        ],
    )
    def test_list_items_get_markers_only_where_pandoc_reads_them_as_list_items(self, before, text, expected):
        attributes = f'{{data-source="a.yaml" {WRAPPER}}}'
        marked = mark_list_items(text, attributes, before)
        if marked is not None:
            marked = tuple(part.replace(f'{{data-source="a.yaml" {MARKER}}}', "{m}") for part in marked)
        assert marked == expected

    @pytest.mark.parametrize(
        ("text", "line_start", "marked"),
        [
            ("Title", False, True),
            ("- Title", False, True),
            ("- Item", True, False),
            ("1. Item", True, False),
            ("```code", True, False),
            ("# Heading", True, False),
            ("Text *with* emphasis", True, True),
            ("Text [with] brackets", False, False),
            ("A `code` title", False, False),
            ("Cost < $5", False, False),
            ("^note", False, False),
            ("", False, False),
        ],
    )
    def test_inline_spans_text_unless_it_could_break_the_span(self, text, line_start, marked):
        attributes = f'{{data-source="a.yaml" {WRAPPER}}}'
        expected = f"[{text}]{attributes}" if marked else text
        assert inline({}, text, attributes, line_start) == expected
        assert inline({"editable": True}, text, attributes, line_start) == text
        assert inline({}, text, f"{{{WRAPPER}}}", line_start) == text
        assert marker(attributes) == f'{{data-source="a.yaml" {MARKER}}}'

    def test_segments_that_continue_a_list_stay_in_its_element_with_their_own_items(self, tmp_path):
        for name in ("a.yaml", "b.yaml", "c.yaml"):
            write(tmp_path / name, "")
        segments = [
            {"text": "First.", "file": "a.yaml", "pointer": "/one"},
            {"text": "1. continued", "file": "b.yaml", "pointer": "/two"},
            {"text": "", "file": "b.yaml", "pointer": "/three"},
            {"text": "    code", "file": "b.yaml", "pointer": "/four"},
            {"text": "Last.", "file": "c.yaml", "pointer": "/five"},
        ]
        part = {"description": "First.\n\n1. continued\n\n\n\n    code\n\nLast.", "sources": {"description": segments}}
        item = f'{{data-source="b.yaml#/two" {MARKER}}}'
        assert Sources(tmp_path).sources(part, "description") == [
            (f"First.\n\n1. ::: {item}\n   :::\n   continued\n\n    code", f"{{{WRAPPER}}}"),
            ("Last.", f'{{data-source="c.yaml#/five" {WRAPPER}}}'),
        ]

    def test_appended_list_items_have_their_own_source(self, tmp_path):
        write(tmp_path / "a.yaml", "")
        write(tmp_path / "pfs.yaml", "")
        segment = {
            "text": "- base\n- added",
            "file": "a.yaml",
            "pointer": "/a",
            "items": [{"text": "- added", "file": "pfs.yaml", "pointer": "/append/a"}],
        }
        part = {"description": "- base\n- added", "sources": {"description": [segment]}}
        item = f'{{data-source="pfs.yaml#/append/a" {MARKER}}}'
        assert Sources(tmp_path).sources(part, "description") == [
            (f"- base\n- ::: {item}\n  :::\n  added", f'{{data-source="a.yaml#/a" {WRAPPER}}}')
        ]
        segment["items"][0]["text"] = "- changed"
        assert Sources(tmp_path).sources(part, "description") == [("- base\n- added", f"{{{WRAPPER}}}")]

    def test_texts_that_dont_match_their_segments_have_no_source(self, tmp_path):
        write(tmp_path / "a.yaml", "")
        segments = [
            {"text": "One.", "file": "a.yaml", "pointer": "/a"},
            {"text": "Two.", "file": "a.yaml", "pointer": "/b"},
        ]
        part = {"description": "Changed.", "sources": {"description": segments}}
        assert Sources(tmp_path).sources(part, "description") == [("Changed.", f"{{{WRAPPER}}}")]

    def test_changes_know_their_position(self):
        class History:
            def merge_commits(self, filepath, changes):
                return [None] * len(changes)

        changes = ["not a change", {"date": "2024-01-01", "change": "Changed."}]
        entries = make_entries(changes, {"filepath": "requirements/a.yaml"}, History())
        assert [(entry["index"], entry["change"]) for entry in entries] == [(1, "Changed.")]


@pytest.fixture(autouse=True)
def empty_caches():
    yaml.YAML_CACHE.clear()
    files.FILE_CACHE.clear()


@needs_pandoc
def test_document_history_names_the_changes(tmp_path):
    workspace(tmp_path)
    block = {"kind": "Requirement", "title": "Title A", "filepath": "requirements/a.yaml", "anchor": "#sec:a"}
    row = {"block": block, "changes": [{"change": "Changed.", "index": 2, "block": block}], "level": "minor"}
    version = {
        "version": "1.0.0",
        "released": True,
        "date": "2024-01-01",
        "initial": False,
        "level": "minor",
        "editors": [],
        "entries": [row["changes"][0]],
        "omitted": 0,
        "rows": [row],
    }
    changelog = {"versions": [version], "patch_changes": True, "truncated": False}
    context = {
        "id": "X",
        "title": "X",
        "type": "Optical",
        "version": "1.0.0",
        "stable": True,
        "combined": False,
        "editable": False,
        "authors": "",
        "applies_to": "",
        "background": "",
        "glossary": [],
        "requirements": [],
        "introduction": [],
        "annexes": [],
        "changelog": changelog,
        "pfs_file": None,
        "pfs_files": {},
        "document": {"draft": None, "status": None, "definition": None, "introduction": None},
    }
    write(tmp_path / "out" / "doc.md", read_template(tmp_path).render(**context))
    write(tmp_path / "out" / "doc.bib", "")
    run_pandoc(tmp_path / "out" / "doc", "html", tmp_path, self_contained=False)

    html = (tmp_path / "out" / "doc.html").read_text(encoding="utf-8")
    elements = Elements(html)
    assert elements.texts("requirements/a.yaml#/changes/2/change") == ["Changed."]
    assert elements.texts("requirements/a.yaml#/title") == ["Title A"]
    assert re.search(r'<table class="changelog"', html)
