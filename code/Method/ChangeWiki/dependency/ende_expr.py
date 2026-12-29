import os
import pickle
from typing import Dict, List, Tuple, Set, Any

from changes.entity import Entity


class ChangeEntityDependency:

    def __init__(self, project_name: str,
                 old_version: str, new_version: str):

        self.project_name = project_name
        self.base_path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'extracted_info')
        self.old_version = old_version
        self.new_version = new_version

        self.before_entities: Dict[int, Dict[str, Any]] = {}
        self.after_entities: Dict[int, Dict[str, Any]] = {}
        self.before_dependencies: Dict[str, Any] = {}
        self.after_dependencies: Dict[str, Any] = {}
        self.before_entity_map: Dict[Tuple[str, str, str], str] = {}
        self.after_entity_map: Dict[Tuple[str, str, str], str] = {}
        self.before_func_deps: Dict[str, List[str]] = {}
        self.after_func_deps: Dict[str, List[str]] = {}
        self.before_class_deps: Dict[str, List[str]] = {}
        self.after_class_deps: Dict[str, List[str]] = {}

        self.load_data(version=self.old_version, is_before=True)
        self.load_data(version=self.new_version, is_before=False)

        self.before_entity_map = self._build_entity_map(self.before_entities)
        self.after_entity_map = self._build_entity_map(self.after_entities)

        self.before_func_deps = self._build_func_dependencies(self.before_dependencies)
        self.after_func_deps = self._build_func_dependencies(self.after_dependencies)

        self.before_class_deps = self._build_class_dependencies(self.before_dependencies)
        self.after_class_deps = self._build_class_dependencies(self.after_dependencies)

        self.before_included_by: Dict[str, Set[str]] = {}
        self.after_included_by: Dict[str, Set[str]] = {}
        self._build_included_by_mappings()

        self.before_circular_deps: Set[Tuple[str, str]] = set()
        self.after_circular_deps: Set[Tuple[str, str]] = set()
        self._find_circular_dependencies()

    def get_version_path(self, version: str) -> str:
        return os.path.join(self.base_path, f"{self.project_name}-{version}")

    def load_data(self, version: str, is_before: bool = True):
        version_path = self.get_version_path(version)

        if not os.path.exists(version_path):
            raise FileNotFoundError(f"版本目录不存在: {version_path}")

        entities_file = os.path.join(version_path, 'id2node_info.pkl')
        print(entities_file)
        if os.path.exists(entities_file):
            with open(entities_file, 'rb') as f:
                entities = pickle.load(f, encoding='bytes', fix_imports=True)
                if is_before:
                    self.before_entities = entities
                else:
                    self.after_entities = entities
        else:
            print(f"警告: 实体文件不存在 - {entities_file}")

        dependencies_file = os.path.join(version_path, 'edges_dict_func.pkl')
        if os.path.exists(dependencies_file):
            with open(dependencies_file, 'rb') as f:
                dependencies = pickle.load(f)
                if is_before:
                    self.before_dependencies = dependencies
                else:
                    self.after_dependencies = dependencies
        else:
            print(f"警告: 依赖文件不存在 - {dependencies_file}")

    @staticmethod
    def build_variant_entity_name(entity_name: 'str') -> List[str]:

        first_dot_index = entity_name.find('.')
        after_first_dot = entity_name[first_dot_index + 1:]
        variant1 = after_first_dot.replace('.', '::')

        variant2 = entity_name.replace('.', '::')

        return [variant1, variant2]

    @staticmethod
    def _build_entity_map(entities: Dict) -> Dict[Tuple[str, str, str], str]:
        entity_map = {}
        for entity_id, entity_info in entities.items():
            entity_name = entity_info.get('object', '')
            file_name = entity_info.get('file')
            entity_type = entity_info.get('type')
            if not entity_name:
                entity_name = file_name
            key = (entity_name, file_name, entity_type)
            entity_map[key] = entity_id

            if '.' in entity_name:
                variants = ChangeEntityDependency.build_variant_entity_name(entity_name)
                variant1 = variants[0]
                key1 = (variant1, file_name, entity_type)
                entity_map[key1] = entity_id

                variant2 = variants[1]
                key2 = (variant2, file_name, entity_type)
                entity_map[key2] = entity_id

        return entity_map


    @staticmethod
    def _build_class_dependencies(dependencies: Dict) -> Dict[str, List[str]]:
        class_deps = {}

        # 类相关的依赖类型
        func_dep_types = ['Extend']
        for dep_type in func_dep_types:
            if dep_type in dependencies:
                ChangeEntityDependency.build_dependencies(class_deps, dependencies[dep_type], [dep_type])

        return class_deps

    @staticmethod
    def _build_func_dependencies(dependencies: Dict) -> Dict[str, List[str]]:
        func_deps = {}

        # 函数相关的依赖类型
        func_dep_types = ['Call', 'Link(possible)', 'Implement']
        for dep_type in func_dep_types:
            if dep_type in dependencies:
                ChangeEntityDependency.build_dependencies(func_deps, dependencies[dep_type], [dep_type])

        return func_deps


    @staticmethod
    def build_dependencies(dependencies_dict: Dict[str, List[str]], edges: Dict, dep_types: List[str] = None) -> None:
        if not edges:
            return

        for edge, count in edges.items():
            if isinstance(edge, str):
                if edge.startswith('(') and edge.endswith(')'):
                    parts = edge[1:-1].split(',')
                    if len(parts) >= 2:
                        source_id = parts[0].strip().strip("'\"")
                        target_id = parts[1].strip().strip("'\"")
                    else:
                        continue
            elif isinstance(edge, tuple) and len(edge) >= 2:
                source_id = str(edge[0])
                target_id = str(edge[1])
            else:
                continue

            if source_id not in dependencies_dict:
                dependencies_dict[source_id] = []
            if target_id not in dependencies_dict[source_id]:
                dependencies_dict[source_id].append(target_id)


    @staticmethod
    def _build_call_dependencies(dependencies: Dict) -> Dict[str, List[str]]:
        call_deps = {}
        call_edges = dependencies.get('Call', {})

        for edge, count in call_edges.items():
            if isinstance(edge, str):
                if edge.startswith('(') and edge.endswith(')'):
                    parts = edge[1:-1].split(',')
                    caller_id = parts[0].strip().strip("'")
                    callee_id = parts[1].strip().strip("'")
            elif isinstance(edge, tuple) and len(edge) == 2:
                caller_id = str(edge[0])
                callee_id = str(edge[1])
            else:
                continue

            if caller_id not in call_deps:
                call_deps[caller_id] = []
            if callee_id not in call_deps[caller_id]:
                call_deps[caller_id].append(callee_id)

        return call_deps


    def _find_circular_dependencies(self):
        self.before_circular_deps = self._find_version_circular(self.before_func_deps)
        self.after_circular_deps = self._find_version_circular(self.after_func_deps)

    @staticmethod
    def _find_version_circular(call_deps: Dict[str, List[str]]) -> Set[Tuple[str, str]]:
        """检测单个版本的循环依赖"""
        circular_pairs = set()

        for caller, callees in call_deps.items():
            for callee in callees:
                # 检查是否存在反向调用
                if callee in call_deps and caller in call_deps[callee]:
                    # 规范化ID顺序，避免重复存储
                    pair = (min(caller, callee), max(caller, callee))
                    circular_pairs.add(pair)

        return circular_pairs


    def display_circular_dependencies(self, version: str):
        if version not in ('old', 'new'):
            raise ValueError("version参数必须是'old'或'new'")

        circular_deps = self.before_circular_deps if version == 'old' else self.after_circular_deps
        entities = self.before_entities if version == 'old' else self.after_entities

        print(f"\n{'=' * 50}")
        print(f"在{self.project_name}的{getattr(self, version + '_version')}版本中发现{len(circular_deps)}个循环依赖:")
        for i, (id1, id2) in enumerate(circular_deps, 1):
            print(f"\n循环依赖 #{i}:")
            for entity_id in (id1, id2):
                entity_info = entities.get(entity_id, {})
                entity_name = entity_info.get('object') or entity_info.get('file', '未知实体')
                file_name = entity_info.get('file', '未知文件')
                entity_type = entity_info.get('type', '未知类型')
                print(f"  - 实体ID: {entity_id}, 名称: {entity_name}, 文件: {file_name}, 类型: {entity_type}")
        print('=' * 50)

    @staticmethod
    def convert_entity_dict_tuple(entity_dict: Dict[str, Any]) -> Tuple[str, str, str]:
        entity_name = entity_dict.get('object')
        entity_type = entity_dict.get('type')
        entity_file_name = entity_dict.get('file')
        return entity_name, entity_file_name, entity_type

    def get_entity_related_entities(self, src_entity: 'Entity') -> List[Tuple]:
        src_entity_file = src_entity.file_name
        src_entity_name = src_entity.entity_name
        granularity = src_entity.entity_granularity

        # 根据粒度类型选择对应的key和依赖映射
        if granularity == 'Function':
            key = (src_entity_name, src_entity_file, "functionimpl")
            dep_maps = {
                'before': self.before_func_deps,
                'after': self.after_func_deps
            }
        elif granularity == 'Class':
            key = (src_entity_name, src_entity_file, "type")
            dep_maps = {
                'before': self.before_class_deps,
                'after': self.after_class_deps
            }
        else:
            return []

        return self._get_related_entities_by_key(key, dep_maps)

    def _get_related_entities_by_key(self, key: Tuple[str, str, str],
                                     dep_maps: Dict[str, Dict]) -> List[Tuple]:
        """通用方法：根据key和依赖映射获取相关实体"""
        entities_tuples = []

        # 处理before和after两个版本
        for phase in ['before', 'after']:
            entity_id = getattr(self, f'{phase}_entity_map').get(key)
            if entity_id is None:
                continue

            # 获取对应的依赖映射
            deps = dep_maps[phase].get(str(entity_id), [])

            # 获取对应的实体字典
            entities_dict = getattr(self, f'{phase}_entities')

            # 收集相关实体
            for dst_id in deps:
                if dst_id.isdigit():
                    int_id = int(dst_id)
                    if int_id in entities_dict:
                        entities_tuples.append(
                            self.convert_entity_dict_tuple(entities_dict[int_id])
                        )

        # 去重并返回
        return list(set(entities_tuples))

    def _build_included_by_mappings(self):
        self.before_included_by = self._build_version_included_by(
            self.before_entities, self.before_dependencies
        )
        self.after_included_by = self._build_version_included_by(
            self.after_entities, self.after_dependencies
        )

    @staticmethod
    def _build_version_included_by(
            entities: Dict[int, Dict],
            dependencies: Dict
    ) -> Dict[str, Set[str]]:
        id_to_file = {}
        for eid, entity in entities.items():
            if entity['type'] == 'file':
                id_to_file[str(eid)] = entity['file']

        included_by = {}
        include_edges = dependencies.get('Import', {})

        for edge, _ in include_edges.items():
            if isinstance(edge, tuple) and len(edge) == 2:
                caller_id, callee_id = map(str, edge)
            elif isinstance(edge, str) and edge.startswith('('):
                caller_id, callee_id = edge[1:-1].split(',')
                caller_id = caller_id.strip().strip("'")
                callee_id = callee_id.strip().strip("'")
            else:
                continue

            caller_file = id_to_file.get(caller_id)
            callee_file = id_to_file.get(callee_id)

            if caller_file and callee_file:
                if callee_file not in included_by:
                    included_by[callee_file] = set()
                included_by[callee_file].add(caller_file)

        return included_by

    def get_included_by_files_one_version(self, version: str, file_path: str) -> List[str]:
        if version == 'old':
            mapping = self.before_included_by
        elif version == 'new':
            mapping = self.after_included_by
        else:
            raise ValueError("version must 'old' or 'new'")

        return list(mapping.get(file_path, set()))

    def get_included_by_files_union(self, file_path: str) -> List[str]:
        before_set = self.before_included_by.get(file_path, set())
        after_set = self.after_included_by.get(file_path, set())
        return list(before_set | after_set)


    @staticmethod
    def check_header_file(file_path):
        filename = os.path.basename(file_path)
        base, ext = os.path.splitext(filename)

        if ext.lower() in ('.h', '.hpp', '.hxx'):
            return True
        elif ext.lower() in ('.c', '.cpp', '.cc'):
            return False
        else:
            return None

    @staticmethod
    def change_header_to_source(file_path):
        base, ext = os.path.splitext(file_path)
        return [base + ext for ext in ['.c', '.cpp', '.cc']]


def main():
    project = "jsoncpp"
    old_ver = "1.5.4"
    new_ver = "1.9.3"

    change_info = ChangeEntityDependency(
        project_name=project,
        old_version=old_ver,
        new_version=new_ver
    )

    # 打印循环依赖信息
    change_info.display_circular_dependencies('old')
    change_info.display_circular_dependencies('new')


if __name__ == '__main__':
    main()