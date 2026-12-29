import argparse
import tempfile
from typing import List, Tuple

try:
    from .a2a_unified import (
        build_module_matching,
        compute_rsf_pair_a2a,
        export_records_csv,
        pair_distance_and_a2a,
        parse_rsf_modules,
        resolve_input_to_rsf,
    )
except ImportError:
    from a2a_unified import (
        build_module_matching,
        compute_rsf_pair_a2a,
        export_records_csv,
        pair_distance_and_a2a,
        parse_rsf_modules,
        resolve_input_to_rsf,
    )


def compute_module_pair_a2a(rsf_a: str, rsf_b: str, output_file: str) -> Tuple[List[dict], float]:
    """
    兼容旧接口：读取两个RSF，输出CSV，并返回 (records, global_a2a)。

    核心实现已合并到 a2a_unified.compute_rsf_pair_a2a。
    """
    records, global_a2a = compute_rsf_pair_a2a(rsf_a, rsf_b)
    export_records_csv(output_file, records)
    return records, global_a2a


def main() -> None:
    parser = argparse.ArgumentParser(description="模块匹配并输出每对模块的a2a值")
    parser.add_argument("--rsf1", help="版本A的RSF文件路径")
    parser.add_argument("--rsf2", help="版本B的RSF文件路径")
    parser.add_argument("--json1", help="版本A的JSON文件路径（会先转换为RSF）")
    parser.add_argument("--json2", help="版本B的JSON文件路径（会先转换为RSF）")
    parser.add_argument("--output", required=True, help="输出CSV文件路径")

    args = parser.parse_args()

    with tempfile.TemporaryDirectory() as temp_dir:
        rsf1 = resolve_input_to_rsf(args.rsf1, args.json1, temp_dir, "1")
        rsf2 = resolve_input_to_rsf(args.rsf2, args.json2, temp_dir, "2")
        records, global_a2a = compute_module_pair_a2a(rsf1, rsf2, args.output)

    print(f"records={len(records)}")
    print(f"global_a2a={global_a2a:.6f}")
    print(f"output={args.output}")


if __name__ == "__main__":
    main()
