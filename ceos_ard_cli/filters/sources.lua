--[[
sources – the divs and spans that tell where a text comes from, in HTML documents

The template puts divs around the texts of the content and marks its headings, see docs/html.md of the CLI and
sanitize.lua. The CLI only runs this filter for the HTML documents of a template that uses them, as the last
filter, so that the other filters don't take longer for the elements that it adds.

- A heading's mark (the attribute ceos-ard="h <inlines> <kind> <source>") tells how many of its first inlines
  the template wrote, e.g. the edit marker and the number, the source of the rest, its title, which gets a span,
  and whether it starts a requirement category (c), a requirement (q) or a part of a requirement (p:<part>).
  These get a div from the heading to the next marked heading of the same or a higher level, another
  heading, a line between requirements or a page break. Only the template writes headings, lines and page
  breaks at the top level of the document, the content is in divs, which sanitize.lua checks. A text without
  source is in a div with ceos-ard="u", which is replaced by its content here.
- Footnotes and elements of the template below the top level are only looked for if the CLI found them
  (CEOS_ARD_SOURCES_NESTED), as that takes a while.
- pandoc writes a div that starts with a heading as a <section> with the heading's id, which an empty raw
  block before the heading prevents.
- The paragraphs of footnotes, which pandoc moves to the end of the document, get a span with the source
  of the text they are in.
- The entries of the bibliography get the file they come from.
]]

local MARK = "ceos-ard"
-- The levels of the divs that the marked headings start: category, requirement, part
local LEVELS = { c = 1, q = 2, p = 3 }

local source = nil

local function mark_note(block)
  block.content = { pandoc.Span(block.content, { ["data-source"] = source }) }
  return block
end

local filter = { traverse = "topdown" }

filter.Note = function(note)
  if source then
    return pandoc.Note(note.content:walk({ Para = mark_note, Plain = mark_note })), false
  end
end

-- citeproc puts each entry of the bibliography in a div with the id ref-<key>, the key is the
-- name of the file in the references folder; only the characters that the server allows in paths
local function bibliography_entry(el)
  local key = el.identifier:match("^ref%-([%w_.~:%-]+)$")
  if key and not el.attributes["data-source"] then
    -- pandoc runs in the input folder; a key that isn't the name of its file has no source
    local path = "references/" .. key .. ".bib"
    local file = io.open(path, "r")
    if file then
      file:close()
      el.attributes["data-source"] = path
      return el
    end
  end
end

local function keep_heading(el)
  if el.content[1] and el.content[1].t == "Header" then
    el.content:insert(1, pandoc.RawBlock("html", ""))
  end
end

filter.Div = function(el)
  if el.attributes[MARK] == "u" then
    return el.content:walk(filter), false
  end
  if bibliography_entry(el) then
    return el
  end
  local value = el.attributes["data-source"]
  if not value then
    return nil
  end
  keep_heading(el)
  local outer = source
  source = value
  el.content = el.content:walk(filter)
  source = outer
  return el, false
end

-- The span around the title of a marked heading, and the level and the attributes of the div it starts
local function heading(el)
  local count, kind, title = el.attributes[MARK]:match("^h (%d+) (%S+) (.*)$")
  el.attributes[MARK] = nil
  count = tonumber(count) or 0
  if title and title ~= "-" and #el.content > count then
    local content, inlines = pandoc.Inlines({}), pandoc.Inlines({})
    for i, inline in ipairs(el.content) do
      (i <= count and content or inlines):insert(inline)
    end
    content:insert(pandoc.Span(inlines, { ["data-source"] = title }))
    el.content = content
  end
  local level = kind and LEVELS[kind:sub(1, 1)]
  if kind == "c" then
    return el, level, { ["data-category"] = (el.identifier:gsub("^sec:", "")) }
  elseif kind == "q" then
    return el, level, { ["data-requirement"] = (el.identifier:gsub("^sec:", "")) }
  elseif level then
    return el, level, { ["data-part"] = kind:sub(3) }
  end
  return el
end

local function is_page_break(el)
  return el.t == "RawBlock" and el.text:find("break-before: page", 1, true) ~= nil
end

-- The divs that the marked headings at the top level of the document start
local function group(blocks)
  local result = pandoc.Blocks({})
  local open = {}
  local function close(level)
    while #open > 0 and open[#open].level >= level do
      local div = table.remove(open)
      local target = #open > 0 and open[#open].content or result
      target:insert(pandoc.Div(div.content, div.attributes))
    end
  end
  local function add(el)
    local target = #open > 0 and open[#open].content or result
    target:insert(el)
  end
  for _, el in ipairs(blocks) do
    if el.t == "Header" and el.attributes[MARK] then
      local header, level, attributes = heading(el)
      close(level or 1)
      if level then
        local content = pandoc.Blocks({ pandoc.RawBlock("html", ""), header })
        table.insert(open, { level = level, content = content, attributes = attributes })
      else
        add(header)
      end
    elseif el.t == "HorizontalRule" then
      -- The line between requirements
      close(LEVELS.q)
      add(el)
    elseif el.t == "Header" or is_page_break(el) then
      close(1)
      add(el)
    elseif el.t == "Div" and el.attributes[MARK] == "u" then
      -- A text of an unknown source, whose headings, lines and page breaks aren't the template's
      for _, child in ipairs(el.content) do
        add(child)
      end
    elseif el.t == "Div" then
      if el.identifier == "refs" then
        local entries = el.content
        for i, entry in ipairs(entries) do
          entries[i] = entry.t == "Div" and bibliography_entry(entry) or entry
        end
        el.content = entries
      elseif el.attributes["data-source"] then
        keep_heading(el)
      end
      add(el)
    else
      add(el)
    end
  end
  close(1)
  return result
end

return {
  {
    Pandoc = function(doc)
      doc.blocks = group(doc.blocks)
      -- The CLI tells whether there are footnotes or such elements below the top level, which takes a while to find
      if os.getenv("CEOS_ARD_SOURCES_NESTED") then
        return doc:walk(filter)
      end
      return doc
    end,
  },
}
