from pathlib import Path
from typing import Dict, Iterable, Optional

import pandas as pd

GRANULARITY_ORDER = [
    "File",
    "calss/ClassDeclaration",
    "Function/FunctionDeclaration",
    "all",
]

OUTPUT_COLUMNS = ["granularity", "准确性", "充分性", "可读性"]

GRANULARITY_ALIASES = ["granularity", "Granularity", "粒度", "实体粒度"]
SCORE_ALIASES: Dict[str, Iterable[str]] = {
    "准确性": ["准确性", "accuracy"],
    "充分性": ["充分性", "completeness"],
    "可读性": ["可读性", "readability"],
}


def normalize_column_name(value: object) -> str:
    text = "" if value is None else str(value).strip()
    return text.lower().replace(" ", "").replace("_", "").replace("-", "")


def find_column(df: pd.DataFrame, aliases: Iterable[str], logical_name: str) -> str:
    exact = {str(c).strip(): c for c in df.columns}
    for alias in aliases:
        if alias in exact:
            return exact[alias]

    normalized = {normalize_column_name(c): c for c in df.columns}
    for alias in aliases:
        key = normalize_column_name(alias)
        if key in normalized:
            return normalized[key]

    # 兜底：允许列名包含关键词（例如“准确性(1-5)”）。
    for col in df.columns:
        normalized_col = normalize_column_name(col)
        for alias in aliases:
            if normalize_column_name(alias) in normalized_col:
                return col

    raise KeyError(f"未找到列 '{logical_name}'，可接受列名: {list(aliases)}；当前列名: {list(df.columns)}")


def normalize_granularity(value: object) -> str:
    text = "" if pd.isna(value) else str(value).strip()
    lowered = text.lower().replace("_", "").replace("-", "")

    if lowered == "file" or lowered.endswith("/file"):
        return "File"
    if "classdeclaration" in lowered or lowered == "class":
        # 保持与现有脚本一致的历史拼写。
        return "calss/ClassDeclaration"
    if "functiondeclaration" in lowered or "methoddeclaration" in lowered or lowered == "function":
        return "Function/FunctionDeclaration"
    if lowered == "all":
        return "all"
    return text


def choose_sheet(file_path: Path, preferred_sheet: Optional[str]) -> str:
    excel = pd.ExcelFile(file_path)
    if preferred_sheet:
        if preferred_sheet in excel.sheet_names:
            return preferred_sheet
        raise ValueError(f"文件 {file_path} 中不存在工作表 '{preferred_sheet}'，可选: {excel.sheet_names}")
    if "summary" in excel.sheet_names:
        return "summary"
    return excel.sheet_names[0]


def read_one_result(file_path: Path, preferred_sheet: Optional[str], strict: bool) -> pd.DataFrame:
    if not file_path.exists():
        raise FileNotFoundError(f"输入文件不存在: {file_path}")

    sheet_name = choose_sheet(file_path=file_path, preferred_sheet=preferred_sheet)
    df = pd.read_excel(file_path, sheet_name=sheet_name)

    granularity_col = find_column(df, GRANULARITY_ALIASES, "granularity")

    rename_map = {granularity_col: "granularity"}
    for output_col, aliases in SCORE_ALIASES.items():
        try:
            src_col = find_column(df, aliases, output_col)
            rename_map[src_col] = output_col
        except KeyError:
            if strict:
                raise
            df[output_col] = pd.NA

    selected = df.rename(columns=rename_map)
    for col in OUTPUT_COLUMNS:
        if col not in selected.columns:
            selected[col] = pd.NA

    selected = selected[OUTPUT_COLUMNS].copy()
    selected["granularity"] = selected["granularity"].map(normalize_granularity)

    for col in ["准确性", "充分性", "可读性"]:
        selected[col] = pd.to_numeric(selected[col], errors="coerce")

    return selected


def aggregate_results(dfs: Iterable[pd.DataFrame]) -> pd.DataFrame:
    merged = pd.concat(list(dfs), ignore_index=True)

    detail_order = GRANULARITY_ORDER[:3]
    detail = merged[merged["granularity"].isin(detail_order)].copy()
    grouped = detail.groupby("granularity", sort=False)[["准确性", "充分性", "可读性"]].mean()

    if detail.empty:
        overall_source = merged[merged["granularity"] != "all"]
        if overall_source.empty:
            overall_source = merged
    else:
        overall_source = detail

    grouped.loc["all"] = overall_source[["准确性", "充分性", "可读性"]].mean()

    out = grouped.reindex(GRANULARITY_ORDER).reset_index().rename(columns={"index": "granularity"})
    return out[OUTPUT_COLUMNS]


def collect_input_paths(input_dir: Path, glob_pattern: str, recursive: bool) -> list[Path]:
    if not input_dir.exists() or not input_dir.is_dir():
        raise NotADirectoryError(f"输入目录无效: {input_dir}")

    iterator = input_dir.rglob(glob_pattern) if recursive else input_dir.glob(glob_pattern)
    files = [p for p in iterator if p.is_file() and p.suffix.lower() == ".xlsx"]
    return sorted(files, key=lambda p: str(p).lower())


def main() -> None:
    # 在这里填写输入文件夹与输出参数。
    input_dir = Path(r"")
    input_glob_pattern = "*.xlsx"
    recursive = False
    expected_input_count = 1

    output_path = Path(r"")

    preferred_sheet: Optional[str] = None
    strict = False

    input_paths = collect_input_paths(
        input_dir=input_dir,
        glob_pattern=input_glob_pattern,
        recursive=recursive,
    )
    if len(input_paths) != expected_input_count:
        raise ValueError(
            f"目录 {input_dir} 下匹配到 {len(input_paths)} 个文件，"
            f"期望 {expected_input_count} 个。匹配规则: {input_glob_pattern}"
        )

    dfs = [read_one_result(path, preferred_sheet=preferred_sheet, strict=strict) for path in input_paths]
    result = aggregate_results(dfs)

    output_path.parent.mkdir(parents=True, exist_ok=True)
    result.to_excel(output_path, index=False)
    print(f"合并完成，共 {len(result)} 行，输出文件: {output_path}")


if __name__ == "__main__":
    main()

