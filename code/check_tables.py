"""Check the released summary CSVs and matching template copies, offline."""
import csv
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def table(name):
    with (ROOT / "results" / name).open(encoding="utf-8-sig", newline="") as src:
        return list(csv.reader(src))


def check(label, observed, expected):
    if observed != expected:
        raise ValueError(f"{label}: expected {expected!r}, found {observed!r}")
    print(f"{label}: {observed}")


def main():
    rq1 = table("RQ1/RQ1-results.csv")
    baseline = next(row for row in rq1 if row[:2] == ["ChangeWiki", "deepseek-v3.2"])
    scores = [round(float(value) * 100, 2) for value in baseline[-3:]]
    check("Table 3 / ChangeWiki / DeepSeek-V3.2 / average (%)", scores, [9.95, 29.95, 70.94])

    rq2 = table("RQ2/RQ2-results_实验.csv")
    bleu = next(row for row in rq2 if row[:2] == ["ChangeWiki", "BLEU"])
    check("Table 4 / ChangeWiki / average BLEU (%)", round(float(bleu[-1]) * 100, 2), 6.07)

    rq3 = table("RQ3/RQ3-results_summary.csv")
    samples = next(row for row in rq3 if row[0] == "# Samples")
    check("Table 5 / samples in the summary", int(float(samples[-1])), 350)

    prompts = sorted(p for p in (ROOT / "configs").rglob("*prompt*") if p.is_file())
    check("Prompt file count", len(prompts), 6)
    for prompt in prompts:
        source = ROOT / "code/Method/ChangeWiki" / prompt.relative_to(ROOT / "configs")
        if source.read_bytes() != prompt.read_bytes():
            raise ValueError(f"Prompt differs from {source}")
    print("All reference prompts match the implementation.")


if __name__ == "__main__":
    main()
