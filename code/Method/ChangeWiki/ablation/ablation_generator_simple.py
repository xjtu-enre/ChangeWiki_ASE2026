import os
import time

from llm.demo.aliyun.use import call_qwen


def read_input_file(file_path):
    """读取输入文件"""
    with open(file_path, 'r', encoding='utf-8') as f:
        return f.read()


def save_output_file(file_path, content):
    """保存输出文件"""
    # 创建目录（如果不存在）
    os.makedirs(os.path.dirname(os.path.abspath(file_path)), exist_ok=True)

    with open(file_path, 'w', encoding='utf-8') as f:
        f.write(content)
    print(f"已保存: {file_path}")


def remove_field(content, field_name):
    """移除指定字段的内容 - 匹配到下一个字段名称作为结束标记"""
    # 所有可能的字段名称
    all_fields = ['{changes}', '{beforeCode}', '{afterCode}', '{commits}', '{relations}']

    # 找到字段标题的位置
    field_header = f"{field_name}\n"
    start_idx = content.find(field_header)

    if start_idx == -1:
        print(f"警告: 未找到字段 '{field_name}'")
        return content

    # 计算字段内容的开始位置
    content_start = start_idx + len(field_header)

    # 查找字段内容的结束位置
    end_idx = len(content)

    # 查找下一个字段的位置（从内容开始位置之后查找）
    for other_field in all_fields:
        if other_field != field_name:  # 排除当前字段本身
            other_field_header = f"\n{other_field}\n"
            marker_idx = content.find(other_field_header, content_start)
            if marker_idx != -1 and marker_idx < end_idx:
                end_idx = marker_idx + 1  # +1 保留前面的换行符

    # 如果没找到其他字段，则使用文件末尾
    if end_idx == len(content):
        # 检查是否已经到文件末尾
        pass

    # 构建新的内容：保留字段标题，替换内容为NULL
    new_content = content[:content_start] + "NULL\n" + content[end_idx:]

    return new_content


def print_generated_files(file_list):
    """打印生成的文件列表"""
    if not file_list:
        print("未生成任何文件")
        return

    print("\n生成的文件列表:")
    for i, file_path in enumerate(file_list, 1):
        file_name = os.path.basename(file_path)
        file_dir = os.path.dirname(file_path)
        print(f"{i}. {file_name}")
        print(f"   路径: {file_path}")
        if i < len(file_list):
            print()


def analyze_ablated_files(input_dir, output_dir):
    """分析所有消融输入文件并生成输出"""
    print(f"\n{'=' * 60}")
    print("开始分析消融实验文件...")
    print(f"输入目录: {input_dir}")
    print(f"输出目录: {output_dir}")
    print(f"{'=' * 60}")

    # 获取所有消融输入文件
    input_files = []
    for file_name in os.listdir(input_dir):
        if file_name.startswith("ablated_input_") and file_name.endswith(".txt"):
            input_files.append(os.path.join(input_dir, file_name))

    if not input_files:
        print("未找到消融输入文件")
        return []

    # 创建输出目录
    os.makedirs(output_dir, exist_ok=True)

    output_files = []

    for i, input_file in enumerate(sorted(input_files)):
        print(f"\n[文件 {i + 1}/{len(input_files)}] 分析: {os.path.basename(input_file)}")

        # 读取输入文件内容
        try:
            input_content = read_input_file(input_file)
            print(f"  输入文件大小: {len(input_content)} 字符")
        except Exception as e:
            print(f"  读取文件失败: {e}")
            continue

        # 准备问题
        user_question = f"""请根据以下输入内容，分析uv_run函数的变更语义：

{input_content}

请按照要求的回答格式进行回答。"""

        # 调用千问模型
        start_time = time.time()
        answer = call_qwen(user_question)
        elapsed = time.time() - start_time

        # 生成输出文件名
        input_name = os.path.basename(input_file)
        output_name = input_name.replace("ablated_input_", "ablated_output_")
        output_file = os.path.join(output_dir, output_name)

        # 保存输出
        save_output_file(output_file, answer)

        # 记录统计信息
        print(f"  分析耗时: {elapsed:.2f} 秒")
        print(f"  输出大小: {len(answer)} 字符")

        output_files.append(output_file)

    return output_files

def main():
    # 输入文件路径
    input_file = "case_analysis/case1/input.txt"

    # 获取输入文件所在目录
    input_dir = os.path.dirname(os.path.abspath(input_file))

    # 设置输出文件基础名和路径
    output_base_name = "ablated_input"
    output_base_dir = input_dir  # 输出到输入文件所在目录

    # 读取输入文件
    print(f"正在读取输入文件: {input_file}")
    try:
        input_text = read_input_file(input_file)
    except Exception as e:
        print(f"读取文件时出错: {e}")
        return

    # 在这里定义你想要生成的组合版本
    # 每个元组包含：(要移除的字段列表, 文件名后缀)
    versions_to_generate = [
        # 单个字段移除
        (['{changes}'], 'no_changes'),
        (['{commits}'], 'no_commits'),
        (['{relatedChanges}'], 'no_related'),

        # 代码相关字段组合移除（beforeCode和afterCode作为一组）
        (['{beforeCode}', '{afterCode}'], 'no_code'),
    ]

    # 存储生成的文件路径列表
    generated_files = []

    # 生成所有指定的版本
    for fields_to_remove, suffix in versions_to_generate:
        print(f"\n正在生成版本: {suffix} (移除字段: {', '.join(fields_to_remove)})")

        # 复制原始内容
        modified_content = input_text

        # 依次移除每个字段
        for field in fields_to_remove:
            modified_content = remove_field(modified_content, field)

        # 构建输出文件路径（在输入文件所在目录）
        output_filename = f"{output_base_name}_{suffix}.txt"
        output_filepath = os.path.join(output_base_dir, output_filename)

        # 保存文件
        save_output_file(output_filepath, modified_content)
        generated_files.append(output_filepath)

    # 打印生成的文件信息
    print_generated_files(generated_files)

    output_files = analyze_ablated_files(input_dir, input_dir)
    if output_files:
        print(f"\n{'=' * 60}")
        print("消融分析输出文件:")
        for i, output_file in enumerate(sorted(output_files), 1):
            file_name = os.path.basename(output_file)
            print(f"{i}. {file_name}")

if __name__ == "__main__":
    main()