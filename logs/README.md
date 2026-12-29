# Raw outputs and timing records

The [Zenodo deposit](https://doi.org/10.5281/zenodo.19251834) contains the raw files. See [download and verification](../data/README.md).

| Archive directory | Contents |
| --- | --- |
| Data/raw-output/RQ1/ | DeepSeek, Kimi and Qwen runs grouped by model and project |
| Data/raw-output/RQ2/ab-arch/ | Runs without architectural constraints |
| Data/raw-output/RQ2/ab-codecontext/ | Runs without code context |
| Data/experiment-results/RQ3/scoring-object/ | Material used in the human evaluation |

Each project run includes a time.txt record. Within an entity directory, input.txt holds the model input and semantic.txt the output. Three semantic.txt files in the deposited RQ1 Qwen/Skia run are empty. Check these cases before computing new aggregates.
