import os
import re
import json
import subprocess

import pygit2


class GitUtil:

    @staticmethod
    def normalize_path(path: str) -> str:
        path.replace("\\", "/")
        path.replace("//", "/")
        path.replace("\\\\", "/")
        return path

    @staticmethod
    def extract_repo_name_from_url(url):
        if url.endswith('.git'):
            url = url[:-4]
        repo_name = url.split('/')[-1]
        if '/' in repo_name:
            repo_name = repo_name.split('/')[-1]
        repo_name = re.sub(r'[^a-zA-Z0-9_-]', '', repo_name)
        if not repo_name:
            repo_name = "repository"

        return repo_name


class GitDiffAnalyzer:
    def __init__(self, url, local_analysis_path, old_rev=None, new_rev=None, commit_hash=None):
        self.url = url
        self.local_path = os.path.abspath(local_analysis_path)

        self.is_consecutive = None

        os.makedirs(self.local_path, exist_ok=True)

        self.repo_name = GitUtil.extract_repo_name_from_url(url)
        self.bare_repo_path = os.path.join(self.local_path)

        self._repo = pygit2.Repository(self.bare_repo_path)

        # self.clone_bare_repository()

        self.language = self.detect_primary_language()
        if self.language not in ['c', 'c++']:
            raise ValueError("Unsupported language. Only C/C++ are supported.")

        if commit_hash:
            self.new_commit = self.resolve_reference(commit_hash)
            self.old_commit = self._get_parent_commit(self.new_commit)
            self.is_consecutive = True
        else:
            if old_rev is None or new_rev is None:
                raise ValueError("Both old_rev and new_rev must be provided if commit is not specified.")
            self.old_commit = self.resolve_reference(old_rev)
            self.new_commit = self.resolve_reference(new_rev)
            self.is_consecutive = False

        print(f"Analyzing changes from {self.old_commit[:7]} to {self.new_commit[:7]}")

    def resolve_reference_ori(self, reference):
        # 检查是否为完整的40位SHA-1
        if re.match(r"^[0-9a-f]{40}$", reference):
            return reference

        # 定义引用类型及其对应的前缀
        ref_types = [
            ("branch", f"refs/heads/{reference}"),
            ("tag", f"refs/tags/{reference}"),
            ("remote branch", f"refs/remotes/origin/{reference}"),
            ("generic", reference)  # 最后尝试原始输入
        ]

        all_errors = []  # 收集所有错误信息

        for ref_type, ref in ref_types:
            git_rev_parse_result = subprocess.run(
                ["git", "rev-parse", ref],
                cwd=self.bare_repo_path,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE
            )

            if git_rev_parse_result.returncode == 0:
                return git_rev_parse_result.stdout.decode().strip()
            else:
                err_msg = git_rev_parse_result.stderr.decode().strip()
                all_errors.append(f"{ref_type} '{ref}': {err_msg}")

        # 所有尝试都失败时抛出包含详细错误的异常
        error_details = "\n".join(all_errors)
        raise ValueError(
            f"Invalid reference '{reference}'. Tried:\n{error_details}"
        )

    def resolve_reference(self, reference):
        """解析Git引用到commit SHA，自动处理标签解引用"""
        # 检查是否为完整的40位SHA-1
        if re.match(r"^[0-9a-f]{40}$", reference):
            return reference

        # 定义引用类型及其对应的前缀
        ref_types = [
            ("branch", f"refs/heads/{reference}"),
            ("tag", f"refs/tags/{reference}"),
            ("remote branch", f"refs/remotes/origin/{reference}"),
            ("generic", reference)  # 最后尝试原始输入
        ]

        all_errors = []  # 收集所有错误信息

        for ref_type, ref in ref_types:
            try:
                # 关键修改：添加 ^{commit} 强制解引用到commit
                result = subprocess.run(
                    ["git", "rev-parse", f"{ref}^{{commit}}"],  # 注意双花括号转义
                    cwd=self.bare_repo_path,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    check=True,
                    text=True
                )
                return result.stdout.strip()
            except subprocess.CalledProcessError as e:
                err_msg = e.stderr.strip()
                # 过滤掉"^{commit}"导致的无效错误（当ref已经是commit时）
                if "invalid suffix" not in err_msg.lower():
                    all_errors.append(f"{ref_type} '{ref}': {err_msg}")

        # 所有尝试都失败时抛出包含详细错误的异常
        error_details = "\n".join(all_errors)
        raise ValueError(
            f"Invalid reference '{reference}'. Tried:\n{error_details}"
        )

    def get_file_content(self, commit, filename):
        try:
            result = subprocess.run(
                ["git", "show", f"{commit}:{filename}"],
                cwd=self.bare_repo_path,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                check=True
            )
            return result.stdout.decode()
        except subprocess.CalledProcessError:
            return None

    def get_file_content_pygit2(self, commit, filename):
        try:
            commit_obj = self._repo.revparse_single(commit)
            entry = commit_obj.tree[filename]
            content = entry.data.decode('utf-8', errors='ignore')
            return content
        except KeyError:
            return None

    def _get_parent_commit(self, commit):
        try:
            result = subprocess.run(
                ["git", "rev-parse", f"{commit}^@"],
                cwd=self.bare_repo_path,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                check=True
            )
            parents = result.stdout.decode().splitlines()
            return parents[0] if parents else None
        except subprocess.CalledProcessError:
            try:
                result = subprocess.run(
                    ["git", "rev-parse", f"{commit}^"],
                    cwd=self.bare_repo_path,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    check=True
                )
                return result.stdout.decode().strip()
            except subprocess.CalledProcessError:
                return None

    def get_commit_messages_for_entity(self, filename, entity_name=None):
        if self.is_consecutive:
            return self._get_single_commit_message(self.new_commit)
        else:
            if entity_name:
                return self._get_function_commit_messages(filename, entity_name)
            else:
                return self._get_file_commit_messages(filename)

    def _get_single_commit_message(self, commit_hash):
        result = subprocess.run(
            ["git", "show", "-s", "--format=full", commit_hash],
            cwd=self.bare_repo_path,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True
        )
        if result.returncode != 0:
            return [f"Error getting commit message for {commit_hash}: {result.stderr}"]
        return [result.stdout.strip()]

    def _get_file_commit_messages(self, filename):
        result = subprocess.run(
            ["git", "log", "--format=full", f"{self.old_commit}..{self.new_commit}", "--", filename],
            cwd=self.bare_repo_path,
            encoding="utf-8",
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True
        )
        if result.returncode != 0:
            return [f"Error getting commit messages for file {filename}: {result.stderr}"]

        commits = result.stdout.strip().split("\ncommit ")
        if commits[0].startswith("commit "):
            return commits

        commits[0] = "commit " + commits[0]
        return commits

    def _get_function_commit_messages(self, filename, function_name):
        # 首选：精确函数签名搜索（-L 模式）
        result = subprocess.run(
            ["git", "log", "-L", f":{function_name}:{filename}",
             f"{self.old_commit}..{self.new_commit}", "--no-patch"],
            cwd=self.bare_repo_path,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            encoding='utf-8',
            text=True
        )

        # 成功获取到提交记录
        if result.returncode == 0 and result.stdout.strip():
            commits = self._format_commit_output(result.stdout)
            if commits:  # 格式化后的提交信息有效
                return commits
            else:
                print("Function signature search found results but formatting returned empty, falling back")

        print("Function signature search failed or no valid results, falling back to enhanced function-name search")
        return self._get_commit_messages_by_function_name(filename, function_name)

    def _get_commit_messages_by_function_name(self, filename, function_name):
        """在diff内容中搜索函数名（增强搜索）"""
        try:
            result = subprocess.run(
                ["git", "log", f"{self.old_commit}..{self.new_commit}",
                 "--no-patch",
                 "-G", function_name,
                 "--", filename],
                cwd=self.bare_repo_path,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                encoding='utf-8',
                text=True
            )

            if result.returncode == 0 and result.stdout.strip():
                commits = self._format_commit_output(result.stdout)
                if commits:  # 格式化后的提交信息有效
                    return commits
                else:
                    print("Enhanced function search found results but formatting returned empty")

            # 如果没有找到结果或格式化无效，继续回退
            print("Enhanced function search found no valid results")
        except Exception as e:
            print(f"Enhanced function search failed: {str(e)}")

        # 最终回退：获取整个文件的提交历史
        print("Falling back to file-level commit messages")
        return self._get_file_commit_messages(filename)

    def _format_commit_output(self, output):
        """统一格式化commit输出，确保与原始方法相同"""
        if not output.strip():
            return []

        commits = output.strip().split("\ncommit ")
        for i in range(len(commits)):
            if not commits[i].startswith("commit "):
                commits[i] = f"commit {commits[i]}"

        return commits

    def detect_primary_language(self) -> str:
        cpp_extensions = {'.cpp', '.cc', '.cxx', '.hpp', '.hxx', '.hh'}
        c_extensions = {'.c', '.h'}

        # 使用 git ls-tree -r 递归列出所有文件
        result = subprocess.run(
            ["git", "ls-tree", "-r", "--name-only", "HEAD"],
            cwd=self.bare_repo_path,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )

        if result.returncode != 0:
            raise RuntimeError(f"Failed to list repository files: {result.stderr}")

        has_cpp = False
        has_c = False

        for filename in result.stdout.splitlines():
            ext = os.path.splitext(filename)[1].lower()

            if ext in cpp_extensions:
                has_cpp = True
            elif ext in c_extensions:
                has_c = True

        return "c++" if has_cpp else "c" if has_c else "unknown"

    def get_entity_source(self, filename, ranges):
        sources = [None, None]  # [old, new]

        old_start = ranges[0]
        old_end = ranges[1]
        new_start = ranges[2]
        new_end = ranges[3]

        old_content = self.get_file_content_pygit2(self.old_commit, filename)
        if old_content is not None:
            if old_start != -1 and old_end != -1:
                lines = old_content.splitlines()

                if old_start == old_end:
                    sources[0] = lines[old_start - 1] if old_start < len(lines) else ""
                else:
                    sources[0] = "\n".join(lines[old_start - 1:old_end])

        new_content = self.get_file_content_pygit2(self.new_commit, filename)
        if new_content is not None:
            if new_start != -1 and new_end != -1:
                lines = new_content.splitlines()

                if new_start == new_end:
                    sources[1] = lines[new_start - 1] if new_start < len(lines) else ""
                else:
                    sources[1] = "\n".join(lines[new_start - 1:new_end])

        return sources

    def get_commits_for_line_ranges(self, filename, old_range, new_range, context_lines=5):
        """
        获取两个版本之间特定代码行范围的所有提交信息

        参数:
            filename: 文件名
            old_range: 旧版本行范围 (start, end)
            new_range: 新版本行范围 (start, end)
            context_lines: 扩展的上下文行数

        返回:
            合并后的提交信息列表
        """
        # 扩展行范围以包含上下文
        old_start, old_end = old_range
        new_start, new_end = new_range

        old_start_extended = max(1, old_start - context_lines)
        old_end_extended = old_end + context_lines

        new_start_extended = max(1, new_start - context_lines)
        new_end_extended = new_end + context_lines

        # 获取旧版本行范围的提交
        old_commits = self._get_commits_for_line_range(
            filename, self.old_commit, old_start_extended, old_end_extended
        )

        # 获取新版本行范围的提交
        new_commits = self._get_commits_for_line_range(
            filename, self.new_commit, new_start_extended, new_end_extended
        )

        # 合并并去重提交
        all_commits = old_commits + new_commits
        unique_commits = []
        seen_hashes = set()

        for commit in all_commits:
            # 提取提交哈希
            hash_match = re.search(r'^commit\s+([0-9a-f]{40})', commit)
            if hash_match:
                commit_hash = hash_match.group(1)
                if commit_hash not in seen_hashes:
                    seen_hashes.add(commit_hash)
                    unique_commits.append(commit)

        return unique_commits

    def _get_commits_for_line_range(self, filename, commit_hash, start_line, end_line):
        """
        获取特定版本中代码行范围的提交信息

        参数:
            filename: 文件名
            commit_hash: 提交哈希
            start_line: 起始行
            end_line: 结束行

        返回:
            提交信息列表
        """
        try:
            # 使用 git log -L 获取特定行范围的提交历史
            result = subprocess.run(
                ["git", "log", "--no-patch", f"{self.old_commit}..{self.new_commit}",
                 "-L", f"{start_line},{end_line}:{filename}"],
                cwd=self.bare_repo_path,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                encoding='utf-8',
                text=True
            )

            if result.returncode == 0 and result.stdout.strip():
                return self._format_commit_output(result.stdout)
            else:
                # 如果失败，回退到文件级别的提交历史
                return self._get_file_commit_messages(filename)
        except Exception as e:
            print(f"Error getting commits for line range: {str(e)}")
            return self._get_file_commit_messages(filename)

def main():
    url = "https://github.com/libuv/libuv.git"
    local_analysis_path = "D:/my/intern/repo/libuv.git"
    local_analysis_path = GitUtil.normalize_path(local_analysis_path)
    old_rev = "v1.44.2"
    # old_rev = "8d4218d"

    new_rev = "v1.48.0"
    # new_rev = "a3b8cb9cc0410b3f40972179b1b430e3a450002a"
    language = "c"
    commit_hash = "0d4f54f0f6a803d7ec06c647d4899e94cd8607c4"

    analyzer1 = GitDiffAnalyzer(
        url=url,
        local_analysis_path=local_analysis_path,
        old_rev=old_rev,
        new_rev=new_rev,
    )

    # print(analyzer1.get_function_diff("src/unix/core.c", "uv_run"))

    # analyzer2 = GitDiffAnalyzer(
    #     url=url,
    #     local_analysis_path=local_analysis_path,
    #     commit_hash=commit_hash,
    #     language=language,
    # )

    # analyzer3 = GitDiffAnalyzer(
    #     url=url,
    #     local_analysis_path=local_analysis_path,
    #     language=language,
    #     old_rev=old_rev,
    #     new_rev=new_rev,
    # )

    # 测试获取文件级别的commit messages
    # print("\nFile-level commit messages:")
    # file_commits = analyzer1.get_commit_messages_for_entity("src/unix/core.c")
    # for commit in file_commits[:2]:  # 只打印前2个
    #     print(commit[:500] + "..." if len(commit) > 500 else commit)
    #     print("-" * 80)

    # 测试获取函数级别的commit messages
    print("\nFunction-level commit messages:")
    function_commits = analyzer1.get_commit_messages_for_entity("src/unix/core.c", "uv_run")
    for commit in function_commits:  # 只打印前2个
        print(commit)

    # # 测试连续版本的情况
    # analyzer2 = GitDiffAnalyzer(
    #     url=url,
    #     local_analysis_path=local_analysis_path,
    #     commit_hash=commit_hash,
    #     language=language,
    # )
    #
    # print("\nSingle commit message (consecutive versions):")
    # single_commit = analyzer2.get_commit_messages_for_entity("src/unix/core.c")
    # print(single_commit[0][:500] + "..." if len(single_commit[0]) > 500 else single_commit[0])

    # print("\nFunction source code:")
    # old_source, new_source = analyzer1.get_entity_source("src/unix/core.c", )
    # print("Old version:")
    # print(old_source or "Function not found in old version")
    # print("\nNew version:")
    # print(new_source or "Function not found in new version")


# 使用示例
if __name__ == "__main__":
    main()
