--[[
problems – collects the problems that a filter finds, not a filter itself

Each problem names the building block it's in, if known: the file of the innermost element with a
data-source attribute around it (see docs/html.md of the CLI), or the bibliography entry. A problem
outside of these elements is in a text of the template, which names the workspace's template.md, if
it has one (the environment variable CEOS_ARD_TEMPLATE). Templates without these attributes mark the
building blocks with <!-- edit:... --> comments instead, and a problem belongs to the last one before it.
All problems are reported together at the end.
A filter that runs before others can save its problems instead, so that the last one reports them all.

    local problems = dofile(pandoc.path.join({ pandoc.path.directory(PANDOC_SCRIPT_FILE), "problems.lua" }))
    return { problems.filter({ Link = check_link }), problems.report }
]]

local M = {}

-- The metadata that carries the saved problems to the filter that reports them
local SAVED = "ceos-ard-problems"

local found = {}
local reported = {}
local source = nil

-- `file` is where the problem is, if the filter knows it better
function M.add(message, file)
  local where = file or source
  local line = where and (where .. ": " .. message) or message
  if not reported[line] then
    reported[line] = true
    table.insert(found, line)
  end
end

local function bibliography_entry(el)
  -- citeproc puts each entry of the bibliography in a div with the id ref-<key>
  local key = el.identifier:match("^ref%-(.+)$")
  return key and ("bibliography entry '" .. key .. "'")
end

local function track_raw(el)
  local marker = el.text:match("^<!%-%-%s*edit:%s*(.-)%s*%-%->$")
  if marker then
    -- Without the JSON pointer to the field, e.g. #/background
    source = marker:match("^[^#]*")
  end
end

local function track_header(el)
  -- The marker is inside the heading, but the heading is visited before its content
  el.content:walk({ RawInline = track_raw })
end

local function track_div(el)
  source = bibliography_entry(el) or source
end

local TRACKERS = { RawBlock = track_raw, RawInline = track_raw, Header = track_header, Div = track_div }

-- The file of an element with a data-source attribute, without the pointer to the field, or the bibliography entry
function M.wrapper_file(el)
  local value = el.attributes["data-source"]
  if value then
    return value:match("^[^#]*")
  end
  return el.t == "Div" and bibliography_entry(el) or nil
end

-- A top-down filter with the given functions, which knows the building block of each element. The CLI only sets
-- CEOS_ARD_TOKEN for Markdown with elements that name their file; without it, the edit markers name the building blocks.
-- `options.wrapper_file` returns the file of an element around content (default: M.wrapper_file), `options.enter`
-- is called for each div and span before the check and returns whether `options.leave` is called after its content.
function M.filter(functions, options)
  local filter = { traverse = "topdown" }
  if (os.getenv("CEOS_ARD_TOKEN") or "") == "" then
    for name, track in pairs(TRACKERS) do
      local check = functions[name]
      filter[name] = function(el)
        track(el)
        if check then
          return check(el)
        end
      end
    end
    for name, check in pairs(functions) do
      if not TRACKERS[name] then
        filter[name] = check
      end
    end
    return filter
  end

  options = options or {}
  local wrapper_file = options.wrapper_file or M.wrapper_file
  local enter = options.enter or function()
    return false
  end
  for name, check in pairs(functions) do
    filter[name] = check
  end
  filter.Pandoc = function(doc)
    source = os.getenv("CEOS_ARD_TEMPLATE")
    if functions.Pandoc then
      return functions.Pandoc(doc)
    end
  end
  -- A heading belongs to the file of its title (see sources.lua), else to the building block of its edit marker
  local apply_header = functions.Header
  filter.Header = function(el)
    local result = apply_header and apply_header(el)
    if result ~= nil and result ~= el then
      return result
    end
    local mark = el.attributes["ceos-ard"]
    local file = mark and mark:match("h %d+ %S+ ([^#]+)")
    if not file or file == "-" then
      local first = el.content[1]
      local marker = first and first.t == "RawInline" and first.text:match("^<!%-%-%s*edit:%s*(.-)%s*%-%->$")
      file = marker and marker:match("^[^#]*")
    end
    if not file then
      return result
    end
    local outer = source
    source = file
    el.content = el.content:walk(filter)
    source = outer
    return el, false
  end
  for _, name in ipairs({ "Div", "Span" }) do
    local apply = functions[name]
    local list = name == "Div" and pandoc.Blocks or pandoc.Inlines
    filter[name] = function(el)
      -- Before the check, which may remove the attributes
      local file = wrapper_file(el)
      local entered = enter(el)
      local result = apply and apply(el)
      local replaced = result ~= nil and result ~= el
      if replaced and result.t ~= nil or not replaced and not file and not entered then
        if entered then
          options.leave(el)
        end
        return result
      end
      -- Its content belongs to its file, what follows it to the file around it again
      local outer = source
      source = file or source
      if replaced then
        -- pandoc doesn't visit the elements of a list that replaces an element
        result = list(result):walk(filter)
      else
        el.content = el.content:walk(filter)
        result = el
      end
      source = outer
      if entered then
        options.leave(el)
      end
      return result, false
    end
  end
  return filter
end

M.save = {
  Pandoc = function(doc)
    doc.meta[SAVED] = pandoc.MetaList(found)
    return doc
  end,
}

M.report = {
  Pandoc = function(doc)
    local all = {}
    for _, line in ipairs(doc.meta[SAVED] or {}) do
      table.insert(all, pandoc.utils.stringify(line))
    end
    for _, line in ipairs(found) do
      table.insert(all, line)
    end
    if #all > 0 then
      error("\n" .. table.concat(all, "\n") .. "\n", 0)
    end
    doc.meta[SAVED] = nil
    return doc
  end,
}

return M
