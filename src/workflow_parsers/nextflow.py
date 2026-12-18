"""Nextflow, read as text: processes with a conda spec or container, and how they connect.

Steps and software: each `process NAME { ... }`, its `conda` spec string or env file and `container`.
Graph: `include { A as B } from './path'` resolves names; a workflow body's calls `B(args)` and
references `B.out.x` give the edges. Channel variables assigned from `B.out` carry it along;
`.out.versions` (nf-core's version collection) is ignored, or everything would feed MultiQC.
A subworkflow's `take:` inputs get the sources of the caller's arguments, in order.
For modules with an nf-core `meta.yml`, software gets its source URL and description.
"""
from __future__ import annotations

import posixpath
import re
from typing import Any

import yaml

from .common import Collector, definition_line, line_at

ENGINE = "nextflow"
IMAGE = re.compile(r"""['"]([^'"\s]+:[^'"\s]+)['"]""")
INCLUDE = re.compile(r"include\s*\{([^}]*)\}\s*from\s*['\"]([^'\"]+)['\"]")
WORKFLOW = re.compile(r"^\s*workflow\s+(\w+)?\s*\{", re.M)
OUT_REF = re.compile(r"\b(\w+)\.out\b(?:\.(\w+))?")
SECTION = re.compile(r"^\s*(take|main|emit)\s*:", re.M)
MAX_DEPTH = 12


def paths(files: dict[str, str]) -> list[str]:
    """List Nextflow source paths in lexical order.

    Parameters
    ----------
    files : dict of str to str
        Repository-relative paths mapped to file contents.

    Returns
    -------
    list of str
        Sorted paths whose names end in ``.nf``.
    """
    return sorted(p for p in files if p.endswith(".nf"))


def entry(files: dict[str, str]) -> str:
    """Choose the Nextflow entry point from a repository file mapping.

    Parameters
    ----------
    files : dict of str to str
        Repository-relative paths mapped to file contents.

    Returns
    -------
    str
        ``main.nf`` when present, otherwise the first sorted Nextflow path.

    Raises
    ------
    IndexError
        If ``files`` contains no ``.nf`` path.
    """
    return "main.nf" if "main.nf" in files else paths(files)[0]


def units(text: str):
    """Yield process names and bodies from Nextflow source text.

    Parameters
    ----------
    text : str
        Nextflow source containing zero or more process definitions.

    Yields
    ------
    tuple of str
        Process name and the text enclosed by its outermost braces.
    """
    for match in re.finditer(r"^\s*process\s+(\w+)\s*\{", text, re.M):
        depth, end = 1, match.end()
        while depth and end < len(text):
            depth += {"{": 1, "}": -1}.get(text[end], 0)
            end += 1
        yield match.group(1), text[match.end():end - 1]


def read(files: dict[str, str], collector: Collector) -> dict[str, dict[str, Any]]:
    """Add each process's step and software to the collector; return the graph by node id."""
    for path in paths(files):
        _collect(collector, path)
    return _Nextflow(files).run(entry(files))


# `process NAME { ... }`; `conda` spec string or env file; `container` image(s).
def _collect(collector: Collector, path: str) -> None:
    text = collector.files[path]
    base = posixpath.dirname(path)
    for name, block in units(text):
        keys: list[str] = []
        for value in re.findall(r"^\s*conda\s+['\"]([^'\"]+)['\"]", block, re.M):
            if value.endswith((".yml", ".yaml")):
                env = value.replace("${moduleDir}", base).replace("$moduleDir", base)
                env = env.replace("${projectDir}/", "").replace("$projectDir/", "")
                keys += collector.env(posixpath.normpath(env if "/" in env else posixpath.join(base, env)), value)
            else:
                for spec in value.split():
                    keys += collector.spec(spec, f"process {name}")
        statement = re.search(r"^\s*container\s+(.+?)(?=^\s*(?:input|output|script|shell|exec|when|"
                              r"stub|conda|tag|label|publishDir|cpus|memory|time)\b|\Z)",
                              block, re.M | re.S)
        if statement:
            for image in IMAGE.findall(statement.group(1)):
                keys += collector.image(image, f"process {name}")
        collector.add_step(name, keys, f"process {name}", path)


class _Nextflow:
    def __init__(self, files: dict[str, str]):
        self.files = files
        self.nodes: dict[str, dict[str, Any]] = {}  # by process name; parents are names too
        self.calls_seen: dict[tuple[str, str, str], int] = {}

    def run(self, entry: str) -> dict[str, dict[str, Any]]:
        """The graph by node id (`<file>::<process>`), parents as ids."""
        if entry not in self.files:
            return {}
        bodies = self._workflows(entry)
        body = bodies.get("") or next(iter(bodies.values()), None)
        if body is not None:
            self._evaluate(entry, body, [], [], depth=0)
        ids = {name: node["id"] for name, node in self.nodes.items()}
        return {node["id"]: {**node, "parents": {ids[p] for p in node["parents"] if p in ids}}
                for node in self.nodes.values()}

    def _call_line(self, path: str, alias: str, within: str) -> int:
        """Line of this call: the n-th `ALIAS (` in the file, n counting its calls in this workflow run."""
        key = (path, alias, within)
        seen = self.calls_seen[key] = self.calls_seen.get(key, 0) + 1
        found = [m.start() for m in re.finditer(rf"(?<![.\w]){re.escape(alias)}\s*\(", self.files.get(path, ""))]
        return line_at(self.files[path], found[min(seen, len(found)) - 1]) if found else 0

    def _workflows(self, path: str) -> dict[str, str]:
        text = _strip_comments(self.files.get(path, ""))
        found = {}
        for match in WORKFLOW.finditer(text):
            found[match.group(1) or ""] = _braced(text, match.end())
        return found

    def _names(self, path: str) -> dict[str, tuple[str, str, str]]:
        """Callable names in a file: alias -> (kind, file, name) for processes and workflows."""
        text = _strip_comments(self.files.get(path, ""))
        names: dict[str, tuple[str, str, str]] = {}
        for listed, target in INCLUDE.findall(text):
            resolved = self._resolve(path, target)
            if resolved is None:
                continue
            for name, alias in re.findall(r"(\w+)(?:\s+as\s+(\w+))?", listed):  # `;` or newlines between
                alias = alias or name
                kind = self._kind(resolved, name)
                if kind:
                    names[alias] = (kind, resolved, name)
        for name, _ in units(text):
            names.setdefault(name, ("process", path, name))
        for name in self._workflows(path):
            if name:
                names.setdefault(name, ("workflow", path, name))
        return names

    def _resolve(self, path: str, target: str) -> str | None:
        if not target.startswith("."):
            return None  # plugin/... or an absolute path
        base = posixpath.normpath(posixpath.join(posixpath.dirname(path), target))
        for candidate in (base, f"{base}.nf", f"{base}/main.nf"):
            if candidate in self.files:
                return candidate
        return None

    def _kind(self, path: str, name: str) -> str:
        text = _strip_comments(self.files.get(path, ""))
        if re.search(rf"^\s*process\s+{re.escape(name)}\s*\{{", text, re.M):
            return "process"
        if re.search(rf"^\s*workflow\s+{re.escape(name)}\s*\{{", text, re.M):
            return "workflow"
        return ""

    def _evaluate(self, path: str, body: str, group: list[str], inputs: list[set[str]],
                  depth: int) -> dict[str, set[str]]:
        """Walk a workflow body; returns its emits (name -> processes). Records process nodes."""
        if depth > MAX_DEPTH:
            return {}
        names = self._names(path)
        sections = _sections(body)
        variables: dict[str, set[str]] = {}
        for index, take in enumerate(_take_names(sections.get("take", ""))):
            variables[take] = set(inputs[index]) if index < len(inputs) else set()
        outs: dict[str, dict[str, set[str]]] = {}  # alias -> output name -> processes

        def sources(expr: str) -> set[str]:
            found: set[str] = set()
            for alias, output in OUT_REF.findall(expr):
                if output == "versions" or alias not in outs:
                    continue
                emitted = outs[alias]  # an output name we didn't find stands for all of them
                found |= emitted[output] if output in emitted else set().union(*emitted.values())
            for alias in re.findall(r"\b(\w+)\s*\(\s*\)", expr):  # `X(...).reads`, its arguments cut
                if alias in outs:
                    found |= set().union(*outs[alias].values())
            for word in set(re.findall(r"\b[a-z_]\w*\b", expr)) & set(variables):
                found |= variables[word]
            return found

        main = sections.get("main", body)
        for kind, _, text in _statements(main, names):
            if kind == "assign":
                target, expr = text
                held = outs.get(expr.strip())
                if held is not None:  # `ch = STAR_ALIGN`, then `ch.out.bam`: both branches of an if add up
                    kept = outs[target] = {**outs.get(target, {})}
                    for output, found in held.items():
                        kept[output] = kept.get(output, set()) | found
                variables[target] = variables.get(target, set()) | sources(expr)
                continue
            alias, args = text
            call_kind, call_path, call_name = names[alias]
            arg_sources = [sources(a) for a in _split_args(args)]
            if call_kind == "process":
                node = self.nodes.setdefault(call_name, {
                    "id": f"{call_path}::{call_name}", "name": call_name, "kind": "process",
                    "file": call_path, "line": definition_line(self.files.get(call_path, ""), "process", call_name),
                    "parents": set(), "group": " > ".join(group) or "main", "used": [],
                    "where": f"{path}: {alias}(...)"})
                node["used"].append({"file": path, "line": self._call_line(path, alias, " > ".join(group)),
                                     "text": f"{alias}(...)", "context": " > ".join(group) or "main"})
                node["parents"] |= set().union(*arg_sources) if arg_sources else set()
                outs[alias] = {"": {call_name}}
                for output in _process_emits(self.files.get(call_path, ""), call_name):
                    outs[alias][output] = {call_name}
            else:
                callee = self._workflows(call_path).get(call_name)
                if callee is None:
                    continue
                called = self._evaluate(call_path, callee, [*group, alias], arg_sources, depth + 1)
                outs[alias] = called or {"": set()}
        emits: dict[str, set[str]] = {}
        for entry in sections.get("emit", "").splitlines():
            match = re.match(r"\s*(\w+)\s*=\s*(.+)", entry)
            if match and match.group(1) != "versions":
                emits[match.group(1)] = sources(match.group(2))
        return emits


def _strip_comments(text: str) -> str:
    text = re.sub(r"/\*.*?\*/", "", text, flags=re.S)
    return re.sub(r"(?m)(^|[^:])//.*$", r"\1", text)


def _braced(text: str, start: int) -> str:
    depth, end = 1, start
    while depth and end < len(text):
        depth += {"{": 1, "}": -1}.get(text[end], 0)
        end += 1
    return text[start:end - 1]


def _sections(body: str) -> dict[str, str]:
    marks = list(SECTION.finditer(body))
    if not marks:
        return {"main": body}
    found = {}
    for index, match in enumerate(marks):
        end = marks[index + 1].start() if index + 1 < len(marks) else len(body)
        found[match.group(1)] = body[match.end():end]
    return found


def _take_names(take: str) -> list[str]:
    return [m.group(1) for m in (re.match(r"\s*(\w+)", line) for line in take.splitlines()) if m]


def _statements(main: str, names: dict[str, tuple[str, str, str]]):
    """Calls of known names and assignments, in order: ("call", pos, (alias, args)) / ("assign", ...)."""
    events = []
    for match in re.finditer(r"\b(\w+)\s*\(", main):
        if match.group(1) in names and not main[:match.start()].rstrip().endswith("."):
            events.append((match.start(), "call", (match.group(1), _parened(main, match.end()))))
    for match in re.finditer(r"(?m)^\s*(?:def\s+)?(\w+)\s*=(?!=)\s*", main):
        events.append((match.start(), "assign", (match.group(1), _statement_text(main, match.end()))))
    for match in re.finditer(r"\.set\s*\{\s*(\w+)\s*\}", main):
        expr = main[_statement_start(main, match.start()):match.start()]
        events.append((match.start(), "assign", (match.group(1), _without_call_args(expr, names))))
    for position, kind, text in sorted(events, key=lambda e: e[0]):
        yield kind, position, text


def _parened(text: str, start: int) -> str:
    depth, end = 1, start
    while depth and end < len(text):
        depth += {"(": 1, ")": -1}.get(text[end], 0)
        end += 1
    return text[start:end - 1]


def _statement_text(text: str, start: int) -> str:
    """From `start` to the end of the line, plus following lines while brackets are open or the
    next line carries the statement on: a chained call (`.map`) or a ternary branch (`?`, `:`)."""
    depth, end = 0, start
    while end < len(text):
        char = text[end]
        depth += {"(": 1, "[": 1, "{": 1, ")": -1, "]": -1, "}": -1}.get(char, 0)
        if char == "\n" and depth <= 0 and not text[end:].lstrip().startswith((".", "?", ":")):
            break
        end += 1
    return text[start:end]


def _statement_start(text: str, end: int) -> int:
    """Where the statement ending at `end` begins: back over lines that carry it on (they start
    with a dot or a closing bracket) and lines inside brackets it closes."""
    start = text.rfind("\n", 0, end) + 1
    while start:
        part = text[start:end]
        opened = sum(part.count(c) for c in "([{") - sum(part.count(c) for c in ")]}")
        if opened >= 0 and not text[start:].lstrip().startswith((".", ")", "]", "}", "?", ":")):
            break
        start = text.rfind("\n", 0, start - 1) + 1
    return start


def _without_call_args(expr: str, names: dict[str, tuple[str, str, str]]) -> str:
    """`X ( a, b ).reads` -> `X().reads`: what a call was given is not what comes out of it."""
    for match in reversed(list(re.finditer(r"\b(\w+)\s*\(", expr))):
        if match.group(1) in names:
            expr = expr[:match.end()] + expr[match.end() + len(_parened(expr, match.end())):]
    return expr


def _split_args(args: str) -> list[str]:
    parts, depth, current = [], 0, ""
    for char in args:
        if char == "," and depth == 0:
            parts.append(current)
            current = ""
            continue
        depth += {"(": 1, "[": 1, "{": 1, ")": -1, "]": -1, "}": -1}.get(char, 0)
        current += char
    if current.strip():
        parts.append(current)
    return parts


def _process_emits(text: str, name: str) -> list[str]:
    for found, block in units(text):
        if found == name:
            return re.findall(r"emit:\s*(\w+)", block)
    return []


# --- software from nf-core meta.yml --------------------------------------------------------------


def software_from_meta(plan: dict[str, Any], files: dict[str, str]) -> None:
    """Enrich collected software from nf-core ``meta.yml`` files.

    Project URLs and descriptions are copied only when the matching software
    record lacks a stronger value. Invalid metadata files are ignored.

    Parameters
    ----------
    plan : dict
        Import plan whose ``software`` records are updated in place.
    files : dict of str to str
        Repository-relative paths mapped to file contents.
    """
    tools: dict[str, tuple[dict[str, Any], str]] = {}
    for path in sorted(p for p in files if p.endswith("/meta.yml")):
        try:
            meta = yaml.safe_load(files[path])
        except yaml.YAMLError:
            continue
        for entry in (meta.get("tools") or []) if isinstance(meta, dict) else []:
            if isinstance(entry, dict):
                for tool, details in entry.items():
                    if isinstance(details, dict):
                        tools.setdefault(str(tool).lower(), (details, path))
    for software in plan["software"]:
        name = software["name"].lower()
        bare = name.split("-", 1)[-1] if name.startswith(("bioconductor-", "r-", "perl-", "python-")) else name
        found = tools.get(name) or tools.get(bare)
        if found is None:
            continue
        details, path = found
        marks = software.setdefault("read", {})
        url = next((u for u in (details.get(k) for k in ("homepage", "documentation", "tool_dev_url"))
                    if isinstance(u, str) and re.match(r"^https://\S+$", u.strip())), "")
        generated = software.get("source_url", "").startswith("https://anaconda.org/")  # from the conda channel
        if url and (not software.get("source_url") or generated):
            software["source_url"], marks["source_url"] = url.strip(), path
        text = " ".join(str(details.get("description") or "").split())[:1000]
        if text and not software.get("description"):
            software["description"], marks["description"] = text, path
