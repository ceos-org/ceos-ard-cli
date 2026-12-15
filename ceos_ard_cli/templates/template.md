---
title: >-
  CEOS-ARD - ~{ type }~ - ~{ title }~ - Version ~{ version }~
lang: en
format:
  - markdown # markdown_mmd doesn't support citations, so we use pandoc's markdown and add extentions
  - definition_lists # for the glossaty
  - yaml_metadata_block # for the header that lists title and langugage in markdown
  - blank_before_header # allow headers without a preceding blank link, often an issue with jinja
  - lists_without_preceding_blankline # allow lists without a preceding blank line, often done wrong by authors
  - autolink_bare_uris # link URIs automatically
  - backtick_code_blocks # backtick code blocks as in GitHub for example
  - pipe_tables # tables
  - table_captions # table captions
  - strikeout # strikeout text with ~...~
link-citations: true
linkReferences: true
tblPrefix:
  - Table
  - Tables
eqnPrefix: Eq.
figPrefix:
  - Figure
  - Figures
lstPrefix:
  - Listing
  - Listings
secPrefixTemplate: $$i$$
# we want to include all citations regardless of usage, see https://pandoc.org/MANUAL.html#including-uncited-items-in-the-bibliography
nocite: |
  @*
---
~# The texts of the content, with attributes that tell where they come from, see docs/html.md of the CLI.
   Only the read-only document has them, the editable one is for Word, which doesn't use them. #~
~( macro fenced(text, attributes) )~
~(   if text | trim and editable )~
~{ text | rstrip }~

~(   elif text | trim )~
::: ~{ open(attributes) }~
~{ text | rstrip }~

~{ close() }~:::

~(   endif )~
~( endmacro )~
~( macro texts(target, field) )~
~(   if editable )~
~{     fenced(target[field], "") }~
~(   else )~
~(     for text, attributes in sources(target, field) )~
~{       fenced(text, attributes) }~
~(     endfor )~
~(   endif )~
~( endmacro )~

![](assets/CEOS_logo_colour_black_text_right.png)

# ~( if not combined )~<!-- edit:pfs/~{ id }~/document.yaml -->~( endif )~CEOS-ARD - ~{ type }~ - ~{ title }~~{ heading(0, "-", braces=true) }~

&nbsp;

~( if not stable and document.draft )~
## <!-- edit:~{ document.draft.filepath }~ -->~{ document.draft.title }~~{ heading(1, "-", document.draft, braces=true) }~

~{ fenced(document.draft.description, source(document.draft)) }~
~( endif )~
## ~( if document.status )~<!-- edit:~{ document.status.filepath }~ -->~{ document.status.title }~~{ heading(1, "-", document.status, braces=true) }~~( else )~Document Status~{ heading(0, "-", braces=true) }~~( endif )~


Product Family Specification, ~{ type }~, ~{ title }~

~( if document.status )~
~{ fenced(document.status.description, source(document.status)) }~
~( endif )~

## ~( if not combined )~<!-- edit:pfs/~{ id }~/document.yaml#/authors -->~( endif )~Contributing Authors~{ heading(0, "-", braces=true) }~

~( if combined )~
See the authors list in the separate PFS documents.
~( else )~
~{ fenced(authors, source(pfs_file, "/authors")) }~
~( endif )~

&#12;

::: {#toc}
:::

&#12;

~( if document.definition )~
## <!-- edit:~{ document.definition.filepath }~ -->~{ document.definition.title }~~{ heading(1, "-", document.definition, braces=true) }~

~{ fenced(document.definition.description, source(document.definition)) }~
~( endif )~
## ~( if not combined )~<!-- edit:pfs/~{ id }~/document.yaml -->~( endif )~Description~{ heading(0, "-", braces=true) }~

**Product Family Specification:**
~{type}~, ~{ title }~ (~{ id }~)

**Version:**
~{ version }~

~( if applies_to )~
~(   if not editable )~
~# Without attributes, so that sanitize.lua checks the `:::` lines in the text #~
::: ~{ open(wrapper(), pfs_file) }~
~(   endif )~
**Applies to:**
~(   if combined and applies_to is mapping )~

~(     for key, value in applies_to.items() )~
~(       if editable )~
- **~{ key }~**: ~{ value | indent(2) }~
~(       else )~
- ::: ~{ marker(source(pfs_files[key], "/applies_to")) }~
  :::
  **~{ inline(key, source(pfs_files[key], "/title")) }~**: ~{ value | indent(2) }~
~(       endif )~
~(     endfor )~
~(   else )~
~{     inline(applies_to, source(pfs_file, "/applies_to"), true) }~
~(   endif )~
~(   if not editable )~

~{ close() }~:::
~(   endif )~
~( endif )~

~( if background )~

## ~( if not combined )~<!-- edit:pfs/~{ id }~/document.yaml#/background -->~( endif )~Background~{ heading(0, "-", braces=true) }~

~(   if combined )~
~(     for key, value in background.items() )~
### ~{ key }~~{ heading(0, "-", pfs_files[key], "/title", braces=true) }~

~{       fenced(value, source(pfs_files[key], "/background")) }~
~(     endfor )~
~(   else )~
~{     fenced(background, source(pfs_file, "/background")) }~
~(   endif )~
~( endif )~

&#12;

## ~( if not combined )~<!-- edit:pfs/~{ id }~/document.yaml#/glossary -->~( endif )~Definitions and Abbreviations~{ heading(0, "-", braces=true) }~

~( for term in glossary )~
<!-- edit:~{ term.filepath }~ -->
~{ inline(term.term, source(term, "term"), true) }~
~# A blank line makes the definition loose, otherwise pandoc renders its paragraphs as one #~
~( if "\n\n" in term.description | rstrip )~

~( endif )~
~( if editable )~
:   ~{ term.description | rstrip | indent(4) }~
~( else )~
~# A marker, as a div around the definition would add a paragraph #~
:   ::: ~{ marker(source(term, "description")) }~
    :::
    ~{ term.description | rstrip | indent(4) }~
~( endif )~

~( endfor )~
&#12;

## ~( if not combined )~<!-- edit:pfs/~{ id }~/document.yaml#/requirements -->~( endif )~Requirements~{ heading(0, "-", braces=true) }~

**WARNING:** The section numbers in front of the title (e.g. 1.1) are not stable and may change or may be removed at any time.
Do **not** use the numbers to refer back to specific requirements!
Instead, use the textual identifier that is provided below the title.

<!-- todo: remove requirement numbers -->

~( for block in requirements )~
~( set i = loop.index )~
### <!-- edit:~{ block.category.filepath }~-->`~{ i }~.` ~{ block.category.title }~ {#sec:~{ block.category.id }~ label="|~{ block.category.title | attribute }~"~{ heading(3, "c", block.category, "title") }~}

~{ texts(block.category, "description") }~
~(   for requirement in block.requirements )~
~(     if loop.index != 1 )~
---

~(     endif )~
#### <!-- edit:~{ requirement.filepath }~-->`~{ i }~.~{ loop.index }~.` ~{ requirement.title }~ {#sec:~{ requirement.uid }~ label="|~{ block.category.title | attribute }~: ~{ requirement.title | attribute }~"~{ heading(3, "q", requirement, "title") }~}

Identifier: `~{ requirement.uid }~`

~(     if combined )~
Applies to: ~{ ", ".join(requirement.applies_to) }~
~(     endif )~

~(     if requirement.description | rstrip )~

~{ texts(requirement, "description") }~
~(     endif )~
~(     for type in ['threshold', 'goal'] )~

##### ~{ type|title }~ requirements:~{ heading(0, "p:" ~ type, braces=true) }~

~(       if requirement[type] )~
~{ texts(requirement[type], "description") }~

~(         if requirement[type].notes )~
Note~( if requirement[type].notes | length > 1)~s~( endif )~:

~(           for note, attributes in sources(requirement[type], "notes") )~
~(             set indentation = " " * (loop.index | string | length + 2) )~
~(             if editable )~
~{ loop.index }~. ~{ note | indent(indentation | length) }~
~(             else )~
~# A marker, as a div around the note would add a paragraph #~
~{ loop.index }~. ::: ~{ marker(attributes) }~
~{ indentation }~:::
~{ indentation }~~{ note | indent(indentation | length) }~
~(             endif )~
~(           endfor )~

~(         endif )~
~(       else )~

~{ "As threshold." if type == "goal" else "Not required." }~
<!-- *None* -->

~(       endif )~

~(     endfor )~
~(     if editable )~
##### Assessment:

- Threshold Self-Assessment:
- Goal Self-Assessment:
- Self-Assessment Explanation/ Justification:
- Recommended Requirement Modification:

~(     endif )~

~(   endfor )~

~( endfor )~
&#12;

~( if editable )~
## Summary Self-Assessment Table

~( for block in requirements )~
### ~{ block.category.title }~

| Requirement ID | Requirement Title | Threshold | Goal |
| -------------- | ----------------- | :-------: | :--: |
~(   for requirement in block.requirements )~
| `~{ requirement.uid }~` | ~{ table_cell(requirement.title) }~ | ~( if not requirement.threshold )~_not required_~( endif )~ | ~( if not requirement.goal )~_as threshold_~( endif )~ |
~(   endfor )~

~( endfor )~
&#12;
~( endif )~

## ~( if document.introduction )~<!-- edit:~{ document.introduction.filepath }~ -->~{ document.introduction.title }~~{ heading(1, "-", document.introduction, braces=true) }~~( else )~Introduction~{ heading(0, "-", braces=true) }~~( endif )~


~( if document.introduction )~
~{ fenced(document.introduction.description, source(document.introduction)) }~
~( endif )~

~( for section in introduction )~
### <!-- edit:~{ section.filepath }~-->~{ section.title }~ {#sec:intro-~{ section.id | slugify }~ label="|~{ section.title | attribute }~"~{ heading(1, "-", section, "title") }~}

~{ texts(section, "description") }~
~( endfor )~
&#12;

## ~( if not combined )~<!-- edit:pfs/~{ id }~/document.yaml#/references -->~( endif )~References~{ heading(0, "-", braces=true) }~

::: {#refs}
:::

&#12;

## Document History~{ heading(0, "-", braces=true) }~

~( if combined )~
See the document history in the separate PFS documents.
~( elif changelog is none and not stable )~
The document history is not included in the draft versions of the document.
~( elif changelog is none )~
The document history is not included in this document.
~( elif not changelog.versions )~
~(   if changelog.first_release )~
This is the first version of this document.
~(   else )~
The history of previous versions is available in the legacy PFS documents on the [CEOS-ARD website](https://ceos.org/ard/index.html#specs).
~(   endif )~
~( else )~
~(   if not changelog.patch_changes )~
Editorial changes are not listed.

~(   endif )~
~(   for v in changelog.versions )~
### Version ~{ v.version }~ (~( if v.released )~~{ v.date }~~( else )~unreleased draft~( endif )~)~{ heading(0, "-", braces=true) }~

~(     if v.initial )~
This is the first version of this document.

~(     endif )~
~(     if not v.released )~
~(       if v.proposed_version )~
This version has not been released yet.
Based on the recorded changes (highest level: ~{ v.proposed_level }~), the proposed next version number is **~{ v.proposed_version }~**.

~(       elif changelog.latest_release )~
This version has not been released yet.
No changes have been recorded since version ~{ changelog.latest_release }~.

~(       else )~
This version has not been released yet.

~(       endif )~
~(     endif )~
~(     if v.level == "major" )~
**This version contains major changes.
Products that comply with a previous version need to be reassessed to confirm their compliance with this version.**

~(     endif )~
~(     if v.editors )~
**Editors:** ~{ v.editors | map(attribute="name") | join(", ") }~

~(     endif )~
~(     if not v.entries and v.omitted )~
This version only contains editorial changes.

~(     endif )~
~(     if v.entries )~
::::: {.changelog columns="Building Block|Change|Level" widths="0.25|0.65|0.10"}
~(       for row in v.rows )~
:::: {.entry}
::: {.cell}
~(         if row.block.kind == "Document" )~
Document
~(         else )~
~(           set title = inline(row.block.title, source(row.block.filepath, "/term" if row.block.kind == "Glossary term" else "/title")) )~
~(           if row.block.anchor )~
~{ row.block.kind }~: [~{ title }~](~{ row.block.anchor }~)
~(           else )~
~{ row.block.kind }~: ~{ title }~
~(           endif )~
~(         endif )~
:::
::: {.cell}
~(         for e in row.changes )~
~{ fenced(e.change, source(e.block.filepath, "/changes/" ~ e.index ~ "/change")) }~
~(         endfor )~
:::
::: {.cell}
~(         if row.level == "major" )~
**~{ row.level }~**
~(         else )~
~{ row.level }~
~(         endif )~
:::
::::
~(       endfor )~
:::::

~(     endif )~
~(   endfor )~
~(   if changelog.truncated )~
The history of the versions before ~{ changelog.oldest_version }~ is available in the older versions of this document, see the [CEOS-ARD website](https://ceos.org/ard/index.html#specs) or the [GitHub releases](https://github.com/ceos-org/ceos-ard/releases).

~(   endif )~
~( endif )~

~( if annexes )~
&#12;

## ~( if not combined )~<!-- edit:pfs/~{ id }~/document.yaml#/annexes -->~( endif )~Annex~( if annexes | length > 1)~es~( endif )~~{ heading(0, "-", braces=true) }~

~(   for annex in annexes )~

### <!-- edit:~{ annex.filepath }~-->~{ annex.title }~ {#sec:annex-~{ annex.id | slugify }~ label="|~{ annex.title | attribute }~"~{ heading(1, "-", annex, "title") }~}

~{ texts(annex, "description") }~
~(   endfor )~

~( endif )~
