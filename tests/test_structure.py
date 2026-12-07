"""Pipeline structure read from code: parents, groups, nf-core meta.yml, the graph."""
from workflow_parsers import plan_from_code, snakemake

# Cut down from nf-core/smrnaseq 2.4.1: a multi-line include with aliases and no `;`, a subworkflow
# with take/emit, the nf-core versions channel, and both branches of an if feeding one channel.
NF_FILES = {
    "main.nf": """
include { NFCORE_DEMO } from './workflows/demo'
workflow {
    main:
    NFCORE_DEMO ()
}
""",
    "workflows/demo.nf": """
include { CAT_FASTQ                       } from '../modules/nf-core/cat/fastq/main'
include { FASTP                           } from '../modules/nf-core/fastp'
include { BOWTIE_BUILD                    } from '../modules/nf-core/bowtie/build/main'
include {   BOWTIE_ALIGN as MAP_MATURE
            BOWTIE_ALIGN as MAP_HAIRPIN   } from '../modules/nf-core/bowtie/align/main'
include { QUANT                           } from '../subworkflows/local/quant'
include { MULTIQC                         } from '../modules/nf-core/multiqc/main'

workflow NFCORE_DEMO {
    main:
    ch_versions = channel.empty()
    CAT_FASTQ ( ch_input )
    ch_versions = ch_versions.mix(CAT_FASTQ.out.versions)
    FASTP ( CAT_FASTQ.out.reads )
    ch_versions = ch_versions.mix(FASTP.out.versions)
    if (params.skip_fastp) {
        ch_reads = CAT_FASTQ.out.reads
    } else {
        ch_reads = FASTP.out.reads
    }
    BOWTIE_BUILD ( params.fasta )
    MAP_MATURE ( ch_reads, BOWTIE_BUILD.out.index )
    QUANT ( MAP_MATURE.out.bam )
    MULTIQC ( FASTP.out.json.mix(QUANT.out.stats), ch_versions )
}
""",
    "subworkflows/local/quant/main.nf": """
include { SAMTOOLS_SORT } from '../../../modules/nf-core/samtools/sort/main'
workflow QUANT {
    take:
    ch_bam // channel: [ val(meta), bam ]

    main:
    SAMTOOLS_SORT ( ch_bam )

    emit:
    stats    = SAMTOOLS_SORT.out.bam
    versions = SAMTOOLS_SORT.out.versions
}
""",
    "modules/nf-core/fastp/meta.yml": """
name: fastp
tools:
  - fastp:
      description: |
        A tool designed to provide fast all-in-one preprocessing for FastQ files.
      homepage: https://github.com/OpenGene/fastp
      documentation: https://github.com/OpenGene/fastp
""",
}
for path, tool, version in (("cat/fastq", "coreutils", "9.5"), ("fastp", "fastp", "0.23.4"),
                            ("bowtie/build", "bowtie", "1.3.1"), ("bowtie/align", "bowtie", "1.3.1"),
                            ("samtools/sort", "samtools", "1.21"), ("multiqc", "multiqc", "1.25")):
    name = path.upper().replace("/", "_")
    NF_FILES[f"modules/nf-core/{path}/main.nf"] = (
        f"process {name} {{\n    conda 'bioconda::{tool}={version}'\n    output:\n"
        f"    path '*', emit: out\n    script: 'run'\n}}\n")


def _steps(plan):
    return {s["label"]: s for s in plan["steps"]}


def test_nextflow_parents_follow_calls_channels_and_subworkflows():
    plan = plan_from_code(NF_FILES)
    steps = _steps(plan)
    assert steps["fastp-step"]["parents"] == ["cat-fastq-step"]
    # both branches of the if feed ch_reads; the bowtie index comes from BOWTIE_BUILD
    assert steps["bowtie-align-step"]["parents"] == ["bowtie-build-step", "cat-fastq-step", "fastp-step"]
    # through the subworkflow's take: input
    assert steps["samtools-sort-step"]["parents"] == ["bowtie-align-step"]
    assert steps["samtools-sort-step"]["group"] == "NFCORE_DEMO > QUANT"
    # through emit:, and not from every step via the versions channel
    assert steps["multiqc-step"]["parents"] == ["fastp-step", "samtools-sort-step"]
    assert steps["fastp-step"]["read"]["parents"] == "workflows/demo.nf: FASTP(...)"
    assert steps["cat-fastq-step"]["parents"] == [] and "read" not in steps["cat-fastq-step"]


def test_nextflow_software_details_come_from_nf_core_meta_yml():
    plan = plan_from_code(NF_FILES)
    software = {s["name"]: s for s in plan["software"]}
    assert software["fastp"]["source_url"] == "https://github.com/OpenGene/fastp"
    assert software["fastp"]["description"].startswith("A tool designed to provide fast all-in-one")
    assert software["fastp"]["read"] == {"source_url": "modules/nf-core/fastp/meta.yml",
                                        "description": "modules/nf-core/fastp/meta.yml"}
    assert software["fastp"]["title"] == ""  # left for the AI model or the reviewer
    # no meta.yml: the conda channel page stays
    assert software["samtools"]["source_url"] == "https://anaconda.org/bioconda/samtools"
    assert "read" not in software["samtools"]


ENV = "dependencies:\n  - bioconda::{tool}={version}\n"

# Cut down from yeolab/skipper v2.0.0: the entry is Skipper.py, a rule indented under an `if`,
# config["NAME"] vs NAME, a {ref} wildcard against a literal, and expand() with {{doubled}} braces.
SNAKE_FILES = {
    "Skipper.py": 'include: "rules/preprocess.smk"\ninclude: "rules/analysis.smk"\n',
    "tools/helper.py": "print('not a Snakefile')\n",
    "rules/preprocess.smk": """
locals().update(config)
if not os.path.exists(CHROM_SIZES):
    rule genome_generate:
        output:
            chrom_sizes = CHROM_SIZES,
        conda:
            "envs/star.yaml"

rule trim:
    input:
        fq = lambda wildcards: config['fastqs'][wildcards.sample],
    output:
        fq = "output/trimmed/{sample}.fq.gz",
    conda:
        "envs/skewer.yaml"

rule align:
    input:
        fq = rules.trim.output.fq,
        chrom_sizes = ancient(config["CHROM_SIZES"]),
    output:
        bam = temp("output/bams/genome/{sample}.genome.bam"),
    conda:
        "envs/star.yaml"

rule sort_bam:
    input:
        bam = "output/bams/{ref}/{sample}.{ref}.bam",
    output:
        sort = "output/bams/{ref}/{sample}.{ref}.sort.bam",
    conda:
        "envs/samtools.yaml"
""",
    "rules/analysis.smk": """
rule call_windows:
    input:
        bams = lambda wildcards: expand("output/bams/genome/{{sample}}.genome.sort.bam", rep=[1, 2]),
    output:
        "output/windows/{sample}.tsv.gz"
    conda:
        "envs/samtools.yaml"
""",
    "rules/envs/star.yaml": ENV.format(tool="star", version="2.7.10a"),
    "rules/envs/skewer.yaml": ENV.format(tool="skewer", version="0.2.2"),
    "rules/envs/samtools.yaml": ENV.format(tool="samtools", version="1.21"),
}


def test_snakemake_entry_named_py_and_parents_from_patterns():
    plan = plan_from_code(SNAKE_FILES)
    assert (plan["engine"], plan["entrypoint"]) == ("snakemake", "Skipper.py")
    steps = _steps(plan)
    assert "genome-generate-step" in steps  # indented under the if
    assert steps["align-step"]["parents"] == ["genome-generate-step", "trim-step"]
    assert steps["sort-bam-step"]["parents"] == ["align-step"]  # {ref} stands for "genome"
    assert steps["call-windows-step"]["parents"] == ["sort-bam-step"]  # expand() with {{sample}}
    assert steps["align-step"]["group"] == "rules/preprocess.smk"
    assert steps["align-step"]["read"]["parents"] == "rules/preprocess.smk: rule align inputs"


def test_static_parents_never_form_a_loop():
    files = {
        "Snakefile": """
rule index_bams:
    input: "out/{name}.bam"
    output: "out/{name}.bam.bai"
    conda: "envs/samtools.yaml"

rule dedup:
    input: "out/{name}.bai"
    output: "out/{name}.dedup.bam"
    conda: "envs/samtools.yaml"
""",
        "envs/samtools.yaml": ENV.format(tool="samtools", version="1.21"),
    }
    steps = _steps(plan_from_code(files))
    assert steps["index-bams-step"]["parents"] == ["dedup-step"]
    assert steps["dedup-step"]["parents"] == []  # would close the loop


def test_only_root_level_py_files_are_read():
    assert snakemake.paths(SNAKE_FILES) == ["Skipper.py", "rules/analysis.smk", "rules/preprocess.smk"]


# --- the workflow graph: every rule/process, where it is used or called ---------------------------

MODULE_FILES = {  # cut down from yeolab/skipper v2.0.0: alternative modules picked by a config branch
    "Snakefile": """
module se:
    snakefile:
        "rules/se.smk"
    config: config

module pe:
    snakefile: "rules/pe.smk"

if config["protocol"] == "ENCODE4":
    use rule * from se as se_*
else:
    use rule * from pe as pe_*
include: "rules/qc.smk"
""",
    "rules/qc.smk": """
rule report:
    input: "out/{s}.sort.bam"
    output: "qc/{s}.html"
    shell: "make-report"
""",
    "rules/envs/samtools.yaml": ENV.format(tool="samtools", version="1.21"),
}
for _variant in ("se", "pe"):
    MODULE_FILES[f"rules/{_variant}.smk"] = """
rule sort_bam:
    input: "out/{s}.bam"
    output: "out/{s}.sort.bam"
    conda: "envs/samtools.yaml"

rule index_bam:
    input: rules.sort_bam.output
    output: "out/{s}.sort.bam.bai"
    conda: "envs/samtools.yaml"

rule dedup:
    input: "out/{s}.sort.bam"
    output: "dedup/{s}.bam"
    conda: "envs/samtools.yaml"
"""


def _line(text: str, needle: str) -> int:
    return text[:text.index(needle)].count("\n") + 1


def test_snakemake_graph_keeps_same_named_rules_apart_with_where_each_is_used():
    plan = plan_from_code(MODULE_FILES)
    nodes = {n["id"]: n for n in plan["graph"]["nodes"]}
    se, pe, report = nodes["rules/se.smk::sort_bam"], nodes["rules/pe.smk::sort_bam"], nodes["rules/qc.smk::report"]
    assert (se["name"], se["kind"], se["file"], se["line"]) == ("sort_bam", "rule", "rules/se.smk", 2)
    snakefile = MODULE_FILES["Snakefile"]
    assert se["used"] == [{"file": "Snakefile", "line": _line(snakefile, "use rule * from se"),
                           "text": "use rule * from se as se_*", "context": 'if config["protocol"] == "ENCODE4"'}]
    assert pe["used"] == [{"file": "Snakefile", "line": _line(snakefile, "use rule * from pe"),
                           "text": "use rule * from pe as pe_*",
                           "context": 'else (after if config["protocol"] == "ENCODE4")'}]
    assert report["used"] == [{"file": "Snakefile", "line": _line(snakefile, "include:"),
                               "text": 'include: "rules/qc.smk"', "context": ""}]
    # each module's sort_bam feeds its own dedup and index_bam, not the other module's copies
    assert sorted(plan["graph"]["edges"]) == sorted(
        [[f"rules/{v}.smk::sort_bam", f"rules/{v}.smk::{child}"] for v in ("se", "pe") for child in ("dedup", "index_bam")]
        + [["rules/pe.smk::sort_bam", "rules/qc.smk::report"], ["rules/se.smk::sort_bam", "rules/qc.smk::report"]])
    assert sorted({s["file"] for s in plan["steps"]}) == ["rules/pe.smk", "rules/se.smk"]  # report: no software


def test_nextflow_graph_records_each_call_with_its_line_and_workflow():
    plan = plan_from_code(NF_FILES)
    nodes = {n["name"]: n for n in plan["graph"]["nodes"]}
    align = nodes["BOWTIE_ALIGN"]
    assert (align["id"], align["kind"], align["line"]) == (
        "modules/nf-core/bowtie/align/main.nf::BOWTIE_ALIGN", "process", 1)
    demo = NF_FILES["workflows/demo.nf"]
    assert align["used"] == [{"file": "workflows/demo.nf", "line": _line(demo, "MAP_MATURE ("),
                              "text": "MAP_MATURE(...)", "context": "NFCORE_DEMO"}]
    quant = NF_FILES["subworkflows/local/quant/main.nf"]
    assert nodes["SAMTOOLS_SORT"]["used"] == [{
        "file": "subworkflows/local/quant/main.nf", "line": _line(quant, "SAMTOOLS_SORT ("),
        "text": "SAMTOOLS_SORT(...)", "context": "NFCORE_DEMO > QUANT"}]
    assert ["modules/nf-core/fastp/main.nf::FASTP", align["id"]] in plan["graph"]["edges"]
