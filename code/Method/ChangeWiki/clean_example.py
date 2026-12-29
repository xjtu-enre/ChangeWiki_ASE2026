#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
文件清理工具使用示例
"""

import logging
from utils.file_cleaner import clean_files

# 配置日志
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s'
)

if __name__ == "__main__":
    # ==================== 在这里赋值路径 ====================
    root_path = r"D:\scire\archChanges\changeWikiOut\experiment\ground-truth\qwen\libuv\libuv-0c1fa696-e9f29cb9"
    # =====================================================

    print(f"开始清理路径: {root_path}")
    print(f"将删除的文件: input.txt, semantic.txt\n")

    try:
        success, fail = clean_files(root_path)
        if fail == 0:
            print("✓ 所有文件已成功删除！")
        else:
            print(f"⚠ 部分文件删除失败，请检查上面的日志")
    except (FileNotFoundError, NotADirectoryError) as e:
        print(f"✗ 错误: {e}")
