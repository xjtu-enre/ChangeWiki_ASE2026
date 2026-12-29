# Data and intermediate files

Download [ChangeWiki-ASE2026.zip on Zenodo](https://zenodo.org/records/19251834) and extract it in a separate workspace. The ZIP is 434,750,760 bytes. Check its SHA-256 before extraction.

```text
3a044bf888517f5a608fbb534c3f9b8138d49ee9cd2d1bd522344b02936711c6
```

Paths below start inside the extracted ChangeWiki-ASE2026 directory.

| Path | Contents |
| --- | --- |
| Data/groundTruth/code-level/ | Reference CSVs for CEF, jsoncpp, libnl, libuv and Skia |
| Data/groundTruth/module-level/ | Module-level references |
| Data/processed-outputs/ | Processed RQ1 and RQ2 outputs |
| Data/experiment-results/ | Detailed aligned pairs, metric breakdowns and RQ3 scoring objects |
| Method/ChangeWiki/extracted_info/ | Version-level intermediate files |
| Method/ChangeWiki/arch/arch_recovery_results/ | SemArc outputs for the five projects |

The six reference CSVs contain 1,400 data rows in total. Table 2 reports 1,387 benchmark summaries. Confirm the filtering and sample IDs before treating a CSV row count as the final benchmark size.

For a pipeline run, keep the intermediate directories under the method root. The Git LFS pointers for the external detectors identify the expected binary SHA-256 digests below.

| Binary | SHA-256 |
| --- | --- |
| ChangeHierDetect.jar | `d824ca90284c5193d7dae941ca2c76cfea0c35e033f79cf0aa57aa9e630c4ac8` |
| ChangeHierDetectSeq.jar | `6e7a666c43a50eeae6d974e173a7bfbf5c2cef1727507a69dcc720f5fae122bf` |
