import os
import subprocess


C_CPP_EXTENSIONS = (
    ".c",
    ".cc",
    ".cpp",
    ".cxx",
    ".c++",
    ".h",
    ".hh",
    ".hpp",
    ".hxx",
)


GLOBAL_OLD_REV = "1.5.4"
GLOBAL_NEW_REV = "1.9.3"

GLOBAL_REPO_PATH = r"D:\scire\archChanges\repo\jsoncpp.git"


def resolve_git_commit(repo_path: str, revision: str) -> str:
    """将分支/标签/SHA 解析为 commit SHA。"""
    candidates = [
        revision,
        f"origin/{revision}",
        f"refs/heads/{revision}",
        f"refs/tags/{revision}",
    ]

    tried = []
    for candidate in candidates:
        if candidate in tried:
            continue
        tried.append(candidate)

        result = subprocess.run(
            ["git", "-C", repo_path, "rev-parse", f"{candidate}^{{commit}}"],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
        )
        if result.returncode == 0:
            return result.stdout.strip()

    show_ref_result = subprocess.run(
        ["git", "-C", repo_path, "show-ref"],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
    )

    similar_refs = []
    if show_ref_result.returncode == 0:
        keyword = revision.lower().split("/")[-1]
        for raw_line in show_ref_result.stdout.splitlines():
            parts = raw_line.strip().split()
            if len(parts) != 2:
                continue
            ref_name = parts[1]
            ref_lower = ref_name.lower()
            if revision.lower() in ref_lower or keyword in ref_lower:
                similar_refs.append(ref_name)
            if len(similar_refs) >= 10:
                break

    message = [
        f"无法解析版本标识: {revision}",
        f"尝试过: {', '.join(tried)}",
    ]
    if similar_refs:
        message.append(f"可能的可用引用: {', '.join(similar_refs)}")
    else:
        message.append("未找到相似引用，请确认仓库路径和版本标识是否匹配。")
    raise ValueError("; ".join(message))


def list_files_at_commit(repo_path: str, commit_sha: str) -> list:
    """列出某个 commit 快照中的所有文件路径。"""
    ls_tree_result = subprocess.run(
        ["git", "-C", repo_path, "ls-tree", "-r", "--name-only", commit_sha],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
    )
    if ls_tree_result.returncode != 0:
        raise RuntimeError(f"读取版本文件列表失败: {ls_tree_result.stderr.strip()}")

    file_paths = []
    for raw_line in ls_tree_result.stdout.splitlines():
        path = raw_line.strip()
        if path:
            file_paths.append(path)
    return file_paths


def count_lines_for_files_at_commit(repo_path: str, commit_sha: str, file_paths: list) -> int:
    """统计给定文件列表在某个 commit 快照中的总行数。"""
    if not file_paths:
        return 0

    process = subprocess.Popen(
        ["git", "-C", repo_path, "cat-file", "--batch"],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )

    request_data = "".join(f"{commit_sha}:{path}\n" for path in file_paths)
    stdout_data, stderr_data = process.communicate(input=request_data.encode("utf-8"))

    if process.returncode != 0:
        raise RuntimeError(f"统计版本代码行数失败: {stderr_data.decode('utf-8', errors='replace').strip()}")

    total_lines = 0
    cursor = 0
    data_len = len(stdout_data)

    while cursor < data_len:
        header_end = stdout_data.find(b"\n", cursor)
        if header_end == -1:
            break

        header = stdout_data[cursor:header_end].decode("utf-8", errors="replace")
        cursor = header_end + 1

        if header.endswith(" missing"):
            raise RuntimeError(f"统计代码行数时文件缺失: {header}")

        header_parts = header.split()
        if len(header_parts) < 3:
            raise RuntimeError(f"无法解析 git cat-file 输出头: {header}")

        try:
            blob_size = int(header_parts[2])
        except ValueError as exc:
            raise RuntimeError(f"无法解析 blob 大小: {header}") from exc

        blob_content = stdout_data[cursor:cursor + blob_size]
        cursor += blob_size

        if cursor < data_len and stdout_data[cursor:cursor + 1] == b"\n":
            cursor += 1

        line_count = blob_content.count(b"\n")
        if blob_size > 0 and not blob_content.endswith(b"\n"):
            line_count += 1
        total_lines += line_count

    return total_lines


def count_all_files_at_commit(repo_path: str, commit_sha: str) -> int:
    """统计某个 commit 快照中的所有文件数量。"""
    return len(list_files_at_commit(repo_path, commit_sha))


def count_c_cpp_files_at_commit(repo_path: str, commit_sha: str) -> int:
    """统计某个 commit 快照中的 C/C++ 相关代码文件数量。"""
    count = 0
    for path in list_files_at_commit(repo_path, commit_sha):
        path = path.lower()
        if path.endswith(C_CPP_EXTENSIONS):
            count += 1
    return count


def count_all_file_lines_at_commit(repo_path: str, commit_sha: str) -> int:
    """统计某个 commit 快照中的所有文件总行数。"""
    file_paths = list_files_at_commit(repo_path, commit_sha)
    return count_lines_for_files_at_commit(repo_path, commit_sha, file_paths)


def count_c_cpp_file_lines_at_commit(repo_path: str, commit_sha: str) -> int:
    """统计某个 commit 快照中的 C/C++ 相关文件总行数。"""
    c_cpp_paths = []
    for path in list_files_at_commit(repo_path, commit_sha):
        if path.lower().endswith(C_CPP_EXTENSIONS):
            c_cpp_paths.append(path)
    return count_lines_for_files_at_commit(repo_path, commit_sha, c_cpp_paths)


def get_version_change_stats(repo_path: str, old_rev: str, new_rev: str) -> dict:
    """统计两个版本之间的 commit 数、变更文件数与变更行数。"""
    abs_repo_path = os.path.abspath(repo_path)
    if not os.path.exists(abs_repo_path):
        raise FileNotFoundError(f"仓库路径不存在: {abs_repo_path}")

    old_commit = resolve_git_commit(abs_repo_path, old_rev)
    new_commit = resolve_git_commit(abs_repo_path, new_rev)

    diff_result = subprocess.run(
        ["git", "-C", abs_repo_path, "diff", "--numstat", old_commit, new_commit],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
    )
    if diff_result.returncode != 0:
        raise RuntimeError(f"统计版本差异失败: {diff_result.stderr.strip()}")

    commit_result = subprocess.run(
        ["git", "-C", abs_repo_path, "rev-list", "--count", f"{old_commit}..{new_commit}"],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
    )
    if commit_result.returncode != 0:
        raise RuntimeError(f"统计版本之间 commit 数失败: {commit_result.stderr.strip()}")

    old_all_files = count_all_files_at_commit(abs_repo_path, old_commit)
    new_all_files = count_all_files_at_commit(abs_repo_path, new_commit)
    old_c_cpp_files = count_c_cpp_files_at_commit(abs_repo_path, old_commit)
    new_c_cpp_files = count_c_cpp_files_at_commit(abs_repo_path, new_commit)
    old_all_lines = count_all_file_lines_at_commit(abs_repo_path, old_commit)
    new_all_lines = count_all_file_lines_at_commit(abs_repo_path, new_commit)
    old_c_cpp_lines = count_c_cpp_file_lines_at_commit(abs_repo_path, old_commit)
    new_c_cpp_lines = count_c_cpp_file_lines_at_commit(abs_repo_path, new_commit)

    changed_files = 0
    added_lines = 0
    deleted_lines = 0

    for raw_line in diff_result.stdout.splitlines():
        line = raw_line.strip()
        if not line:
            continue

        parts = line.split("\t", 2)
        if len(parts) < 3:
            continue

        add_str, del_str = parts[0], parts[1]
        changed_files += 1

        if add_str.isdigit():
            added_lines += int(add_str)
        if del_str.isdigit():
            deleted_lines += int(del_str)

    return {
        "old_commit": old_commit,
        "new_commit": new_commit,
        "commit_count": int(commit_result.stdout.strip() or 0),
        "old_all_file_count": old_all_files,
        "new_all_file_count": new_all_files,
        "old_c_cpp_file_count": old_c_cpp_files,
        "new_c_cpp_file_count": new_c_cpp_files,
        "old_all_file_line_count": old_all_lines,
        "new_all_file_line_count": new_all_lines,
        "old_c_cpp_file_line_count": old_c_cpp_lines,
        "new_c_cpp_file_line_count": new_c_cpp_lines,
        "changed_files": changed_files,
        "added_lines": added_lines,
        "deleted_lines": deleted_lines,
        "changed_lines": added_lines + deleted_lines,
    }


def print_version_change_stats(repo_path: str, old_rev: str, new_rev: str) -> None:
    """调用统计并输出版本变更规模。"""
    try:
        stats = get_version_change_stats(repo_path, old_rev, new_rev)
        print("\n" + "=" * 60)
        print("版本变更规模统计")
        print("=" * 60)
        print(f"旧版本: {old_rev} ({stats['old_commit'][:8]})")
        print(f"新版本: {new_rev} ({stats['new_commit'][:8]})")
        
        print("\n【文件统计】")
        print(f"  旧版本 文件总数: {stats['old_all_file_count']}")
        print(f"    计算: git ls-tree -r --name-only <旧版本> | 统计所有行数")
        print(f"  新版本 文件总数: {stats['new_all_file_count']}")
        print(f"    计算: git ls-tree -r --name-only <新版本> | 统计所有行数")
        print(f"  旧版本 文件总行数: {stats['old_all_file_line_count']}")
        print(f"    计算: git cat-file --batch 读取 <旧版本> 所有文件内容后逐文件累加行数")
        print(f"  新版本 文件总行数: {stats['new_all_file_line_count']}")
        print(f"    计算: git cat-file --batch 读取 <新版本> 所有文件内容后逐文件累加行数")
        print(f"  旧版本 C/C++ 文件数: {stats['old_c_cpp_file_count']}")
        print(f"    计算: git ls-tree -r --name-only <旧版本> | 过滤 C/C++ 相关后缀")
        print(f"  新版本 C/C++ 文件数: {stats['new_c_cpp_file_count']}")
        print(f"    计算: git ls-tree -r --name-only <新版本> | 过滤 C/C++ 相关后缀")
        print(f"  旧版本 C/C++ 文件总行数: {stats['old_c_cpp_file_line_count']}")
        print(f"    计算: 过滤 C/C++ 文件后，git cat-file --batch 读取内容并累加行数")
        print(f"  新版本 C/C++ 文件总行数: {stats['new_c_cpp_file_line_count']}")
        print(f"    计算: 过滤 C/C++ 文件后，git cat-file --batch 读取内容并累加行数")
        
        print("\n【提交统计】")
        print(f"  commit数: {stats['commit_count']}")
        print(f"    计算: git rev-list --count <旧版本>..<新版本>")
        
        print("\n【变更统计】")
        print(f"  变更文件数: {stats['changed_files']}")
        print(f"    计算: git diff --numstat <旧版本> <新版本> | 统计行数")
        print(f"  新增行数: {stats['added_lines']}")
        print(f"    计算: git diff --numstat 中第一列求和")
        print(f"  删除行数: {stats['deleted_lines']}")
        print(f"    计算: git diff --numstat 中第二列求和")
        print(f"  总变更行数: {stats['changed_lines']}")
        print(f"    计算: 新增行数 + 删除行数")
        
    except Exception as exc:
        print(f"警告: 统计两个版本之间的变更规模失败: {exc}")

def main_count():
    print_version_change_stats(GLOBAL_REPO_PATH, GLOBAL_OLD_REV, GLOBAL_NEW_REV)

if __name__ == "__main__":
    main_count()