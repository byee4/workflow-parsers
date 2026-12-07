"""Nextflow links found by comparing with BioFlow-Insight on nf-core-stampseq (issue 3).

Cut down from that pipeline: a subworkflow whose emits come from different processes through
`def` variables, and a channel built over several lines inside an `if` block.
"""
from snapshot import plan

from workflow_parsers import plan_from_code


def _process(name: str) -> str:
    return f'process {name} {{\n    conda "bioconda::{name.lower()}=1.0"\n    output:\n    path "x", emit: out\n}}\n'


FILES = {
    "main.nf": """
include { PREPROCESS } from './subworkflows/preprocess'
include { DEPTH      } from './modules/depth'
include { FILTER     } from './modules/filter'
include { NORMALIZE  } from './modules/normalize'
include { CALL       } from './modules/call'

workflow {
    main:
    PREPROCESS ( ch_reads )
    CALL ( PREPROCESS.out.bams )
    NORMALIZE ( PREPROCESS.out.counts )
    ch_called = CALL.out.out
    if (params.depth) {
        DEPTH ( ch_called )
        ch_filter_input = ch_called
            .join(DEPTH.out.out.map { meta, depth -> [ meta.id, depth ] })
            .map { _id, meta, depth -> [ meta, depth ] }
    } else {
        ch_filter_input = ch_called
            .map { meta -> [ meta, [] ] }
    }
    FILTER ( ch_filter_input )
}
""",
    "subworkflows/preprocess.nf": """
include { TRIM  } from '../modules/trim'
include { QC    } from '../modules/qc'
include { ALIGN } from '../modules/align'
include { COUNT } from '../modules/count'

workflow PREPROCESS {
    take:
    reads

    main:
    QC ( reads )
    TRIM ( reads )
    ALIGN ( TRIM.out.out )
    def ch_all_bams = ALIGN.out.out
    COUNT ( ch_all_bams )

    emit:
    bams   = ch_all_bams
    counts = COUNT.out.out
}
""",
    **{f"modules/{name.lower()}.nf": _process(name)
       for name in ("TRIM", "QC", "ALIGN", "COUNT", "DEPTH", "FILTER", "NORMALIZE", "CALL")},
}


def _parents(found: dict) -> dict[str, list[str]]:
    return {step["rule"]: sorted(p.removesuffix("-step") for p in step["parents"]) for step in found["steps"]}


def test_a_subworkflow_output_links_only_the_process_that_emits_it():
    parents = _parents(plan_from_code(FILES))
    assert parents["CALL"] == ["align"]        # .out.bams: a `def` variable set from ALIGN, not QC or TRIM
    assert parents["NORMALIZE"] == ["count"]   # .out.counts
    assert parents["COUNT"] == ["align"]       # the `def` variable used inside the subworkflow


def test_a_channel_built_over_several_lines_keeps_its_sources():
    parents = _parents(plan_from_code(FILES))
    assert parents["FILTER"] == ["call", "depth"]


def test_stampseq_links_checked_by_hand():
    edges = {(a.split("::")[1], b.split("::")[1]) for a, b in plan("stampseq")["graph"]["edges"]}
    assert ("SITE_DEPTH_SC", "FILTER_SITE_FRAC_SC") in edges   # subworkflows/local/sc_marine/main.nf:124
    assert ("STAR_ALIGN", "MARINE_BULK") in edges              # bams_with_strand comes from the BAMs
    assert ("MERGE_COUNTS", "NORMALIZE_EDITS_SAILOR") in edges
    for wrong in [("FASTQC", "MARINE_BULK"), ("FASTP", "SAILOR"), ("FASTQC", "SAILOR"),
                  ("FEATURECOUNTS", "MARINE_BULK")]:
        assert wrong not in edges
