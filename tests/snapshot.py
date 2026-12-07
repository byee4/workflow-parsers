"""Rewrite tests/corpus/<name>/plan.json with what the parsers return today.

Run it only when a parser is changed on purpose, and commit the result on its own:

    python tests/snapshot.py
"""
import json
from pathlib import Path

from workflow_parsers import plan_from_code

CORPUS = Path(__file__).parent / "corpus"


def names() -> list[str]:
    return sorted(p.name for p in CORPUS.iterdir() if (p / "files").is_dir())


def files(name: str) -> dict[str, str]:
    """A fixture's files: repository-relative path -> text."""
    root = CORPUS / name / "files"
    return {p.relative_to(root).as_posix(): p.read_bytes().decode("utf-8", "replace")
            for p in sorted(root.rglob("*")) if p.is_file()}


def plan(name: str) -> dict:
    return json.loads(json.dumps(plan_from_code(files(name))))


if __name__ == "__main__":
    for name in names():
        found = plan(name)
        (CORPUS / name / "plan.json").write_text(json.dumps(found, indent=1, sort_keys=True) + "\n")
        print(f"{name}: {len(found['steps'])} steps, {len(found['software'])} software, "
              f"{len(found['graph']['edges'])} arrows, {len(found['skipped'])} left out")
