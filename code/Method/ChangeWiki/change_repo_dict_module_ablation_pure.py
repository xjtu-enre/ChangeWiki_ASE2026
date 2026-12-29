#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
第二层消融版本 - 彻底消融架构信息
- 移除特性维度的聚合
- 直接输出扁平化变更点（无功能/非功能特性分类）
- 让模型自己识别和聚合变更
"""

import os
import re
import json
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple
import logging
import time

from llm.demo.aliyun.use import call_qwen
from llm.input_expr import EntityInput

logger = logging.getLogger(__name__)

# ===================== 报告生成（LLM提示词与树构建） =====================

def call_llm(prompt: str) -> str:
    """占位：如需本地调试，可临时启用此函数替代真实 LLM 调用。"""
    header = "# 模块级架构变更报告\n\n"
    note = "> 说明：此为占位输出，请接入真实 LLM 后获取正式报告。\n\n"
    body = f"**提示上下文**：\n\n```\n{prompt}\n```\n"
    return header + note + body

@dataclass
class ModuleNode:
    """目录节点（模块）"""
    name: str
    path: str  # 相对根的目录路径（根为 ""）
    files: Dict[str, str] = field(default_factory=dict)           # file_name -> semantic 内容（仅本目录直接文件）
    children: Dict[str, "ModuleNode"] = field(default_factory=dict)
    summary_md: Optional[str] = None

def path_join_unix(a: str, b: str) -> str:
    return f"{a}/{b}" if a else b

def read_semantic_txt(folder_path: str) -> Optional[str]:
    """只读取 semantic.txt；忽略 func--* 等子项。"""
    fp = os.path.join(folder_path, "semantic.txt")
    if os.path.isfile(fp):
        with open(fp, "r", encoding="utf-8", errors="ignore") as f:
            return f.read().strip()
    return None

def build_tree_from_changes(changes_folder: str, path_token: str) -> ModuleNode:
    """
    从 changes_folder 的"文件文件夹"构建虚拟目录树（假定这些文件文件夹就在 changes_folder 的第一层）。
    - 文件文件夹名：用 path_token 代替 '/' 的源文件相对路径
    - 仅将该层视为"文件"，并读取其 semantic.txt
    """
    if not os.path.isdir(changes_folder):
        raise FileNotFoundError(
            f"changes folder not found: {changes_folder}"
        )
    root = ModuleNode(name="", path="")
    for entry in sorted(os.listdir(changes_folder)):
        folder_path = os.path.join(changes_folder, entry)
        if not os.path.isdir(folder_path):
            continue

        rel_file_path = entry.replace(path_token, "/")
        parts = rel_file_path.split("/")
        if len(parts) < 2:  # 至少应有 目录/文件
            continue
        *dirs, filename = parts

        node = root
        for d in dirs:
            if d not in node.children:
                node.children[d] = ModuleNode(name=d, path=path_join_unix(node.path, d))
            node = node.children[d]

        sem = read_semantic_txt(folder_path)
        if sem is None:
            sem = "(无 semantic.txt 或为空)"
        node.files[filename] = sem
    return root

def normalize_directory_key(directory: str) -> str:
    """统一目录键：根目录映射为 '.'，其余目录使用 '/' 分隔。"""
    d = (directory or "").strip().replace("\\", "/")
    if not d or d == ".":
        return "."
    d = d.strip("/")
    return d if d else "."


def load_a2a_module_records(a2a_pair_json_path: Optional[str]) -> List[Dict[str, Any]]:
    """读取模块对匹配结果中的 records。"""
    if not a2a_pair_json_path:
        return []
    if not os.path.isfile(a2a_pair_json_path):
        logger.warning("未找到A2A结果文件: %s", a2a_pair_json_path)
        return []

    try:
        with open(a2a_pair_json_path, "r", encoding="utf-8", errors="ignore") as f:
            payload = json.load(f)
    except Exception as exc:
        logger.warning("读取A2A结果失败: %s; error=%s", a2a_pair_json_path, exc)
        return []

    records = payload.get("records", [])
    if not isinstance(records, list):
        return []
    return [rec for rec in records if isinstance(rec, dict)]


def build_directory_module_index(records: List[Dict[str, Any]]) -> Dict[str, List[Dict[str, Any]]]:
    """构建目录 -> 模块变更记录列表的索引。"""
    index: Dict[str, List[Dict[str, Any]]] = {}

    for rec in records:
        dirs = rec.get("directories", [])
        if not isinstance(dirs, list):
            continue
        for d in dirs:
            if not isinstance(d, str):
                continue
            key = normalize_directory_key(d)
            bucket = index.setdefault(key, [])

            rec_id = rec.get("id")
            if rec_id is not None:
                duplicated = any(item.get("id") == rec_id for item in bucket)
                if duplicated:
                    continue
            elif rec in bucket:
                continue

            bucket.append(rec)

    return index


def format_module_context(module_path: str,
                          module_records: List[Dict[str, Any]],
                          file_semantics: Dict[str, str],
                          max_chars: int) -> str:
    """消融版本：仅提供目录下文件语义，不注入模块配对/模块变更信息。"""

    lines: List[str] = []
    total_chars = 0

    def to_posix_path(path: str) -> str:
        return str(path or "").strip().replace("\\", "/").strip("/")

    def append_line(line: str) -> bool:
        nonlocal total_chars
        line_len = len(line) + 1
        if total_chars + line_len > max_chars:
            return False
        lines.append(line)
        total_chars += line_len
        return True

    current_dir_key = normalize_directory_key(module_path)
    direct_file_map: Dict[str, Tuple[str, str]] = {}
    for filename, semantic in sorted(file_semantics.items()):
        filename_norm = to_posix_path(filename)
        if current_dir_key == ".":
            full_path = filename_norm
        else:
            full_path = f"{current_dir_key}/{filename_norm}" if filename_norm else current_dir_key
        direct_file_map[full_path] = (filename, semantic)

    append_line("【本目录直接文件变更语义】")
    for full_path in sorted(direct_file_map.keys()):
        filename, semantic = direct_file_map[full_path]
        if not append_line(f"- 文件：`{filename}`（路径：`{full_path}`）语义："):
            lines.append("…(文件语义较长，已截断)…")
            break
        if not append_line(f"```\n{semantic}\n```"):
            lines.append("…(文件语义较长，已截断)…")
            break

    return "\n".join(lines) + "\n"

def build_prompt(module_path: str,
                 project_name: str,
                 file_semantics: Dict[str, str],
                 child_module_summaries: List[Tuple[str, str]],
                 module_records: Optional[List[Dict[str, Any]]] = None,
                 max_chars: int = 1800000) -> str:
    """
    第二层消融版本提示词：
    - 移除特性维度的聚合结构
    - 直接输出扁平化变更点（无功能/非功能分类）
    - 让模型自己识别变更的性质
    """
    module_display = module_path if module_path else project_name
   
    header = (
        """
        你是一名资深软件架构师。基于"本目录直接文件语义"和"子模块摘要"，为目录/模块 `{module_display}` 分析并识别代码级变更点。输出语言为中文。
        
        仅允许基于提供的输入材料进行变更语义分析。
        禁止编造未在输入中出现的动机或影响。
        
        
        
        ------------------------------------------------------------
        一、允许的输出结构（必须严格遵循）
        ------------------------------------------------------------
        
        报告必须且只能包含以下两部分：
        
        ## 变更概览
        ## 变更明细
        
        禁止输出：
        - 任何额外章节
        - 总结性说明
        - 附录
        - 分析过程解释
        - 与结构无关的文本
        
        允许标准 Markdown 结构空行。
        
        ------------------------------------------------------------
        二、变更识别与输出规则
        ------------------------------------------------------------
        
        输入上下文仅包含"本目录直接文件语义"和"子模块摘要"。
        
        - 你必须基于这些下层输入，自主识别所有架构级变更点。
        - 每类变更点代表一个独立的语义变更。
        - 对同一文件或语义的相关变更可适当合并，但不应跨越变更的本质差异。
        
        禁止在无实质变更时生成泛化描述。
        禁止使用"优化""增强""改进""提升"等模糊表述。
        
        若信息不足以支撑架构级判断：必须输出"无显著变更"。
        
        ------------------------------------------------------------
        三、架构级变更判定标准
        ------------------------------------------------------------
        
        只有满足以下任一条件，才可认定为"架构级变更"：
        
        - 对外函数/方法/接口签名变化
        - 参数增删、顺序、默认值、类型、泛型边界变化
        - 返回类型变化
        - API契约变化
        - 模块职责变化
        - 跨模块依赖关系变化
        - 多个文件形成可聚合的语义方向变更
        
        以下情况必须忽略：
        
        - 纯注释/格式化变更
        - 无对外语义影响的简单重命名
        - 纯测试文件变更（除非改变契约）
        - 无法形成聚合语义的零散修改
        
        若信息不足以支撑架构级判断：必须输出"无显著变更"。
        
        ------------------------------------------------------------
        四、各部分内容要求
        ------------------------------------------------------------
        
        ## 变更概览
        
        - 使用 1–3 句，从架构层概括本目录/模块的整体变化趋势。
        - 禁止逐文件描述。
        - 禁止出现文件路径。
        
        ## 变更明细
        
        列举所有识别到的变更点。每个变更点使用以下三级标题与字段结构：
        
        ### 变更点1
        
        - 变更点描述：用 1–2 句话从架构层概括本变更的整体行为（"做了什么、为什么"），禁止逐文件描述，禁止列举文件路径。
        - 变更概况：列出该变更涉及的所有相关文件，每个文件一行。每行用 1 句话说明具体变更语义。必须覆盖全部相关文件，不得遗漏。文件必须给出相对路径。具体代码元素必须使用如下格式：```代码元素名```元素类型，例如：```main```函数、```EventLoop```类、```config```变量。
        - 变更原因：必须基于输入中的文件变更语义或子模块摘要归纳变更动机，禁止推测未给出的信息。
        - 类型：新增 / 修改 / 移除
        - 影响：(1) 对当前模块功能的影响；(2) 受影响模块/接口及上下游影响。
        - 建议：对使用方或维护者的升级或迁移建议。
        
        ### 变更点2
        
        （相同结构）
        
        若无满足架构级变更阈值的变更：
        
        ## 变更明细
        
        - 无显著变更
        
        禁止生成结构化字段来描述不存在的变更。
        
        ------------------------------------------------------------
        五、格式与合规性强制要求
        ------------------------------------------------------------
        
        1. 所有字段名后的冒号必须与正文在同一行，禁止换行。
        
        2. 所有代码元素必须使用：```代码元素名```元素类型
        
        3. 不得出现：
           - "可能""预计""大概率""推测"等不确定措辞
           - 未在输入中出现的动机或效果
        
        4. 若无法确定是否属于架构级变更：必须判定为"无显著变更"。
        
        
        5. 变更点的排序建议：优先重要的、跨度大的变更，其次细粒度变更。
        
        ------------------------------------------------------------
        内部执行顺序（不得输出）：
        1. 从文件变更语义与子模块摘要中识别所有可能的变更
        2. 对每个变更独立进行架构级变更判定
        3. 筛选出满足阈值的变更，排除琐碎或无语义影响的变更
        4. 生成最终的变更点列表
        ------------------------------------------------------------
        """
            )
    module_part = format_module_context(
        module_path=module_path,
        module_records=module_records or [],
        file_semantics=file_semantics,
        max_chars=max_chars,
    )

    child_part = ""
    if child_module_summaries:
        child_part += "【子模块摘要（用于归纳，不要逐字展开）】\n"
        for mpath, md in child_module_summaries:
            block = f"\n- 子模块：`{mpath}` 摘要：\n```\n{md}\n```\n"
            child_part += block
            if len(child_part) > max_chars:
                child_part += "\n…(子模块摘要较长，已截断)…\n"
                break

    prompt_parts = [header]
    if module_part:
        prompt_parts.append(module_part)
    if child_part:
        prompt_parts.append(child_part)

    prompt = "\n".join(prompt_parts)
    if len(prompt) > max_chars * 2:
        prompt = prompt[:max_chars * 2] + "\n…(提示过长，已截断)…\n"
    return prompt

def ensure_dir(p: str):
    os.makedirs(p, exist_ok=True)


def write_module_input(output_root: str, module_path: str, input_md: str) -> str:
    """
    写入 output_root/<module_path>/module_input.md。
    module_path == ""（根）时，写入 output_root/module_input.md。
    返回生成的相对路径（相对于 output_root）。
    """
    out_dir = os.path.join(output_root, *module_path.split("/")) if module_path else output_root
    ensure_dir(out_dir)
    out_file = os.path.join(out_dir, "module_input.md")
    with open(out_file, "w", encoding="utf-8") as f:
        f.write(input_md)
    rel = os.path.relpath(out_file, output_root).replace("\\", "/")
    return rel

def write_module_report(output_root: str, module_path: str, content_md: str) -> str:
    """
    写入 output_root/<module_path>/module_report.md。
    module_path == ""（根）时，写入 output_root/module_report.md。
    返回生成的相对路径（相对于 output_root）。
    """
    out_dir = os.path.join(output_root, *module_path.split("/")) if module_path else output_root
    ensure_dir(out_dir)
    out_file = os.path.join(out_dir, "module_report.md")
    with open(out_file, "w", encoding="utf-8") as f:
        f.write(content_md)
    rel = os.path.relpath(out_file, output_root).replace("\\", "/")
    return rel

def post_order_generate(node: ModuleNode,
                        output_root: str,
                        project_name: str,
                        generated: List[str],
                        generate_root_report: bool,
                        module_records_by_dir: Optional[Dict[str, List[Dict[str, Any]]]] = None,
                        max_reports: Optional[int] = None) -> None:
    """后序遍历：先子后父；为每个"非空目录"生成报告。"""
    if max_reports is not None and len(generated) >= max_reports:
        return

    # 1) 子模块先生成
    for child_name in sorted(node.children.keys()):
        if max_reports is not None and len(generated) >= max_reports:
            break
        post_order_generate(
            node.children[child_name],
            output_root,
            project_name,
            generated,
            generate_root_report,
            module_records_by_dir,
            max_reports,
        )

    if max_reports is not None and len(generated) >= max_reports:
        return

    # 2) 汇总输入
    child_summaries: List[Tuple[str, str]] = []
    for ch in node.children.values():
        if ch.summary_md and ch.summary_md.strip():
            child_summaries.append((ch.path, ch.summary_md))

    has_input = bool(node.files) or bool(child_summaries)
    if not has_input:
        node.summary_md = ""
        return

    # 3) 生成并落盘（使用model调用）
    prompt = build_prompt(
        node.path,
        project_name,
        node.files,
        child_summaries,
        module_records=None,
    )
    write_module_input(output_root, node.path, prompt)
    print(prompt)
    logger.info(f"正在生成模块 {node.path} 的变更报告（第二层消融版本）...")

    summary_md = call_qwen(prompt)
    node.summary_md = summary_md
    rel = write_module_report(output_root, node.path, summary_md)
    generated.append(rel)

# ===================== 主函数 =====================

def generate_arch_change_report(changes_folder: str,
                                output_dir: str,
                                path_token: str = "----",
                                project_name: str = "Project",
                                generate_root_report: bool = True,
                                a2a_pair_json: Optional[str] = None,
                                max_reports: Optional[int] = None):
    """
    主入口：生成架构变更报告
    
    参数：
    - changes_folder: 变更数据源文件夹
    - output_dir: 输出文件夹
    - path_token: 文件路径分隔符替代（默认 "----"）
    - project_name: 项目名称（用于生成根报告）
    - generate_root_report: 是否生成根报告
    - a2a_pair_json: A2A模块对JSON文件路径（此版本忽略）
    - max_reports: 最多生成多少个报告
    """
    
    # 重建目录树
    root_node = build_tree_from_changes(changes_folder, path_token)
    
    # 后序遍历生成报告
    generated = []
    post_order_generate(
        root_node,
        output_dir,
        project_name,
        generated,
        generate_root_report,
        module_records_by_dir=None,  # 第二层消融版本不使用模块配对信息
        max_reports=max_reports
    )
    
    return generated

if __name__ == "__main__":
    # 示例使用
    print("第二层消融版本 - 彻底消融架构信息")
    print("此版本移除特性维度聚合，直接输出扁平化变更点")
