# ChangeWiki

**Repository-Level Change Summarization Augmented with Architecture Semantics**  
Zijun Wang, Wuxia Jin, Jiale Li, Zhanhong Mou, and Ting Liu  
41st IEEE/ACM International Conference on Automated Software Engineering (ASE 2026)

[Paper](https://doi.org/10.1145/3832783.3834436) · [Full research artifact on Zenodo](https://doi.org/10.5281/zenodo.19251834) · [Demo](https://youtu.be/5y0astdmblA) · [Citation](paper/README.md)

ChangeWiki summarizes how a repository evolves between two revisions. It groups code changes into an entity hierarchy, adds dependency and commit context, and uses architectural information to relate local changes to module-level behavior.

## Explore the results

The following tables are available directly in this repository. You can inspect them without an API key or a model run.

| Research question | Published table | Files |
| --- | --- | --- |
| RQ1 — How does ChangeWiki compare with the baselines? | Table 3 | [Automatic evaluation](results/RQ1/RQ1-results.csv) |
| RQ2 — What changes when we remove architecture or code context? | Table 4 | [Ablation scores](results/RQ2/RQ2-results_实验.csv) and [working table](results/RQ2/RQ2-results_Sheet1.csv) |
| RQ3 — How do developers rate the summaries? | Table 5 | [Human evaluation](results/RQ3/RQ3-results_summary.csv) |

For example, the DeepSeek-V3.2 row for ChangeWiki in Table 3 reports average BLEU, ROUGE-L and BERTScore of 9.95, 29.95 and 70.94 on the paper's percentage scale. RQ1 and RQ2 store these scores as fractions. RQ3 uses a five-point scale.

Run the lightweight check from the repository root with Python 3. It reads the published tables and verifies the prompt copies without installing dependencies or making network calls.

```sh
python code/check_tables.py
```

## Repository layout

| Directory | Contents |
| --- | --- |
| [code](code/) | [Core backend](code/Method/ChangeWiki/), [evaluation scripts](code/Scripts/) and the table check |
| [configs](configs/) | Dependency snapshot, model configuration, prompt templates and a project runner for reference |
| [data](data/) | Download instructions for reference summaries, processed outputs and intermediate files |
| [logs](logs/) | Index of raw model inputs, outputs and timing records on Zenodo |
| [results](results/) | Summary CSVs and selected per-field metric tables |
| [paper](paper/) | DOI, author list and BibTeX entry |

## Working with the pipeline

This is a compact companion to [Zenodo record 19251834](https://zenodo.org/records/19251834). It contains the research backend and evaluation scripts. The industrial web application is outside the release. See the [data guide](data/README.md) for paths in the original archive and [configuration notes](configs/README.md) before attempting a run.

- [main.py](code/Method/ChangeWiki/main.py) defines the CLI in `main()`. Executing the archived script directly invokes `main_ide()` with local example paths. Inspect the paths and dependencies first. From `code/Method/ChangeWiki`, use `python -c "import main; main.main()" --help` to see the CLI after installing the dependencies.
- The pipeline needs a local Git checkout, old and new revision identifiers, SemArc outputs, and the matching change detector. The two JAR entries in the Zenodo package are Git LFS pointers. The binaries are not bundled here. A full rerun requires the matching binaries and any necessary external services.
- Some evaluation scripts expect XLSX workbooks or original local directory layouts. The public tables are CSV exports. Check input formats and paths before rerunning those scripts. The included table check reads these CSVs directly.
- The human-evaluation summary reports 350 samples. The four public detail CSVs contain 297 data rows in total. Treat the summary as the published aggregate. The row-to-sample mapping needs verification before recomputing that aggregate from those exports.

## Source and reuse

This edition reorganizes material from [the original Zenodo release](https://doi.org/10.5281/zenodo.19251834), credited to the paper authors above. Zenodo lists [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) for that deposit. This edition links to the large files, omits local environment artifacts, redacts example email addresses and adds documentation and a table check. Third-party components retain their own terms. Please cite both the [paper and dataset](paper/README.md) when using this work.
