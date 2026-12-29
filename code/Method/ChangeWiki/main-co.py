import argparse
import sys
import os
import time
from datetime import timedelta

# 添加项目模块路径
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from change_repo_dict_module import change_repo_dict
from arch.generate_feature_tables import generate_feature_tables
from arch.arch_changes.a2a_module_pair_match_named import process_arch_versions
from version_change_stats import print_version_change_stats

from llm.change_semantic_concurrent_generate import AnalysisInput, SemanticChangeAnalyzer


# IDE 本地调试默认参数（改这里即可全局生效）
# GLOBAL_URL = "https://github.com/libuv/libuv.git"
# GLOBAL_OLD_REV = "v1.44.2"
# GLOBAL_NEW_REV = "v1.48.0"
# GLOBAL_SAVE_PATH = "D:\\scire\\archChanges\\changeWikiOut\\experiment\\ground-truth\\base\\libuv"
# GLOBAL_REPO_PATH = "D:/scire/archChanges/repo/libuv.git"
# GLOBAL_INCLUDE_PATTERN = ""

# GLOBAL_URL = "https://github.com/thom311/libnl.git"
# GLOBAL_OLD_REV = "libnl3_0"
# GLOBAL_NEW_REV = "libnl3_8_0"
# GLOBAL_SAVE_PATH = "D:\\scire\\archChanges\\changeWikiOut\\experiment\\ground-truth\\aliyun\\libnl"
# GLOBAL_REPO_PATH = "D:/scire/archChanges/repo/libnl.git"
# GLOBAL_INCLUDE_PATTERN = "src"

# GLOBAL_URL = "https://github.com/open-source-parsers/jsoncpp.git"
# GLOBAL_OLD_REV = "1.5.4"
# GLOBAL_NEW_REV = "1.9.3"
# GLOBAL_SAVE_PATH = r"D:\scire\archChanges\changeWikiOut\experiment\abiligation\code-context\aliyun\jsoncpp"
# GLOBAL_REPO_PATH = "D:/scire/archChanges/repo/jsoncpp.git"
# GLOBAL_INCLUDE_PATTERN = ""

# GLOBAL_URL = "https://github.com/libuv/libuv.git"
# GLOBAL_OLD_REV = "v1.44.2"
# GLOBAL_NEW_REV = "v1.48.0"
# GLOBAL_SAVE_PATH = "D:\\scire\\archChanges\\changeWikiOut\\experiment\\ground-truth\\deepseek\\libuv"
# GLOBAL_REPO_PATH = "D:/scire/archChanges/repo/libuv.git"
# GLOBAL_INCLUDE_PATTERN = ""
#
# GLOBAL_URL = "https://github.com/google/cef.git"
# GLOBAL_OLD_REV = "dc18c542"
# GLOBAL_NEW_REV = "99817d2d"
# GLOBAL_SAVE_PATH = r"D:\scire\archChanges\changeWikiOut\experiment\abiligation\code-context\aliyun\cef"
# GLOBAL_REPO_PATH = "D:/scire/archChanges/repo/cef.git"
# GLOBAL_INCLUDE_PATTERN = ""

# GLOBAL_URL = "https://github.com/google/skia.git"
# GLOBAL_OLD_REV = "9ab7c206"
# GLOBAL_NEW_REV = "dcd08c5a"
# GLOBAL_SAVE_PATH = "D:\\scire\\archChanges\\changeWikiOut\\experiment\\ground-truth\\kimi\\skia"
# GLOBAL_REPO_PATH = "D:/scire/archChanges/repo/skia.git"
# GLOBAL_INCLUDE_PATTERN = "src"


def run_with_args(url: str,
                  old_rev: str,
                  new_rev: str,
                  save_path: str,
                  repo_path: str,
                  include_pattern: str = ""):
    total_begin_time = time.time()

    code_start_time = time.time()

    os.makedirs(save_path, exist_ok=True)


    # 创建配置对象
    input_config = AnalysisInput(
        url=url,
        old_revision=old_rev,
        new_revision=new_rev,
        local_root_save_path=save_path,
        local_analysis_path=repo_path,
        include_path_pattern=include_pattern
    )

    # 运行分析
    analyzer = SemanticChangeAnalyzer(input_config)
    analyzer.run_analysis()  # 运行代码级分析 注释掉代码级分析，直接使用之前的分析结果

    code_last_time = time.time() - code_start_time


    arch_start_time = time.time()
    code_change_dir = analyzer.changes_root_path
    out_dir = save_path + f"/{analyzer.repo_name}_module_port"
    path_token = "----"
    generate_root_report = True
    repo_root = os.path.dirname(os.path.abspath(__file__))
    # generate_feature_tables(
    #     repo_name=analyzer.repo_name,
    #     before_version=old_rev,
    #     after_version=new_rev,
    # )  # 生成特征表，注释掉生成特征表，直接使用之前的特征表结果

    
    # ============ 模块对匹配与a2a分析 ============
    print("\n" + "="*60)
    print("开始计算模块对a2a分析...")
    print("="*60)
    a2a_pair_json_path = None
    
    # 检查是否存在架构恢复结果
    arch_recovery_base = os.path.join(repo_root, "arch", "arch_recovery_results", analyzer.repo_name)
    if os.path.exists(arch_recovery_base):
        old_version_dir = os.path.join(arch_recovery_base, old_rev)
        new_version_dir = os.path.join(arch_recovery_base, new_rev)
        
        cluster1 = os.path.join(old_version_dir, "cluster_result.json")
        named1 = os.path.join(old_version_dir, "cluster_result_named.json")
        cluster2 = os.path.join(new_version_dir, "cluster_result.json")
        named2 = os.path.join(new_version_dir, "cluster_result_named.json")
        
        # 验证所有必需的文件都存在
        required_files = [cluster1, named1, cluster2, named2]
        if all(os.path.exists(f) for f in required_files):
            try:
                version_pair_name = f"{analyzer.repo_name}_{old_rev}_to_{new_rev}".replace(".", "_")
                a2a_pair_json_path, global_a2a = process_arch_versions(
                    cluster1, named1, cluster2, named2,
                    version_name=version_pair_name
                )
                print(f"✓ 模块对a2a分析完成，结果已保存到: {a2a_pair_json_path}\n")
            except Exception as e:
                print(f"✗ 模块对a2a分析出错: {e}\n")
        else:
            missing = [f for f in required_files if not os.path.exists(f)]
            print(f"⚠ 缺少必需的架构恢复结果文件:")
            for f in missing:
                print(f"  - {f}")
            print()
    else:
        print(f"⚠ 未找到 {analyzer.repo_name} 的架构恢复结果\n")

    change_repo_dict(
        code_change_dir,
        out_dir,
        analyzer.repo_name,
        path_token,
        generate_root_report,
        a2a_pair_json_path=a2a_pair_json_path,
    )

    arch_last_time = time.time() - arch_start_time
    total_last_time = time.time() - total_begin_time

    llm_time_info = f"\n代码级--LLM模块分析总耗时: {timedelta(seconds=analyzer.llm_time)} [时:分:秒]\n"
    code_time_info = f"\n代码级分析总耗时: {timedelta(seconds=code_last_time)} [时:分:秒]\n"
    arch_time_info = f"\n架构级分析总耗时: {timedelta(seconds=arch_last_time)} [时:分:秒]\n"
    total_time_info = f"\n变更分析分析总耗时: {timedelta(seconds=total_last_time)} [时:分:秒]\n"

    time_lines = [
        llm_time_info, code_time_info, arch_time_info, total_time_info
    ]

    # 使用writelines方法
    with open(save_path + '/time.txt', 'w', encoding='utf-8') as file:
        file.writelines(line + '\n' for line in time_lines)


def main():
    parser = argparse.ArgumentParser(description='代码语义变更分析工具')
    parser.add_argument('--url', required=True, help='Git仓库URL')
    parser.add_argument('--old-rev', required=True, help='旧版本标识')
    parser.add_argument('--new-rev', required=True, help='新版本标识')
    parser.add_argument('--save-path', required=True, help='输出保存路径')
    parser.add_argument('--repo-path', required=True, help='本地仓库路径')
    parser.add_argument('--include-pattern', default="", help='包含文件模式(可选)')

    args = parser.parse_args()
    run_with_args(
        url=args.url,
        old_rev=args.old_rev,
        new_rev=args.new_rev,
        save_path=args.save_path,
        repo_path=args.repo_path,
        include_pattern=args.include_pattern,
    )


def main_ide():
    # IDE运行：jsoncpp 两版本分析示例
    run_with_args(
        url=GLOBAL_URL,
        old_rev=GLOBAL_OLD_REV,
        new_rev=GLOBAL_NEW_REV,
        save_path=GLOBAL_SAVE_PATH,
        repo_path=GLOBAL_REPO_PATH,
        include_pattern=GLOBAL_INCLUDE_PATTERN,
    )



if __name__ == '__main__':
    main_ide()