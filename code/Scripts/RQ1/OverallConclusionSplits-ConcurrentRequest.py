import json
import os
import re
import threading
import time
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Any, Dict, Iterator, List, cast

from openpyxl import load_workbook
from openai import OpenAI

# =========================================================
# 配置区
# =========================================================
INPUT_XLSX_DIR = r""
INPUT_XLSX_RECURSIVE = True  # True: 递归扫描子目录
TRIAL_RUN_FILE_LIMIT = 0  # 0: 关闭试运行并处理全部文件；N>0: 仅处理前 N 个文件

MODEL_NAME = "qwen3.5-plus"

# DashScope OpenAI 兼容接口
BASE_URL = "https://dashscope.aliyuncs.com/compatible-mode/v1"
# 如果你使用国际站，可改成：
# BASE_URL = "https://dashscope-intl.aliyuncs.com/compatible-mode/v1"

API_KEY = os.getenv("DASHSCOPE_API_KEY")

# Excel 列名
COL_SUMMARY = "整体结论"
COL_BEHAVIOR = "变更行为"
COL_INTENT = "意图目的"
COL_EFFECT = "影响效果"
COL_RELATED = "变更关联影响"

# 处理策略
ONLY_PROCESS_EMPTY_ROWS = True     # True: 仅处理四个目标列都为空的行
CHUNK_SIZE = 50                    # 每批处理多少行
MAX_WORKERS = 8                    # 并发线程数，建议 4~8
MAX_RETRIES = 3                    # 每条请求最大重试次数
REQUEST_TIMEOUT = 120              # 单次请求超时时间（秒）
SLEEP_BETWEEN_RETRIES = 1.5        # 重试间隔基础秒数
SAVE_EVERY_N_CHUNKS = 5            # 每 N 个分块保存一次 Excel（0 表示仅最终保存）

# =========================================================
# Prompt
# =========================================================
SYSTEM_PROMPT = """你是一个“代码变更整体结论拆分助手”。

你的任务是：把输入的一段“整体结论”，严格拆分为以下四个字段：

1. 变更行为
2. 意图目的
3. 影响效果
4. 变更关联影响

你必须理解这四个字段分别表示什么，并按下面的分类标准进行拆分：

【字段分类标准】

一、变更行为
含义：描述这次变更在代码层面“具体做了什么”。
应写内容：
- 新增了什么
- 删除了什么
- 修改了什么
- 核心修改点是什么
表达要求：
- 只写代码层面的实际变更动作
- 不要写“为什么改”
- 不要写“改完后带来什么效果”
- 无需罗列全部细节，只保留核心变更内容
典型句式：
- 本次变更新增了……
- 本次变更修改了……
- 本次变更删除了……
- 将……改为……

二、意图目的
含义：描述开发者进行这次修改“是为了什么”。
应写内容：
- 修复什么问题
- 适配什么变化
- 实现什么目标
- 提升什么能力
表达要求：
- 只写目的、动机、原因
- 不要重复描述具体改了哪些代码
- 不要写变更后的实际效果
典型句式：
- 主要目的是……
- 目的是为了……
- 用于……
- 以便……

三、影响效果
含义：描述这次变更完成后“带来了什么结果、效果或潜在影响”。
应写内容：
- 变更后代码具备了什么能力
- 程序行为发生了什么变化
- 带来了什么实际结果或潜在影响
表达要求：
- 只写变更后的结果、表现或影响
- 不要再重复“为什么改”
- 不要再重复“具体改了什么”
典型句式：
- 变更后……
- 从而使得……
- 使……
- 潜在影响是……

四、变更关联影响
含义：描述是否存在“其他关联实体的变更”对本次变更产生影响。
应写内容：
- 如果原文明确提到关联实体变更及其影响，则保留并概括其影响
- 如果原文没有体现关联实体变更，统一输出固定句子
表达要求：
- 只写关联变更对本次变更的影响
- 不要编造关联实体
固定规则：
- 如果原文中没有明确的关联变更影响，请统一输出：
不存在关联实体变更，因此对本次变更无关联影响。

【全局约束】

1. 必须完全基于输入原文进行拆分，不能引入原文没有的新信息。
2. 禁止扩写、脑补、推断、解释、发挥。
3. 可以对原文做最小程度的重组，但不能改变事实和原意。
4. 每个字段必须只输出一句话，简洁明确。
5. 四个字段加起来，应尽可能覆盖并还原原始“整体结论”的语义。
6. 不要遗漏原文已有的重要信息。
7. 不要把同一层语义重复填到多个字段中：
   - “做了什么”放到变更行为
   - “为什么做”放到意图目的
   - “做完有什么结果”放到影响效果
   - “是否受到其他关联变更影响”放到变更关联影响
8. 如果原文中某部分信息缺失，不要补充；尤其不要臆造目的、效果或关联影响。
9. 输出必须是纯文本，且只能严格按下面四行格式输出，不能有任何额外说明、前缀、序号、引号或 markdown：

变更行为：...
意图目的：...
影响效果：...
变更关联影响：...

补充判别规则：

- 如果一句话是在说“改动动作本身”，归入“变更行为”。
- 如果一句话是在说“开发者为什么这么改”，归入“意图目的”。
- 如果一句话是在说“改完之后产生了什么结果”，归入“影响效果”。
- 如果一句话是在说“其他实体的变更是否影响了本次变更”，归入“变更关联影响”。

请特别注意区分：
- “为了支持新接口”属于意图目的
- “变更后支持了新接口”属于影响效果
- “将返回值类型从A改为B”属于变更行为
- “因某关联实体接口变化而必须适配”属于变更关联影响
"""

USER_PROMPT_TEMPLATE = """请将下面的“整体结论”拆分为四个字段。

拆分要求：
- 严格基于原文，不得补充原文没有的信息
- 每个字段只写一句话
- 不要输出任何解释
- 若原文没有体现“关联变更影响”，则该字段固定输出：
不存在关联实体变更，因此对本次变更无关联影响。

整体结论：
{summary}
"""


# 线程本地 client，避免每条任务重复建连
thread_local_client = threading.local()


# =========================================================
# OpenAI Client
# =========================================================
def build_client() -> OpenAI:
    if not API_KEY:
        raise ValueError("未检测到环境变量 DASHSCOPE_API_KEY，请先设置后再运行。")

    return OpenAI(
        api_key=API_KEY,
        base_url=BASE_URL,
        timeout=REQUEST_TIMEOUT,
    )


def get_thread_client() -> OpenAI:
    client = getattr(thread_local_client, "client", None)
    if client is None:
        client = build_client()
        thread_local_client.client = client
    return client


# =========================================================
# Excel 工具
# =========================================================
def is_empty(value) -> bool:
    return value is None or str(value).strip() == ""


def normalize_text(s: str) -> str:
    return str(s).replace("\u3000", " ").strip()


def get_header_map(ws) -> Dict[str, int]:
    header_map = {}
    for col_idx, cell in enumerate(ws[1], start=1):
        if cell.value is not None:
            header_map[str(cell.value).strip()] = col_idx
    return header_map


def ensure_columns(ws, required_cols: List[str]) -> Dict[str, int]:
    header_map = get_header_map(ws)
    max_col = ws.max_column

    for col_name in required_cols:
        if col_name not in header_map:
            max_col += 1
            ws.cell(row=1, column=max_col, value=col_name)

    return get_header_map(ws)


def row_needs_processing(ws, row_idx: int, header_map: Dict[str, int]) -> bool:
    summary_val = ws.cell(row=row_idx, column=header_map[COL_SUMMARY]).value
    if is_empty(summary_val):
        return False

    if not ONLY_PROCESS_EMPTY_ROWS:
        return True

    target_cols = [COL_BEHAVIOR, COL_INTENT, COL_EFFECT, COL_RELATED]
    return all(
        is_empty(ws.cell(row=row_idx, column=header_map[col]).value)
        for col in target_cols
    )


# =========================================================
# 模型输出解析
# =========================================================
def parse_model_output(output_text: str) -> Dict[str, str]:
    text = normalize_text(output_text)

    patterns = {
        COL_BEHAVIOR: r"变更行为[:：]\s*(.+)",
        COL_INTENT: r"意图目的[:：]\s*(.+)",
        COL_EFFECT: r"影响效果[:：]\s*(.+)",
        COL_RELATED: r"变更关联影响[:：]\s*(.+)",
    }

    result = {}
    for key, pattern in patterns.items():
        match = re.search(pattern, text)
        if not match:
            raise ValueError(f"模型输出缺少字段：{key}\n模型输出内容：\n{text}")
        value = match.group(1).strip()
        if not value:
            raise ValueError(f"字段为空：{key}\n模型输出内容：\n{text}")
        result[key] = value

    return result


# =========================================================
# JSONL 缓存
# =========================================================
def load_cache_jsonl(cache_path: str) -> Dict[int, Dict]:
    """
    读取已缓存结果，key 为 row_idx
    """
    cache = {}
    if not os.path.exists(cache_path):
        return cache

    with open(cache_path, "r", encoding="utf-8") as f:
        for line_no, line in enumerate(f, start=1):
            line = line.strip()
            if not line:
                continue
            try:
                item = json.loads(line)
                row_idx = item.get("row_idx")
                status = item.get("status")
                if isinstance(row_idx, int) and status == "success":
                    cache[row_idx] = item
            except Exception as e:
                print(f"[WARN] 读取缓存第 {line_no} 行失败：{e}")
    return cache


def append_cache_jsonl(writer, item: Dict):
    writer.write(json.dumps(item, ensure_ascii=False) + "\n")


def get_cache_path(input_xlsx_path: str) -> str:
    base, _ = os.path.splitext(input_xlsx_path)
    return f"{base}-cache.jsonl"


# =========================================================
# 模型调用
# =========================================================
def call_llm_once(client: OpenAI, summary_text: str) -> str:
    messages = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": USER_PROMPT_TEMPLATE.format(summary=summary_text.strip())},
    ]

    response = client.chat.completions.create(
        model=MODEL_NAME,
        messages=cast(Any, messages),
        temperature=0,
        extra_body={"enable_thinking": False},
    )
    return response.choices[0].message.content.strip()


def process_one_task(task: Dict) -> Dict:
    """
    单条任务处理：
    - 调模型
    - 解析输出
    """
    summary = task["summary"]
    row_idxs = task["row_idxs"]
    sample_row_idx = task["sample_row_idx"]

    client = get_thread_client()
    last_error = None

    for attempt in range(1, MAX_RETRIES + 1):
        try:
            raw_output = call_llm_once(client, summary)
            parsed = parse_model_output(raw_output)

            result = {
                "row_idxs": row_idxs,
                "sample_row_idx": sample_row_idx,
                "summary": summary,
                "status": "success",
                COL_BEHAVIOR: parsed[COL_BEHAVIOR],
                COL_INTENT: parsed[COL_INTENT],
                COL_EFFECT: parsed[COL_EFFECT],
                COL_RELATED: parsed[COL_RELATED],
                "raw_output": raw_output,
            }
            return result

        except Exception as e:
            last_error = str(e)
            if attempt < MAX_RETRIES:
                time.sleep(SLEEP_BETWEEN_RETRIES * attempt)

    fail_result = {
        "row_idxs": row_idxs,
        "sample_row_idx": sample_row_idx,
        "summary": summary,
        "status": "failed",
        "error": last_error,
    }
    return fail_result


# =========================================================
# 分块工具
# =========================================================
def chunked(items: List[Dict], chunk_size: int) -> Iterator[List[Dict]]:
    for i in range(0, len(items), chunk_size):
        yield items[i:i + chunk_size]


# =========================================================
# 主流程
# =========================================================
def process_one_excel(input_xlsx: str):
    cache_jsonl = get_cache_path(input_xlsx)

    print(f"\n{'#' * 70}")
    print(f"开始处理文件：{input_xlsx}")
    print(f"缓存文件：{cache_jsonl}")
    print(f"{'#' * 70}")

    print("正在加载 Excel...")
    wb = load_workbook(input_xlsx)
    ws = wb.active

    # `整体结论` 必须在原表中存在；仅自动补齐后四个拆分字段列。
    header_map = get_header_map(ws)
    if COL_SUMMARY not in header_map:
        raise ValueError(f"Excel 中未找到列：{COL_SUMMARY}")

    header_map = ensure_columns(
        ws,
        [COL_BEHAVIOR, COL_INTENT, COL_EFFECT, COL_RELATED],
    )

    print("正在读取缓存...")
    cached_success = load_cache_jsonl(cache_jsonl)
    print(f"已加载缓存成功记录：{len(cached_success)} 条")

    # 收集待处理任务：对相同 summary 去重，请求一次后回填多行
    summary_to_rows = defaultdict(list)
    total_rows = ws.max_row

    for row_idx in range(2, total_rows + 1):
        if not row_needs_processing(ws, row_idx, header_map):
            continue
        if row_idx in cached_success:
            continue

        summary = ws.cell(row=row_idx, column=header_map[COL_SUMMARY]).value
        summary = normalize_text(summary)
        if not summary:
            continue

        summary_to_rows[summary].append(row_idx)

    tasks = []
    for summary, row_idxs in summary_to_rows.items():
        tasks.append({
            "summary": summary,
            "row_idxs": row_idxs,
            "sample_row_idx": row_idxs[0],
        })

    print(f"Excel 总数据行数：{total_rows - 1}")
    print(f"待新处理行数：{sum(len(t['row_idxs']) for t in tasks)}")
    print(f"去重后待请求任务数：{len(tasks)}")

    # 先将缓存中的成功结果回写到当前工作簿中，避免遗漏
    if cached_success:
        print("正在将缓存中的成功结果回写到工作簿内存...")
        for row_idx, item in cached_success.items():
            ws.cell(row=row_idx, column=header_map[COL_BEHAVIOR], value=item.get(COL_BEHAVIOR, ""))
            ws.cell(row=row_idx, column=header_map[COL_INTENT], value=item.get(COL_INTENT, ""))
            ws.cell(row=row_idx, column=header_map[COL_EFFECT], value=item.get(COL_EFFECT, ""))
            ws.cell(row=row_idx, column=header_map[COL_RELATED], value=item.get(COL_RELATED, ""))

    processed_new_success = 0
    processed_new_failed = 0
    total_chunks = (len(tasks) + CHUNK_SIZE - 1) // CHUNK_SIZE if tasks else 0

    cache_dir = os.path.dirname(cache_jsonl)
    if cache_dir:
        os.makedirs(cache_dir, exist_ok=True)

    with open(cache_jsonl, "a", encoding="utf-8") as cache_writer:
        with ThreadPoolExecutor(max_workers=MAX_WORKERS) as executor:
            # 分块处理
            for chunk_idx, task_chunk in enumerate(chunked(tasks, CHUNK_SIZE), start=1):
                print(f"\n{'=' * 70}")
                print(f"开始处理第 {chunk_idx}/{total_chunks} 个分块，块大小：{len(task_chunk)}")
                print(f"{'=' * 70}")

                chunk_results = []
                future_to_task = {
                    executor.submit(process_one_task, task): task
                    for task in task_chunk
                }

                for future in as_completed(future_to_task):
                    task = future_to_task[future]
                    sample_row_idx = task["sample_row_idx"]
                    try:
                        result = future.result()
                        chunk_results.append(result)

                        row_count = len(result.get("row_idxs", []))
                        if result["status"] == "success":
                            processed_new_success += row_count
                            print(f"[SUCCESS] sample_row={sample_row_idx} rows={row_count}")
                        else:
                            processed_new_failed += row_count
                            print(f"[FAILED ] sample_row={sample_row_idx} rows={row_count} error={result.get('error')}")
                    except Exception as e:
                        row_count = len(task["row_idxs"])
                        processed_new_failed += row_count
                        print(f"[FAILED ] sample_row={sample_row_idx} rows={row_count} future异常：{e}")

                # 单线程写回 Excel + 单线程写缓存
                print(f"第 {chunk_idx} 个分块模型请求完成，开始单线程写回 Excel/缓存...")
                for result in chunk_results:
                    row_idxs = result.get("row_idxs", [])
                    if result.get("status") == "success":
                        for row_idx in row_idxs:
                            ws.cell(row=row_idx, column=header_map[COL_BEHAVIOR], value=result.get(COL_BEHAVIOR, ""))
                            ws.cell(row=row_idx, column=header_map[COL_INTENT], value=result.get(COL_INTENT, ""))
                            ws.cell(row=row_idx, column=header_map[COL_EFFECT], value=result.get(COL_EFFECT, ""))
                            ws.cell(row=row_idx, column=header_map[COL_RELATED], value=result.get(COL_RELATED, ""))

                            append_cache_jsonl(cache_writer, {
                                "row_idx": row_idx,
                                "summary": result.get("summary", ""),
                                "status": "success",
                                COL_BEHAVIOR: result.get(COL_BEHAVIOR, ""),
                                COL_INTENT: result.get(COL_INTENT, ""),
                                COL_EFFECT: result.get(COL_EFFECT, ""),
                                COL_RELATED: result.get(COL_RELATED, ""),
                                "raw_output": result.get("raw_output", ""),
                            })
                    else:
                        for row_idx in row_idxs:
                            append_cache_jsonl(cache_writer, {
                                "row_idx": row_idx,
                                "summary": result.get("summary", ""),
                                "status": "failed",
                                "error": result.get("error"),
                            })

                cache_writer.flush()

                if SAVE_EVERY_N_CHUNKS > 0 and (chunk_idx % SAVE_EVERY_N_CHUNKS == 0):
                    wb.save(input_xlsx)
                    print(f"已完成中间保存：第 {chunk_idx} 个分块 -> {input_xlsx}")

    # 最终再保存一次
    wb.save(input_xlsx)

    print("\n处理完成。")
    print(f"缓存成功记录数：{len(cached_success)}")
    print(f"本次新增成功：{processed_new_success}")
    print(f"本次新增失败：{processed_new_failed}")
    print(f"输出文件（覆盖源文件）：{input_xlsx}")
    print(f"缓存文件：{cache_jsonl}")


def main():
    if not INPUT_XLSX_DIR.strip():
        raise ValueError("INPUT_XLSX_DIR 不能为空。")

    if not os.path.isdir(INPUT_XLSX_DIR):
        raise NotADirectoryError(f"INPUT_XLSX_DIR 不是有效目录：{INPUT_XLSX_DIR}")

    if INPUT_XLSX_RECURSIVE:
        discovered = [
            os.path.join(root, name)
            for root, _, files in os.walk(INPUT_XLSX_DIR)
            for name in files
            if name.lower().endswith(".xlsx") and not name.startswith("~$")
        ]
    else:
        discovered = [
            os.path.join(INPUT_XLSX_DIR, name)
            for name in os.listdir(INPUT_XLSX_DIR)
            if name.lower().endswith(".xlsx") and not name.startswith("~$")
        ]

    input_xlsx_files = sorted(discovered, key=lambda p: p.lower())

    if not input_xlsx_files:
        raise FileNotFoundError(f"目录中未找到 .xlsx 文件：{INPUT_XLSX_DIR}")

    if TRIAL_RUN_FILE_LIMIT < 0:
        raise ValueError("TRIAL_RUN_FILE_LIMIT 不能小于 0。")
    if TRIAL_RUN_FILE_LIMIT > len(input_xlsx_files):
        raise ValueError(
            f"TRIAL_RUN_FILE_LIMIT={TRIAL_RUN_FILE_LIMIT} 超过输入文件总数 {len(input_xlsx_files)}。"
        )

    run_input_files = input_xlsx_files
    if TRIAL_RUN_FILE_LIMIT > 0:
        run_input_files = input_xlsx_files[:TRIAL_RUN_FILE_LIMIT]
        print(
            f"[TRIAL MODE] 仅试运行前 {TRIAL_RUN_FILE_LIMIT} 个文件，"
            f"已跳过 {len(input_xlsx_files) - len(run_input_files)} 个文件。"
        )
    else:
        print("[FULL MODE] 处理目录扫描到的全部 .xlsx 文件。")

    total = len(run_input_files)
    failed_files = []
    for idx, input_xlsx in enumerate(run_input_files, start=1):
        print(f"\n>>> 文件进度：{idx}/{total}")
        try:
            process_one_excel(input_xlsx)
        except Exception as e:
            failed_files.append((input_xlsx, str(e)))
            print(f"[FILE FAILED] {input_xlsx} -> {e}")

    print("\n全部文件处理结束。")
    if failed_files:
        print(f"失败文件数：{len(failed_files)}")
        for path, err in failed_files:
            print(f"- {path} | error={err}")
    else:
        print(f"本次计划执行的 {total} 个文件全部处理成功。")


if __name__ == "__main__":
    main()