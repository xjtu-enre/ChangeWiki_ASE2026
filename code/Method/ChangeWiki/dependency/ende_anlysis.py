import subprocess
import json
from pathlib import Path
from typing import Dict, List, Any, Optional


def analyze_with_depends(
        jar_path: str,
        lang: str,
        src_dir: str,
        output_path: str,
        includes: Optional[List[str]] = None,
        jvm_memory: str = "4g"
) -> Dict[str, Any]:
    """
    使用 Depends 分析代码并生成 JSON 输出

    参数:
        jar_path: depends.jar 的完整路径
        lang: 语言类型 (cpp/java/ruby/python/pom)
        src_dir: 源代码目录路径
        output_path: 输出JSON文件路径(不含扩展名)
        includes: 包含目录列表 (None 表示自动包含所有子目录)
        jvm_memory: JVM内存分配 (如 "2g", "4g")

    返回:
        包含分析结果的字典
    """
    # 构造基本命令
    cmd = [
        "java",
        f"-Xmx{jvm_memory}",
        "-jar",
        str(jar_path),
        lang,
        str(src_dir),
        str(output_path),
        "-f", "json",
        "-g", "file"  # 文件级别分析
    ]

    # 处理包含路径
    if includes is not None:
        for include_path in includes:
            cmd.extend(["-i", str(include_path)])
    else:
        cmd.append("--auto-include")  # 当 includes 为 None 时自动包含所有子目录

    # 执行分析
    subprocess.run(
        cmd,
        stdout=subprocess.DEVNULL,  # 忽略标准输出
        stderr=subprocess.DEVNULL,  # 忽略错误输出
        check=True
    )

    # 读取生成的JSON文件
    json_file = Path(f"{output_path}.json")
    if not json_file.exists():
        raise FileNotFoundError(f"输出文件未生成: {json_file}")

    with open(json_file, "r", encoding="utf-8") as f:
        analysis_data = json.load(f)

    return {
        "output_file": str(json_file),
        "entities": analysis_data.get("entities", []),
        "relations": analysis_data.get("relations", []),
        "summary": {
            "entity_count": len(analysis_data.get("entities", [])),
            "relation_count": len(analysis_data.get("relations", []))
        }
    }


# 使用示例
if __name__ == "__main__":
    try:
        # 示例1: 不指定 includes，使用自动包含
        analysis_result = analyze_with_depends(
            jar_path="../libs/depends.jar",
            lang="cpp",
            src_dir="D:/scire/archChanges/repo_src/libuv/libuv_v1.48.0",
            output_path="auto_include_output",
            includes=None,  # 这里设置为 None 将触发 --auto-include
            jvm_memory="8g"
        )

        # 示例2: 显式指定 includes
        # analysis_result = analyze_with_depends(
        #     jar_path="../libs/depends.jar",
        #     lang="cpp",
        #     src_dir="D:/scire/archChanges/repo_src/libuv/libuv_v1.48.0",
        #     output_path="extracted_info/manual_include_output",
        #     includes=[
        #         "D:/scire/archChanges/repo_src/libuv/libuv_v1.48.0/include",
        #         "D:/scire/archChanges/repo_src/libuv/libuv_v1.48.0/src"
        #     ],
        #     jvm_memory="8g"
        # )

        # 打印摘要信息
        print(f"分析完成！结果已保存到: {analysis_result['output_file']}")
        print(f"发现实体数量: {analysis_result['summary']['entity_count']}")
        print(f"发现关系数量: {analysis_result['summary']['relation_count']}")

        # 示例: 打印前10个实体
        print("\n示例实体:")
        for entity in analysis_result['entities'][:10]:
            print(f"- {entity.get('name', '')} ({entity.get('type', '')})")

    except subprocess.CalledProcessError as e:
        print(f"分析过程出错: {e.stderr}")
    except Exception as e:
        print(f"发生错误: {str(e)}")