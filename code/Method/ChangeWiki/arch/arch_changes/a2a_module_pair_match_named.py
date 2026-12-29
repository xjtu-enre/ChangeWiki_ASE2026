import argparse
import os
import sys
from typing import Dict, List, Tuple

try:
    from .a2a_unified import (
        build_module_matching,
        compute_json_pair_a2a,
        export_json,
        module_sort_key,
        pair_distance_and_a2a,
        parse_cluster_result_json,
        parse_named_modules_json,
        process_arch_versions_json,
    )
except ImportError:
    from a2a_unified import (
        build_module_matching,
        compute_json_pair_a2a,
        export_json,
        module_sort_key,
        pair_distance_and_a2a,
        parse_cluster_result_json,
        parse_named_modules_json,
        process_arch_versions_json,
    )


def get_module_info(info_map: Dict[str, Dict[str, str]], module_id: str) -> Tuple[str, str]:
    """兼容旧接口：返回 (name, description)。"""
    if not module_id:
        return "", ""

    module_info = info_map.get(module_id)
    if not module_info:
        return module_id, ""

    name = module_info.get("name", "") or module_id
    description = module_info.get("description", "")
    return name, description


def compute_pair_records(
    cluster1_path: str,
    named1_path: str,
    cluster2_path: str,
    named2_path: str,
) -> Tuple[List[dict], float]:
    """兼容旧接口：计算并返回 records 与 global_a2a。"""
    return compute_json_pair_a2a(cluster1_path, named1_path, cluster2_path, named2_path)


def run_example(
    project_name: str = "skia",
    old_version: str = "9ab7c206",
    new_version: str = "dcd08c5a",
) -> Tuple[str, float]:
    """IDE可运行入口：一次输入项目名与前后版本号。"""
    if not (project_name and old_version and new_version):
        user_input = input("请输入: 项目名 旧版本 新版本 (空格分隔): ").strip()
        parts = user_input.split()
        if len(parts) != 3:
            print("输入格式错误，请按: 项目名 旧版本 新版本")
            return "", 0.0
        project_name, old_version, new_version = parts

    current_dir = os.path.dirname(os.path.abspath(__file__))
    arch_dir = os.path.dirname(current_dir)

    cluster1_path = os.path.join(
        arch_dir, "arch_recovery_results", project_name, old_version, "cluster_result.json"
    )
    named1_path = os.path.join(
        arch_dir, "arch_recovery_results", project_name, old_version, "cluster_result_named.json"
    )
    cluster2_path = os.path.join(
        arch_dir, "arch_recovery_results", project_name, new_version, "cluster_result.json"
    )
    named2_path = os.path.join(
        arch_dir, "arch_recovery_results", project_name, new_version, "cluster_result_named.json"
    )

    required_files = [cluster1_path, named1_path, cluster2_path, named2_path]
    for path in required_files:
        if not os.path.exists(path):
            print(f"文件不存在: {path}")
            return "", 0.0

    output_dir = os.path.join(current_dir, "results")
    os.makedirs(output_dir, exist_ok=True)
    output_file = os.path.join(
        output_dir, f"{project_name}_{old_version}_{new_version}_pair_a2a.json"
    )

    output_file, global_a2a = process_arch_versions_json(
        cluster1_path,
        named1_path,
        cluster2_path,
        named2_path,
        output_file=output_file,
        version_name=f"{project_name}_{old_version}_to_{new_version}",
    )

    print(f"project={project_name}")
    print(f"from={old_version}, to={new_version}")
    print(f"global_a2a={global_a2a:.6f}")
    print(f"output={output_file}")

    return output_file, global_a2a


def process_arch_versions(
    cluster1_path: str,
    named1_path: str,
    cluster2_path: str,
    named2_path: str,
    version_name: str = "unknown",
) -> Tuple[str, float]:
    """
    通用入口（供 main.py 调用）。

    输出固定保存到 arch/arch_changes/results/pair_a2a_{version_name}.json。
    """
    current_dir = os.path.dirname(os.path.abspath(__file__))
    output_dir = os.path.join(current_dir, "results")
    os.makedirs(output_dir, exist_ok=True)
    output_file = os.path.join(output_dir, f"pair_a2a_{version_name}.json")

    return process_arch_versions_json(
        cluster1_path,
        named1_path,
        cluster2_path,
        named2_path,
        output_file=output_file,
        version_name=version_name,
    )


def main() -> None:
    parser = argparse.ArgumentParser(description="读取四个JSON文件，输出带描述的模块匹配与a2a结果")
    parser.add_argument("--cluster1", required=True, help="版本A cluster_result.json 路径")
    parser.add_argument("--named1", required=True, help="版本A cluster_result_named.json 路径")
    parser.add_argument("--cluster2", required=True, help="版本B cluster_result.json 路径")
    parser.add_argument("--named2", required=True, help="版本B cluster_result_named.json 路径")
    parser.add_argument("--output", required=True, help="输出JSON路径")

    args = parser.parse_args()

    output_file, global_a2a = process_arch_versions_json(
        args.cluster1,
        args.named1,
        args.cluster2,
        args.named2,
        output_file=args.output,
        version_name="cli",
    )

    print(f"global_a2a={global_a2a:.6f}")
    print(f"output={output_file}")


if __name__ == "__main__":
    if len(sys.argv) == 1:
        print("=" * 60)
        print("模块对匹配与a2a分析 - IDE运行模式")
        print("=" * 60)
        run_example()
    else:
        main()
