import argparse
import os
from contextlib import contextmanager

from main import run_with_args


DEFAULT_BASELINE_OUTPUT = "D:/scire/archChanges/changeWikiOut/libuv/ori"


ABLATION_ENV_VARS = [
    "ABLATE_CHANGES",
    "ABLATE_BEFORE_CODE",
    "ABLATE_AFTER_CODE",
    "ABLATE_COMMITS",
    "ABLATE_RELATIONS",
]


@contextmanager
def set_ablation_env(flags):
    original = {key: os.environ.get(key) for key in ABLATION_ENV_VARS}
    try:
        for key in ABLATION_ENV_VARS:
            os.environ.pop(key, None)
        for key, value in flags.items():
            os.environ[key] = value
        yield
    finally:
        for key in ABLATION_ENV_VARS:
            os.environ.pop(key, None)
        for key, value in original.items():
            if value is not None:
                os.environ[key] = value


def build_variants(include_baseline=True):
    variants = []
    if include_baseline:
        variants.append(("baseline", {}))

    variants.extend(
        [
            ("no-changes", {"ABLATE_CHANGES": "1"}),
            ("no-commits", {"ABLATE_COMMITS": "1"}),
            ("no-relations", {"ABLATE_RELATIONS": "1"}),
            ("no-code", {"ABLATE_BEFORE_CODE": "1", "ABLATE_AFTER_CODE": "1"}),
        ]
    )
    return variants


def run_variants(url, old_rev, new_rev, repo_path, output_base, include_pattern, baseline_output, include_baseline):
    variants = build_variants(include_baseline=include_baseline)
    for name, flags in variants:
        if name == "baseline":
            output_dir = baseline_output
        else:
            output_dir = os.path.join(output_base, name)
        print(f"\n=== Running variant: {name} ===")
        with set_ablation_env(flags):
            run_with_args(
                url=url,
                old_rev=old_rev,
                new_rev=new_rev,
                save_path=output_dir,
                repo_path=repo_path,
                include_pattern=include_pattern,
            )


def main():
    parser = argparse.ArgumentParser(description="Run ablation variants and save to separate paths")
    parser.add_argument("--url", required=True, help="Git repository URL")
    parser.add_argument("--old-rev", required=True, help="Old revision")
    parser.add_argument("--new-rev", required=True, help="New revision")
    parser.add_argument("--repo-path", required=True, help="Local repo path")
    parser.add_argument("--output-base", required=True, help="Base output directory")
    parser.add_argument("--include-pattern", default="", help="Optional include path pattern")
    parser.add_argument("--no-baseline", action="store_true", help="Skip baseline run")
    parser.add_argument(
        "--baseline-output",
        default=DEFAULT_BASELINE_OUTPUT,
        help="Baseline output directory",
    )

    args = parser.parse_args()

    run_variants(
        url=args.url,
        old_rev=args.old_rev,
        new_rev=args.new_rev,
        repo_path=args.repo_path,
        output_base=args.output_base,
        include_pattern=args.include_pattern,
        baseline_output=args.baseline_output,
        include_baseline=not args.no_baseline,
    )


def main_ide():
    # IDE运行：jsoncpp 两版本分析示例
    run_variants(
        url="https://github.com/libuv/libuv.git",
        old_rev="v1.44.2",
        new_rev="v1.48.0",
        repo_path="D:/scire/archChanges/repo/libuv.git",
        output_base="D:/scire/archChanges/changeWikiOut/libuv/compare/code/",
        include_pattern="",
        baseline_output="D:/scire/archChanges/changeWikiOut/libuv/ori",
        include_baseline=True,
    )


if __name__ == "__main__":
    main_ide()
