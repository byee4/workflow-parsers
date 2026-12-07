"""Values the parsers find must fit the IGVF records they end up in.

The patterns are copied from the IGVF schema (https://api.data.igvf.org/profiles/, read
2026-12-07). The full conversion, against the live schema, is tested in the IGVF data
management portal; this keeps the parsers from drifting in between.
"""
import re

import pytest
from snapshot import names, plan

from workflow_parsers.common import clean_version

VERSION = re.compile(r"^v(?!0\.0\.0$)([0-9]+[a-zA-Z0-9]*(\.[0-9]+[a-zA-Z0-9]*){0,3})$")  # SoftwareVersion.version
SOFTWARE_NAME = re.compile(r"^[A-Za-z0-9\-_@.]+$")  # Software.name
STEP_LABEL = re.compile(r"^[a-z0-9-]+-step$")  # AnalysisStep.step_label
STEP_TITLE = re.compile(r"^[a-zA-Z\d_().,-]+(?:\s[a-zA-Z\d_().,-]+)*[step|Step]$")  # AnalysisStep.title


@pytest.mark.parametrize("name", names())
def test_corpus_values_fit_igvf(name):
    found = plan(name)
    bad = [(s["name"], s["version"]) for s in found["software"]
           if not SOFTWARE_NAME.match(s["name"]) or (s["version"] and not VERSION.match(s["version"]))]
    bad += [(s["label"], s["title"]) for s in found["steps"]
            if not STEP_LABEL.match(s["label"]) or not STEP_TITLE.match(s["title"])]
    assert bad == []


@pytest.mark.parametrize("raw, cleaned", [
    ("2.7.10a", "v2.7.10a"),
    ("v1.2.0", "v1.2.0"),
    ("1.1_3", "v1.1.3"),            # conda's spelling of R's 1.1-3
    ("4.8.0-1", "v4.8.0.1"),
    ("0.8.1.post1", "v0.8.1post1"),
    ("v1.98_1.17", "v1.98.1.17"),
    ("latest", "latest"),           # not a version: left for a person to fix
    ("", ""),
])
def test_clean_version_writes_the_igvf_form(raw, cleaned):
    assert clean_version(raw) == cleaned
    assert clean_version(cleaned) == cleaned
