"""Snakemake, read as text: rules with a conda environment or container, and how they connect.

Steps and software: each top-level `rule`/`checkpoint` block, its `conda:` env file and `container:`.
Graph: `rules.X.output` references, and input patterns equal to another rule's output pattern
(wildcard names ignored) or the same upper-case constant (`CHROM_SIZES`). `used` comes from
`include:` lines and `module`/`use rule` lines, with the enclosing `if` branch.
"""
from __future__ import annotations

import posixpath
import re
from typing import Any

from .common import Collector, definition_line

ENGINE = "snakemake"
SNAKEFILE_PY = re.compile(r"^(?:rule|checkpoint)\s+\w+\s*:|^include\s*:", re.M)
SNAKE_SECTION = re.compile(r"^(\s+)(\w+)\s*:(.*)$")
QUOTED = re.compile(r"""(?<![\w])[rRfF]?(['"])(.*?)(?<!\\)\1""")
CONFIG_KEY = re.compile(r"""config\[\s*['"](\w+)['"]\s*\]""")
CONSTANT = re.compile(r"(?<![\w.'\"])([A-Z][A-Z0-9_]{2,})(?![\w'\"(])")


def paths(files: dict[str, str]) -> list[str]:
    """Snakefile, *.smk, and root-level .py files written as Snakefiles (yeolab/skipper: Skipper.py)."""
    found = []
    for path in sorted(files):
        base = path.rsplit("/", 1)[-1]
        if base == "Snakefile" or path.endswith(".smk"):
            found.append(path)
        elif "/" not in path and path.endswith(".py") and SNAKEFILE_PY.search(files[path]):
            found.append(path)
    return found


def entry(files: dict[str, str]) -> str:
    """Choose the Snakemake entry point from a repository file mapping.

    Parameters
    ----------
    files : dict of str to str
        Repository-relative paths mapped to file contents.

    Returns
    -------
    str
        Preferred conventional Snakefile, then a root Python Snakefile, then
        the first sorted path recognized by :func:`paths`.

    Raises
    ------
    IndexError
        If ``files`` contains no recognized Snakemake path.
    """
    found = paths(files)
    return next((p for p in ("Snakefile", "workflow/Snakefile") if p in files),
                next((p for p in found if p.endswith(".py")), found[0]))


def units(text: str):
    """`rule`/`checkpoint` blocks, including ones indented under an `if` (yeolab/skipper)."""
    lines = text.splitlines()
    for index, line in enumerate(lines):
        match = re.match(r"^(\s*)(?:rule|checkpoint)\s+(\w+)\s*:", line)
        if not match:
            continue
        indent = len(match.group(1))
        body = []
        for following in lines[index + 1:]:
            stripped = following.lstrip()
            if stripped and not stripped.startswith("#") and len(following) - len(stripped) <= indent:
                break
            body.append(following)
        yield match.group(2), "\n".join(body)


def read(files: dict[str, str], collector: Collector) -> dict[str, dict[str, Any]]:
    """Add each rule's step and software to the collector; return the graph by node id."""
    for path in paths(files):
        _collect(collector, path)
    return _graph(files)


# Top-level `rule name:` blocks; `conda:` env file and `container:` per rule.
def _collect(collector: Collector, path: str) -> None:
    text = collector.files[path]
    for line in text.splitlines():
        top = re.match(r"^(?:container|singularity):\s*['\"]([^'\"]+)['\"]", line)
        if top:
            collector.skipped.append(f"{path}: the global container {top.group(1)} is the run "
                                     "environment for every rule; not added as software.")
    for name, block in units(text):
        keys: list[str] = []
        for env in re.findall(r"conda:\s*\n?\s*['\"]([^'\"]+)['\"]", block):
            keys += collector.env(posixpath.normpath(posixpath.join(posixpath.dirname(path), env)), env)
        for image in re.findall(r"(?:container|singularity):\s*\n?\s*['\"]([^'\"]+)['\"]", block):
            keys += collector.image(image, f"rule {name}")
        collector.add_step(name, keys, f"rule {name}", path)


def _graph(files: dict[str, str]) -> dict[str, dict[str, Any]]:
    """The graph by node id (`<file>::<rule>`): same-named rules in two files stay two nodes."""
    found = paths(files)
    rules: dict[str, dict[str, Any]] = {}
    for path in found:
        for name, body in units(files[path]):
            sections = _rule_sections(body)
            rules.setdefault(f"{path}::{name}", {
                "name": name, "file": path,
                "refs": set(re.findall(r"\brules\.(\w+)\.output", sections.get("input", ""))),
                "inputs": _patterns(sections.get("input", "")),
                "outputs": _patterns(sections.get("output", "")),
            })
    used = _snakemake_uses(files, found, rules)
    producers = [(pattern, rule_id) for rule_id, rule in rules.items() for pattern in rule["outputs"]]
    graph = {}
    for rule_id, rule in rules.items():
        parents = set()
        for ref in rule["refs"]:
            same_file = f"{rule['file']}::{ref}"
            parents |= {same_file} if same_file in rules else {i for i, r in rules.items() if r["name"] == ref}
        for pattern in rule["inputs"]:
            exact = {other for output, other in producers if output == pattern}
            parents |= exact or {other for output, other in producers if _fits(pattern, output)}
        # Of same-named parents in several files (alternative modules), keep the one in this rule's file.
        parents = {p for p in parents if f"{rule['file']}::{rules[p]['name']}" not in rules
                   or rules[p]["file"] == rule["file"]}
        graph[rule_id] = {
            "id": rule_id, "name": rule["name"], "kind": "rule", "file": rule["file"],
            "line": definition_line(files[rule["file"]], "(?:rule|checkpoint)", rule["name"]),
            # a same-named rule in another file is an alternative (skipper's se_/pe_ modules), not a parent
            "parents": {p for p in parents if rules[p]["name"] != rule["name"]},
            "group": rule["file"], "used": used.get(rule_id, []),
            "where": f"{rule['file']}: rule {rule['name']} inputs"}
    return graph


def _snakemake_uses(files: dict[str, str], paths: list[str], rules: dict[str, dict[str, Any]]):
    """Rule id -> where it is brought in: `include:` lines and `use rule ... from <module>` lines."""
    by_file: dict[str, list[str]] = {}
    for rule_id, rule in rules.items():
        by_file.setdefault(rule["file"], []).append(rule_id)
    used: dict[str, list[dict[str, Any]]] = {}

    def add(path, lines, index, target, names=None):
        for rule_id in by_file.get(target, []):
            if names is None or "*" in names or rules[rule_id]["name"] in names:
                used.setdefault(rule_id, []).append({"file": path, "line": index + 1,
                                                     "text": lines[index].strip(),
                                                     "context": _branch(lines, index)})

    for path in paths:
        lines = files[path].splitlines()
        here = posixpath.dirname(path)
        modules = {}
        for index, line in enumerate(lines):
            include = re.match(r"\s*include\s*:\s*['\"]([^'\"]+)['\"]", line)
            if include:
                add(path, lines, index, posixpath.normpath(posixpath.join(here, include.group(1))))
            module = re.match(r"(\s*)module\s+(\w+)\s*:", line)
            if module:
                block = []
                for following in lines[index + 1:]:
                    if following.strip() and len(following) - len(following.lstrip()) <= len(module.group(1)):
                        break
                    block.append(following)
                snakefile = re.search(r"snakefile\s*:\s*['\"]([^'\"]+)['\"]", "\n".join(block))
                if snakefile:
                    modules[module.group(2)] = posixpath.normpath(posixpath.join(here, snakefile.group(1)))
        for index, line in enumerate(lines):
            use = re.match(r"\s*use\s+rule\s+(.+?)\s+from\s+(\w+)", line)
            if use and use.group(2) in modules:
                add(path, lines, index, modules[use.group(2)], {n.strip() for n in use.group(1).split(",")})
    return used


def _branch(lines: list[str], index: int) -> str:
    """The `if`/`elif`/`else` line a line sits under, if any; `elif`/`else` say what came before."""
    def indent(line):
        return len(line) - len(line.lstrip())

    def header(line):
        return line.strip().rstrip(":").strip()

    for above in range(index - 1, -1, -1):
        line = lines[above]
        if not line.strip() or line.lstrip().startswith("#") or indent(line) >= indent(lines[index]):
            continue
        if not re.match(r"(if|elif|else)\b", header(line)):
            return ""
        before: list[str] = []
        if not header(line).startswith("if"):
            for earlier in lines[above - 1::-1]:  # the if/elif branches above it, at its indent
                if not earlier.strip() or earlier.lstrip().startswith("#") or indent(earlier) > indent(line):
                    continue
                if indent(earlier) < indent(line) or not re.match(r"(if|elif)\b", header(earlier)):
                    break
                before.insert(0, header(earlier))
                if header(earlier).startswith("if"):
                    break
        return f"{header(line)} (after {'; '.join(before)})" if before else header(line)
    return ""


def _rule_sections(body: str) -> dict[str, str]:
    lines = body.splitlines()
    indents = [len(m.group(1)) for m in (SNAKE_SECTION.match(line) for line in lines) if m]
    if not indents:
        return {}
    level = min(indents)
    found: dict[str, list[str]] = {}
    current = None
    for line in lines:
        match = SNAKE_SECTION.match(line)
        if match and len(match.group(1)) == level:
            current = match.group(2)
            found[current] = [match.group(3)]
        elif current:
            found[current].append(line)
    return {k: "\n".join(v) for k, v in found.items()}


def _patterns(section: str) -> set[str]:
    """Path patterns with wildcards as `{}` (`{{x}}` in expand() too); constants as `const:NAME`."""
    found = {f"const:{name}" for name in CONFIG_KEY.findall(section)}
    section = CONFIG_KEY.sub("", section)
    for _, value in QUOTED.findall(section):
        if "/" in value or "." in value:
            found.add(re.sub(r"\{+[^{}]*\}+", "{}", value))
    for constant in CONSTANT.findall(section):
        found.add(f"const:{constant}")
    return found


def _fits(pattern: str, other: str) -> bool:
    """Same file: equal, or a wildcard in one stands for text in the other ({ref} and genome)."""
    if pattern == other:
        return True
    if pattern.startswith("const:") or other.startswith("const:"):
        return False
    return any(re.fullmatch(re.escape(a).replace(r"\{\}", ".+"), b) for a, b in ((pattern, other), (other, pattern)))
