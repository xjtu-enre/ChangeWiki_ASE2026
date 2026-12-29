import concurrent
import csv
import io
import json
import logging
import os
import sys
import time
from datetime import timedelta
from typing import Dict, Tuple, List

import pandas as pd

from changes.code_change_expr import ChangeHierGroup
from changes.entity import Entity
from changes.read_changes_group_info import CodeChangeInput
from changes.run_change_hier_jar import run_jar_analysis, run_jar_analysis_filter
from dependency.dependency_chain import group_entities_by_dependency
from dependency.ende_expr import ChangeEntityDependency
from git_info.git_analyzer import GitUtil, GitDiffAnalyzer
from llm.build_order import EntityOrder
from llm.demo.aliyun.use import call_qwen
from llm.input_expr import EntityInput
from concurrent.futures import ThreadPoolExecutor, as_completed
# from llm.demo.openrouter.use import call_llm


class AnalysisInput:
    def __init__(self, url, old_revision, new_revision, local_root_save_path, local_analysis_path, include_path_pattern=""):
        self.url = url
        self.old_rev = old_revision
        self.new_rev = new_revision
        self.local_root_save_path = local_root_save_path  # 输出根路径
        self.local_analysis_path = local_analysis_path  # 仓库裸克隆地址
        self.include_path_pattern = include_path_pattern
        # self.local_root_save_path = 'D:/my/intern/mlccd/changeHierOut/rapid3' # 输出根路径
        # self.local_analysis_path = "D:/my/intern/mlccd/changeHierTemp" # 仓库裸克隆地址


class SemanticChangeAnalyzer:
    _json_change_info_id = 1

    def __init__(self, input_config: AnalysisInput):
        self.config = input_config
        self.git_analyzer = self._create_git_analyzer()
        self.language = self.git_analyzer.language
        self.entity_order = None
        self.code_change_input = None
        self.before_version_hash = self.git_analyzer.resolve_reference(self.config.old_rev)[:8]
        self.after_version_hash = self.git_analyzer.resolve_reference(self.config.new_rev)[:8]
        self.repo_name = input_config.url.split('/')[-1].replace('.git', '')
        self.changes_root_path = (
            f"{self.config.local_root_save_path}/"
            f"{self.repo_name}-{self.before_version_hash}-{self.after_version_hash}"
        )
        self.all_change_entities_info = []

        self.ende =  ChangeEntityDependency(project_name=self.repo_name, old_version=self.config.old_rev,
                                            new_version=self.config.new_rev)

        self.file_name_code_map: Dict[str, Tuple[str, str]] = {}
        self.llm_time = 0

    def _create_git_analyzer(self) -> GitDiffAnalyzer:
        return GitDiffAnalyzer(
            url=self.config.url,
            local_analysis_path=GitUtil.normalize_path(self.config.local_analysis_path),
            old_rev=self.config.old_rev,
            new_rev=self.config.new_rev
        )

    def _prepare_code_change_input(self):

        self.code_change_input = CodeChangeInput(
            root_save_path=self.config.local_root_save_path,
            change_hier_group=ChangeHierGroup(self.language),
            repo_name=self.repo_name,
            before_version=self.before_version_hash,
            after_version=self.after_version_hash,
            changes_root_path=self.changes_root_path,
            language=self.language
        )

        self.code_change_input.url = self.config.local_root_save_path

    def _associate_by_dependency(self):
        for entity in self.entity_order.order:
            if entity.entity_name == 'ReaderTest' and entity.entity_granularity == 'Class' and entity.file_name == 'src/test_lib_json/main.cpp':
                print("test")
            entity_input =  self.entity_order.entity_input_map[entity]
            related_entities_tuples = self.ende.get_entity_related_entities(entity)

            for entity_tuple in related_entities_tuples:
                entity_file_name = entity_tuple[1]
                entity_name = entity_tuple[0]
                if entity_tuple[2] == 'type':
                    entity_type = 'Class'
                else:
                    entity_type = 'Function'
                self.check_and_add_changed_related_entity(entity_file_name, entity_input, entity_name, entity_type)


    def check_and_add_changed_related_entity(self, entity_file_name: 'str', entity_input: 'EntityInput',
                                             entity_name: 'str', entity_type):


        simple_node_string_info = entity_file_name + '-' + entity_name + '-' + entity_type

        if entity_file_name in self.code_change_input.change_hier_group.file_name_dict:
            current_file = self.code_change_input.change_hier_group.file_name_dict[entity_file_name]
            current_file_hierarchy_change = (
                self.code_change_input.change_hier_group.file_hierarchy_change_dict)[current_file]

            simple_string_entity_map = current_file_hierarchy_change.simple_string_entity_map

            # 尝试用原始键查找
            if simple_node_string_info in simple_string_entity_map:
                entity_input.related_entities.extend(simple_string_entity_map[simple_node_string_info])
                return  # 找到就直接返回，无需尝试变体

            # 如果原始键没找到，尝试变体键
            variant_names = ChangeEntityDependency.build_variant_entity_name(entity_name)

            variant_key1 = entity_file_name + '-' + variant_names[0] + '-' + entity_type
            variant_key2 = entity_file_name + '-' + variant_names[1] + '-' + entity_type
            variant_keys = [variant_key1, variant_key2]

            for variant_key in variant_keys:
                if variant_key in simple_string_entity_map:
                    entity_input.related_entities.extend(simple_string_entity_map[variant_key])
                    break  # 找到任意一个变体就停止



    def _build_entity_order(self):
        self.code_change_input.read_changes_info()
        self.entity_order = EntityOrder(self.code_change_input)
        self.entity_order.build_entity_map_order()

    def _analyze_single_entity_input(self, entity: Entity):
        entity_input = self.entity_order.entity_input_map[entity]

        ranges = [-1, -1, -1, -1]
        if entity.entity_granularity != 'File':
            ranges[0] = int(entity.before_begin_line)
            ranges[1] = int(entity.before_end_line)
            ranges[2] = int(entity.after_begin_line)
            ranges[3] = int(entity.after_end_line)

            old_range = ranges[0], ranges[1]
            new_range = ranges[2], ranges[3]
            entity_input.commits = self.git_analyzer.get_commits_for_line_ranges(
                entity.file_name, old_range, new_range)

            src_codes = self.git_analyzer.get_entity_source(entity.file_name, ranges)
            entity_input.before_code = src_codes[0]
            entity_input.after_code = src_codes[1]
        else:
            entity_input.commits = self.git_analyzer.get_commit_messages_for_entity(
                entity.file_name)
            entity_input.before_code = self.git_analyzer.get_file_content_pygit2(self.before_version_hash, entity.file_name)
            entity_input.after_code = self.git_analyzer.get_file_content_pygit2(self.after_version_hash, entity.file_name)
            self.file_name_code_map[entity.file_name] = (entity_input.before_code, entity_input.after_code)

        input_str = entity_input.get_input_string()

        if not input_str:
            raise ValueError(f"Error: Entity '{entity.entity_name}' has empty prompt")

        input_path = os.path.join(entity_input.entity_path, 'input.txt')
        with open(input_path, 'w', encoding='utf-8') as file:
            file.write(input_str)

        print('end========================')

    def _analyze_single_entity_output(self, entity: Entity):
        entity_input = self.entity_order.entity_input_map[entity]
        input_path = os.path.join(entity_input.entity_path, 'input.txt')
        try:
            with open(input_path, 'r', encoding='utf-8') as file:
                input_str = file.read()
        except FileNotFoundError:
            print(f"Tip: Changes input file not found at {input_path}")
            return

        # 暂不消融，仅文件级考虑内部实体
        if entity.entity_granularity == 'File':
            inner_changes = entity_input.read_json_as_str("innerChanges")
            # inner_changes = ""
            if inner_changes:
                input_str += "\n\n{innerChanges}\n"
                input_str += inner_changes
            else:
                input_str += "\n\n{innerChanges}\n"
                input_str += "null\n\n"

        if EntityInput.keep_changes_only_mode():
            input_path = os.path.join(entity_input.entity_path, 'input.txt')
            with open(input_path, 'w', encoding='utf-8') as file:
                file.write(input_str)
            if entity.entity_granularity.startswith("Function"):
                semantic_str = call_qwen(input_str)
                # semantic_str = entity.entity_granularity + ' from: ' + entity.file_name + "//" + entity.entity_name + '\n快速调试，暂不调用llm\n'
            else:
                semantic_str = call_qwen(input_str)
                # semantic_str = entity.entity_granularity + ' from: ' + entity.file_name + "//" + entity.entity_name+ '\n快速调试，暂不调用llm\n'
            semantic_path = os.path.join(entity_input.entity_path, "semantic.txt")
            with open(semantic_path, 'w', encoding='utf-8') as file:
                file.write(semantic_str)
            print('----------------\n')
            print(semantic_str)
            print('----------------\n')
            return

        # 消融：依赖关联信息
        ablate_relations = os.getenv("ABLATE_RELATIONS", "").lower() in ("1", "true", "yes", "y")
        related_changes = "" if ablate_relations else entity_input.read_related_semantic_as_str(self.entity_order.entity_input_map)
        if related_changes:
            input_str += "\n\n{relations}\n"
            input_str += related_changes
        else:
            input_str += "\n\n{relations}\n"
            input_str += "null\n\n"


        input_path = os.path.join(entity_input.entity_path, 'input.txt')
        with open(input_path, 'w', encoding='utf-8') as file:
            file.write(input_str)
        if entity.entity_granularity.startswith("Function"):
            semantic_str = call_qwen(input_str)
            # semantic_str = entity.entity_granularity + ' from: ' + entity.file_name + "//" + entity.entity_name + '\n快速调试，暂不调用llm\n'
        else:
            semantic_str = call_qwen(input_str)
            # semantic_str = entity.entity_granularity + ' from: ' + entity.file_name + "//" + entity.entity_name+ '\n快速调试，暂不调用llm\n'
        semantic_path = os.path.join(entity_input.entity_path, "semantic.txt")
        with open(semantic_path, 'w', encoding='utf-8') as file:
            file.write(semantic_str)
        print('----------------\n')
        print(semantic_str)
        print('----------------\n')

    def _save_entity_change_info_to_json(self, entity: Entity):
        entity_input = self.entity_order.entity_input_map[entity]

        input_path = os.path.join(entity_input.entity_path, 'input.txt')
        semantic_path = os.path.join(entity_input.entity_path, "semantic.txt")

        try:
            with open(input_path, 'r', encoding='utf-8') as file:
                input_str = file.read()
        except FileNotFoundError:
            input_str = ''
            print(f"Tip: Changes input file not found at {input_path}")

        try:
            with open(semantic_path, 'r', encoding='utf-8') as file:
                semantic_str = file.read()
        except FileNotFoundError:
            semantic_str = ''
            print(f"Tip: Changes semantic file not found at {semantic_path}")

        entity_info = {
            "id": SemanticChangeAnalyzer._json_change_info_id,
            "entity_name": entity.entity_name,
            "entity_id": entity.entity_id,
            "entity_granularity": entity.entity_granularity,
            "entity_file_name": entity.file_name,
            "entity_parent_id": entity.parent_id,
            "entity_path": entity_input.entity_path,
            "input_string": input_str,
            "semantic_string": semantic_str,
            # "before_code": entity_input.before_code,
            # "after_code": entity_input.after_code,
            # "before_file_code": self.file_name_code_map[entity.file_name][0],
            # "after_file_code": self.file_name_code_map[entity.file_name][1],
        }

        self.all_change_entities_info.append(entity_info)
        SemanticChangeAnalyzer._json_change_info_id += 1




    def check_history(self):
        code_changes_save_path = os.path.join(self.config.local_root_save_path,
                                              f"{self.repo_name}-{self.config.old_rev}{self.config.new_rev}", 'code_changes')
        code_changes_repo_path = os.path.join(code_changes_save_path,
                                              f"{self.repo_name}-{self.before_version_hash}-{self.after_version_hash}")
        if not os.path.exists(code_changes_repo_path):
            return False
        file_path = os.path.join(code_changes_repo_path, '/entities_changes_info.json')

        if os.path.exists(file_path) and os.path.getsize(file_path) > 0:
            return True
        else:
            return False

    def linear_analysis_input(self):
        i = 1
        for entity in self.entity_order.order:
            if entity.entity_granularity == 'File':
                print()
            print(f"entity # input: {i}/{len(self.entity_order.order)}")
            self._analyze_single_entity_input(entity)
            i += 1

    def concurrent_analysis_input(self):
        with ThreadPoolExecutor(max_workers=10) as executor:  # 根据系统资源调整线程数
            futures = {
                executor.submit(self._analyze_single_entity_input, entity): entity
                for entity in self.entity_order.order
            }

            for i, future in enumerate(as_completed(futures), 1):
                entity = futures[future]
                try:
                    future.result()  # 获取结果（主要是捕获异常）
                    print(f"实体输入分析完成: {i}/{len(self.entity_order.order)}")
                except Exception as e:
                    print(f"实体输入分析失败---: {i}/{len(self.entity_order.order)}")
                    print(f"实体 {entity.entity_name} 分析失败: {str(e)}")
                    print(entity.file_name)

    def linear_analysis_output(self):
        i = 1
        for entity in self.entity_order.order:
            print('entity # out: ', i)
            self._analyze_single_entity_output(entity)
            i += 1

    def linear_analysis_output_entities(self, entities):
        i = 1
        for entity in entities:
            print('entity # out: ', i)
            self._analyze_single_entity_output(entity)
            i += 1

    def concurrent_analysis_output(self, heir_entity_order):
        # 根据模型API的并发限制调整线程数
        # 假设模型API允许最大10个并发请求
        max_concurrent_api_calls = 10
        with ThreadPoolExecutor(max_workers=min(max_concurrent_api_calls, os.cpu_count() * 2)) as executor:
            futures = {executor.submit(self._analyze_single_entity_output, entity): entity
                       for entity in heir_entity_order}

            for i, future in enumerate(as_completed(futures), 1):
                entity = futures[future]
                try:
                    future.result()
                    print(f"\n变更语义分析完成: {i}/{len(heir_entity_order)}/{len(self.entity_order.order)}")
                except Exception as e:
                    print(f"语义 {entity.entity_name} 输出分析失败: {str(e)}")

    def linear_save_change_info(self):
        i = 1
        for entity in self.entity_order.order:
            print('entity # save: ', i)
            self._save_entity_change_info_to_json(entity)
            i += 1

    def linear_save_verify_info_excel(self):
        def normalize_path(path):
            if path.startswith('\\\\?\\'):
                return path[4:]
            return path

        rows = []

        for entity in self.entity_order.order:
            entity_input = self.entity_order.entity_input_map[entity]
            abs_save_path = entity_input.entity_path

            normalized_save_path = normalize_path(abs_save_path)
            normalized_root_path = normalize_path(self.config.local_root_save_path)

            try:
                rel_save_path = os.path.relpath(normalized_save_path, start=normalized_root_path)
            except ValueError:
                rel_save_path = abs_save_path  # 失败时保持原路径


            row = {
                "entity_id": entity.entity_id,
                "entity_name": entity.entity_name,
                "granularity": entity.entity_granularity,
                "before_begin_line": entity.before_begin_line,
                "after_begin_line": entity.after_begin_line,
                "file": entity.file_name,
                "rel_save_path": rel_save_path
            }
            rows.append(row)

        try:
            file_path = os.path.join(self.config.local_root_save_path,
                                     f"{self.repo_name}-{self.config.old_rev}-{self.config.new_rev}-verify.xlsx")

            df = pd.DataFrame(rows)
            df = df.sort_values(by='rel_save_path', ascending=True)
            df.to_excel(file_path, index=False)

            print(f"verify excel save successfully: {file_path}")
            return True

        except Exception as e:
            print(f"verify excel save failed: {str(e)}")
            return False

    def run_analysis(self):

        start_time = time.time()

        if self.check_history():
            return

        print(f"开始分析 {self.repo_name} ({self.config.old_rev}: {self.before_version_hash} -> "
              f"{self.config.new_rev}: {self.after_version_hash})")
        print(f"项目语言: {self.language}")

        run_jar_analysis_filter(
            local_analysis_path=self.config.local_analysis_path,
            before_version_hash=self.before_version_hash,
            after_version_hash=self.after_version_hash,
            output_dir=self.config.local_root_save_path,
            repo_name=self.repo_name,
            language=self.language,
            include_path_pattern=self.config.include_path_pattern
        )

        self._prepare_code_change_input()
        self._build_entity_order()
        self._associate_by_dependency()

        func_order_related = group_entities_by_dependency(self.entity_order.init_func_order, self.entity_order.entity_input_map)
        class_order_related = group_entities_by_dependency(self.entity_order.init_class_order, self.entity_order.entity_input_map)


        self.concurrent_analysis_input()


        func_order = []
        class_decl_order = []
        class_order = []
        file_order = []
        for entity in self.entity_order.order:
            if entity.entity_granularity.startswith('Function'):
                func_order.append(entity)
            if entity.entity_granularity == 'ClassDeclaration':
                class_decl_order.append(entity)
            if entity.entity_granularity == 'Class':
                class_order.append(entity)
            if entity.entity_granularity == 'File':
                file_order.append(entity)


        llm_start_time = time.time()


        # self.linear_analysis_output_entities(func_order)
        # self.linear_analysis_output_entities(class_decl_order)
        # self.linear_analysis_output_entities(class_order)
        # self.linear_analysis_output_entities(file_order)


        # self.concurrent_analysis_output(func_order)
        for func_order_related_group in func_order_related:
            self.concurrent_analysis_output(func_order_related_group)
        self.concurrent_analysis_output(class_decl_order)
        # self.concurrent_analysis_output(class_order)
        for class_order_related_group in class_order_related:
            self.concurrent_analysis_output(class_order_related_group)
        self.concurrent_analysis_output(file_order)

        self.linear_save_change_info()
        self.linear_save_verify_info_excel()
        with io.open(self.changes_root_path + "/entities_changes_info.json", 'w', encoding='utf-8') as json_file:
            json.dump(self.all_change_entities_info, json_file, indent=4, ensure_ascii=False)

        elapsed = time.time() - start_time
        self.llm_time = time.time() - llm_start_time
        print(f"\n分析完成! 总耗时: {timedelta(seconds=elapsed)} [时:分:秒]")



if __name__ == '__main__':
    # input_config = AnalysisInput("https://github.com/libuv/libuv.git",
    #                              "v1.44.2",
    #                              "v1.48.0",
    #                              'D:/my/intern/mlccd/changeHierOut/rapid3',
    #                              "D:/my/intern/mlccd/changeHierTemp/libuv.git")
    # analyzer = SemanticChangeAnalyzer(input_config)
    # num_entities = analyzer.run_analysis()

    input_config = AnalysisInput("https://github.com/libuv/libuv.git",
                                 "v1.44.2",
                                 "v1.48.0",
                                 'D:/scire/archChanges/changeHierOut/rapid3/ground_truth_base',
                                 "D:/scire/archChanges/repo/libuv.git",
                                 "")
    # 1 commit -- 20164f3 -> 84d9fd6
    # android/10-release -> android/11-release
    input_config1 = AnalysisInput("https://github.com/google/skia.git",
                                  "20164f3",
                                  "84d9fd6",
                                  'D:/my/intern/mlccd/changeHierOut/rapid6',
                                  "D:/my/intern/repo/skia.git")

    input_config2 = AnalysisInput("https://github.com/google/skia.git",
                                  "9ab7c206",
                                  "dcd08c5a",
                                  r'D:\scire\archChanges\changeWikiOut\experiment\test\deepseek\skia',
                                  "D:/scire/archChanges/repo/skia.git",
                                  "src/ore/SkRuntimeEffectPriv.h")

    # 5735 6834
    #
    input_config3 = AnalysisInput("https://github.com/google/cef.git",
                                  "5735",
                                  "6834",
                                  'D:/scire/archChanges/changeHierOut/rapid8',
                                  "D:/scire/archChanges/repo/cef.git")

    input_config4 = AnalysisInput("https://github.com/google/curve.git",
                                  "v0.1.0",
                                  "v0.2.0-beta",
                                  'D:/my/intern/mlccd/changeHierOut/rapid9',
                                  "D:/my/intern/repo/curve.git")

    input_config5 = AnalysisInput("https://github.com/DaveGamble/cJSON.git",
                                  "v1.0.0",
                                  "v1.4.6",
                                  'D:/my/intern/mlccd/changeHierOut/rapid10',
                                  "D:/my/intern/repo/cJSON.git")


    input_config11 = AnalysisInput("https://github.com/GNOME/libxml2.git",
                                  "v2.10.0",
                                  "v2.14.0",
                                  'D:/my/intern/mlccd/changeHierOut/rapid11',
                                  "D:/my/intern/repo/libxml2.git")

    input_config12 = AnalysisInput("https://github.com/linux-test-project/ltp.git",
                                  "20240524",
                                  "20240930",
                                  'D:/my/intern/mlccd/changeHierOut/rapid12',
                                  "D:/my/intern/repo/ltp.git")

    input_config13 = AnalysisInput("https://github.com/kraj/musl.git",
                                  "v0.9.15",
                                  "v1.1.0",
                                  'D:/my/intern/mlccd/changeHierOut/rapid13',
                                  "D:/my/intern/repo/musl.git")

    input_config14 = AnalysisInput("https://github.com/MirBSD/mksh.git",
                                  "mksh-R41",
                                  "mksh-R51",
                                  'D:/my/intern/mlccd/changeHierOut/rapid14',
                                  "D:/my/intern/repo/mksh.git")

    input_config16 = AnalysisInput("https://github.com/mpartel/bindfs.git",
                                   "1.13.0",
                                   "1.18.0",
                                   'D:/scire/archChanges/changeHierOut/rapid16',
                                   "D:/scire/archChanges/repo/bindfs.git")

    input_config17 = AnalysisInput("https://github.com/thom311/libnl.git",
                                   "libnl-libnl3_0",
                                   "libnl-libnl3_8_0",
                                   'D:/my/intern/mlccd/changeHierOut/rapid17',
                                   r"D:\scire\archChanges\repo\libnl.git")

    input_config18 = AnalysisInput("https://github.com/mpartel/libpng.git",
                                   "libpng-1.0.61-signed",
                                   "libpng-1.6.7-signed",
                                   'D:/scire/archChanges/changeHierOut/rapid18',
                                   "D:/scire/archChanges/repo/libpng.git")
    # 7.0.0->8.5.0;
    # 5.0.0->11.3.0
    input_config19 = AnalysisInput("https://github.com/harfbuzz/harfbuzz.git",
                                   "5.0.0",
                                   "11.3.0",
                                   'D:/my/intern/mlccd/changeHierOut/rapid19',
                                   "D:/my/intern/repo/harfbuzz.git")

    # v0.5.0  --> v0.9.5
    input_config20 = AnalysisInput("https://github.com/alibaba/weex.git",
                                   "v0.9.4",
                                   "v0.9.5",
                                   'D:/scire/archChanges/changeHierOut/rapid20',
                                   "D:/scire/archChanges/repo/weex.git")

    input_config21 = AnalysisInput("https://github.com/open-source-parsers/jsoncpp.git",
                                   "1.5.4",
                                   "1.9.3",
                                   'D:/scire/archChanges/changeWikiOut/experiment/test/test',
                                   "D:/scire/archChanges/repo/jsoncpp.git")

    input_config_test_file_diff = AnalysisInput("D:/scire/archChanges/repo/change-hier-test.git",
                                   "828987a4",
                                   "75bf8746",
                                   'D:/scire/archChanges/changeHierOut/rapidTestFileDiff',
                                   "D:/scire/archChanges/repo/change-hier-test.git")

    analyzer = SemanticChangeAnalyzer(input_config2)
    analyzer.run_analysis()

