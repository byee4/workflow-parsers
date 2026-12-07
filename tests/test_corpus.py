"""The parsers against whole real pipelines (tests/corpus).

`plan.json` records what the parsers return, right or wrong; a difference means a parser's
behaviour changed. It is rewritten on purpose with `python tests/snapshot.py`.
"""
import json

import pytest
from snapshot import CORPUS, names, plan

ENGINES = {"rnaseq": "nextflow", "skipper": "snakemake", "stampseq": "nextflow"}


def test_the_corpus_is_the_three_chosen_pipelines():
    assert names() == sorted(ENGINES)


@pytest.mark.parametrize("name", sorted(ENGINES))
def test_parsers_return_the_recorded_plan(name):
    found = plan(name)
    assert found["engine"] == ENGINES[name] and found["steps"]
    assert found == json.loads((CORPUS / name / "plan.json").read_text())
