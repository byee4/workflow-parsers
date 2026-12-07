# workflow-parsers

Read a Snakemake or Nextflow pipeline's steps, software and structure from its code, without
running it.

The parsers read the workflow files as text. Nothing is executed, and nothing is installed beyond
PyYAML, so it is safe to point at a repository you don't trust.

## Install

```bash
pip install "workflow-parsers @ https://github.com/byee4/workflow-parsers/archive/refs/tags/v0.1.0.tar.gz"
```

The folder reader, command line and plan file below are on `main` (0.2.0, not yet tagged):

```bash
pip install "workflow-parsers @ https://github.com/byee4/workflow-parsers/archive/refs/heads/main.tar.gz"
```

## Use

From the command line, point it at the pipeline's folder:

```bash
python -m workflow_parsers path/to/pipeline -o workflow-plan.json
```

From Python:

```python
from workflow_parsers import files_from_folder, plan_from_code, to_document

plan = plan_from_code(files_from_folder("path/to/pipeline"))
document = to_document(plan)   # the plan as written to a file
```

Or pass the files yourself:

```python
from workflow_parsers import plan_from_code

files = {"Snakefile": open("Snakefile").read(), "envs/align.yaml": open("envs/align.yaml").read()}
plan = plan_from_code(files)   # raises workflow_parsers.ImportProblem if there is no workflow

plan["engine"]      # "snakemake" or "nextflow"
plan["steps"]       # one per rule or process that has pinned software
plan["software"]    # each exactly pinned package or versioned container image
plan["graph"]       # every rule or process, with file, line, parents and where it is used
plan["skipped"]     # what was left out, and why
```

`files` maps repository-relative paths to text. The caller decides which files to pass; the parsers
look at `Snakefile`, `*.smk`, root-level `*.py` Snakefiles, `*.nf`, conda environment files and
nf-core `meta.yml`.

## The plan file

A plan file is one JSON object, UTF-8, conventionally named `workflow-plan.json`. Its schema is
[`src/workflow_parsers/plan.schema.json`](src/workflow_parsers/plan.schema.json) (JSON Schema
2020-12), and every corpus plan is checked against it.

| Field | What it holds |
|---|---|
| `format`, `format_version`, `parser_version` | `"workflow-plan"`, `"1.0"`, and the release that wrote it |
| `source`, `engine`, `entrypoint` | how it was read, `snakemake` or `nextflow`, and the starting file |
| `steps[]` | `rule`, `file`, `label`, `title`, `software` (keys), `parents` (labels), `group`, `read` |
| `software[]` | `key`, `name`, `version`, `source_url`, `description`, `read` |
| `graph.nodes[]` | every rule or process: `id` (`<file>::<name>`), `kind`, `file`, `line`, `group`, `used[]` |
| `graph.edges[]` | `[parent id, child id]` |
| `skipped[]` | one sentence per thing left out, and why |
| `name`, `version`, `repository_url`, ... | blank: not in the code, filled by the caller |

`files_from_folder` reads `Snakefile`, `*.smk`, `*.nf`, `*.yaml`, `*.yml` and root-level `*.py`
Snakefiles. It skips links, files over 2 MB, and the folders `.git`, `.github`, `.test`, `assets`,
`docs`, `example`, `test-datasets` and `tests`.

## What is read

- **Steps.** Each Snakemake `rule`/`checkpoint` or Nextflow `process` with a conda environment or
  container. Rules with no pinned software are listed in `skipped`, not made into steps.
- **Software.** Exactly pinned conda and pip packages (`star=2.7.10a`) and container images with a
  version tag. Unpinned packages, mulled images and tags like `latest` are listed in `skipped`.
- **Structure.**
  - Snakemake: `rules.X.output` references and input patterns that match another rule's outputs;
    `include:`, `module` and `use rule` lines with their `if` branch.
  - Nextflow: `include { A as B }`, workflow and subworkflow calls, `.out` references and channel
    variables. nf-core `meta.yml` adds each tool's URL and description.
- A root `main.nf` means Nextflow, even when Snakefiles exist elsewhere in the repository.

Steps are shaped for [IGVF](https://data.igvf.org) analysis steps: labels end in `-step`, and the
IGVF-only fields (step types, content types) are left blank for the caller to fill.

## Limits

This is pattern matching, not a full parser for either language. Rules built in loops, inputs that
come from functions and channels passed through many variables can give missing or wrong arrows.
`tests/corpus/` exists to measure that.

## Each parser

`workflow_parsers.READERS` maps an engine name to a module with the same five names:

| Name | What it gives |
|---|---|
| `ENGINE` | `"snakemake"` or `"nextflow"` |
| `paths(files)` | that language's files, sorted |
| `entry(files)` | the entry point |
| `units(text)` | `(name, body)` for each rule or process in one file |
| `read(files, collector)` | adds steps, software and left-out notes; returns the code graph |

## Tests

```bash
pip install -e ".[dev]"
ruff check .
pytest -q
```

`tests/corpus/` holds three real pipelines, as a code import would keep them:

| Fixture | Language | Source | Version | Copied | Licence |
|---|---|---|---|---|---|
| `rnaseq` | Nextflow | https://github.com/nf-core/rnaseq | tag `3.28.0` (`f24c6c0`) | 2026-12-07 | MIT |
| `skipper` | Snakemake | https://github.com/yeolab/skipper | tag `v2.0.0` (`857db3e`) | 2026-12-07 | UC Regents: copying for educational, research and non-profit use |
| `stampseq` | Nextflow | https://github.com/Aravind-sunda/nf-core-stampseq | `dev` at `2a26d49` | 2026-12-07 | MIT |

Each fixture keeps its repository's `LICENSE` beside `files/`. The files are other projects' code,
copied unchanged; don't edit or reformat them.

`plan.json` records what the parsers return today, right or wrong, and the test compares exactly.
When a parser is changed on purpose, rewrite the snapshots with `python tests/snapshot.py` and
commit them on their own.
