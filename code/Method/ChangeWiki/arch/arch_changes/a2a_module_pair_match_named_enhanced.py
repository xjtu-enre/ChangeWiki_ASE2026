import argparse
import os
import sys
from typing import Dict, List, Tuple

try:
    from .a2a_unified import (
        collect_all_directories,
        export_json,
        pair_distance_and_a2a,
        parse_cluster_result_json,
        parse_named_modules_json,
    )
except ImportError:
    from a2a_unified import (
        collect_all_directories,
        export_json,
        pair_distance_and_a2a,
        parse_cluster_result_json,
        parse_named_modules_json,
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


def _compute_backup_style_result(records: List[dict]) -> Tuple[List[dict], float, int]:
    """按a2a_backup口径计算每条记录贡献、归一化权重和全局a2a。"""
    all_files_a = set()
    all_files_b = set()

    modules_count_a = 0
    modules_count_b = 0
    sum_files_count_a = 0
    sum_files_count_b = 0

    for record in records:
        status = str(record.get("status", "")).strip().lower()
        files_a = set(record.get("files_a", []) or [])
        files_b = set(record.get("files_b", []) or [])

        if status in {"matched", "deleted"}:
            modules_count_a += 1
            sum_files_count_a += len(files_a)
            all_files_a.update(files_a)

        if status in {"matched", "added"}:
            modules_count_b += 1
            sum_files_count_b += len(files_b)
            all_files_b.update(files_b)

    delefile = all_files_a - all_files_b
    addfile = all_files_b - all_files_a

    dis_sum = abs(modules_count_a - modules_count_b) + 2 * abs(sum_files_count_a - sum_files_count_b)
    mto = 0

    contributions: List[int] = []
    for record in records:
        status = str(record.get("status", "")).strip().lower()
        files_a = set(record.get("files_a", []) or [])
        files_b = set(record.get("files_b", []) or [])

        if status == "deleted":
            contrib = 1 + 2 * len(files_a)
            mto += contrib
        elif status == "added":
            contrib = 1 + 2 * len(files_b)
            mto += contrib
        elif status == "matched":
            overlap = len(files_a & files_b)
            contrib = len(files_a - delefile) - 2 * overlap + len(files_b - addfile)
            mto += contrib
            dis_sum += contrib
        else:
            # 理论上不会进入；兜底保持非负。
            contrib = len(files_a - files_b) + len(files_b - files_a)
            mto += contrib
            dis_sum += contrib

        contributions.append(max(0, int(contrib)))

    aco1 = 2 * sum_files_count_a + modules_count_a
    aco2 = 2 * sum_files_count_b + modules_count_b
    denom = aco1 + aco2
    global_a2a = 1 - float(dis_sum) / float(denom) if denom > 0 else 0.0

    enhanced_records: List[dict] = []
    for record, contrib in zip(records, contributions):
        item = dict(record)
        item["arch_change_contribution"] = int(contrib)
        item["arch_change_weight_norm"] = round((contrib / mto), 5) if mto > 0 else 0.0
        enhanced_records.append(item)

    return enhanced_records, global_a2a, mto


def _build_backup_style_matching(
    modules_a: Dict[str, List[str]], modules_b: Dict[str, List[str]]
) -> Tuple[List[Tuple[str, str]], List[str], List[str], Dict[Tuple[str, str], int]]:
    """按a2a_backup的igraph流程构建最大权重二分图匹配。"""
    igraph = __import__("igraph")
    names_a = list(modules_a.keys())
    names_b = list(modules_b.keys())

    if not names_a:
        return [], [], names_b, {}
    if not names_b:
        return [], names_a, [], {}

    len_a = len(names_a)
    edge_dict: Dict[Tuple[int, int], int] = {}
    overlap_weights: Dict[Tuple[str, str], int] = {}

    for i, module_a in enumerate(names_a):
        files_a = set(modules_a[module_a])
        for j, module_b in enumerate(names_b):
            files_b = set(modules_b[module_b])
            overlap = len(files_a & files_b)
            edge_dict[(i, j + len_a)] = overlap
            overlap_weights[(module_a, module_b)] = overlap

    g = igraph.Graph()
    g.add_vertices(len_a + len(names_b))
    g.add_edges(list(edge_dict.keys()))

    types = [0] * len_a + [1] * len(names_b)
    matching = g.maximum_bipartite_matching(types=types, weights=tuple(edge_dict.values()))

    matched_pairs: List[Tuple[str, str]] = []
    matched_a = set()
    matched_b = set()

    for i, module_a in enumerate(names_a):
        j = matching.match_of(i)
        if j is not None and j >= len_a:
            module_b = names_b[j - len_a]
            matched_pairs.append((module_a, module_b))
            matched_a.add(module_a)
            matched_b.add(module_b)

    unmatched_a = [name for name in names_a if name not in matched_a]
    unmatched_b = [name for name in names_b if name not in matched_b]

    return matched_pairs, unmatched_a, unmatched_b, overlap_weights


def compute_pair_records(
    cluster1_path: str,
    named1_path: str,
    cluster2_path: str,
    named2_path: str,
) -> Tuple[List[dict], float]:
    """兼容旧接口：计算并返回增强版records与global_a2a(backup口径)。"""
    modules_a_raw = parse_cluster_result_json(cluster1_path)
    modules_b_raw = parse_cluster_result_json(cluster2_path)
    # 与rsf口径对齐：忽略空模块。
    modules_a = {k: v for k, v in modules_a_raw.items() if v}
    modules_b = {k: v for k, v in modules_b_raw.items() if v}
    named_a = parse_named_modules_json(named1_path)
    named_b = parse_named_modules_json(named2_path)

    matched_pairs, unmatched_a, unmatched_b, _ = _build_backup_style_matching(modules_a, modules_b)

    records: List[dict] = []
    row_id = 1

    for module_a_id, module_b_id in matched_pairs:
        files_a = sorted(set(modules_a[module_a_id]))
        files_b = sorted(set(modules_b[module_b_id]))
        directories = collect_all_directories(files_a + files_b)
        _, score = pair_distance_and_a2a(set(files_a), set(files_b), set(), set())

        module_a_name = named_a.get(module_a_id, {}).get("name", module_a_id) or module_a_id
        module_a_desc = named_a.get(module_a_id, {}).get("description", "")
        module_b_name = named_b.get(module_b_id, {}).get("name", module_b_id) or module_b_id
        module_b_desc = named_b.get(module_b_id, {}).get("description", "")

        records.append({
            "id": row_id,
            "status": "matched",
            "module_a_id": module_a_id,
            "module_a_name": module_a_name,
            "module_a_description": module_a_desc,
            "module_b_id": module_b_id,
            "module_b_name": module_b_name,
            "module_b_description": module_b_desc,
            "files_a": files_a,
            "files_b": files_b,
            "directories": directories,
            "a2a": round(score, 6),
        })
        row_id += 1

    for module_a_id in unmatched_a:
        files_a = sorted(set(modules_a[module_a_id]))
        directories = collect_all_directories(files_a)
        _, score = pair_distance_and_a2a(set(files_a), set(), set(), set(), force_unmatched=True)

        module_a_name = named_a.get(module_a_id, {}).get("name", module_a_id) or module_a_id
        module_a_desc = named_a.get(module_a_id, {}).get("description", "")

        records.append({
            "id": row_id,
            "status": "deleted",
            "module_a_id": module_a_id,
            "module_a_name": module_a_name,
            "module_a_description": module_a_desc,
            "module_b_id": "",
            "module_b_name": "",
            "module_b_description": "",
            "files_a": files_a,
            "files_b": [],
            "directories": directories,
            "a2a": round(score, 6),
        })
        row_id += 1

    for module_b_id in unmatched_b:
        files_b = sorted(set(modules_b[module_b_id]))
        directories = collect_all_directories(files_b)
        _, score = pair_distance_and_a2a(set(), set(files_b), set(), set(), force_unmatched=True)

        module_b_name = named_b.get(module_b_id, {}).get("name", module_b_id) or module_b_id
        module_b_desc = named_b.get(module_b_id, {}).get("description", "")

        records.append({
            "id": row_id,
            "status": "added",
            "module_a_id": "",
            "module_a_name": "",
            "module_a_description": "",
            "module_b_id": module_b_id,
            "module_b_name": module_b_name,
            "module_b_description": module_b_desc,
            "files_a": [],
            "files_b": files_b,
            "directories": directories,
            "a2a": round(score, 6),
        })
        row_id += 1

    enhanced_records, global_a2a, _ = _compute_backup_style_result(records)
    return enhanced_records, global_a2a


def process_arch_versions_json_enhanced(
    cluster1_path: str,
    named1_path: str,
    cluster2_path: str,
    named2_path: str,
    output_file: str,
    version_name: str = "unknown",
) -> Tuple[str, float]:
    """增强版JSON处理：输出增加每个模块对的归一化架构变更权重。"""
    records, global_a2a = compute_pair_records(cluster1_path, named1_path, cluster2_path, named2_path)
    export_json(output_file, records, global_a2a)

    print(f"✓ 处理完成: {version_name}")
    print(f"  记录数: {len(records)}")
    print(f"  全局a2a: {global_a2a:.6f}")

    return output_file, global_a2a


def run_example(
    project_name: str = "libuv",
    old_version: str = "v1.44.2",
    new_version: str = "v1.48.0",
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
        output_dir, f"{project_name}_{old_version}_{new_version}_pair_a2a_enhanced.json"
    )

    output_file, global_a2a = process_arch_versions_json_enhanced(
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

    输出固定保存到 arch/arch_changes/results/pair_a2a_enhanced_{version_name}.json。
    """
    current_dir = os.path.dirname(os.path.abspath(__file__))
    output_dir = os.path.join(current_dir, "results")
    os.makedirs(output_dir, exist_ok=True)
    output_file = os.path.join(output_dir, f"pair_a2a_enhanced_{version_name}.json")

    return process_arch_versions_json_enhanced(
        cluster1_path,
        named1_path,
        cluster2_path,
        named2_path,
        output_file=output_file,
        version_name=version_name,
    )


def main() -> None:
    parser = argparse.ArgumentParser(
        description="读取四个JSON文件，输出增强版模块匹配、a2a与归一化架构变更权重"
    )
    parser.add_argument("--cluster1", required=True, help="版本A cluster_result.json 路径")
    parser.add_argument("--named1", required=True, help="版本A cluster_result_named.json 路径")
    parser.add_argument("--cluster2", required=True, help="版本B cluster_result.json 路径")
    parser.add_argument("--named2", required=True, help="版本B cluster_result_named.json 路径")
    parser.add_argument("--output", required=True, help="输出JSON路径")

    args = parser.parse_args()

    output_file, global_a2a = process_arch_versions_json_enhanced(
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
        print("模块对匹配与a2a分析(增强版) - IDE运行模式")
        print("=" * 60)
        run_example()
    else:
        main()
