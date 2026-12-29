"""
统一的架构版本对匹配与a2a分析模块

这个模块整合了a2a_module_pair_match.py和a2a_module_pair_match_named.py
的共同功能，可以处理：
1. RSF和JSON格式的输入
2. 原始数据和命名模块数据的处理
3. CSV和JSON格式的输出

主要改进：
- 消除了两个脚本之间的代码重复
- 统一的bipartite matching算法
- 灵活的输入输出格式支持
"""

import argparse
import csv
import json
import os
import sys
import tempfile
from typing import Dict, List, Optional, Set, Tuple, Union

import networkx as nx

# 条件导入，如果json2rsf不可用则跳过。
# 同时兼容：
# 1) 作为包导入：from arch.arch_changes import ...
# 2) 直接脚本运行：python a2a_unified.py
try:
    from .json2rsf import json_to_rsf  # type: ignore
    HAS_JSON2RSF = True
except ImportError:
    try:
        from json2rsf import json_to_rsf  # type: ignore
        HAS_JSON2RSF = True
    except ImportError:
        HAS_JSON2RSF = False


# ============================================================================
# 核心算法函数
# ============================================================================

def module_sort_key(module_id: str) -> Tuple[int, object]:
    """排序键函数：数字ID优先，按数值排序；非数字按字母排序"""
    if module_id.isdigit():
        return 0, int(module_id)
    return 1, module_id


def build_module_matching(
    modules_a: Dict[str, List[str]],
    modules_b: Dict[str, List[str]],
    sort_keys: bool = True,
) -> Tuple[List[Tuple[str, str]], List[str], List[str], Dict[Tuple[str, str], int]]:
    """
    构建最大权重二分图匹配。
    
    按 a2a_backup 的原则构建完整二分图（包含零重叠边），
    并在其上做最大权重、最大基数匹配。
    
    Args:
        modules_a: 版本A的模块mapping: 模块名 -> 文件列表
        modules_b: 版本B的模块mapping: 模块名 -> 文件列表
        sort_keys: 是否对模块ID进行排序
    
    Returns:
        (匹配的模块对列表, A中未匹配的模块, B中未匹配的模块, 重叠权重dict)
    """
    if sort_keys:
        module_names_a = sorted(modules_a.keys(), key=module_sort_key)
        module_names_b = sorted(modules_b.keys(), key=module_sort_key)
    else:
        module_names_a = list(modules_a.keys())
        module_names_b = list(modules_b.keys())

    if not module_names_a:
        return [], [], module_names_b, {}
    if not module_names_b:
        return [], module_names_a, [], {}

    overlap_weights: Dict[Tuple[str, str], int] = {}

    graph = nx.Graph()
    for module_a in module_names_a:
        graph.add_node(("A", module_a), bipartite=0)
    for module_b in module_names_b:
        graph.add_node(("B", module_b), bipartite=1)

    a_sets = {name: set(modules_a[name]) for name in module_names_a}
    b_sets = {name: set(modules_b[name]) for name in module_names_b}

    for module_a in module_names_a:
        for module_b in module_names_b:
            overlap = len(a_sets[module_a] & b_sets[module_b])
            overlap_weights[(module_a, module_b)] = overlap
            graph.add_edge(("A", module_a), ("B", module_b), weight=overlap)

    matched_pairs: List[Tuple[str, str]] = []
    matched_a: Set[str] = set()
    matched_b: Set[str] = set()

    if graph.number_of_edges() > 0:
        matching = nx.algorithms.matching.max_weight_matching(graph, maxcardinality=True)
        for left, right in matching:
            if left[0] == "A":
                module_a = left[1]
                module_b = right[1]
            else:
                module_a = right[1]
                module_b = left[1]

            matched_pairs.append((module_a, module_b))
            matched_a.add(module_a)
            matched_b.add(module_b)

    unmatched_a = [name for name in module_names_a if name not in matched_a]
    unmatched_b = [name for name in module_names_b if name not in matched_b]

    return matched_pairs, unmatched_a, unmatched_b, overlap_weights


def pair_distance_and_a2a(
    files_a: Set[str],
    files_b: Set[str],
    deleted_files: Set[str],
    added_files: Set[str],
    force_unmatched: bool = False,
) -> Tuple[int, float]:
    """
    计算模块对层面的 mto 距离和 a2a。

    模块 a2a 按以下口径：
    - mto(A_i, A_j) = |A_i - A_j| + |A_j - A_i|
    - aco(A_i) + aco(A_j) = |A_i| + |A_j|
    - a2a(A_i, A_j) = 1 - mto(A_i, A_j) / (aco(A_i) + aco(A_j))
    
    Args:
        files_a: 版本A的文件集合
        files_b: 版本B的文件集合
        deleted_files: 删除的文件集合
        added_files: 新增的文件集合
        force_unmatched: 强制计算未匹配模块的分数
    
    Returns:
        (mto距离, a2a分数[0,1])
    """
    del deleted_files, added_files, force_unmatched

    distance = len(files_a - files_b) + len(files_b - files_a)

    aco_a = len(files_a)
    aco_b = len(files_b)
    denom = aco_a + aco_b
    if denom <= 0:
        return distance, 0.0

    score = 1 - float(distance) / float(denom)
    score = max(0.0, min(1.0, score))
    return distance, score


# ============================================================================
# 输入解析函数
# ============================================================================

def parse_rsf_modules(file_path: str) -> Dict[str, List[str]]:
    """解析RSF文件：模块名 -> 文件列表的mapping"""
    modules: Dict[str, List[str]] = {}
    with open(file_path, "r", encoding="utf-8") as fp:
        for raw_line in fp:
            line = raw_line.strip()
            if not line:
                continue
            parts = line.split(" ")
            if len(parts) < 3 or parts[0] != "contain":
                continue
            module_name = " ".join(parts[1:-1])
            file_name = parts[-1]
            modules.setdefault(module_name, []).append(file_name)
    return modules


def parse_cluster_result_json(file_path: str) -> Dict[str, List[str]]:
    """解析cluster_result.json：cluster_id -> 文件列表的mapping"""
    with open(file_path, "r", encoding="utf-8") as fp:
        data = json.load(fp)

    modules: Dict[str, List[str]] = {}
    for node in data.get("structure", []):
        if node.get("@type") != "group":
            continue
        cluster_id = str(node.get("name", ""))
        nested = node.get("nested", [])
        files: List[str] = []
        for item in nested:
            if item.get("@type") != "item":
                continue
            file_name = item.get("name")
            if isinstance(file_name, str) and file_name:
                files.append(file_name)
        modules[cluster_id] = files

    return modules


def parse_named_modules_json(file_path: str) -> Dict[str, Dict[str, str]]:
    """解析cluster_result_named.json：cluster_id -> {name, description}的mapping"""
    with open(file_path, "r", encoding="utf-8") as fp:
        data = json.load(fp)

    info_map: Dict[str, Dict[str, str]] = {}
    for module in data.get("modules", []):
        module_id = str(module.get("no", ""))
        info_map[module_id] = {
            "name": str(module.get("name", "")),
            "description": str(module.get("description", "")),
        }
    return info_map


def collect_all_directories(files: List[str]) -> List[str]:
    """
    从相对文件路径中提取目录集合，包含：
    - 根目录: "."
    - 所有层级目录: 例如 a/b/c/file -> a, a/b, a/b/c
    """
    directories: Set[str] = {"."}

    for file_path in files:
        if not isinstance(file_path, str) or not file_path:
            continue

        normalized = file_path.replace("\\", "/").strip("/")
        if not normalized:
            continue

        parts = normalized.split("/")
        # 仅文件名（无目录）时，仅保留根目录即可。
        for i in range(1, len(parts)):
            directories.add("/".join(parts[:i]))

    ordered_dirs = sorted((d for d in directories if d != "."), key=lambda d: (d.count("/"), d))
    return ["."] + ordered_dirs


# ============================================================================
# 输出导出函数
# ============================================================================

def export_records_csv(output_file: str, records: List[dict]) -> None:
    """导出为CSV格式"""
    header = [
        "id",
        "module_a",
        "module_b",
        "files_a",
        "files_b",
        "a2a",
    ]

    with open(output_file, "w", newline="", encoding="utf-8-sig") as fp:
        writer = csv.DictWriter(fp, fieldnames=header)
        writer.writeheader()
        for row in records:
            writer.writerow(row)


def export_json(output_file: str, records: List[dict], global_a2a: float) -> None:
    """导出为JSON格式"""
    payload = {
        "global_a2a": round(global_a2a, 6),
        "records_count": len(records),
        "records": records,
    }

    with open(output_file, "w", encoding="utf-8") as fp:
        json.dump(payload, fp, ensure_ascii=False, indent=2)


# ============================================================================
# 处理流程函数
# ============================================================================

def resolve_input_to_rsf(
    rsf_path: Optional[str],
    json_path: Optional[str],
    temp_dir: str,
    version_name: str,
) -> str:
    """将一个版本的输入转换为RSF路径"""
    if bool(rsf_path) == bool(json_path):
        raise ValueError(
            f"版本{version_name}请且仅请提供一种输入：--rsf{version_name} 或 --json{version_name}"
        )

    if rsf_path:
        return rsf_path

    if not HAS_JSON2RSF:
        raise ImportError("json2rsf模块未安装，无法进行JSON转换")

    converted_rsf = os.path.join(temp_dir, f"converted_v{version_name}.rsf")
    json_to_rsf(json_path, converted_rsf)
    return converted_rsf


def compute_rsf_pair_a2a(rsf_a: str, rsf_b: str) -> Tuple[List[dict], float]:
    """
    处理RSF格式的模块对。
    
    Returns:
        (记录列表, 全局a2a)
    """
    modules_a = parse_rsf_modules(rsf_a)
    modules_b = parse_rsf_modules(rsf_b)

    total_files_count_a = sum(len(set(v)) for v in modules_a.values())
    total_files_count_b = sum(len(set(v)) for v in modules_b.values())

    matched_pairs, unmatched_a, unmatched_b, _ = build_module_matching(modules_a, modules_b, sort_keys=False)
    matched_pairs = sorted(matched_pairs, key=lambda x: (x[0], x[1]))

    records: List[dict] = []
    # 全局口径对齐 comparing_clusters.fun_a2a_zyr。
    global_mto = 0
    row_id = 1

    overlap_map = {
        (module_a, module_b): len(set(modules_a[module_a]) & set(modules_b[module_b]))
        for module_a, module_b in matched_pairs
    }

    for module_a, module_b in matched_pairs:
        files_a = sorted(set(modules_a[module_a]))
        files_b = sorted(set(modules_b[module_b]))
        overlap = overlap_map[(module_a, module_b)]
        global_mto += len(files_a) - overlap
        _, score = pair_distance_and_a2a(set(files_a), set(files_b), set(), set())

        records.append({
            "id": row_id,
            "module_a": module_a,
            "module_b": module_b,
            "files_a": json.dumps(files_a, ensure_ascii=False),
            "files_b": json.dumps(files_b, ensure_ascii=False),
            "a2a": f"{score:.6f}",
        })
        row_id += 1

    for module_a in unmatched_a:
        files_a = sorted(set(modules_a[module_a]))
        global_mto += len(files_a)
        global_mto += 1
        _, score = pair_distance_and_a2a(set(files_a), set(), set(), set(), force_unmatched=True)

        records.append({
            "id": row_id,
            "module_a": module_a,
            "module_b": "",
            "files_a": json.dumps(files_a, ensure_ascii=False),
            "files_b": "",
            "a2a": f"{score:.6f}",
        })
        row_id += 1

    for module_b in unmatched_b:
        files_b = sorted(set(modules_b[module_b]))
        global_mto += 1
        _, score = pair_distance_and_a2a(set(), set(files_b), set(), set(), force_unmatched=True)

        records.append({
            "id": row_id,
            "module_a": "",
            "module_b": module_b,
            "files_a": "",
            "files_b": json.dumps(files_b, ensure_ascii=False),
            "a2a": f"{score:.6f}",
        })
        row_id += 1

    aco1 = total_files_count_a + len(modules_a)
    aco2 = total_files_count_b + len(modules_b)
    if (aco1 + aco2) > 0:
        global_a2a = 1 - float(global_mto) / 2.0 / float(aco1 + aco2)
        global_a2a = max(0.0, min(1.0, global_a2a))
    else:
        global_a2a = 0.0

    return records, global_a2a


def compute_json_pair_a2a(
    cluster1_path: str,
    named1_path: str,
    cluster2_path: str,
    named2_path: str,
) -> Tuple[List[dict], float]:
    """
    处理JSON格式的命名模块对。
    
    Returns:
        (记录列表, 全局a2a)
    """
    modules_a_raw = parse_cluster_result_json(cluster1_path)
    modules_b_raw = parse_cluster_result_json(cluster2_path)
    # 与 a2a_backup 的 RSF 口径保持一致：忽略空模块。
    modules_a = {k: v for k, v in modules_a_raw.items() if v}
    modules_b = {k: v for k, v in modules_b_raw.items() if v}
    named_a = parse_named_modules_json(named1_path)
    named_b = parse_named_modules_json(named2_path)

    total_files_count_a = sum(len(set(v)) for v in modules_a.values())
    total_files_count_b = sum(len(set(v)) for v in modules_b.values())

    matched_pairs, unmatched_a, unmatched_b, _ = build_module_matching(modules_a, modules_b, sort_keys=True)

    records: List[dict] = []
    row_id = 1
    # 全局口径对齐 comparing_clusters.fun_a2a_zyr。
    global_mto = 0

    overlap_map = {
        (module_a, module_b): len(set(modules_a[module_a]) & set(modules_b[module_b]))
        for module_a, module_b in matched_pairs
    }

    # 匹配的模块
    for module_a_id, module_b_id in matched_pairs:
        files_a = sorted(set(modules_a[module_a_id]))
        files_b = sorted(set(modules_b[module_b_id]))
        directories = collect_all_directories(files_a + files_b)
        overlap = overlap_map[(module_a_id, module_b_id)]
        global_mto += len(files_a) - overlap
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

    # 删除的模块（仅在A中）
    for module_a_id in unmatched_a:
        files_a = sorted(set(modules_a[module_a_id]))
        directories = collect_all_directories(files_a)
        global_mto += len(files_a)
        global_mto += 1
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

    # 新增的模块（仅在B中）
    for module_b_id in unmatched_b:
        files_b = sorted(set(modules_b[module_b_id]))
        directories = collect_all_directories(files_b)
        global_mto += 1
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

    aco1 = total_files_count_a + len(modules_a)
    aco2 = total_files_count_b + len(modules_b)
    if (aco1 + aco2) > 0:
        global_a2a = 1 - float(global_mto) / 2.0 / float(aco1 + aco2)
        global_a2a = max(0.0, min(1.0, global_a2a))
    else:
        global_a2a = 0.0

    return records, global_a2a


# ============================================================================
# 高级API
# ============================================================================

def process_arch_versions_rsf(
    rsf1: str,
    rsf2: str,
    output_file: str,
    output_format: str = "csv",
) -> Tuple[str, float]:
    """
    处理RSF格式的版本对。
    
    Args:
        rsf1: 版本A的RSF文件路径
        rsf2: 版本B的RSF文件路径
        output_file: 输出文件路径
        output_format: 输出格式 ("csv" 或 "json")
    
    Returns:
        (输出文件路径, 全局a2a)
    """
    records, global_a2a = compute_rsf_pair_a2a(rsf1, rsf2)
    
    if output_format == "json":
        export_json(output_file, records, global_a2a)
    else:
        export_records_csv(output_file, records)
    
    return output_file, global_a2a


def process_arch_versions_json(
    cluster1_path: str,
    named1_path: str,
    cluster2_path: str,
    named2_path: str,
    output_file: str,
    version_name: str = "unknown",
) -> Tuple[str, float]:
    """
    处理命名JSON格式的版本对。
    
    Args:
        cluster1_path: 版本A的cluster_result.json
        named1_path: 版本A的cluster_result_named.json
        cluster2_path: 版本B的cluster_result.json
        named2_path: 版本B的cluster_result_named.json
        output_file: 输出文件路径
        version_name: 版本对名称（用于日志）
    
    Returns:
        (输出文件路径, 全局a2a)
    """
    records, global_a2a = compute_json_pair_a2a(cluster1_path, named1_path, cluster2_path, named2_path)
    export_json(output_file, records, global_a2a)
    
    print(f"✓ 处理完成: {version_name}")
    print(f"  记录数: {len(records)}")
    print(f"  全局a2a: {global_a2a:.6f}")
    
    return output_file, global_a2a


# ============================================================================
# 命令行接口
# ============================================================================

def main():
    parser = argparse.ArgumentParser(description="统一的模块对匹配与a2a分析")
    
    subparsers = parser.add_subparsers(dest="command", help="子命令")
    
    # RSF命令
    rsf_parser = subparsers.add_parser("rsf", help="处理RSF格式")
    rsf_parser.add_argument("--rsf1", required=True, help="版本A的RSF文件")
    rsf_parser.add_argument("--rsf2", required=True, help="版本B的RSF文件")
    rsf_parser.add_argument("--output", required=True, help="输出文件路径")
    rsf_parser.add_argument("--format", choices=["csv", "json"], default="csv", help="输出格式")
    
    # JSON命令
    json_parser = subparsers.add_parser("json", help="处理JSON格式（带命名信息）")
    json_parser.add_argument("--cluster1", required=True, help="版本A的cluster_result.json")
    json_parser.add_argument("--named1", required=True, help="版本A的cluster_result_named.json")
    json_parser.add_argument("--cluster2", required=True, help="版本B的cluster_result.json")
    json_parser.add_argument("--named2", required=True, help="版本B的cluster_result_named.json")
    json_parser.add_argument("--output", required=True, help="输出文件路径")
    json_parser.add_argument("--name", default="unknown", help="版本对名称")
    
    args = parser.parse_args()
    
    if args.command == "rsf":
        output_file, global_a2a = process_arch_versions_rsf(
            args.rsf1, args.rsf2, args.output, args.format
        )
        print(f"output={output_file}")
        print(f"global_a2a={global_a2a:.6f}")
    
    elif args.command == "json":
        output_file, global_a2a = process_arch_versions_json(
            args.cluster1, args.named1, args.cluster2, args.named2,
            args.output, args.name
        )
        print(f"output={output_file}")
        print(f"global_a2a={global_a2a:.6f}")
    
    else:
        parser.print_help()


if __name__ == "__main__":
    main()
