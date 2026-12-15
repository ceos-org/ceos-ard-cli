import bisect
import copy
import logging
import re
from collections import defaultdict
from pathlib import Path

from dirsync import sync

from .changelog import DEFAULT_GITHUB_REPO, compile_changelog
from .links import resolve_links, resolve_titles
from .problems import MultipleErrors, deprecation, report
from .schema import REFERENCE_PATH, get_empty_requirement_part
from .utils.deprecation import describe, find_deprecated_blocks
from .utils.files import check_no_symlinks, content_file, fix_path, read_file, write_file
from .utils.pfs import read_pfs
from .utils.sources import (
    append_sources,
    child,
    join_sources,
    origin,
    part_sources,
    pointer,
    set_sources,
    with_sources,
)
from .utils.template import read_document_sections, read_template

# Marks an assets folder in the output as a copy made by the CLI, which may be purged
ASSETS_MARKER = ".ceos-ard-cli"

OUTPUT_EXTENSIONS = [".md", ".bib", ".docx", ".html", ".pdf"]


def topological_sort_requirements(
    requirements_by_pfs: list[list[str]], equivalence_groups: dict[str, str] = None
) -> list[str]:
    """
    Topologically sort requirements while preserving relative order from each PFS document.

    Args:
        requirements_by_pfs: List of requirement ID lists, one per PFS document.
                            Each inner list represents the order of requirements in that PFS.
        equivalence_groups: Optional mapping from requirement ID to a group key.
                           Requirements with the same group key are considered equivalent
                           for ordering purposes and will be placed together.
                           If None, each requirement is its own group.

    Returns:
        A merged list of all unique requirement IDs, sorted to respect the relative
        ordering from all input documents. Requirements in the same equivalence group
        are placed consecutively.

    Example:
        Input: [['A', 'B', 'C', 'D', 'E'], ['A', 'C', 'E', 'F', 'X'], ['A', 'A2', 'B', 'E', 'F']]
        With equivalence_groups={'A': 'grp1', 'A2': 'grp1'}
        Output: ['A', 'A2', 'B', 'C', 'D', 'E', 'F', 'X']  (A and A2 stay together)
    """
    if equivalence_groups is None:
        equivalence_groups = {}

    def get_group(req_id: str) -> str:
        return equivalence_groups.get(req_id, req_id)

    # Build a graph of ordering constraints between GROUPS
    # If group(A) appears before group(B) in any document, we add an edge group(A) -> group(B)
    graph = defaultdict(set)  # group -> set of groups that must come after
    in_degree = defaultdict(int)  # count of incoming edges per group
    all_groups = set()
    group_members = defaultdict(list)  # group -> list of requirement IDs in this group (ordered by first appearance)
    seen_members = set()

    for pfs_reqs in requirements_by_pfs:
        for i, req_id in enumerate(pfs_reqs):
            group = get_group(req_id)
            all_groups.add(group)

            # Track members of each group (preserve first-appearance order)
            if req_id not in seen_members:
                group_members[group].append(req_id)
                seen_members.add(req_id)

            # Add edges to all subsequent GROUPS in this document
            for j in range(i + 1, len(pfs_reqs)):
                successor = pfs_reqs[j]
                successor_group = get_group(successor)

                # Don't add edge within the same group
                if group != successor_group and successor_group not in graph[group]:
                    graph[group].add(successor_group)
                    in_degree[successor_group] += 1

    # Initialize in_degree for groups with no incoming edges
    for group in all_groups:
        if group not in in_degree:
            in_degree[group] = 0

    # Kahn's algorithm for topological sort on groups
    queue = [group for group in all_groups if in_degree[group] == 0]
    queue.sort()

    sorted_groups = []
    while queue:
        group = queue.pop(0)
        sorted_groups.append(group)

        successors = sorted(graph[group])
        for successor in successors:
            in_degree[successor] -= 1
            if in_degree[successor] == 0:
                bisect.insort(queue, successor)

    # Check for cycles
    if len(sorted_groups) != len(all_groups):
        # Fall back to simple ordering by first appearance if cycle detected
        seen = set()
        sorted_groups = []
        for pfs_reqs in requirements_by_pfs:
            for req_id in pfs_reqs:
                group = get_group(req_id)
                if group not in seen:
                    seen.add(group)
                    sorted_groups.append(group)

    # Expand groups back to individual requirement IDs
    result = []
    for group in sorted_groups:
        result.extend(group_members[group])

    return result


def unique_merge(existing, additional, key=None):
    if key is None:
        # deduplicate, but preserve the order for deterministic output
        return list(dict.fromkeys(existing + additional))
    else:
        existing_keys = [e[key] for e in existing]
        for a in additional:
            if a[key] not in existing_keys:
                existing.append(a)
        return existing


def bubble_up(root):
    return _bubble_up(root, root)


def _bubble_up(data, root):
    if isinstance(data, dict):
        if "glossary" in data:
            root["glossary"] = unique_merge(root["glossary"], data["glossary"], "term")
        if "references" in data:
            root["references"] = unique_merge(root["references"], data["references"])
        for v in data.values():
            _bubble_up(v, root)
    elif isinstance(data, list):
        for v in data:
            _bubble_up(v, root)
    return root


def to_id_dict(data):
    d = {}
    for item in data:
        d[item["id"]] = item
    return d


def combine_pfs(multi_pfs):
    data = {
        "combined": True,
        "id": [],
        "title": [],
        "version": "n/a",
        "type": set(),
        "applies_to": {},
        "background": {},
        "dependencies": {},
        "sections": {},
        "introduction": {},
        "glossary": {},
        "references": set(),
        "annexes": {},
        "authors": "",
        "requirements": [],
    }
    categories = {}
    requirements = {}
    # Track requirement order per category per PFS for topological sorting
    requirement_orders = defaultdict(list)  # cat_id -> list of [req_id lists per pfs]
    # Track equivalence groups: requirements with the same title should be grouped together
    equivalence_groups = defaultdict(dict)  # cat_id -> {req_id: group_key}
    title_to_group = defaultdict(dict)  # cat_id -> {title: group_key}

    for pfs in multi_pfs.values():
        data["id"].append(pfs["id"])
        data["title"].append(pfs["title"])
        data["type"].add(pfs["type"])
        applies_to = pfs.get("applies_to", "").rstrip()
        if applies_to:
            data["applies_to"][pfs["title"]] = applies_to
        background = pfs.get("background", "").rstrip()
        if background:
            data["background"][pfs["title"]] = background
        data["dependencies"].update(pfs.get("dependencies", {}))
        data["sections"].update(pfs.get("sections", {}))
        data["introduction"].update(to_id_dict(pfs["introduction"]))
        data["glossary"].update(to_id_dict(pfs["glossary"]))
        data["references"].update(pfs["references"])
        data["annexes"].update(to_id_dict(pfs["annexes"]))

        for block in pfs["requirements"]:
            cat_id = block["category"]["id"]
            if cat_id not in categories:
                categories[cat_id] = block["category"]
                requirements[cat_id] = {}

            # Collect the order of requirements for this PFS
            pfs_req_order = []
            for item in block["requirements"]:
                req_id = item["id"]
                req_title = item.get("title", "")
                pfs_req_order.append(req_id)

                # Build equivalence groups based on title
                # Requirements with the same title get the same group key
                if req_title:
                    if req_title in title_to_group[cat_id]:
                        # Use existing group key for this title
                        equivalence_groups[cat_id][req_id] = title_to_group[cat_id][req_title]
                    else:
                        # Create new group with this req_id as the group key
                        title_to_group[cat_id][req_title] = req_id
                        equivalence_groups[cat_id][req_id] = req_id

                # Store which PFS this requirement applies to
                if req_id not in requirements[cat_id]:
                    item = item.copy()
                    item["applies_to"] = [pfs["id"]]
                    requirements[cat_id][req_id] = item
                else:
                    requirements[cat_id][req_id]["applies_to"].append(pfs["id"])

            requirement_orders[cat_id].append(pfs_req_order)

    data["id"] = "+".join(data["id"])
    data["title"] = "Combined: " + " / ".join(data["title"])
    data["type"] = "Fusion" if len(data["type"]) > 1 else data["type"].pop()
    data["introduction"] = list(data["introduction"].values())
    data["glossary"] = list(data["glossary"].values())
    data["references"] = sorted(data["references"])
    data["annexes"] = list(data["annexes"].values())

    if len(set(data["applies_to"].values())) == 1:
        # If all applies_to are the same, simplify to a single string
        data["applies_to"] = next(iter(data["applies_to"].values()))

    for value in categories.values():
        cat_id = value["id"]
        # Use topological sort to merge requirements from all PFS documents
        # Pass equivalence groups so requirements with same title stay together
        sorted_req_ids = topological_sort_requirements(requirement_orders[cat_id], equivalence_groups.get(cat_id, {}))
        sorted_requirements = [requirements[cat_id][req_id] for req_id in sorted_req_ids]

        data["requirements"].append(
            {
                "category": value,
                "requirements": sorted_requirements,
            }
        )

    return data


def deep_replace(base, overrides, source=None):
    """Deep merge where override values replace base values, `source` is where the overrides come from."""
    result = base.copy()
    for key, value in overrides.items():
        if key in result and isinstance(result[key], dict) and isinstance(value, dict):
            result[key] = deep_replace(result[key], value, source and child(source, key))
        else:
            result[key] = set_sources(result, key, value, source and child(source, key))
    return result


def deep_append(base, additions, source=None):
    """
    Deep merge where addition values are appended to base values, `source` is where the additions come from.

    If there's no logical way to append (e.g., boolean values), the addition value replaces the base value.
    """
    result = base.copy()
    for key, value in additions.items():
        added = source and child(source, key)
        if key not in result:
            result[key] = set_sources(result, key, value, added)
        elif isinstance(result[key], str) and isinstance(value, str):
            if len(result[key]) > 0:
                # Append to Markdown lists with a single newline.
                # Otherwise, use two newlines to create a separate paragraph
                separator = "\n" if re.match(r"^\s*[-*]\s+", value) else "\n\n"
                result[key] += separator + value
                append_sources(result, key, value, added, separator)
            else:
                result[key] = set_sources(result, key, value, added)
        elif isinstance(result[key], list) and isinstance(value, list):
            result[key] = result[key] + value
            append_sources(result, key, value, added)
        elif isinstance(result[key], dict) and isinstance(value, dict):
            result[key] = deep_append(result[key], value, added)
        else:
            result[key] = set_sources(result, key, value, added)
    return result


def resolve_ref(item, source=None):
    """Resolve a single ref/replace/append pattern into a flat structure, `source` is where the pattern is."""
    if isinstance(item, dict) and "ref" in item:
        result = item["ref"]
        if source and (item.get("replace") or item.get("append")) and result.get("filepath"):
            result = with_sources(result, origin(result["filepath"]))
        if item.get("replace"):
            result = deep_replace(result, item["replace"], source and child(source, "replace"))
        if item.get("append"):
            result = deep_append(result, item["append"], source and child(source, "append"))
        return result
    return item


def resolve_refs(data, file=None):
    """Resolve all ref/replace/append patterns in PFS data, `file` is the PFS document."""
    for i, block in enumerate(data["requirements"]):
        category = file and origin(file, pointer("requirements", i, "category"))
        block["category"] = resolve_ref(block["category"], category)
        for idx, req in enumerate(block["requirements"]):
            source = file and origin(file, pointer("requirements", i, "requirements", idx))
            block["requirements"][idx] = resolve_ref(req, source)
    return data


def read_data(
    pfs: list[str], input_dir: Path, stable: bool = False, metadata: dict | None = None, warn: bool = True
) -> dict:
    """The data for the template of one PFS or of several PFS combined."""
    multi_pfs = {}
    files = {}
    for p in pfs:
        # read the PFS information,
        # resolve ref/replace/append patterns and
        # move the glossary and references to the top level
        document = read_pfs(p, input_dir)
        files[p] = fix_path(content_file(input_dir, f"pfs/{p}/document.yaml"))
        multi_pfs[p] = bubble_up(resolve_refs(document, files[p]))
        if warn:
            for block in find_deprecated_blocks(multi_pfs[p]):
                report(f"WARNING [{p}]: {describe(block)} is deprecated", deprecation(block, input_dir, p))

    if len(pfs) > 1:
        data = combine_pfs(multi_pfs)
    else:
        data = multi_pfs[pfs[0]]
        data["combined"] = False

    data["stable"] = stable
    # The PFS documents, by their titles for the fields of combined documents
    data["pfs_file"] = files[pfs[0]] if len(pfs) == 1 else None
    data["pfs_files"] = {multi_pfs[p]["title"]: files[p] for p in pfs}

    if isinstance(data["authors"], list):
        # Convert list of authors to Markdown
        data["authors"] = "\n".join(map(lambda a: f"- {a}", data["authors"]))

    # Override metadata if provided
    metadata = metadata or {}
    data["id"] = metadata.get("id") or data["id"]
    data["title"] = metadata.get("title") or data["title"]
    data["type"] = metadata.get("type") or data["type"]
    if metadata.get("version"):
        data["version"] = metadata["version"]
    elif not stable:
        data["version"] = data["version"] + "-draft"
    return data


def sync_assets(source: Path, target: Path, debug: bool = False):
    """Makes `target` a copy of `source`: copies new and changed files, removes all others."""
    marker = target / ASSETS_MARKER
    if target.is_dir() and any(target.iterdir()) and not marker.is_file():
        raise ValueError(
            f"'{fix_path(target)}' was not created by the CLI and its files would be removed: "
            "choose another output folder or remove it"
        )
    target.mkdir(parents=True, exist_ok=True)
    marker.touch()

    logger = logging.getLogger("ceos_ard_cli.dirsync")
    logger.handlers.clear()
    logger.propagate = False
    logger.addHandler(logging.StreamHandler() if debug else logging.NullHandler())
    logger.setLevel(logging.INFO if debug else logging.CRITICAL)
    sync(
        str(source),
        str(target),
        "sync",
        create=True,
        purge=True,
        content=True,
        ignore=[re.escape(ASSETS_MARKER) + "$"],
        logger=logger,
    )


def prepare(
    pfs: list[str],
    out: Path | str,
    input_dir: Path | str,
    stable: bool = False,
    metadata: dict | None = None,
    debug: bool = False,
) -> tuple[dict, Path]:
    """The part of a compilation that the editable and the read-only document share:
    checks the input folder, copies the assets and reads the data. Returns the data and the name of the document."""
    check_no_symlinks(input_dir)
    out = Path(out)
    folder = out.parent
    # create folder if needed
    folder.mkdir(parents=True, exist_ok=True)
    # sync assets (copy new/changed files, remove stale ones)
    assets_target = folder.resolve() / "assets"
    input_dir = Path(input_dir).resolve()
    assets_source = input_dir / "assets"
    if assets_source != assets_target:
        sync_assets(assets_source, assets_target, debug)

    try:
        data = read_data(pfs, input_dir, stable, metadata)
    except Exception:
        # Without the data, the name of a stable document isn't known, and the draft's files must stay
        if not stable:
            remove_outputs(out)
        raise
    if stable:
        # A version can have characters that file names can't, e.g. n/a for combined documents
        version = re.sub(r'[\\/:*?"<>|]+', "-", data["version"])
        out = out.with_name(f"{out.name}-v{version}")
    return data, out


def compile_files(
    data: dict, out: Path, pfs: list[str], input_dir: Path | str, editable: bool = False, debug: bool = False, **history
):
    """Writes the Markdown and the bibliography of a prepared document."""
    try:
        # write a json file for debugging
        if debug:
            import json

            write_file(f"{out}.debug.json", json.dumps(data, indent=2))

        # Rendering changes the data, which the other variant of the document needs as it was read
        compile_markdown(
            copy.deepcopy(data), f"{out}.md", editable, input_dir, pfs=pfs[0] if len(pfs) == 1 else None, **history
        )
        compile_bibtex(data, f"{out}.bib", input_dir)
    except Exception:
        remove_outputs(out)
        raise


def compile(
    pfs: list[str] | str,
    out: Path | str,
    input_dir: Path | str,
    editable: bool = False,
    stable: bool = False,
    metadata: dict | None = None,
    debug: bool = False,
    history: bool = False,
    github_repo: str = DEFAULT_GITHUB_REPO,
    patch_changes: bool = False,
    offline: bool = False,
):
    if isinstance(pfs, str):
        pfs = [pfs]

    data, out = prepare(pfs, out, input_dir, stable, metadata, debug)
    compile_files(
        data,
        out,
        pfs,
        input_dir,
        editable,
        debug,
        history=history,
        github_repo=github_repo,
        patch_changes=patch_changes,
        offline=offline,
    )
    return out


def remove_outputs(out: Path | str):
    """Left behind, the files of a failed or an earlier run would look like a result."""
    for extension in OUTPUT_EXTENSIONS:
        Path(f"{out}{extension}").unlink(missing_ok=True)


def compile_bibtex(data, out, input_dir: Path):
    write_file(out, merge_bibtex(data, input_dir))


def merge_bibtex(data, input_dir: Path) -> str:
    input_dir = Path(input_dir).resolve()
    return "\n".join(read_file(content_file(input_dir, REFERENCE_PATH.format(id=ref))) for ref in data["references"])


def append_requirement(target, req, sources=None):
    joined = len(target["description"]) > 0
    if joined:
        target["description"] += "\n\n" + req["description"]
    else:
        target["description"] = req["description"]
    target["notes"].extend(req["notes"])
    target["metadata"].update(req["metadata"])
    if sources is not None:
        join_sources(target, joined, req, sources)


def compile_markdown(data, out, editable, input_dir: Path, **options):
    write_file(out, render_markdown(data, editable, input_dir, **options))


def render_markdown(
    data,
    editable,
    input_dir: Path,
    history: bool = False,
    github_repo: str = DEFAULT_GITHUB_REPO,
    patch_changes: bool = False,
    pfs: str = None,
    strict: bool = False,
    offline: bool = False,
) -> str:
    input_dir = Path(input_dir).resolve()
    # create a copy of the data for the template
    context = data.copy()

    context["editable"] = editable
    # sort glossary
    context["glossary"] = sorted(context["glossary"], key=lambda x: x["term"].lower())

    # Merge individual requirements into goal and threshold requirements
    for block in context["requirements"]:
        for req in block["requirements"]:
            threshold = None
            goal = None
            for reqname in req["requirements"]:
                subreq = req["requirements"][reqname]
                if subreq.get("optional", False):
                    if goal is None:
                        goal = get_empty_requirement_part()
                    append_requirement(goal, subreq, part_sources(req, reqname))
                else:
                    if threshold is None:
                        threshold = get_empty_requirement_part()
                    append_requirement(threshold, subreq, part_sources(req, reqname))

            req["threshold"] = threshold
            req["goal"] = goal

    # replace the @title: references in the texts with the titles of the
    # referenced building blocks (soft references, read directly from disk);
    # must run before resolve_links rewrites the @alias references
    errors = resolve_titles(context, input_dir)
    # generate requirement uids, resolve the dependencies and sections aliases
    # and replace the @alias references in the texts with @sec: anchors
    errors += resolve_links(context, input_dir)
    if errors:
        raise MultipleErrors("\n".join(errors), errors)

    # combined documents never have a document history
    if history and not context.get("combined"):
        context["changelog"] = compile_changelog(
            context, input_dir, pfs or context["id"], github_repo, patch_changes, offline
        )
    else:
        context["changelog"] = None

    context["document"] = read_document_sections(input_dir)

    # read and fill the template
    template = read_template(input_dir, strict)
    return template.render(**context)
