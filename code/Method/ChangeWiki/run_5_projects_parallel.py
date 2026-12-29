#!/usr/bin/env python3
# -*- coding: utf-8 -*-

import logging
import os
import time
from concurrent.futures import ProcessPoolExecutor, as_completed
from typing import Dict, List, Optional, Tuple

from change_repo_dict_module_ablation_pure import generate_arch_change_report


# 与当前仓库 main_ide 中保持一致的真实 5 组版本目录。
BASE_DIR = r"D:\scire\archChanges\changeWikiOut\experiment\abiligation\arch\no-arch-qwen"
PATH_TOKEN = "----"
GENERATE_ROOT_REPORT = True
MAX_WORKERS = 5

RUN_ITEMS: List[Tuple[str, str]] = [
    ("cef", "cef-dc18c542-99817d2d"),
    ("jsoncpp", "jsoncpp-ee4ea0ec-6aba23f4"),
    ("libnl", "libnl-55f803c6-6b2533c0"),
    ("libuv", "libuv-0c1fa696-e9f29cb9"),
    ("skia", "skia-9ab7c206-dcd08c5a"),
]


def run_one_project(task: Dict[str, str], max_reports: Optional[int] = None) -> Dict[str, object]:
    project_name = task["project_name"]
    pair_dir_name = task["pair_dir_name"]

    code_change_dir = os.path.join(BASE_DIR, project_name, pair_dir_name)
    output_dir = os.path.join(BASE_DIR, project_name, "module_port_qwen_arch")

    started = time.time()

    if not os.path.isdir(code_change_dir):
        return {
            "project": project_name,
            "pair": pair_dir_name,
            "status": "skipped",
            "reason": f"输入目录不存在: {code_change_dir}",
            "elapsed": round(time.time() - started, 2),
        }

    generated = generate_arch_change_report(
        changes_folder=code_change_dir,
        output_dir=output_dir,
        path_token=PATH_TOKEN,
        project_name=project_name,
        generate_root_report=GENERATE_ROOT_REPORT,
        max_reports=max_reports,
    )

    return {
        "project": project_name,
        "pair": pair_dir_name,
        "status": "ok",
        "generated_count": len(generated),
        "output_dir": output_dir,
        "elapsed": round(time.time() - started, 2),
    }


def main(max_reports: Optional[int] = None, max_workers: int = MAX_WORKERS) -> None:
    start_time = time.time()

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(message)s",
    )

    tasks = [
        {"project_name": project_name, "pair_dir_name": pair_dir_name}
        for project_name, pair_dir_name in RUN_ITEMS
    ]

    print("开始并发处理 5 个项目...")
    print(f"BASE_DIR: {BASE_DIR}")
    print(f"并发进程数: {max_workers}")

    results: List[Dict[str, object]] = []
    errors: List[Tuple[Dict[str, str], str]] = []

    with ProcessPoolExecutor(max_workers=max_workers) as executor:
        future_to_task = {
            executor.submit(run_one_project, task, max_reports): task
            for task in tasks
        }

        for future in as_completed(future_to_task):
            task = future_to_task[future]
            project_name = task["project_name"]
            pair_dir_name = task["pair_dir_name"]
            try:
                result = future.result()
                results.append(result)
                if result.get("status") == "ok":
                    print(
                        f"[OK] {project_name} ({pair_dir_name}) | "
                        f"generated={result.get('generated_count')} | "
                        f"elapsed={result.get('elapsed')}s"
                    )
                else:
                    print(
                        f"[SKIP] {project_name} ({pair_dir_name}) | "
                        f"{result.get('reason')}"
                    )
            except Exception as exc:
                errors.append((task, str(exc)))
                print(f"[ERR] {project_name} ({pair_dir_name}) | {exc}")

    print("\n=== 并发运行汇总 ===")
    ok_count = sum(1 for r in results if r.get("status") == "ok")
    skip_count = sum(1 for r in results if r.get("status") == "skipped")

    print(f"成功: {ok_count}")
    print(f"跳过: {skip_count}")
    print(f"失败: {len(errors)}")

    if results:
        print("\n--- 结果明细 ---")
        for r in sorted(results, key=lambda x: str(x.get("project", ""))):
            if r.get("status") == "ok":
                print(
                    f"{r['project']}: generated={r.get('generated_count')}, "
                    f"output={r.get('output_dir')}, elapsed={r.get('elapsed')}s"
                )
            else:
                print(f"{r['project']}: skipped, reason={r.get('reason')}")

    if errors:
        print("\n--- 错误明细 ---")
        for task, msg in errors:
            print(f"{task['project_name']} ({task['pair_dir_name']}): {msg}")

    print(f"\n总耗时: {time.time() - start_time:.2f}s")


if __name__ == "__main__":
    main()
