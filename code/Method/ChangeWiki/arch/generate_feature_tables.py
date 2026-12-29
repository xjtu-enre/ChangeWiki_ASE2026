import os
from typing import List, Optional, Tuple

from llm.demo.aliyun.use import call_qwen
from llm.demo.aliyun.config import QwenConfig


def _read_text(path: str) -> Optional[str]:
    if not os.path.isfile(path):
        return None
    with open(path, "r", encoding="utf-8") as file:
        return file.read().strip()


def _find_file_by_suffix(folder: str, suffix: str) -> Optional[str]:
    # Use first matching file for the given suffix inside a version folder.
    for name in os.listdir(folder):
        if name.endswith(suffix):
            return os.path.join(folder, name)
    return None


def _build_prompt_prefix(prompt_path: str) -> str:
    # Keep the instruction part of prompt.md and append the version info marker.
    prompt_text = _read_text(prompt_path)
    if not prompt_text:
        raise FileNotFoundError(f"prompt file not found or empty: {prompt_path}")

    marker = "**各版本文档信息**"
    if marker in prompt_text:
        before = prompt_text.split(marker, 1)[0].rstrip()
        return f"{before}\n\n{marker}\n\n"

    return f"{prompt_text.rstrip()}\n\n{marker}\n\n"


def _collect_version_inputs(version_dir: str) -> Tuple[List[Tuple[str, str]], List[str]]:
    # Collect arch semantic JSON + cluster JSON + README (README last).
    sections: List[Tuple[str, str]] = []
    arch_files: List[str] = []

    arch_sem_path = _find_file_by_suffix(version_dir, "_ArchSem.json")
    arch_sem_text = _read_text(arch_sem_path) if arch_sem_path else None
    if arch_sem_text:
        sections.append(("架构逆向信息", f"```json\n{arch_sem_text}\n```"))
        arch_files.append(arch_sem_path)

    cluster_path = os.path.join(version_dir, "cluster_result_named.json")
    cluster_text = _read_text(cluster_path)
    if cluster_text:
        sections.append(("模块聚类信息", f"```json\n{cluster_text}\n```"))
        arch_files.append(cluster_path)

    # To disable README input, comment out the next four lines.
    readme_path = os.path.join(version_dir, "README.md")
    readme_text = _read_text(readme_path)
    if readme_text:
        sections.append(("README", f"```\n{readme_text}\n```"))
        arch_files.append(readme_path)

    return sections, arch_files


def generate_feature_tables(
    repo_name: str,
    before_version: str,
    after_version: str,
    arch_results_dir: Optional[str] = None,
    results_dir: Optional[str] = None,
    prompt_path: Optional[str] = None,
):
    # Skip LLM calls when API key is missing.
    if not QwenConfig.API_KEY:
        print("Qwen API key not set; skip feature table generation.")
        return None

    repo_root = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
    arch_results_dir = arch_results_dir or os.path.join(
        repo_root, "arch", "arch_recovery_results"
    )
    results_dir = results_dir or os.path.join(
        repo_root, "arch", "results"
    )
    prompt_path = prompt_path or os.path.join(
        repo_root, "arch", "extract_features", "results", "prompt.md"
    )

    if not os.path.isdir(arch_results_dir):
        raise FileNotFoundError(f"arch results dir not found: {arch_results_dir}")

    os.makedirs(results_dir, exist_ok=True)
    prompt_prefix = _build_prompt_prefix(prompt_path)

    project_dir = os.path.join(arch_results_dir, repo_name)
    if not os.path.isdir(project_dir):
        raise FileNotFoundError(f"project dir not found: {project_dir}")

    version_names = [before_version, after_version]
    version_sections: List[str] = []
    arch_file_paths: List[str] = []
    for version in version_names:
        version_dir = os.path.join(project_dir, version)
        if not os.path.isdir(version_dir):
            raise FileNotFoundError(f"version dir not found: {version_dir}")

        sections, arch_files = _collect_version_inputs(version_dir)
        if not sections:
            continue

        if arch_files:
            arch_file_paths.extend(arch_files)
            print(f"v{version} read {len(arch_files)} file(s):")
            for arch_path in arch_files:
                print(f"  - {arch_path}")

        section_lines = [f"v{version}：", ""]
        for title, content in sections:
            section_lines.append(f"{title}：")
            section_lines.append(content)

        version_sections.append("\n".join(section_lines))

    if not version_sections:
        return None

    prompt = prompt_prefix + "\n\n".join(version_sections)
    print("Prompt sent to LLM:\n")
    print(prompt)
    response = call_qwen(prompt)

    # Write per project+version pair so outputs do not overwrite each other.
    output_path = os.path.join(
        results_dir, f"{repo_name}-{before_version}-{after_version}.md"
    )
    with open(output_path, "w", encoding="utf-8") as file:
        file.write(response)

    # Overwrite existing feature list file in the prompt results dir if present.
    feature_list_dir = os.path.dirname(prompt_path)
    feature_list_path = os.path.join(
        feature_list_dir, f"{repo_name}_{before_version}-{after_version}_features.md"
    )
    if os.path.isfile(feature_list_path):
        with open(feature_list_path, "w", encoding="utf-8") as file:
            file.write(response)

    if arch_file_paths:
        print(f"Total arch files read: {len(arch_file_paths)}")

    return None


def main() :
    generate_feature_tables("libuv", "v1.44.2", "v1.48.0")

if __name__ == '__main__':
    main()