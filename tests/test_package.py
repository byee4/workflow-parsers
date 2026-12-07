"""The package stays small: standard library and PyYAML only, one shape per parser."""
import ast
import sys
from pathlib import Path

import pytest

import workflow_parsers

PACKAGE = Path(workflow_parsers.__file__).parent


def test_package_imports_only_the_standard_library_pyyaml_and_itself():
    outside = []
    for path in sorted(PACKAGE.glob("*.py")):
        for node in ast.walk(ast.parse(path.read_text())):
            if isinstance(node, ast.Import):
                modules = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom):
                modules = [] if node.level else [node.module or ""]  # `from . import x` is the package
            else:
                continue
            outside += [f"{path.name}: {m}" for m in modules
                        if m.split(".")[0] not in sys.stdlib_module_names | {"yaml"}]
    assert outside == []


def test_each_parser_has_the_same_five_names():
    assert sorted(workflow_parsers.READERS) == ["nextflow", "snakemake"]
    for engine, reader in workflow_parsers.READERS.items():
        assert reader.ENGINE == engine
        assert all(callable(getattr(reader, name)) for name in ("paths", "entry", "units", "read"))


def test_a_root_main_nf_wins_over_snakefiles_elsewhere():
    plan = workflow_parsers.plan_from_code({
        "main.nf": "process ALIGN {\n    conda 'bioconda::star=2.7.10a'\n    script: 'run'\n}\n",
        "assets/helper/Snakefile": "rule all:\n    input: 'x'\n",
    })
    assert plan["engine"] == "nextflow" and plan["entrypoint"] == "main.nf"
    assert [s["label"] for s in plan["steps"]] == ["align-step"]


def test_no_workflow_files_is_an_import_problem():
    with pytest.raises(workflow_parsers.ImportProblem):
        workflow_parsers.plan_from_code({"README.md": "nothing here"})
