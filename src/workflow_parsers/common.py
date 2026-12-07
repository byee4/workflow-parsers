"""What the workflow readers share: the software collector and small helpers.

Nothing here needs more than the standard library and PyYAML.
"""
from __future__ import annotations

import re
from typing import Any

import yaml

PIN = re.compile(r"^(?:(?P<channel>[\w.-]+)::)?(?P<name>[A-Za-z0-9_.-]+)\s*(?:==|=)\s*"
                 r"(?P<version>[A-Za-z0-9_.+!-]+?)(?:=[\w.]+)?$")


class ImportProblem(Exception):
    """The pipeline source can't be read or contradicts the form (shown on the form)."""


class Collector:
    """The steps, software and left-out notes of one import, filled in the order the code is read."""

    def __init__(self, files: dict[str, str]):
        self.files = files
        self.software: dict[str, dict[str, Any]] = {}
        self.steps: list[dict[str, Any]] = []
        self.skipped: list[str] = []

    def add_step(self, name: str, keys: list[str], where: str, path: str) -> None:
        keys = list(dict.fromkeys(keys))
        if not keys:
            self.skipped.append(f"{where}: declares no pinned conda package or versioned container; "
                                "not added as a step.")
            return
        self.steps.append({
            "rule": name, "file": path, "label": f"{label_slug(name)}-step", "title": f"{name.replace('_', ' ')} step",
            "description": "", "analysis_step_types": [], "input_content_types": [],
            "output_content_types": [], "parents": [], "software": keys,
        })

    def env(self, env_path: str, written: str) -> list[str]:
        text = self.files.get(env_path)
        if text is None:
            if not written.endswith((".yml", ".yaml")):
                self.skipped.append(f"conda: {written} is a named environment, not a file; not read.")
            else:
                self.skipped.append(f"{env_path}: conda environment file not found in the repository.")
            return []
        try:
            data = yaml.safe_load(text) or {}
        except yaml.YAMLError:
            self.skipped.append(f"{env_path}: not valid YAML; not read.")
            return []
        keys = []
        for dep in data.get("dependencies", []) if isinstance(data, dict) else []:
            if isinstance(dep, dict):
                for pip_spec in dep.get("pip", []) or []:
                    keys += self.spec(str(pip_spec), env_path, channel="pypi")
            else:
                keys += self.spec(str(dep), env_path)
        return keys

    def spec(self, spec: str, where: str, channel: str = "") -> list[str]:
        match = PIN.match(spec.strip())
        if not match:
            self.skipped.append(f"{spec} in {where}: version not pinned exactly; not added.")
            return []
        channel = match.group("channel") or channel
        if channel == "pypi":
            url = f"https://pypi.org/project/{match.group('name')}/"
        elif channel:
            url = f"https://anaconda.org/{channel}/{match.group('name')}"
        else:
            url = ""
        return [self.add_software(match.group("name"), match.group("version"), url)]

    def image(self, image: str, where: str) -> list[str]:
        ref = image.split("://", 1)[-1]
        name_part, _, tag = ref.rpartition(":")
        name = name_part.rsplit("/", 1)[-1]
        if "/" in tag or not name:
            return []
        if name.startswith("mulled-v2"):
            self.skipped.append(f"{image} ({where}): a combined (mulled) image; its tools aren't named. "
                                "Not added.")
            return []
        version = tag.split("--", 1)[0]
        if not re.match(r"^v?\d", version):
            self.skipped.append(f"{image} ({where}): tag '{tag}' isn't a version; not added.")
            return []
        return [self.add_software(name, version, "")]

    def add_software(self, name: str, version: str, source_url: str) -> str:
        version = clean_version(version)
        key = name
        existing = self.software.get(key)
        if existing and existing["version"] != version:
            key = f"{name} {version}"
            existing = self.software.get(key)
        if existing is None:
            self.software[key] = {"key": key, "name": name, "title": "", "source_url": source_url,
                                  "description": "", "version": version, "version_source_url": ""}
        elif source_url and not existing["source_url"]:
            existing["source_url"] = source_url
        return key


def clean_version(version: str) -> str:
    """A version in the form IGVF takes: v, then up to four dotted parts that each start with a digit.

    1.1_3 -> v1.1.3, 4.8.0-1 -> v4.8.0.1, 0.8.1.post1 -> v0.8.1post1. Text that does not start
    with a digit (latest, a branch name) is returned as it is.
    """
    version = str(version or "").strip()
    bare = version[1:] if version[:1] == "v" and version[1:2].isdigit() else version
    if not bare[:1].isdigit():
        return version
    bare = re.sub(r"[_+-]", ".", bare)
    return "v" + re.sub(r"\.(?=[^0-9])", "", bare)


def label_slug(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")


def line_at(text: str, offset: int) -> int:
    return text.count("\n", 0, offset) + 1


def definition_line(text: str, keyword: str, name: str) -> int:
    match = re.search(rf"^\s*{keyword}\s+{re.escape(name)}\b", text, re.M)
    return line_at(text, match.start() + len(match.group(0)) - len(match.group(0).lstrip())) if match else 0


def reaches(edges: dict[str, set[str]], start: str, target: str) -> bool:
    """`target` is `start` or one of its ancestors."""
    seen, todo = set(), [start]
    while todo:
        label = todo.pop()
        if label == target:
            return True
        if label not in seen:
            seen.add(label)
            todo.extend(edges.get(label, ()))
    return False
