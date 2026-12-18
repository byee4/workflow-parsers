"""From a pipeline's folder to a plan file: which files are read, and the file's envelope.

    python -m workflow_parsers path/to/pipeline -o workflow-plan.json

The file's shape is `plan.schema.json` in this package.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

FORMAT = "workflow-plan"
FORMAT_VERSION = "1.0"
KEEP = (".smk", ".nf", ".yaml", ".yml")
KEEP_NAMES = ("Snakefile",)
SKIP_DIRS = {".git", ".github", ".test", "assets", "docs", "example", "test-datasets", "tests"}
MAX_FILE_BYTES = 2 * 1024 * 1024


def wanted(path: str) -> bool:
    """Workflow files, conda environment files and nf-core meta.yml; a `.py` Snakefile only at the root."""
    *dirs, base = path.split("/")
    if SKIP_DIRS.intersection(dirs):
        return False
    if base.endswith(".py"):
        return not dirs
    return base in KEEP_NAMES or base.endswith(KEEP)


def files_from_folder(folder: str | Path) -> dict[str, str]:
    """Repository-relative path -> text, for the files the parsers look at. Links and big files are skipped."""
    root = Path(folder)
    found = {}
    for path in sorted(root.rglob("*")):
        relative = path.relative_to(root).as_posix()
        if path.is_symlink() or not path.is_file() or not wanted(relative):
            continue
        if path.stat().st_size <= MAX_FILE_BYTES:
            found[relative] = path.read_bytes().decode("utf-8", "replace")
    return found


def to_document(plan: dict[str, Any]) -> dict[str, Any]:
    """The plan as it is written to a file: with the format's name and version, and this package's."""
    from . import __version__

    return {"format": FORMAT, "format_version": FORMAT_VERSION, "parser_version": __version__, **plan}


def main(argv: list[str] | None = None) -> int:
    """Read command-line arguments and emit a workflow plan as JSON.

    Parameters
    ----------
    argv : list of str, optional
        Arguments excluding the program name. ``None`` reads from ``sys.argv``.

    Returns
    -------
    int
        Zero after the plan is printed or written successfully.

    Raises
    ------
    SystemExit
        If argument parsing fails or the folder contains no supported workflow.
    """
    from . import ImportProblem, plan_from_code

    parser = argparse.ArgumentParser(prog="workflow_parsers", description=__doc__.splitlines()[0])
    parser.add_argument("folder", help="the pipeline's folder (a Snakemake or Nextflow repository)")
    parser.add_argument("-o", "--output", help="where to write the plan (default: print it)")
    args = parser.parse_args(argv)
    try:
        plan = plan_from_code(files_from_folder(args.folder))
    except ImportProblem as problem:
        parser.exit(1, f"{problem}\n")
    text = json.dumps(to_document(plan), indent=1) + "\n"
    if args.output:
        Path(args.output).write_text(text)
    else:
        print(text, end="")
    return 0
