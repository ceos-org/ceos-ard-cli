--[[
sanitize – refuse raw output, attributes and metadata that the content can't use

Raw output (e.g. HTML) and attributes (e.g. `poster` on a video) can make pandoc embed
files from anywhere into the documents, and metadata can make it read files or insert
raw output. Raw output and most attributes also only work in some of the formats.

Runs before all other filters, so it only sees the content, not the raw output and the
attributes that the other filters and citeproc create on purpose. It removes what it
refuses, so that nothing of it reaches the other filters and citeproc, and saves the
problems for links.lua, which reports them together with its own.

Only the template can set the attributes that tell where a text comes from (see docs/html.md
of the CLI): its divs and spans have the attribute ceos-ard with the token of the CLI's process
(the environment variable CEOS_ARD_TOKEN, only set for Markdown that has it), which the content
can't know. The token is removed here. An empty div of the template with the value "<token> r"
(a marker) at the start of a list item or definition takes the rest of it, as wrapping it in the
Markdown would change how pandoc reads it. The template numbers its other divs ("<token> <number>
<number of the div around it>"), which shows whether a `:::` of the content ended one of them
too early or a div of the content took the end of one.
]]

local problems = dofile(pandoc.path.join({ pandoc.path.directory(PANDOC_SCRIPT_FILE), "problems.lua" }))

-- label is read by pandoc-crossref and no-sectionnumbers.lua, columns and widths by changelog-table.lua,
-- width and height work in all formats
local ATTRIBUTES = { label = true, columns = true, widths = true, width = true, height = true }

-- Only on the divs and spans of the template
local TEMPLATE_ATTRIBUTES = {
  ["data-source"] = true,
  ["data-category"] = true,
  ["data-requirement"] = true,
  ["data-part"] = true,
}
local TOKEN_ATTRIBUTE = "ceos-ard"
local TOKEN = os.getenv("CEOS_ARD_TOKEN") or ""
local TEMPLATE = os.getenv("CEOS_ARD_TEMPLATE")
local UNCLOSED = "The text has a div (:::) that it doesn't end"
local CLOSED = "The text has a ::: that ends a div that it didn't start"

-- "wrapper" or "marker" for the divs and spans of the template, nil for all others; for a numbered
-- wrapper also its number, the number of the wrapper around it and the file of its texts without data-source
local function template_kind(el)
  local value = el.attributes[TOKEN_ATTRIBUTE]
  if TOKEN == "" or value == nil or value:sub(1, #TOKEN) ~= TOKEN then
    return nil
  end
  local rest = value:sub(#TOKEN + 1)
  if rest == "" then
    return "wrapper"
  elseif rest == " r" then
    return "marker"
  end
  local number, parent, owner = rest:match("^ (%d+) (%d+) ?(.*)$")
  if number then
    return "wrapper", number, parent, owner ~= "" and owner or nil
  end
end

local function has_template_attributes(el)
  for key, _ in pairs(el.attributes) do
    if TEMPLATE_ATTRIBUTES[key] then
      return true
    end
  end
  return false
end

local function source_file(el)
  local value = el.attributes["data-source"]
  return value and value:match("^[^#]*") or nil
end

-- The wrappers around the current element, and the file of the last text before it
local open = {}
local recent = nil
local reported = false

-- Only the first, as each later wrapper is in the wrong one, too
local function report(message, file)
  if not reported then
    reported = true
    problems.add(message, file or TEMPLATE)
  end
end

-- A numbered wrapper must be in the wrapper that the template put it in: if it's in a wrapper in there,
-- a div of the content took the end of that one, if it's outside, a `:::` of the content ended that too early.
-- A div of the content can only be in a text, else a `:::` of the content ended the text before it too early.
local function enter(el)
  if el.t ~= "Div" then
    return false
  end
  local kind, number, parent, owner = template_kind(el)
  local file = kind and (source_file(el) or owner)
  if not number then
    if not file then
      return false
    end
    -- A marker, with the text of a list item
    recent = file
    table.insert(open, { file = file })
    return true
  end
  local current = nil
  for _, frame in ipairs(open) do
    current = frame.number or current
  end
  if (current or "0") ~= parent then
    local inside, inner = parent == "0", nil
    for _, frame in ipairs(open) do
      inside = inside or frame.number == parent
      inner = frame.file or inner
    end
    report(inside and UNCLOSED or CLOSED, inside and inner or recent)
  end
  recent = file or recent
  table.insert(open, { number = number, file = file })
  return true
end

local function leave()
  table.remove(open)
end

-- A `:::` of the content that ends a wrapper at the top too early is text there; reported after the
-- other problems, which tell better where it is
local top = nil

local function is_form_feed(el)
  return el.t == "Para" and #el.content == 1 and el.content[1].t == "Str" and el.content[1].text == "\f"
end

-- The kind of a heading's mark (see sources.lua) or nil
local function heading_kind(el)
  local value = el.t == "Header" and el.attributes[TOKEN_ATTRIBUTE]
  return value and value:sub(1, #TOKEN + 3) == TOKEN .. " h " and (value:match("^%S+ h %d+ (%S+)") or "-") or nil
end

-- At the top level of the document, the template writes all headings, lines and page breaks, which sources.lua
-- reads as the ends of its divs: one there is from content that a `:::` of it ended too early
local function check_top(doc)
  local file, after_text = nil, nil
  local blocks = doc.blocks
  for i, el in ipairs(blocks) do
    local next = blocks[i + 1]
    local stray = false
    if el.t == "Div" then
      local kind, _, _, owner = template_kind(el)
      -- A div of the content right after a text
      stray = not kind and after_text ~= nil
      file = kind and (source_file(el) or owner) or file
      after_text = kind and (source_file(el) or owner or "") or nil
    else
      if el.t == "Header" then
        stray = heading_kind(el) == nil
      elseif el.t == "HorizontalRule" then
        -- The line between two requirements
        stray = not (next and heading_kind(next) == "q")
      elseif is_form_feed(el) then
        stray = not (next and (heading_kind(next) or next.t == "Div" and next.identifier == "toc"))
      elseif el.t == "Para" and #el.content == 1 and el.content[1].t == "Str" then
        stray = el.content[1].text:match("^:::+$") ~= nil
      end
      after_text = nil
    end
    if stray then
      top = top or { file = file ~= "" and file or nil }
    end
  end
end

local save = {
  Pandoc = function(doc)
    if top then
      report(CLOSED, top.file)
    end
    return problems.save.Pandoc(doc)
  end,
}

local function check_attributes(el, allowed)
  local keys = {}
  for key, _ in pairs(el.attributes) do
    table.insert(keys, key)
  end
  table.sort(keys)
  for _, key in ipairs(keys) do
    if not ATTRIBUTES[key:lower()] and not (allowed and allowed[key]) then
      problems.add("The attribute '" .. key .. "' is not allowed")
      el.attributes[key] = nil
    end
  end
  return el
end

-- Removes the token of an element of the template. One without attributes for the documents, e.g. a text of an
-- unknown source, is replaced by its content, but a numbered one only by sources.lua, which needs it at the top
-- level of the document (ceos-ard="u"), as the content can't set the attribute after this filter.
local function check_wrapper(el)
  local kind, number = template_kind(el)
  if not kind then
    return check_attributes(el)
  end
  el.attributes[TOKEN_ATTRIBUTE] = nil
  el = check_attributes(el, TEMPLATE_ATTRIBUTES)
  if not has_template_attributes(el) and el.identifier == "" and #el.classes == 0 then
    if not number then
      return el.content
    end
    el.attributes[TOKEN_ATTRIBUTE] = "u"
  end
  return el
end

-- A marker at the start of a list item or definition takes the rest of it
local function take_rest(blocks)
  local first = blocks[1]
  if not (first and first.t == "Div" and #first.content == 0 and template_kind(first) == "marker") then
    return nil
  end
  local rest = pandoc.Blocks({})
  for i = 2, #blocks do
    rest:insert(blocks[i])
  end
  first.content = rest
  return { first }
end

local function arrange_items(el)
  local changed = false
  for i, item in ipairs(el.content) do
    local arranged = take_rest(item)
    if arranged then
      el.content[i] = arranged
      changed = true
    end
  end
  return changed and el or nil
end

local function arrange_definitions(el)
  local changed = false
  for i, item in ipairs(el.content) do
    local definitions = item[2]
    for j, definition in ipairs(definitions) do
      local arranged = take_rest(definition)
      if arranged then
        definitions[j] = arranged
        changed = true
      end
    end
    el.content[i] = { item[1], definitions }
  end
  return changed and el or nil
end

-- The token is only in the attributes of the template, unless the content takes the text of the template after it,
-- e.g. with a comment that it doesn't close; the CLI also checks the documents for it
local function check_text(el)
  if TOKEN ~= "" and el.text:find(TOKEN, 1, true) then
    problems.add("The text ends in an unfinished element, e.g. a comment, that takes the text after it")
    el.text = (el.text:gsub(TOKEN, ""))
    return el
  end
end

-- A single complete comment, e.g. the template's <!-- edit:pfs/x/document.yaml --> markers.
-- Raw fences and inlines keep their text as is, so it could continue after the first comment.
local function is_comment(text)
  local inner = text:match("^<!%-%-(.*)%-%->$")
  -- Browsers end a comment at the first --> or --!>, and right away after <!--> or <!--->
  return inner ~= nil
    and not inner:find("-->", 1, true)
    and not inner:find("--!>", 1, true)
    and not inner:match("^%-?>")
end

local function check_raw(el)
  if el.format:match("^html") and is_comment(el.text) then
    return check_text(el)
  end
  problems.add("Raw " .. el.format .. " is not allowed: " .. el.text:sub(1, 60))
  return {}
end

local function check_meta(meta)
  -- The CLI passes the keys of the template's front matter, as content could add others, e.g. css
  local allowed = {}
  for key in (os.getenv("CEOS_ARD_METADATA") or ""):gmatch("[^,]+") do
    allowed[key] = true
  end
  local keys = {}
  for key, _ in pairs(meta) do
    table.insert(keys, key)
  end
  table.sort(keys)
  for _, key in ipairs(keys) do
    if not allowed[key] then
      problems.add("The metadata '" .. key .. "' is not allowed")
      meta[key] = nil
    end
  end
  return meta
end

local checks = {
  RawBlock = check_raw,
  RawInline = check_raw,
  Header = check_attributes,
  Div = check_attributes,
  Span = check_attributes,
  Image = check_attributes,
  Link = check_attributes,
  CodeBlock = check_attributes,
  Code = check_attributes,
  Table = check_attributes,
  Figure = check_attributes,
}

if TOKEN == "" then
  return { { Meta = check_meta }, problems.filter(checks), problems.save }
end

-- The mark of a heading of the template, see sources.lua: the token is removed, as the mark is refused on all
-- other headings here
checks.Header = function(el)
  local value = el.attributes[TOKEN_ATTRIBUTE]
  if not (value and value:sub(1, #TOKEN + 3) == TOKEN .. " h ") then
    return check_attributes(el)
  end
  el.attributes[TOKEN_ATTRIBUTE] = nil
  el = check_attributes(el)
  el.attributes[TOKEN_ATTRIBUTE] = value:sub(#TOKEN + 2)
  return el
end
checks.Pandoc = check_top
checks.Div = check_wrapper
checks.Span = check_wrapper
checks.BulletList = arrange_items
checks.OrderedList = arrange_items
checks.DefinitionList = arrange_definitions
checks.CodeBlock = function(el)
  el = check_attributes(el)
  return check_text(el) or el
end
checks.Code = checks.CodeBlock

return {
  { Meta = check_meta },
  problems.filter(checks, {
    wrapper_file = function(el)
      return template_kind(el) and problems.wrapper_file(el) or nil
    end,
    enter = enter,
    leave = leave,
  }),
  save,
}
