"""From a folder to a plan file, and the file's schema (src/workflow_parsers/plan.schema.json)."""
import json
from pathlib import Path

import jsonschema
import pytest
from snapshot import CORPUS, names, plan

import workflow_parsers
from workflow_parsers import folder

SCHEMA = json.loads((Path(workflow_parsers.__file__).parent / "plan.schema.json").read_text())


def test_the_schema_is_a_valid_schema():
    jsonschema.Draft202012Validator.check_schema(SCHEMA)


@pytest.mark.parametrize("name", names())
def test_every_corpus_plan_fits_the_schema(name):
    jsonschema.Draft202012Validator(SCHEMA).validate(workflow_parsers.to_document(plan(name)))


@pytest.mark.parametrize("name", names())
def test_reading_the_folder_gives_the_recorded_plan(name):
    files = workflow_parsers.files_from_folder(CORPUS / name / "files")
    assert json.loads(json.dumps(workflow_parsers.plan_from_code(files))) == plan(name)


def test_the_schema_refuses_an_unknown_field_and_a_wrong_engine():
    document = workflow_parsers.to_document(plan("stampseq"))
    validator = jsonschema.Draft202012Validator(SCHEMA)
    assert list(validator.iter_errors({**document, "surprise": 1}))
    assert list(validator.iter_errors({**document, "engine": "wdl"}))


def test_folder_reading_skips_tests_assets_links_and_nested_python(tmp_path):
    for path in ("Snakefile", "rules/a.smk", "envs/a.yaml", "Pipeline.py", "tests/Snakefile",
                 "assets/x/Snakefile", "scripts/helper.py", "README.md"):
        (tmp_path / path).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / path).write_text("rule a:\n    input: 'x'\n")
    (tmp_path / "linked.smk").symlink_to(tmp_path / "Snakefile")
    assert sorted(folder.files_from_folder(tmp_path)) == ["Pipeline.py", "Snakefile", "envs/a.yaml", "rules/a.smk"]


def test_command_line_writes_a_plan_file_that_fits_the_schema(tmp_path):
    out = tmp_path / "workflow-plan.json"
    assert folder.main([str(CORPUS / "stampseq" / "files"), "-o", str(out)]) == 0
    document = json.loads(out.read_text())
    jsonschema.Draft202012Validator(SCHEMA).validate(document)
    assert document["format"] == "workflow-plan" and document["engine"] == "nextflow"


def test_command_line_says_when_there_is_no_workflow(tmp_path, capsys):
    (tmp_path / "notes.yaml").write_text("a: 1\n")
    with pytest.raises(SystemExit) as stop:
        folder.main([str(tmp_path)])
    assert stop.value.code == 1 and "No igvf-pipeline.yaml manifest" in capsys.readouterr().err
