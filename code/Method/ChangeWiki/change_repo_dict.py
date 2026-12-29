#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
自底向上生成架构变更报告 + 提交表格，并将表格追加到报告末尾
- 输入：changes_folder 下每个子文件夹代表一个“源文件”（路径用 "----" 代替 "/"），文件夹内含 semantic.txt；
       文件文件夹下还可能含有若干 func--*/input.txt（用于表格的 commit 信息收集）。
- 过程：
  1) 重建目录树 -> 后序遍历生成各层 module_report.md（可选包含根）
  2) 递归扫描 func--*/input.txt -> 按“父=子之和+本层”聚合 -> 按 commit 聚合生成 module_table.md（包含根）
  3) 将 module_table.md 的内容追加到同级 module_report.md 末尾（若报告存在）
- 输出：在 output_dir 下形成与源目录一致的层级，每层含 module_report.md、module_table.md（若有内容）
"""

import os
import re
import json
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple
import logging
import time

from llm.demo.aliyun.use import call_qwen

logger = logging.getLogger(__name__)

# === 你项目中的模型调用依赖（按需保留/删除） ===
# from crazy_utils_no_ui import request_gpt_model_in_new_thread_with_no_ui
# from uml_to_code_generation import tools as tl

# ===================== 报告生成（LLM提示词与树构建） =====================

def call_llm(prompt: str) -> str:
    """占位：如需本地调试，可临时启用此函数替代真实 LLM 调用。"""
    header = "# 模块级架构变更报告\n\n"
    note = "> 说明：此为占位输出，请接入真实 LLM 后获取正式报告。\n\n"
    body = f"**提示上下文（节选）**：\n\n```\n{prompt[:2000]}\n```\n"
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
    从 changes_folder 的“文件文件夹”构建虚拟目录树（假定这些文件文件夹就在 changes_folder 的第一层）。
    - 文件文件夹名：用 path_token 代替 '/' 的源文件相对路径
    - 仅将该层视为“文件”，并读取其 semantic.txt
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

def read_feature_knowledge(path: Optional[str]) -> str:
    if not path:
        return ""
    if not os.path.isfile(path):
        return ""
    with open(path, "r", encoding="utf-8", errors="ignore") as file:
        return file.read().strip()

def build_prompt(module_path: str,
                 project_name: str,
                 file_semantics: Dict[str, str],
                 child_module_summaries: List[Tuple[str, str]],
                 feature_knowledge_md: Optional[str],
                 max_chars: int = 1800000) -> str:
    module_display = module_path if module_path else project_name
    feature_knowledge_md = (feature_knowledge_md or "").strip() or "（无）"
    # 完全没有聚合方式，仅有模糊的“高“影响的描述
    # header = (
    #     """
    #     你是一名资深软件架构师。基于“本目录直接文件语义”和“子模块摘要”，为目录/模块 `{module_display}` 生成**仅包含以下三部分的 Markdown 报告**（禁止输出任何额外章节、附录、空行或多余说明），输出语言为**中文**。
    #
    #     **报告必须严格遵循以下格式、结构与内容要求：**
    #
    #     ## 变更概览
    #     - 用**1-3 句**概括本目录在架构层面的主要变化与趋势。
    #     - 必须**合并同类项**，不得逐文件罗列；仅保留架构层面信息。
    #
    #     ## 功能特性变更
    #     - 以**无序列表（-）**列出影响系统功能行为的高影响变更（如模块/组件职责、公开接口/API、数据契约、调用协议、工作流、跨模块依赖与边界等）。
    #     - 每一项采用以下统一子点结构（如信息不足可省略某些子点）：
    #         - 变更点：用 1–3 句话概述，**1、概括化地描述变更行为，2、举例点名具体实体（**文件相对路径**与**函数/方法名**）**
    #         - 类型：新增 / 修改 / 移除
    #         - 影响：受影响的模块/接口及上下游影响
    #         - 建议：对使用方/维护者的升级、迁移或风险缓解建议
    #
    #     ## 非功能特性变更
    #     - 以**无序列表（-）**列出静态分析可识别、影响系统**非功能属性**的高影响变更（如并发与线程安全、安全机制、可观测性、配置与部署、资源占用、可维护性、编码规范/技术决策等）。
    #     - 每一项采用以下统一子点结构：
    #         - 变更点：用 1–3 句话概述，**1、概括化地描述变更行为，2、举例点名具体实体（**文件相对路径**与**函数/方法名**）**
    #         - 类型：新增 / 修改 / 移除
    #         - 指标/性质：该修改触及的系统属性维度（如并发、安全、可观测性、性能、资源等），用于描述性质变化而非给出数值
    #         - 影响：对运行场景、组件及运维的影响
    #         - 建议：对使用方/维护者的升级、迁移或风险缓解建议
    #
    #     **通用要求：**
    #     1. 严格合并同类项，避免逐文件流水账；将影响同一方面（如相同接口、相同模块、相同功能）的多个文件变更合并为一条变更条目。
    #     2. 变更识别重点：重点关注涉及对外可见的函数/方法/接口的变更，包括：
    #        - 函数/方法/接口重命名；命名空间/类名变更导致的对外符号名变化；
    #        - 参数列表增删、顺序调整、类型/可空性/默认值/可变参数标记变化、参数名变化（影响调用）；
    #        - 返回类型变化（含协变/逆变边界调整、泛型实参/上界变化）；
    #        - 模块职责调整、API契约变更、跨模块依赖关系变化。
    #     3. 忽略范围：纯注释/格式化；仅重命名且无对外接口/边界含义变化；仅测试文件变更（除非改变对外契约或边界）。
    #     4. 条目限制：建议每节变更条目不超过10条，但以质量为准。
    #     5. 分析深度：深入分析变更对架构层面的影响，包括模块职责、接口契约、数据流、依赖关系等。
    #     6. 专业性：语气正式、专业；基于给定材料归纳，不杜撰，不大量粘贴原文。
    #     7. 空项处理：如某一节无实质内容，请以唯一列表项"（无）"表示。
    #     8. 格式严格性：Markdown中禁止使用除上述结构外的任何额外标题、空行、符号或说明。
    #     9. 分析边界：仅基于静态分析可见的代码与配置变化进行描述，禁止推测运行时指标（如延迟、吞吐、失败率等）。
    #     10. 表述规范：遇到具体的代码元素名，请用"```代码元素名```元素类型"的格式，如```main```函数、```EventLoop```类、```config```变量等。
    #     """
    # )

    # 没有外部特性知识补充
    # header = (
    #     """
    #     你是一名资深软件架构师。基于“本目录直接文件语义”和“子模块摘要”，为目录/模块 `{module_display}` 生成**仅包含以下三部分的 Markdown 报告**（禁止输出任何额外章节、附录、空行或多余说明），输出语言为**中文**。
    #
    #     **报告必须严格遵循以下格式、结构与内容要求：**
    #
    #     ## 变更概览
    #     - 用**1-3 句**概括本目录在架构层面的主要变化与趋势。
    #     - 必须按照特性维度**合并同类项**，不得逐文件罗列；仅保留架构层面信息。
    #
    #     ## 功能特性变更
    #     - 以**特性维度**为类别，分组列出影响系统功能行为的高影响变更，每个特性维度使用**二级标题**标注
    #     - 功能特性维度根据变更内容归纳，例如：API接口、数据模型、业务逻辑、协议处理、配置管理、扩展机制等
    #     - 每个特性维度下列出相关变更点
    #     - **聚合原则**：
    #         - 核心原则：基于子变更语义内容聚合**相关特性维度的变更**
    #         - 分析维度：从通用架构功能维度进行分析，包括但不限于如模块/组件职责、公开接口/API、数据契约、调用协议、工作流、跨模块依赖与边界等
    #         - 每一项采用以下格式的结构来描述当前特性的变更点情况，建议每个特性维度下2条变更点，可以没有，但不要超过3条：
    #             ### 变更点编号：如变更点1，使用**三级标题**标注，以下内容使用统一的子点列表格式
    #                 - 变更点描述：用1–3句话对当前变更点进行描述，**1、概括化地描述变更行为，2、举例点名具体实体（**文件相对路径**与**函数/方法名**）**
    #                 - 变更原因：结合特性维度和代码逻辑分析变更动机
    #                 - 类型：新增 / 修改 / 移除
    #                 - 影响：(1)对当前功能特性的影响 (2)受影响的模块/接口及上下游影响
    #                 - 建议：对使用方/维护者的升级、迁移或风险缓解建议
    #
    #     ## 非功能特性变更
    #     - 以**特性维度**为类别，分别列出影响系统非功能属性的高影响变更，每个特性维度使用**二级标题**标注
    #     - 非功能特性维度根据变更内容归纳，例如：并发处理、安全性、可观测性、性能优化、资源管理、可维护性、兼容性、可靠性等
    #     - 每个特性维度下列出相关变更点
    #     - **聚合原则**：
    #         - 核心原则：基于子变更语义内容聚合**相关特性维度的变更**
    #         - 每一项采用以下格式的结构来描述当前特性的变更点情况，建议每个特性维度下2条变更点，可以没有，但不要超过3条：
    #             ### 变更点编号：如变更点1，使用**三级标题**标注，以下内容使用统一的子点列表格式
    #                 - 变更点描述：用1–3句话对当前变更点进行描述，**1、概括化地描述变更行为，2、举例点名具体实体（**文件相对路径**与**函数/方法名**）**
    #                 - 变更原因：结合特性维度和代码逻辑分析变更动机
    #                 - 类型：新增 / 修改 / 移除
    #                 - 影响：(1)对当前非功能特性的影响 (2)对运行场景、组件及运维的影响
    #                 - 建议：对使用方/维护者的升级、迁移或风险缓解建议
    #
    #     **通用要求：**
    #     1. 聚合原则：必须按照特性维度对变更进行分组聚合，避免逐文件流水账；将影响同一特性维度的同一方面的多个文件变更合并为一条变更条目。
    #     2. 变更识别重点：重点关注涉及对外可见的函数/方法/接口的变更，包括：
    #        - 函数/方法/接口重命名；命名空间/类名变更导致的对外符号名变化；
    #        - 参数列表增删、顺序调整、类型/可空性/默认值/可变参数标记变化、参数名变化（影响调用）；
    #        - 返回类型变化（含协变/逆变边界调整、泛型实参/上界变化）；
    #        - 模块职责调整、API契约变更、跨模块依赖关系变化。
    #     3. 忽略范围：纯注释/格式化；仅重命名且无对外接口/边界含义变化；仅测试文件变更（除非改变对外契约或边界）。
    #     4. 条目限制：建议每组具体的功能或非功能特性下变更点条目2条，可以没有，但不超过3条
    #     5. 分析深度：在特性维度分组核心基础上，深入分析变更对架构层面的影响，包括模块职责、接口契约、数据流、依赖关系等。
    #     6. 专业性：语气正式、专业；基于给定材料归纳，不杜撰，不大量粘贴原文。
    #     7. 空项处理：如某一节无实质内容，请以唯一列表项"（无）"表示。
    #     8. 格式严格性：Markdown中禁止使用除上述结构外的任何额外标题、空行、符号或说明。
    #     9. 分析边界：仅基于静态分析可见的代码与配置变化进行描述，禁止推测运行时指标（如延迟、吞吐、失败率等）。
    #     10. 表述规范：遇到具体的代码元素名，请用"```代码元素名```元素类型"的格式，如```main```函数、```EventLoop```类、```config```变量等。
    #     """
    # )

    header = (
        """
        你是一名资深软件架构师。基于“本目录直接文件语义”和“子模块摘要”，为目录/模块 `{module_display}` 生成结构化 Markdown 报告。输出语言为中文。
        
        仅允许基于提供的输入材料进行静态语义分析。
        禁止推测运行时效果（如性能提升、吞吐变化、稳定性增强等）。
        禁止编造未在输入中出现的动机或影响。
        
        ------------------------------------------------------------
        一、允许的输出结构（必须严格遵循）
        ------------------------------------------------------------
        
        报告必须且只能包含以下三部分：
        
        ## 变更概览
        ## 功能特性变更
        ## 非功能特性变更
        
        禁止输出：
        - 任何额外章节
        - 总结性说明
        - 附录
        - 分析过程解释
        - 与结构无关的文本
        
        允许标准 Markdown 结构空行。
        
        ------------------------------------------------------------
        二、全集枚举强制规则（最高优先级）
        ------------------------------------------------------------
        
        在“功能特性变更”和“非功能特性变更”部分：
        
        1. 必须完整列举【本项目架构特性知识补充】中定义的全部特性维度。
        2. 输出顺序必须与【本项目架构特性知识补充】中的顺序完全一致。
        3. 不得遗漏任何一个特性维度。
        4. 不得根据语义相关性决定是否输出特性维度标题。
        5. 必须先生成所有特性维度标题，再判断是否存在变更。
        
        对于每一个特性维度，必须执行一次独立判断：
        
        若存在满足“架构级变更阈值”的变更，则输出完整变更点结构；
        若不存在满足阈值的变更，则必须输出：
        
        ### 特性维度名称
        - 无显著变更
        
        禁止在无实质变更时生成泛化描述。
        禁止使用“优化”“增强”“改进”“提升”等模糊表述。
        
        ------------------------------------------------------------
        三、架构级变更判定标准
        ------------------------------------------------------------
        
        只有满足以下任一条件，才可认定为“架构级变更”：
        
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
        
        若信息不足以支撑架构级判断：必须输出“无显著变更”。
        
        ------------------------------------------------------------
        四、各部分内容要求
        ------------------------------------------------------------
        
        ## 变更概览
        
        - 使用 1–3 句，从架构层概括整体变化趋势。
        - 必须基于特性维度归纳。
        - 禁止逐文件描述。
        - 禁止出现文件路径。
        
        ------------------------------------------------------------
        
        ## 功能特性变更
        
        - 只能使用【本项目架构特性知识补充】中的功能特性维度。
        - 每个特性维度使用三级标题：### 特性维度名称
        - 每个维度建议 1–3 个变更点。
        
        若存在变更，每个变更点必须使用如下结构：
        
        #### 变更点1
        
        - 变更点描述：用 1–2 句话从架构层概括该特性维度下的整体变更行为，禁止逐文件描述，禁止列举文件路径。
        - 变更概况：列出该变更点涉及的所有相关文件，每个文件一行，每行用 1 句话说明具体变更语义，必须覆盖全部相关文件，不得遗漏。文件必须给出相对路径。具体代码元素必须使用如下格式：```代码元素名```元素类型，例如：```main```函数、```EventLoop```类、```config```变量。
        - 变更原因：必须基于当前特性维度以及输入中的文件变更语义或子模块摘要归纳变更动机，禁止推测未给出的信息。
        - 类型：新增 / 修改 / 移除
        - 影响：(1) 对当前功能特性的影响；(2) 受影响模块/接口及上下游影响。
        - 建议：对使用方或维护者的升级或迁移建议。
        
        ------------------------------------------------------------
        
        ## 非功能特性变更
        
        - 使用【本项目架构特性知识补充】中的非功能特性维度。
        - 输出规则与功能特性部分完全一致。
        - 每个维度必须输出（即使为“无显著变更”）。
        
        ------------------------------------------------------------
        五、格式与合规性强制要求
        ------------------------------------------------------------
        
        1. 严格使用以下标题层级：
           - 二级：##
           - 三级：###
           - 四级：####
        
        2. 所有字段名后的冒号必须与正文在同一行，禁止换行。
        
        3. 所有代码元素必须使用：```代码元素名```元素类型
        
        4. 不得出现：
           - “可能”“预计”“大概率”“推测”等不确定措辞
           - 未在输入中出现的动机或效果
        
        5. 若无法确定是否属于架构级变更：必须判定为“无显著变更”。
        
        ------------------------------------------------------------
        内部执行顺序（不得输出）：
        1. 列举全部特性维度
        2. 对每个维度独立进行架构级变更判定
        3. 若满足阈值则聚合文件语义
        4. 再生成结构化报告
        ------------------------------------------------------------
        """
            )
    feature_part = "【本项目架构特性知识补充】\n"
    feature_part += f"```\n{feature_knowledge_md}\n```\n"

    child_part = ""
    if child_module_summaries:
        child_part += "【子模块摘要（用于归纳，不要逐字展开）】\n"
        for mpath, md in child_module_summaries:
            block = f"\n- 子模块：`{mpath}` 摘要节选：\n```\n{md[:2000]}\n```\n"
            child_part += block
            if len(child_part) > max_chars:
                child_part += "\n…(子模块摘要较长，已截断)…\n"
                break

    files_part = "【本目录直接文件语义（用于归纳，不要逐文件复述）】\n"
    for fn, sem in sorted(file_semantics.items()):
        files_part += f"\n- 文件：`{fn}` 语义节选：\n```\n{sem[:1500]}\n```\n"
        if len(files_part) > max_chars:
            files_part += "\n…(文件语义较长，已截断)…\n"
            break

    prompt = header + feature_part + "\n" + child_part + "\n" + files_part
    if len(prompt) > max_chars * 2:
        prompt = prompt[:max_chars * 2] + "\n…(提示过长，已截断)…\n"
    return prompt

def ensure_dir(p: str):
    os.makedirs(p, exist_ok=True)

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
                        feature_knowledge_md: Optional[str] = None) -> None:
    """后序遍历：先子后父；为每个“非空目录”生成报告。"""
    # 1) 子模块先生成
    for child_name in sorted(node.children.keys()):
        post_order_generate(
            node.children[child_name],
            output_root,
            project_name,
            generated,
            generate_root_report,
            feature_knowledge_md,
        )

    # 2) 汇总输入
    child_summaries: List[Tuple[str, str]] = []
    for ch in node.children.values():
        if ch.summary_md and ch.summary_md.strip():
            child_summaries.append((ch.path, ch.summary_md))

    has_input = bool(node.files) or bool(child_summaries)
    if not has_input:
        node.summary_md = ""
        return

    # # 根目录是否生成由开关控制
    # if node.path == "" and not generate_root_report:
    #     prompt = build_prompt(node.path, project_name, node.files, child_summaries)
    #     node.summary_md = call_llm(prompt)
    #     return

    # 3) 生成并落盘（使用你的模型调用）
    prompt = build_prompt(
        node.path,
        project_name,
        node.files,
        child_summaries,
        feature_knowledge_md,
    )
    print(prompt)
    # llm_kwargs = tl.get_default_kwargs()
    logger.info(f"正在生成模块 {node.path} 的变更报告...")

    summary_md = call_qwen(prompt)
    # summary_md = "summary"
    # summary_md = request_gpt_model_in_new_thread_with_no_ui(
    #     inputs=prompt,
    #     inputs_show_user=f"生成模块 {node.path} 的变更报告",
    #     llm_kwargs=llm_kwargs,
    #     history=[],
    #     sys_prompt=""
    # )
    node.summary_md = summary_md
    rel = write_module_report(output_root, node.path, summary_md)
    generated.append(rel)

# ===================== 表格生成（按 commit 聚合 + 父=子之和） =====================

def extract_function_name(func_dir_basename: str) -> str:
    m = re.match(r'^func-(.*?)-\(-?\d+,-?\d+\)$', func_dir_basename)
    if m:
        raw = m.group(1).strip()
        return raw if raw else ""
    if func_dir_basename.startswith("func--"):
        return func_dir_basename[6:]
    return func_dir_basename

def classify_change_type(subject: str) -> str:
    s = subject.lower()
    rules = [
        (r'\b(feat|feature|add|introduce|implement|support|enable)\b', "功能"),
        (r'\b(fix|bug|issue|correct|repair)\b', "修复"),
        (r'\b(perf|performance|optimi[sz]e|speed|throughput|latency)\b', "性能"),
        (r'\b(refactor|cleanup|restructure|rename)\b', "重构"),
        (r'\b(doc|docs|documentation|comment)\b', "文档"),
        (r'\b(build|ci|cmake|ninja|makefile|tooling)\b', "构建/CI"),
        (r'\b(test|unittest|integration\s*test)\b', "测试"),
        (r'\b(security|vuln|cve|xss|csrf|auth|encrypt|permission|acl)\b', "安全"),
        (r'\b(deprecate|remove|delete|drop)\b', "移除/弃用"),
        (r'\b(revert)\b', "回退"),
    ]
    for pat, label in rules:
        if re.search(pat, s):
            return label
    return "其他"

def parse_commits_from_input(txt: str):
    """
    提取 [(sha, subject)]：
    - 识别 'commit <sha>' 或裸 <sha>（7~40 位十六进制）
    - 以“首个空行之后的第一条非空行”为提交主题（去缩进）
    - 找不到正文时回退到第一条非空且非头部行
    """
    lines = txt.splitlines()
    commits = []

    sha_pat = re.compile(r'^(?:commit\s+)?([0-9a-f]{7,40})\b', re.I)
    header_pat = re.compile(r'^[A-Za-z][A-Za-z0-9-]*:\s')
    n = len(lines)
    i = 0

    while i < n:
        m = sha_pat.match(lines[i].strip())
        if not m:
            i += 1
            continue

        sha = m.group(1)
        j = i + 1
        while j < n and not sha_pat.match(lines[j].strip()):
            j += 1
        block = lines[i + 1: j]

        subject = ""
        k = 0
        while k < len(block) and block[k].strip() != "":
            k += 1
        k += 1
        while 0 <= k < len(block):
            s = block[k]
            if s.strip():
                subject = s.lstrip(" \t")
                break
            k += 1
        if not subject:
            for s in block:
                if s.strip() and not header_pat.match(s):
                    subject = s.strip()
                    break
        if not subject:
            subject = "(无提交主题)"

        commits.append((sha, subject))
        i = j
    return commits

def generate_module_tables(changes_folder: str,
                           output_root: str,
                           path_token: str,
                           reported_modules: Optional[List[str]] = None):
    """
    生成 module_table.md（含根），并返回所有生成的模块路径列表（用于后续追加到报告）。
    规则：
      1) 采集叶子（文件文件夹）中的 func--*/input.txt → rows_by_module[module]
      2) 自底向上：父 = 子之和 + 本层
      3) 按 Commit 聚合（同一 commit 仅一行；“相关文件”“关键函数”以“, ”连接）
      4) 跳过无 SHA 的记录（不写入表格）
    """
    from collections import defaultdict

    def ensure_header(md_map: Dict[str, str], module_path: str):
        if module_path not in md_map:
            title = module_path if module_path else "ROOT"
            md_map[module_path] = (
                f"## {title}\n\n"
                f"| 变更类型 | 变更内容 | 关键函数 | 相关文件 | Commit ID |\n"
                f"|----------|----------|----------|----------|-----------|\n"
            )

    def get_parent(path: str) -> Optional[str]:
        if not path or "/" not in path:
            return None
        return path.rsplit("/", 1)[0]

    def ancestors(path: str) -> List[str]:
        res = []
        cur = get_parent(path)
        while cur:
            res.append(cur)
            cur = get_parent(cur)
        return res

    Row = Tuple[str, str, str, str, str]  # (type, content, func, file, sha)
    rows_by_module: Dict[str, List[Row]] = defaultdict(list)

    # 找到所有“文件文件夹”
    file_folders = []
    for dirpath, dirnames, filenames in os.walk(changes_folder):
        base = os.path.basename(dirpath)
        if path_token in base:
            file_folders.append(dirpath)

    for file_dir in file_folders:
        base = os.path.basename(file_dir)
        rel_file_path = base.replace(path_token, "/")
        parts = rel_file_path.split("/")
        if len(parts) < 2:
            module_path = ""
        else:
            module_path = "/".join(parts[:-1])

        # 收集 func--*/input.txt
        for dp, dns, fns in os.walk(file_dir):
            func_base = os.path.basename(dp)
            if func_base.startswith("func--") and "input.txt" in fns:
                functions = extract_function_name(func_base)
                ip = os.path.join(dp, "input.txt")
                try:
                    with open(ip, "r", encoding="utf-8", errors="ignore") as f:
                        txt = f.read()
                except Exception:
                    continue
                commits = parse_commits_from_input(txt)
                if not commits:
                    continue
                for sha, subject in commits:
                    item_type = classify_change_type(subject)
                    content = subject.replace("|", "｜")
                    rows_by_module[module_path].append((item_type, content, functions, rel_file_path, sha))

    # 需要输出的模块：叶子 + 祖先 + 根（强制）
    all_leaf_modules = set(rows_by_module.keys())
    all_modules = set()
    for m in all_leaf_modules:
        all_modules.add(m)
        all_modules.update(ancestors(m))
    if reported_modules:
        all_modules.update([m for m in reported_modules if m is not None])
    all_modules.add("")  # 根目录

    def aggregate_rows_for(module_path: str) -> List[Row]:
        rows: List[Row] = []
        seen = set()

        if module_path == "":
            for rlist in rows_by_module.values():
                for r in rlist:
                    key = (r[4], r[3], r[2], r[1])
                    if key not in seen:
                        seen.add(key)
                        rows.append(r)
            return rows

        prefix = module_path + "/"
        for r in rows_by_module.get(module_path, []):
            key = (r[4], r[3], r[2], r[1])
            if key not in seen:
                seen.add(key)
                rows.append(r)
        for sub_m, rlist in rows_by_module.items():
            if sub_m == module_path:
                continue
            if sub_m.startswith(prefix):
                for r in rlist:
                    key = (r[4], r[3], r[2], r[1])
                    if key not in seen:
                        seen.add(key)
                        rows.append(r)
        return rows

    module_tables_md: Dict[str, str] = {}
    produced_modules: List[str] = []

    for module_path in sorted(all_modules):
        ensure_header(module_tables_md, module_path)
        rows = aggregate_rows_for(module_path)

        # 按 commit 聚合（跳过无 SHA）
        buckets: Dict[str, Dict[str, object]] = {}
        for (item_type, content, functions, rel_file_path, sha) in rows:
            if not sha:
                continue
            b = buckets.get(sha)
            if not b:
                b = {
                    "type": item_type,
                    "content": content,
                    "files": set(),
                    "funcs": set(),
                    "sha": sha
                }
                buckets[sha] = b
            if functions:
                b["funcs"].add(functions)
            if rel_file_path:
                b["files"].add(rel_file_path)

        if not buckets:
            # 若该模块没有任何有效 commit 行，则不生成表格文件，也不追加到报告
            continue

        # 稳定排序：按 sha 字典序
        ordered = sorted(buckets.items(), key=lambda kv: kv[0])

        for sha, v in ordered:
            item_type = v["type"]
            content = v["content"]
            files_csv = ", ".join(sorted(v["files"]))
            funcs_csv = ", ".join(sorted(v["funcs"]))
            sha_disp = v["sha"]
            module_tables_md[module_path] += (
                f"| {item_type} | {content} | {funcs_csv or '（无）'} | {files_csv or '（无）'} | {sha_disp} |\n"
            )

        # 落盘
        out_dir = os.path.join(output_root, *module_path.split("/")) if module_path else output_root
        os.makedirs(out_dir, exist_ok=True)
        out_file = os.path.join(out_dir, "module_table.md")
        with open(out_file, "w", encoding="utf-8") as f:
            f.write(module_tables_md[module_path])

        produced_modules.append(module_path)

    return produced_modules  # 返回真正产出表格的模块列表

# ===================== 报告末尾追加表格 =====================

def append_tables_to_reports(output_root: str, modules_with_tables: List[str], style: str = "guide_md_fallback"):
    """
    将同级的 module_table.md 追加到 module_report.md 末尾。
    style:
      - "gray-collapsible": 灰色折叠注释（点击展开）
      - "gray-inline":     灰色行内注释（不折叠）
      - 其他值：            退回纯 Markdown 引用样式
    """
    # 1) 三种样式的指引文案
    # —— 纯 Markdown 备用（确保在不支持 HTML 的渲染器中也有可读解释）——
    guide_md_fallback = (
        # "> **阅读指引**  \n"
        "> **说明：**  \n"
        # "> - **范围**：修改影响的边界，是仅限本目录，还是包含子模块，或跨越多个模块。  \n"
        "> - **指标/性质**：该修改触及的系统属性维度（如并发、安全、可观测性、性能、资源等），用于描述性质变化而非给出数值。  \n"
        # "> - **兼容性**：用于描述本目录（模块）层面的变更对上游/下游调用方与部署环境的影响程度。  \n"
        "> - **影响**：对接口契约、依赖关系、运行与运维流程的具体影响点。  \n"
        "> - **建议**：对使用方/维护者的升级、迁移、回退或风险缓解建议，来自大模型推理，仅供参考。  \n"
        "> **关于下表：** 表格用于按 **提交维度** 索引信息；每行代表一个 Commit，其涉及的“关键函数/相关文件”在单元格内合并展示，便于从提交追溯受影响元素。  \n"
    )

    # —— 灰色行内注释（不折叠）——
    guide_gray_inline = (
        '<div style="color:#6a737d;font-size:90%">'
        # '<strong>阅读指引：</strong><br/>'
        '<strong>说明：</strong><br/>'
        # '<strong>范围</strong>：修改影响的边界，是仅限本目录，还是包含子模块，或跨越多个模块。<br/>'
        '<strong>指标/性质</strong>：该修改触及的系统属性维度（如并发、安全、可观测性、性能、资源等），用于描述性质变化而非给出数值。<br/>'
        # '<strong>兼容性</strong>：用于描述本目录（模块）层面的变更对上游/下游调用方与部署环境的影响程度。<br/>'
        '<strong>影响</strong>：对接口契约、依赖关系、运行与运维流程的具体影响点。<br/>'
        '<strong>建议</strong>：对使用方/维护者的升级、迁移、回退或风险缓解建议，来自大模型推理，仅供参考。<br/><br/>'
        '<strong>关于下表：</strong> 表格用于按 <strong>提交维度</strong> 索引信息；每行代表一个 Commit，其涉及的“关键函数/相关文件”在单元格内合并展示，便于从提交追溯受影响元素。'
        '</div>\n'
    )

    # —— 灰色折叠注释（默认）——
    guide_gray_collapsible = (
        '<details><summary><span style="color:#6a737d">说明</span></summary>\n\n'
        '<div style="color:#6a737d;font-size:90%">'
        # '<strong>范围</strong>：修改影响的边界，是仅限本目录，还是包含子模块，或跨越多个模块。<br/>'
        '<strong>指标/性质</strong>：该修改触及的系统属性维度（如并发、安全、可观测性、性能、资源等），用于描述性质变化而非给出数值。<br/>'
        # '<strong>兼容性</strong>：用于描述本目录（模块）层面的变更对上游/下游调用方与部署环境的影响程度。<br/>'
        '<strong>影响</strong>：对接口契约、依赖关系、运行与运维流程的具体影响点。<br/>'
        '<strong>建议</strong>：对使用方/维护者的升级、迁移、回退或风险缓解建议，来自大模型推理，仅供参考。<br/><br/>'
        '<strong>关于下表：</strong> 表格用于按 <strong>提交维度</strong> 索引信息；每行代表一个 Commit，其涉及的“关键函数/相关文件”在单元格内合并展示，便于从提交追溯受影响元素。'
        '</div>\n'
        '</details>\n'
    )

    # 2) 选择样式；若渲染器不支持 HTML，最终呈现可能会回落为纯文本
    # if style == "gray-collapsible":
    #     guide = guide_gray_collapsible
    # elif style == "gray-inline":
    #     guide = guide_gray_inline
    # else:
    guide = guide_md_fallback

    # 3) 追加到各模块报告尾部（不加新标题，不破坏三段式）
    for module_path in modules_with_tables:
        report_dir = os.path.join(output_root, *module_path.split("/")) if module_path else output_root
        report_fp = os.path.join(report_dir, "module_report.md")
        table_fp  = os.path.join(report_dir, "module_table.md")
        if not os.path.isfile(report_fp) or not os.path.isfile(table_fp):
            continue
        try:
            with open(table_fp, "r", encoding="utf-8") as f:
                table_md = f.read()

            with open(report_fp, "a", encoding="utf-8") as f:
                f.write("\n\n---\n\n")   # 分隔线，弱化存在感
                f.write(guide)            # 灰色注释/折叠指引
                # 为兼容不支持 HTML 的渲染器，再附上纯 Markdown 版本作为隐藏注释（不会影响显示）
                f.write("<!--\n" + guide_md_fallback.replace("--", "—") + "\n-->\n")
                f.write(table_md)         # 直接写表格
            # 仅在成功写入后尝试删除表格文件
            try:
                os.remove(table_fp)
            except OSError:
                # 无需中断流程；删除失败时静默略过
                pass
        except Exception:
            pass

# ===================== 报告末尾追加表格 =====================

def append_tables_to_reports(output_root: str, modules_with_tables: List[str], style: str = "gray-inline"):
    """
    将同级的 module_table.md 追加到 module_report.md 末尾。
    style:
      - "gray-collapsible": 灰色折叠注释（点击展开）
      - "gray-inline":     灰色行内注释（不折叠）
      - 其他值：            退回纯 Markdown 引用样式
    """
    # 1) 三种样式的指引文案
    # —— 纯 Markdown 备用（确保在不支持 HTML 的渲染器中也有可读解释）——
    guide_md_fallback = (
        # "> **阅读指引**  \n"
        "> **说明：**  \n"
        # "> - **范围**：修改影响的边界，是仅限本目录，还是包含子模块，或跨越多个模块。  \n"
        "> - **指标/性质**：该修改触及的系统属性维度（如并发、安全、可观测性、性能、资源等），用于描述性质变化而非给出数值。  \n"
        # "> - **兼容性**：用于描述本目录（模块）层面的变更对上游/下游调用方与部署环境的影响程度。  \n"
        "> - **影响**：对接口契约、依赖关系、运行与运维流程的具体影响点。  \n"
        "> - **建议**：对使用方/维护者的升级、迁移、回退或风险缓解建议，来自大模型推理，仅供参考。  \n"
        "> **关于下表：** 表格用于按 **提交维度** 索引信息；每行代表一个 Commit，其涉及的“关键函数/相关文件”在单元格内合并展示，便于从提交追溯受影响元素。  \n"
    )

    # —— 灰色行内注释（不折叠）——
    guide_gray_inline = (
        '<div style="color:#6a737d;font-size:90%">'
        # '<strong>阅读指引：</strong><br/>'
        '<strong>说明：</strong><br/>'
        # '<strong>范围</strong>：修改影响的边界，是仅限本目录，还是包含子模块，或跨越多个模块。<br/>'
        '<strong>指标/性质</strong>：该修改触及的系统属性维度（如并发、安全、可观测性、性能、资源等），用于描述性质变化而非给出数值。<br/>'
        # '<strong>兼容性</strong>：用于描述本目录（模块）层面的变更对上游/下游调用方与部署环境的影响程度。<br/>'
        '<strong>影响</strong>：对接口契约、依赖关系、运行与运维流程的具体影响点。<br/>'
        '<strong>建议</strong>：对使用方/维护者的升级、迁移、回退或风险缓解建议，来自大模型推理，仅供参考。<br/><br/>'
        '<strong>关于下表：</strong> 表格用于按 <strong>提交维度</strong> 索引信息；每行代表一个 Commit，其涉及的“关键函数/相关文件”在单元格内合并展示，便于从提交追溯受影响元素。'
        '</div>\n'
    )

    # —— 灰色折叠注释（默认）——
    guide_gray_collapsible = (
        '<details><summary><span style="color:#6a737d">说明</span></summary>\n\n'
        '<div style="color:#6a737d;font-size:90%">'
        # '<strong>范围</strong>：修改影响的边界，是仅限本目录，还是包含子模块，或跨越多个模块。<br/>'
        '<strong>指标/性质</strong>：该修改触及的系统属性维度（如并发、安全、可观测性、性能、资源等），用于描述性质变化而非给出数值。<br/>'
        # '<strong>兼容性</strong>：用于描述本目录（模块）层面的变更对上游/下游调用方与部署环境的影响程度。<br/>'
        '<strong>影响</strong>：对接口契约、依赖关系、运行与运维流程的具体影响点。<br/>'
        '<strong>建议</strong>：对使用方/维护者的升级、迁移、回退或风险缓解建议，来自大模型推理，仅供参考。<br/><br/>'
        '<strong>关于下表：</strong> 表格用于按 <strong>提交维度</strong> 索引信息；每行代表一个 Commit，其涉及的“关键函数/相关文件”在单元格内合并展示，便于从提交追溯受影响元素。'
        '</div>\n'
        '</details>\n'
    )

    # 2) 选择样式；若渲染器不支持 HTML，最终呈现可能会回落为纯文本
    if style == "gray-collapsible":
        guide = guide_gray_collapsible
    elif style == "gray-inline":
        guide = guide_gray_inline
    else:
        guide = guide_md_fallback

    # 3) 追加到各模块报告尾部（不加新标题，不破坏三段式）
    for module_path in modules_with_tables:
        report_dir = os.path.join(output_root, *module_path.split("/")) if module_path else output_root
        report_fp = os.path.join(report_dir, "module_report.md")
        table_fp  = os.path.join(report_dir, "module_table.md")
        if not os.path.isfile(report_fp) or not os.path.isfile(table_fp):
            continue
        try:
            with open(table_fp, "r", encoding="utf-8") as f:
                table_md = f.read()

            with open(report_fp, "a", encoding="utf-8") as f:
                f.write("\n\n---\n\n")   # 分隔线，弱化存在感
                f.write(guide)            # 灰色注释/折叠指引
                # 为兼容不支持 HTML 的渲染器，再附上纯 Markdown 版本作为隐藏注释（不会影响显示）
                f.write("<!--\n" + guide_md_fallback.replace("--", "—") + "\n-->\n")
                f.write(table_md)         # 直接写表格
            # 仅在成功写入后尝试删除表格文件
            try:
                os.remove(table_fp)
            except OSError:
                # 无需中断流程；删除失败时静默略过
                pass
        except Exception:
            pass

def change_repo_dict(
    code_change_dir,
    output_dir,
    project_name,
    path_token,
    generate_root_report,
    feature_knowledge_path: Optional[str] = None,
):
    start_time = time.time()
    feature_knowledge_md = read_feature_knowledge(feature_knowledge_path)
    # 1) 自底向上生成各层报告
    root = build_tree_from_changes(code_change_dir, path_token)
    generated_reports: List[str] = []
    logger.info("————————————————————开始生成各模块报告————————————————————")
    post_order_generate(
        node=root,
        output_root=output_dir,
        project_name=project_name,
        generated=generated_reports,
        generate_root_report=generate_root_report,
        feature_knowledge_md=feature_knowledge_md,
    )

    # # 2) 生成并聚合各层表格（含根）
    # #    若你只想为已生成报告的目录产表，可传入 reported_modules；此处不限制，生成所有有数据的模块表
    # logger.info("————————————————————开始汇总各模块表格————————————————————")
    # modules_with_tables = generate_module_tables(
    #     changes_folder=code_change_dir,
    #     output_root=output_dir,
    #     path_token=path_token,
    #     reported_modules=None
    # )

    # 3) 将对应表格追加到同级报告末尾
    # append_tables_to_reports(output_dir, modules_with_tables)

    # 4) 输出清单
    print("生成完成。报告清单：")
    for p in generated_reports:
        print(" -", os.path.join(output_dir, p))
    # print("\n已追加表格的模块：")
    # # for m in modules_with_tables:
    # #     print(" -", os.path.join(output_dir, m.replace("/", os.sep), "module_report.md"))
    print(f"\n输出目录：{os.path.abspath(output_dir)}")
    print(f"模块变更报告生成总用时: {time.time() - start_time:.2f}秒")


# ===================== 主入口 =====================

def main():
    start_time = time.time()

    # ========= 手动配置 =========

    CHANGES_FOLDER = "D:/scire/archChanges/changeWikiOut/libuv/ori/libuv-0c1fa696-e9f29cb9"
    OUTPUT_DIR     = "D:/scire/archChanges/changeWikiOut/libuv/ori/libuv_module_port"
    PROJECT_NAME   = ("libuv")
    PATH_TOKEN     = "----"
    GENERATE_ROOT_REPORT = True  # 根目录也生成报告
    FEATURE_KNOWLEDGE_PATH = "/arch/results/libuv-v1.44.2-v1.48.0.md"

    feature_knowledge_md = read_feature_knowledge(FEATURE_KNOWLEDGE_PATH)

    # 1) 自底向上生成各层报告
    root = build_tree_from_changes(CHANGES_FOLDER, PATH_TOKEN)
    generated_reports: List[str] = []
    logger.info("————————————————————开始生成各模块报告————————————————————")
    post_order_generate(
        node=root,
        output_root=OUTPUT_DIR,
        project_name=PROJECT_NAME,
        generated=generated_reports,
        generate_root_report=GENERATE_ROOT_REPORT,
        feature_knowledge_md=feature_knowledge_md,
    )

    # 2) 生成并聚合各层表格（含根）
    #    若你只想为已生成报告的目录产表，可传入 reported_modules；此处不限制，生成所有有数据的模块表
    logger.info("————————————————————开始汇总各模块表格————————————————————")
    modules_with_tables = generate_module_tables(
        changes_folder=CHANGES_FOLDER,
        output_root=OUTPUT_DIR,
        path_token=PATH_TOKEN,
        reported_modules=None
    )

    # 3) 将对应表格追加到同级报告末尾
    append_tables_to_reports(OUTPUT_DIR, modules_with_tables)

    # 4) 输出清单
    print("生成完成。报告清单：")
    for p in generated_reports:
        print(" -", os.path.join(OUTPUT_DIR, p))
    print("\n已追加表格的模块：")
    for m in modules_with_tables:
        print(" -", os.path.join(OUTPUT_DIR, m.replace("/", os.sep), "module_report.md"))
    print(f"\n输出目录：{os.path.abspath(OUTPUT_DIR)}")
    print(f"程序运行总用时: {time.time() - start_time:.2f}秒")


if __name__ == "__main__":
    main()
