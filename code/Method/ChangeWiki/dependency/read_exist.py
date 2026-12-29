import pickle
import json
import os

import os
import pickle
import json
from typing import Dict, Any


def convert_pkl_to_json(version_dir: str):
    dependency_info_dir = "extracted_info"
    current_exe_dir = os.path.dirname(os.path.abspath(__file__))
    project_root = os.path.dirname(current_exe_dir)

    version_path = os.path.join(project_root, dependency_info_dir, version_dir)
    output_dir = version_path

    os.makedirs(output_dir, exist_ok=True)
    for filename in os.listdir(version_path):
        if filename.endswith(".pkl"):
            pkl_path = os.path.join(version_path, filename)
            with open(pkl_path, 'rb') as pkl_file:
                data = pickle.load(pkl_file)
                print(f"Loaded: {filename} (Type: {type(data)})")

            json_filename = filename.replace(".pkl", ".json")
            json_path = os.path.join(output_dir, json_filename)

            with open(json_path, 'w', encoding='utf-8') as json_file:
                data_serializable = convert_keys_to_str(data)
                json.dump(data_serializable, json_file, ensure_ascii=False, indent=4)
                print(f"Saved: {json_filename}")

def convert_keys_to_str(obj):
    if isinstance(obj, dict):
        return {str(k): convert_keys_to_str(v) for k, v in obj.items()}
    elif isinstance(obj, (list, tuple)):
        return [convert_keys_to_str(x) for x in obj]
    else:
        return obj


import os
import pickle
from typing import Dict, Any, List, Union


def load_pkl_data(version: str, input_dir: str = "extracted_info") -> Dict[str, Any]:
    """
    加载指定版本目录下的所有 PKL 文件，返回结构化的 Python 数据

    Args:
        version (str): 版本号（如 "libuv-v1.44.2"）
        input_dir (str): 输入目录（默认 "extracted_info"）

    Returns:
        Dict[str, Any]: 包含所有加载数据的字典，键为文件名（不含扩展名）
    """
    # 获取当前脚本所在目录的父目录（项目根目录）
    current_dir = os.path.dirname(os.path.abspath(__file__))
    project_root = os.path.dirname(current_dir)

    # 构建版本路径
    version_path = os.path.join(project_root, input_dir, version)

    # 检查路径是否存在
    if not os.path.exists(version_path):
        raise FileNotFoundError(f"版本目录不存在: {version_path}")

    # 存储所有加载的数据
    loaded_data = {}

    # 遍历目录下的所有 .pkl 文件
    for filename in os.listdir(version_path):
        if filename.endswith(".pkl"):
            # 读取 PKL 文件
            pkl_path = os.path.join(version_path, filename)
            with open(pkl_path, 'rb') as pkl_file:
                try:
                    data = pickle.load(pkl_file, encoding='bytes', fix_imports=True)
                    raw_data = pkl_file.read()
                    print(f"文件大小: {len(raw_data)} bytes --{filename}")
                    # 使用文件名（不含扩展名）作为键
                    key = filename[:-4]  # 移除 .pkl 扩展名
                    loaded_data[key] = data
                    print(f"成功加载: {filename} (类型: {type(data).__name__})")
                except Exception as e:
                    print(f"加载 {filename} 时出错: {str(e)}")

    return loaded_data


# 示例使用
if __name__ == "__main__":
    # 加载指定版本的数据
    origin_data = load_pkl_data(version="jsoncpp-1.5.4")
    convert_pkl_to_json("jsoncpp-1.5.4")

    # 示例：访问加载的数据
    if "id2node_info" in origin_data:
        id2node = origin_data["id2node_info"]
        print(f"加载了 {len(id2node)} 个节点信息")

        # 示例：查看第一个节点信息
        if id2node:
            first_key = next(iter(id2node))
            print(f"第一个节点ID: {first_key}, 内容: {id2node[first_key]}")