import os
import re
import subprocess
from pathlib import Path
from typing import List, Dict

from changes.entity import Entity


class EntityInput:
    def __init__(self, entity: 'Entity'):

        self.entity = entity
        self.commits = []
        self.entity_path = ''
        self.url = str
        self.before_code = ''
        self.after_code = ''
        self.isCommit = bool
        self.project_root = self.get_project_root()
        self.related_entities: List[Entity] = []


    @staticmethod
    def add_string_block(string):
        return "```\n" + string + "\n```\n"

    @staticmethod
    def keep_changes_only_mode() -> bool:
        """Whether to only keep {changes} (including diff) in input payload."""
        raw = os.getenv("ABLATE_KEEP_ONLY_CHANGES", "1").strip().lower()
        return raw in ("1", "true", "yes", "y")

    def get_input_string(self) -> str:

        input_parts = []
        print("root analysis: " + self.entity_path)
        if not os.listdir(self.entity_path):
            return ""
        prompt = ("本次分析的**变更实体**：" + self.entity.entity_name + "\n"
                  + self.read_json_as_str("prompt"))
        if prompt:
            input_parts.append(prompt)

        input_parts.append("\n{changes}\n")
        # 消融：changes（仅影响 input.txt 生成）
        ablate_changes = os.getenv("ABLATE_CHANGES", "").lower() in ("1", "true", "yes", "y")
        changes = "" if ablate_changes else self.read_json_as_str("changes")
        if changes:
            input_parts.append(self.add_string_block(changes))
        else:
            input_parts.append("null\n\n")

        # 仅保留 changes（含 diff）时，不再拼接 before/after/commits
        if self.keep_changes_only_mode():
            return "".join(input_parts)

        input_parts.append("\n{beforeCode}\n")
        # 消融：beforeCode（仅影响 input.txt 生成）
        ablate_before_code = os.getenv("ABLATE_BEFORE_CODE", "").lower() in ("1", "true", "yes", "y")
        before_code = "" if ablate_before_code else self.before_code
        if self.entity.entity_granularity != 'File':
            if before_code:
                input_parts.append(self.add_string_block(before_code))
            else:
                input_parts.append("null\n\n")
        else:
            input_parts.append("null\n\n")

        input_parts.append("\n{afterCode}\n")
        # 消融：afterCode（仅影响 input.txt 生成）
        ablate_after_code = os.getenv("ABLATE_AFTER_CODE", "").lower() in ("1", "true", "yes", "y")
        after_code = "" if ablate_after_code else self.after_code
        if self.entity.entity_granularity != 'File':
            if after_code:
                input_parts.append(self.add_string_block(after_code))
            else:
                input_parts.append("null\n\n")
        else:
            input_parts.append("null\n\n")


        input_parts.append("\n{commits}\n")
        # 消融：commits（仅影响 input.txt 生成）
        ablate_commits = os.getenv("ABLATE_COMMITS", "").lower() in ("1", "true", "yes", "y")
        commits = [] if ablate_commits else self.commits
        if commits:
            formatted_commits = []
            for i, commit in enumerate(commits, start=1):
                formatted_commits.append(f"commitMessage{i}\n{self.add_string_block(commit)}")
            input_parts.append("\n".join(formatted_commits))
        else:
            input_parts.append("null\n\n")

        return "".join(input_parts)


    def get_project_root(self, marker_dir=None):
        if marker_dir is None:
            marker_dir = ['llm']

        if isinstance(marker_dir, str):
            marker_dir = [marker_dir]

        current_dir = os.path.abspath(os.path.dirname(__file__))

        while current_dir != os.path.dirname(current_dir):
            if any(os.path.exists(os.path.join(current_dir, marker)) for marker in marker_dir):
                return current_dir
            current_dir = os.path.dirname(current_dir)

        return current_dir

    def read_json_as_str(self, content: str) -> str|None:
        script_dir = Path(__file__).parent
        project_root = script_dir.parent
        llm_dir = project_root / "llm"
        if content == 'prompt':
            if self.entity.entity_granularity == "File":
                with open(f"{llm_dir}/prompt/file_prompt.txt", 'r', encoding='utf-8') as file:
                    return file.read()
            elif self.entity.entity_granularity.startswith("Function"):
                with open(f"{llm_dir}/prompt/function_prompt.txt", 'r', encoding='utf-8') as file:
                    return file.read()
            elif self.entity.entity_granularity == "Commit":
                with open(f"{llm_dir}/prompt/commit_prompt.txt", 'r', encoding='utf-8') as file:
                    return file.read()
            elif (self.entity.entity_granularity == "Class"
                  or self.entity.entity_granularity == "ClassDeclaration"):
                with open(f"{llm_dir}/prompt/class_prompt.txt", 'r', encoding='utf-8') as file:
                    return file.read()


        elif content == 'changes':
            changes_content = ""
            changes_path = os.path.join(self.entity_path, 'changes.json')
            try:
                with open(changes_path, 'r', encoding='utf-8') as file:
                    changes_content += file.read()
            except FileNotFoundError:
                print(f"Tip: Changes file not found at {changes_path}")
            changes_path = os.path.join(self.entity_path, 'changes.txt')
            try:
                with open(changes_path, 'r', encoding='utf-8') as file:
                    changes_content += file.read()
            except FileNotFoundError:
                print(f"Tip: Diff file not found at {changes_path}")
            return changes_content if changes_content else None

        elif content == 'innerChanges':
            if not os.path.isdir(self.entity_path):
                return None
            semantic_contents = []
            i = 1
            for entry in os.scandir(self.entity_path):
                if entry.is_dir():
                    semantic_path = os.path.join(entry.path, "semantic.txt")
                    if os.path.exists(semantic_path):
                        try:
                            with open(semantic_path, 'r', encoding='utf-8') as file:
                                content = file.read().strip()
                                if content:
                                    semantic_contents.append(f"\ninnerChange{i}\n{self.add_string_block(content)}")
                                    i += 1
                        except IOError:
                            continue
            return "\n\n".join(semantic_contents) if semantic_contents else None

        return None

    def read_related_semantic_as_str(self, entity_map: Dict['Entity', 'EntityInput']) -> str | None:
        #
        # if self.entity.entity_name == 'uv_run' and self.entity.file_name == 'src/unix/core.c':
        #     print('test')
        if not self.related_entities:
            return None
        related_contents = []
        i = 0
        for re_entity in self.related_entities:
            re_entity_input = entity_map[re_entity]
            related_path = re_entity_input.entity_path
            if os.path.isdir(related_path):
                semantic_path = os.path.join(related_path, "semantic.txt")
                if os.path.exists(semantic_path):
                    try:
                        with open(semantic_path, 'r', encoding='utf-8') as file:
                            content = file.read().strip()
                            if content:
                                i = i + 1
                                related_contents.append(
                                    f"\nrelation{i}：变更实体——{re_entity.entity_name}-"
                                    f"({re_entity.entity_granularity} in {re_entity.file_name})"
                                    f"\n{self.add_string_block(EntityInput.remove_related_des_from_semantics(content))}"
                                )
                    except IOError:
                        continue
        return "\n\n".join(related_contents) if related_contents else None


    def get_git_commits(self) -> None:

        if self.isCommit:
            return

        try:
            repo_path = self.url
            git_log_cmd = [
                "git",
                "-C",
                repo_path,
                "log",
                self.after_code,
                "-n", "1",
                "--pretty=format:%s"
            ]

            result = subprocess.run(
                git_log_cmd,
                check=True,
                capture_output=True,
                text=True
            )

            commit_message = result.stdout.strip()
            if commit_message:
                self.commits.append("commitMessage1" + commit_message)

        except subprocess.CalledProcessError as e:
            print(f"Error getting git commits: {e.stderr}")
        except Exception as e:
            print(f"Unexpected error: {str(e)}")

    @staticmethod
    def remove_related_des_from_semantics(text: str) -> str:
        """
        删除从 '4-2 关联变更分析'（各种可能格式）开始到文本结尾的内容
        """
        pattern = (
            r'4\s*'  # 4
            r'[-–—\.]?\s*'  # - / . / –（可选）
            r'2'  # 2
            r'\s*'  # 可选空格
            r'[、\.]?\s*'  # 可选 、 或 .
            r'\*{0,2}\s*'  # 可选 Markdown **
            r'关联变更分析'  # 关键标题
            r'\s*\*{0,2}'  # 可选 **
            r'[\s\S]*$'  # 删到结尾
        )
        return re.sub(pattern, '', text).rstrip()

    @staticmethod
    def keep_overall_conclusion_from_semantics(text: str) -> str:
        """
        删除从 '2、变更前'（各种可能格式）开始到文本结尾的内容，
        仅保留“整体结论”及之前的内容。
        """
        pattern = (
            r'(^|\n)'  # 行首
            r'[^\n]*?'  # 允许 2 前有额外前缀（如 **、### 等）
            r'2\s*'  # 2
            r'[-–—\.]?\s*'  # - / . / –（可选）
            r'[、\.:：]?\s*'  # 可选 、 / . / : / ：
            r'\*{0,2}\s*'  # 可选 Markdown **
            r'变更前'  # 关键标题
            r'\s*\*{0,2}'  # 可选 **
            r'[^\n]*'  # 标题行剩余内容
            r'[\s\S]*$'  # 删到结尾
        )
        return re.sub(pattern, '', text).rstrip()

def main() :
    user_question1 = '''**uv_run函数变更语义**

**变更维度**：
函数内部变更 | 函数重构

1、 **整体结论**
本次变更主要目的是重构`uv_run`函数，以解决在不同运行模式下的定时器执行顺序问题，并提高代码的可读性和功能性。具体来说，变更包括：
- 替换`QUEUE_EMPTY`为`uv__queue_empty`，以提高代码的安全性和可读性。
- 在`UV_RUN_DEFAULT`模式下，提前运行一次定时器，以维持向后兼容性。
- 移除了在`UV_RUN_ONCE`模式下的定时器重复调用，确保在退出循环前只运行一次。
- 在每次循环迭代中调用`uv__metrics_inc_loop_count`，以记录事件循环的迭代次数。

这些变更解决了定时器执行顺序的问题，并提升了代码的可维护性和功能性。

2、**变更前**
在变更前，`uv_run`函数在`UV_RUN_DEFAULT`模式下未在进入循环前运行定时器，这可能导致在某些情况下不符合预期的行为。此外，在`UV_RUN_ONCE`模式下，定时器可能在退出循环前被多次调用。

3、**变更后**
在变更后，`uv_run`函数在`UV_RUN_DEFAULT`模式下提前运行一次定时器，以维持向后兼容性。在`UV_RUN_ONCE`模式下，定时器只会在退出循环前运行一次。此外，新增了`uv__metrics_inc_loop_count`的调用，以记录事件循环的迭代次数。

4、**变更描述**
4-1、本次变更描述
- 替换`QUEUE_EMPTY(& loop -> pending_queue)`为`uv__queue_empty(& loop -> pending_queue)`。
- 替换`QUEUE_EMPTY(& loop -> idle_handles)`为`uv__queue_empty(& loop -> idle_handles)`。
- 移除了`if(mode == UV_RUN_ONCE){}`块内的`uv__update_time(loop);`和`uv__run_timers(loop);`。
- 在`UV_RUN_DEFAULT`模式下，新增`if(mode == UV_RUN_DEFAULT && r != 0 && loop -> stop_flag == 0){}`块，内含`uv__update_time(loop);`和`uv__run_timers(loop);`。
- 在每次循环迭代中新增`uv__metrics_inc_loop_count(loop);`调用。

4-2、关联变更分析
第1组：relation1, relation2, relation3, relation4——uv__io_poll函数

- **关联实体**：uv__io_poll函数
- **影响等级**：中
- **判定标签**：[适配依赖]
- **影响说明**
  1. **依赖变更概况**：替换原有的`QUEUE`宏定义为`struct uv__queue`类型的相关函数调用，以提高类型安全性和代码可读性，解决编译器警告问题。
  2. **依赖变更影响**：`uv__io_poll`函数的变更直接影响了`uv_run`函数中对队列空检查的实现，从`QUEUE_EMPTY`宏替换为`uv__queue_empty`函数。这种替换提高了代码的安全性和可读性，同时也解决了编译器警告问题。此外，`uv__io_poll`函数的变更引入了新的度量指标记录机制，`uv_run`函数也相应地在每次循环迭代中新增了`uv__metrics_inc_loop_count`的调用，以记录事件循环的迭代次数。

第2组：relation5——uv__run_timers函数

- **关联实体**：uv__run_timers函数
- **影响等级**：中
- **判定标签**：[适配依赖]
- **影响说明**
  1. **依赖变更概况**：重构`uv__run_timers`函数，解决了定时器频繁重启导致忙等待的问题，引入了新的`ready_queue`队列来收集到期的定时器。
  2. **依赖变更影响**：`uv__run_timers`函数的变更影响了`uv_run`函数中定时器的执行顺序。在`UV_RUN_DEFAULT`模式下，`uv_run`函数现在在进入循环前调用`uv__run_timers`，以维持向后兼容性。在`UV_RUN_ONCE`模式下，`uv_run`函数在退出循环前只运行一次`uv__run_timers`，确保在退出循环前不会多次调用定时器。'''
    user_question2 = '''**uv_run函数变更语义**

**变更维度**：
函数内部变更 | 函数重构

1、 **整体结论**
本次变更是对`uv_run`函数逻辑的重构与优化，主要解决了三个问题：
（1）将`QUEUE_EMPTY`宏调用替换为`uv__queue_empty`函数调用，以响应`QUEUE`宏向类型安全的`struct uv__queue`结构体的迁移，解决编译器警告并提高代码安全性。
（2）调整了定时器(`uv__run_timers`)和时间更新(`uv__update_time`)的执行顺序与条件。将`UV_RUN_ONCE`模式下的执行移出循环，并在`UV_RUN_DEFAULT`模式下于循环开始前执行一次，以修正事件循环的概念模型，确保定时器只在每次`uv_run()`调用中执行最多一次，并解决循环停止时不应执行初始定时器的问题。
（3）新增了循环计数指标`uv__metrics_inc_loop_count`的收集。
关联变更中，`uv__queue_empty`函数的新增是导致本实体将`QUEUE_EMPTY`替换为`uv__queue_empty`的直接原因，对本实体变更有高影响。

**2、变更前
变更前，在`UV_RUN_ONCE`模式下，每次循环迭代都会在末尾执行`uv__update_time`和`uv__run_timers`。同时，检查队列是否为空的逻辑依赖`QUEUE_EMPTY`宏。代码未收集每次循环迭代的计数指标。

3、**变更后**
变更后：
（1）队列空检查改为调用`uv__queue_empty`函数。
（2）对于`UV_RUN_DEFAULT`模式，在进入主`while`循环前，若循环存活且未停止，会先执行一次`uv__update_time`和`uv__run_timers`。原`UV_RUN_ONCE`模式下的相应执行被移除，改为在每次循环迭代的末尾（`uv__run_check`之后）无条件执行`uv__update_time`和`uv__run_timers`。
（3）在主`while`循环内，`uv__io_poll`调用前新增了`uv__metrics_inc_loop_count(loop)`以记录循环计数。

4、**变更描述**
4-1、本次变更描述
- 将变量`can_sleep`的赋值表达式从使用`QUEUE_EMPTY(&loop->pending_queue) && QUEUE_EMPTY(&loop->idle_handles)`更改为使用`uv__queue_empty(&loop->pending_queue) && uv__queue_empty(&loop->idle_handles)`。
- 将`for`循环的条件表达式从`r < 8 && !QUEUE_EMPTY(&loop->pending_queue)`更改为`r < 8 && !uv__queue_empty(&loop->pending_queue)`。
- 删除了一个`if(mode == UV_RUN_ONCE){...}`控制语句及其内部的`uv__update_time(loop);`和`uv__run_timers(loop);`函数调用。
- 新增了一个`if(mode == UV_RUN_DEFAULT && r != 0 && loop->stop_flag == 0){...}`控制语句，其内部新增了`uv__update_time(loop);`和`uv__run_timers(loop);`函数调用。
- 在`while`循环内新增了序列语句`uv__metrics_inc_loop_count(loop);`及对应的函数调用。4-2. 关联变更分析
- **第1组：uv__queue_empty函数——relation7**
  - 关联实体：uv__queue_empty函数
  - 影响等级：高
  - 判定标签：[接口变化]
  - 影响说明：
    1. 依赖变更概况：relation7显示新增了`uv__queue_empty`函数，旨在替换原有的`QUEUE_EMPTY`宏，以提高类型安全性和代码清晰度，解决GCC编译器警告。
    2. 依赖变更影响：该关联实体的新增直接导致了本实体`uv_run`中`QUEUE_EMPTY`宏调用点的变更。`uv__queue_empty`作为一个新的、类型安全的接口替代了原有的宏，本实体的修改（将`QUEUE_EMPTY(...)`替换为`uv__queue_empty(...)`）是对此接口变化的直接响应和适配。如果仅合入`uv__queue_empty`函数的新增而不修改`uv_run`，原`QUEUE_EMPTY`调用将因宏被替换而无法编译或功能错误。'''
    dealt_user_question = EntityInput.keep_overall_conclusion_from_semantics(user_question2)
    print(dealt_user_question)

if __name__ == '__main__':
    main()

