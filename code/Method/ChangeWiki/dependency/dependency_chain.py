from collections import defaultdict
from typing import Dict, List

from changes.entity import Entity
from llm.input_expr import EntityInput

from collections import defaultdict
from typing import Dict, List, Set, Tuple


def group_entities_by_dependency(entities: List['Entity'], entity_map: Dict['Entity', 'EntityInput']) -> List[
    List['Entity']]:
    # 步骤1: 构建依赖图和反向图
    graph = defaultdict(list)  # 正向图: 调用者 -> 被调用者
    reverse_graph = defaultdict(list)  # 反向图: 被调用者 -> 调用者
    id_to_entity = {}  # 实体ID到Entity对象的映射

    # 初始化图和映射
    for entity in entities:
        entity_id = entity.entity_id
        id_to_entity[entity_id] = entity
        graph[entity_id] = []
        reverse_graph[entity_id] = []

    # 填充图
    for entity in entities:
        caller_id = entity.entity_id
        entity_input = entity_map[entity]

        for callee_entity in entity_input.related_entities:
            callee_id = callee_entity.entity_id
            # 只处理在我们实体列表中的依赖
            if callee_id in id_to_entity:
                graph[caller_id].append(callee_id)
                reverse_graph[callee_id].append(caller_id)

    # 步骤2: 检测并打破循环依赖
    visited = defaultdict(int)  # 0: 未访问, 1: 访问中, 2: 已访问
    to_remove = []  # 要删除的边列表

    def dfs_cycle(node: str):
        visited[node] = 1
        for neighbor in graph.get(node, []):
            if visited[neighbor] == 0:
                if dfs_cycle(neighbor):
                    return True
            elif visited[neighbor] == 1:
                # 找到循环依赖，记录要删除的边
                to_remove.append((node, neighbor))
        visited[node] = 2
        return False

    # 检测所有节点的循环
    for node in list(graph.keys()):
        if visited[node] == 0:
            dfs_cycle(node)

    # 删除形成循环的边
    for caller, callee in to_remove:
        if callee in graph[caller]:
            graph[caller].remove(callee)
        if caller in reverse_graph[callee]:
            reverse_graph[callee].remove(caller)

    # 步骤3: 计算每个节点的深度
    depth_map = {}
    visited_depth = set()

    def calculate_depth(node: str) -> int:
        if node in depth_map:
            return depth_map[node]

        visited_depth.add(node)
        max_depth = -1

        # 获取所有依赖（被调用者）
        for callee in graph.get(node, []):
            # 确保处理所有依赖
            if callee not in visited_depth:
                calculate_depth(callee)
            callee_depth = depth_map.get(callee, -1)
            if callee_depth > max_depth:
                max_depth = callee_depth

        # 如果没有依赖，深度为0，否则为最大依赖深度+1
        depth = 0 if max_depth == -1 else max_depth + 1
        depth_map[node] = depth
        return depth

    # 计算所有节点的深度
    for node in list(graph.keys()):
        if node not in depth_map:
            calculate_depth(node)

    # 步骤4: 按深度分组
    depth_groups = defaultdict(list)
    for node, depth in depth_map.items():
        # 存储Entity对象而不是ID
        depth_groups[depth].append(id_to_entity[node])

    # 步骤5: 处理没有依赖关系的独立节点
    # 这些节点在图中没有出现，但需要包含在深度0组
    all_entity_ids = {entity.entity_id for entity in entities}
    processed_entities = set(depth_map.keys())
    independent_entities = all_entity_ids - processed_entities

    for entity_id in independent_entities:
        depth_groups[0].append(id_to_entity[entity_id])

    # 按深度排序分组
    sorted_groups = []
    for depth in sorted(depth_groups.keys()):
        sorted_groups.append(depth_groups[depth])

    return sorted_groups