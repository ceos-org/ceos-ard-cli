# Sources in the HTML

The HTML document tells tools where each part of its text comes from, e.g. the CEOS-ARD Editor for comments
and editing, or the CEOS-ARD Assessor for cutting out requirements. The information is in attributes of
`div` and `span` elements that the template puts around the content. These elements have no styling and
add no paragraphs, so the document looks the same with and without them. Word documents don't contain them
(the CLI generates them from Markdown without them), and PDFs are printed from the HTML.

## Attributes

| Attribute | On | Value |
| --- | --- | --- |
| `data-source` | Every content of a building block | The file and the field the content comes from, see below. |
| `data-category` | A requirement category, from its heading to its last requirement | The id of the category, which is also its anchor `#sec:<id>`, e.g. `meta`. |
| `data-requirement` | A requirement, from its heading to its last part | The identifier shown under its title (`Identifier:`), which is also its anchor `#sec:<identifier>`, e.g. `meta-memare-optical`. |
| `data-part` | The threshold or the goal part of a requirement, from its heading to its last note | `threshold` or `goal` |

### `data-source`

`<file>` or `<file>#<pointer>`:

- `<file>` is relative to the workspace (the input folder), with `/` and without a leading `/`,
  e.g. `requirements/metadata/time.yaml`. Only files that exist in the workspace are named.
- `<pointer>` is a [JSON Pointer](https://www.rfc-editor.org/rfc/rfc6901) into the YAML of the file,
  e.g. `/requirements/threshold/description` or `/requirements/threshold/notes/0`. It isn't URL-encoded.
  Without a pointer, the content is the whole file, e.g. for the Markdown files in `sections/document`.

The innermost element with `data-source` is where a text comes from. Text outside of all of them is
written by the template, e.g. headings like "Threshold requirements:".

| Building block | `data-source` |
| --- | --- |
| Requirement | `#/title`, `#/description`, and for each of its parts (e.g. `threshold`, or the key of a part that is merged into the threshold or the goal) `#/requirements/<part>/description` and `#/requirements/<part>/notes/<index>` |
| Requirement category, introduction, annex | `#/title`, `#/description` |
| Glossary term | `#/term`, `#/description` |
| PFS document (`pfs/<PFS>/document.yaml`) | `#/applies_to`, `#/background`, `#/authors`, in combined documents also `#/title` for the name of a PFS |
| Document section (`sections/document/<id>.md`) | The file, for its heading and its text |
| Entry of the bibliography (`references/<key>.bib`) | The file, on the `div` of the entry (`id="ref-<key>"`), if a file has the name of the key |
| Document history | `#/changes/<index>/change` of the building block a change belongs to, and `#/title` (`#/term` for glossary terms) for the name of the building block |

- A requirement shows its parts as threshold and goal. Each part's description and notes have their own
  element. A part's description that starts like a list item or with indentation would continue the list
  or the code block of the part before it, so it stays in the element of that part: its list items get
  elements with their own `data-source` in their `li`, see the list items that a PFS appends below. Text
  indented like code has no `data-source` of its own, so the element around both has none.
- Footnotes, which are listed at the end of the document, get a `span` in each of their paragraphs with the
  `data-source` of the text that has the footnote.
- Titles and terms have a `span`, texts a `div`. The `div` of a note is in its `li`, the `div` of the
  description of a glossary term is in its `dd`. The `span` of a title in a heading is after the heading's
  edit marker and number.

Content that a PFS adds to or replaces in a building block (`append` and `replace` in its `document.yaml`)
points into the PFS document, e.g. `pfs/SR/document.yaml#/requirements/2/requirements/0/append/requirements/goal/description`
or `pfs/AR/document.yaml#/requirements/0/category/append/description`:

- A replaced text or list points to its field under `replace`.
- An appended text is a separate element, unless it starts with `- ` or `* `: then the CLI adds it with a
  line break instead of a blank line. Where pandoc reads its list items as items of the list that the text
  before it ends with, they stay in that text's element, and each of them has an element with the
  `data-source` of the appended text in its `li`, e.g.
  `<li><div data-source="pfs/INSAR/document.yaml#/requirements/3/requirements/1/append/requirements/goal/description">...</div></li>`.
  Text after the items that starts after a blank line is an element of its own with that `data-source`.
- Otherwise, e.g. if the text before ends with a paragraph that the appended text continues, the element
  with both texts has no `data-source`.
- An appended note points to its item under `append`, e.g. `.../append/requirements/image/notes/0`.

### What has no `data-source`

- The texts of the template, e.g. "Threshold requirements:", "Identifier:", "As threshold.", "Not required.",
  "Notes:" and the numbers of the sections.
- The title, type, version and id of the PFS in the title and the "Description" section: the CLI changes
  them (e.g. `-draft`) or takes them from its options.
- The PFS names in "Applies to:" of the requirements of combined documents, and the "Applies to:" text of
  a combined document if all PFS have the same text.
- The "Applies to:" text of a PFS after its first paragraph, as the first paragraph continues the paragraph
  of "Applies to:". This text and a glossary term have no `span` if they start like a block, e.g. a list item.
- Terms, the names of the PFS and the titles in the document history, and the "Applies to:" text with a
  character that could end their `span` early or make pandoc read it as something else: `[`, `]`, `` ` ``,
  `\`, `<`, `>`, `{`, `}`, `$`, `@` or a `^` at the start. Titles in headings always have their `span`.
- The editors and the levels in the document history, which are collected from several building blocks.
- The table of contents, which repeats the headings.

## Examples

```html
<div data-category="meta">
  <h3 id="sec:meta"><!-- edit:... --><code>1.</code> <span data-source="sections/requirement-categories/general-metadata.yaml#/title">General Metadata</span></h3>
  <div data-source="sections/requirement-categories/general-metadata.yaml#/description">...</div>
  <div data-requirement="meta-memare-optical">
    <h4 id="sec:meta-memare-optical"><!-- edit:... --><code>1.2.</code> <span data-source="requirements/metadata/machine-readability-optical.yaml#/title">Metadata Machine Readability</span></h4>
    <p>Identifier: <code>meta-memare-optical</code></p>
    <div data-part="threshold">
      <h5>Threshold requirements:</h5>
      <div data-source="requirements/metadata/machine-readability-optical.yaml#/requirements/threshold/description">...</div>
      <ol>
        <li><div data-source="requirements/metadata/machine-readability-optical.yaml#/requirements/threshold/notes/0">...</div></li>
      </ol>
    </div>
    <div data-part="goal">...</div>
  </div>
</div>
```

The exact structure around the attributes isn't fixed. Use the attributes, e.g. with
`element.closest('[data-source]')` or `querySelector('[data-requirement="..."] [data-part="goal"]')`.

## Safety

Only the template can set these attributes. Content that contains them, e.g. `::: {data-source="..."}`
in a description, is refused like other attributes. The CLI checks this with a random token per run
that the content can't know (see `sanitize.lua`), and removes the token from the documents.
The divs with `data-category`, `data-requirement` and `data-part` and the spans of the titles in headings
aren't in the Markdown: the template marks its headings, and the last filter (`sources.lua`) creates them,
so that the other filters don't take longer. Such a div goes from its heading to the next heading of the
same or a higher level, the line between two requirements or a page break. The template marks all its
headings, and the content is in its divs, also a text without `data-source`, which becomes part of the
div around it only after the divs are created. A mark on a heading of the content is refused like other
attributes, and so is a heading without mark, a line that isn't followed by a requirement and a page break
that isn't followed by a heading or the table of contents at the top level of the document ("The text has
a ::: that ends a div that it didn't start"): content that a `:::` ended too early can't end such a div.

The template numbers the divs around the texts and gives each of them the number of the div around it.
Content with `:::` lines that don't match, which would move the following texts into other elements, is
refused: a div that the content doesn't end ("The text has a div (:::) that it doesn't end") or a `:::`
that ends one of the template's divs ("The text has a ::: that ends a div that it didn't start"), also if
the content starts a div right after it. The "Applies to:" text of a PFS is in such a div, without
attributes. The problem names the file of the content where this can be determined, otherwise the
template. Content that takes the text of the template after it into one of its elements, e.g. an HTML
comment that isn't closed, is refused, as is the token anywhere in the HTML document.

Limits: content that ends its text with `:::` and then has more paragraphs, lists or tables before it starts
a div isn't refused; these have no `data-source`. A div that the content doesn't end in the last text of
the document takes no text of the template, so it isn't refused either.

## Templates

The built-in `template.md` creates the attributes with these functions:

- `source(block, field)` for a field of a building block, `source(path, pointer)` for a file.
- `sources(block, field)`: the texts of a field with their attributes, e.g. the parts of a merged description or the notes.
- `wrapper(source="<file>#<pointer>")` for the attributes of a file and a pointer, which it checks like `source`.
- `heading(inlines, kind, block, field)` for the mark at the end of a heading's attributes (`braces=true` for
  a heading without attributes): how many of its first inlines the template writes (e.g. 3 for the edit
  marker, the number and the space after it), what it starts (`"c"` for a requirement category, `"q"` for a
  requirement, `"p:threshold"` or `"p:goal"` for a part, `"-"` for nothing) and the source of its title.
  Each heading of such a template needs a mark, e.g. `heading(0, "-", braces=true)` without a title source.
- `open(attributes)` for the start of a div (`::: ~{ open(...) }~`) and `close()` in front of its `:::`, which number
  the div, see [Safety](#safety). `open(attributes, file)` names the file of the texts in a div without `data-source`.
- `inline(text, attributes)` for a `span` around a title, `marker(attributes)` for a `div` around the rest of a
  list item or definition (`::: {...}` and `:::` before the text), which keeps pandoc from adding paragraphs.

The attributes are only in the read-only document (`editable` is false); the editable one is only used for Word.
Templates of a workspace that don't use them get documents without the attributes, also on the entries of
the bibliography, and the CLI checks them as before.

## Compatibility

- Documents of older CLI versions have none of these attributes. Tools fall back to the `<!-- edit:... -->`
  markers, which stay as they are.
- New attributes may be added. Tools ignore attributes and values they don't know.
