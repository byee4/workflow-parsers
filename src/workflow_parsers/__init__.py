"""Read a pipeline's steps, software and structure from its code, without running it.

One module per workflow language (`snakemake`, `nextflow`). Each has `ENGINE`, `paths(files)` (its
files), `entry(files)` (the entry point), `units(text)` (each rule or process in one file) and
`read(files, collector)`, which adds steps, software and left-out notes to the collector and returns
the code graph: every rule or process by id (`<file>::<name>`) with its line, group, parents and
`used` (where it is brought in or called).

`plan_from_code(files)` picks the reader and builds the import plan. Each step whose rule has a
conda environment or container becomes an analysis step, and each exactly pinned package or
versioned container image a software version. Parents are read statically and can be wrong for
unusual code; every value read is marked in `record["read"][field]` with where it came from.

The steps are shaped for IGVF analysis steps (`<rule>-step` labels, blank IGVF lists to fill in).

Import rule: this package imports only the standard library, PyYAML and itself.
"""
from __future__ import annotations

from typing import Any

from . import nextflow, snakemake
from .common import Collector, ImportProblem, label_slug, reaches
from .folder import files_from_folder, to_document

__version__ = "0.2.0"
__all__ = ["READERS", "ImportProblem", "files_from_folder", "plan_from_code", "to_document"]

READERS = {snakemake.ENGINE: snakemake, nextflow.ENGINE: nextflow}
MAX_PARENTS = 40


def plan_from_code(files: dict[str, str]) -> dict[str, Any]:
    """Build an import plan from workflow source files.

    Parameters
    ----------
    files : dict[str, str]
        File contents keyed by repository-relative paths. A root
        ``main.nf`` selects Nextflow. Otherwise Snakemake takes precedence
        when both readers recognize files.

    Returns
    -------
    dict[str, Any]
        The engine, entry point, steps, software, graph and skipped items.
        The graph includes rules and processes without pinned software.
        Repository metadata such as the name and version starts empty.

    Raises
    ------
    ImportProblem
        If neither reader recognizes a workflow file.
    """
    reader: Any = snakemake
    if "main.nf" in files:  # a root main.nf is the pipeline; Snakefiles elsewhere are helpers
        reader = nextflow
    elif not snakemake.paths(files):
        if not nextflow.paths(files):
            raise ImportProblem("No igvf-pipeline.yaml manifest, Snakefile, .smk or .nf file found.")
        reader = nextflow
    collector = Collector(files)
    graph = reader.read(files, collector)
    plan = {
        "source": f"{reader.ENGINE} code", "name": "", "engine": reader.ENGINE, "repository_url": "",
        "description": "", "preferred_assay_titles": [], "version": "", "source_url": "",
        "entrypoint": reader.entry(files), "git_commit": "", "container_image": "", "workflow_definition": "",
        "software": list(collector.software.values()), "steps": collector.steps,
        "skipped": collector.skipped,
    }
    _attach(plan, graph)
    if reader is nextflow:
        nextflow.software_from_meta(plan, files)
    return plan


def _attach(plan: dict[str, Any], graph: dict[str, dict[str, Any]]) -> None:
    """Keep the code graph in the plan and give each step its group and parents from it."""
    plan["graph"] = {
        "nodes": [{key: node[key] for key in ("id", "name", "kind", "file", "line", "group", "used")}
                  for node in graph.values()],
        "edges": [[parent, node["id"]] for node in graph.values() for parent in sorted(node["parents"])],
    }
    labels = {s["label"] for s in plan["steps"]}
    by_label = {f"{label_slug(node['name'])}-step": node for node in graph.values()}
    edges: dict[str, set[str]] = {s["label"]: set(s.get("parents") or []) for s in plan["steps"]}
    for step in plan["steps"]:
        node = graph.get(f"{step.get('file')}::{step.get('rule')}") or by_label.get(step["label"])
        if node is None:
            continue
        step["group"] = step.get("group") or node["group"]
        if step.get("parents"):
            continue
        parents = sorted({f"{label_slug(graph[p]['name'])}-step" for p in node["parents"]} - {step["label"]})
        # Static reading over-connects (both branches of an if, broad wildcards); never close a loop.
        parents = [p for p in parents if p in labels and not reaches(edges, p, step["label"])][:MAX_PARENTS]
        if parents:
            step["parents"] = parents
            edges[step["label"]] |= set(parents)
            step.setdefault("read", {})["parents"] = node["where"]
