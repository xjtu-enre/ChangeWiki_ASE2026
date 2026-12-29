import math
import os
from typing import Dict, List

import pandas as pd

FIELD_ALIASES = {
    "entity_id": ["entity_id", "EntityID", "id"],
    "整体结论": ["整体结论"],
    "变更行为": ["变更行为"],
    "意图目的": ["意图目的"],
    "影响效果": ["影响效果"],
    "关联变更影响": ["关联变更影响", "变更关联影响"],
}

EVAL_FIELDS = ["整体结论", "变更行为", "意图目的", "影响效果", "关联变更影响"]


def normalize_text(x) -> str:
    if x is None:
        return ""
    if isinstance(x, float) and math.isnan(x):
        return ""
    text = str(x).strip()
    if text.lower() == "nan":
        return ""
    return text


def find_column(df: pd.DataFrame, aliases: List[str], logical_name: str) -> str:
    existing = {str(c).strip(): c for c in df.columns}
    for alias in aliases:
        if alias in existing:
            return existing[alias]
    raise KeyError(f"未找到列“{logical_name}”，可接受列名：{aliases}；当前列名：{list(df.columns)}")


def standardize_columns(df: pd.DataFrame) -> pd.DataFrame:
    rename_map: Dict[str, str] = {}
    for logical_name, aliases in FIELD_ALIASES.items():
        col = find_column(df, aliases, logical_name)
        rename_map[col] = logical_name
    out = df.rename(columns=rename_map).copy()
    keep_cols = ["entity_id"] + EVAL_FIELDS
    return out[keep_cols]


def build_duplicate_rows(df: pd.DataFrame, source_name: str):
    grouped_rows = []
    expanded_rows = []
    summary_rows = []

    for field in EVAL_FIELDS:
        work = pd.DataFrame(
            {
                "entity_id": df["entity_id"].map(normalize_text),
                "value": df[field].map(normalize_text),
            }
        )
        work = work[(work["entity_id"] != "") & (work["value"] != "")]

        grouped = work.groupby("value", sort=False)["entity_id"].apply(list)
        duplicates = grouped[grouped.map(len) > 1]

        duplicate_group_count = int(len(duplicates))
        duplicate_entity_count = int(sum(len(ids) for ids in duplicates.values))
        summary_rows.append(
            {
                "source": source_name,
                "field": field,
                "duplicate_group_count": duplicate_group_count,
                "duplicate_entity_count": duplicate_entity_count,
            }
        )

        for dup_text, entity_ids in duplicates.items():
            grouped_rows.append(
                {
                    "source": source_name,
                    "field": field,
                    "duplicate_text": dup_text,
                    "duplicate_count": len(entity_ids),
                    "entity_ids": "|".join(entity_ids),
                }
            )
            for entity_id in entity_ids:
                expanded_rows.append(
                    {
                        "source": source_name,
                        "field": field,
                        "duplicate_text": dup_text,
                        "entity_id": entity_id,
                    }
                )

    return pd.DataFrame(grouped_rows), pd.DataFrame(expanded_rows), pd.DataFrame(summary_rows)


def derive_gt_path(pred_path: str) -> str:
    pred_dir = os.path.dirname(pred_path)
    pred_name = os.path.basename(pred_path)
    suffix = "-实验结果.xlsx"
    if not pred_name.endswith(suffix):
        raise ValueError(
            f"无法从 pred 文件名推导 gt：{pred_name}；期望以 {suffix} 结尾。"
        )
    project_prefix = pred_name[: -len(suffix)]
    return os.path.join(pred_dir, f"{project_prefix}-ground_truth.xlsx")


def derive_output_xlsx_path(pred_path: str) -> str:
    pred_dir = os.path.dirname(pred_path)
    return os.path.join(pred_dir, "重复条目", "duplicate_entity_ids_report.xlsx")


def main(pred_path: str, gt_path: str, output_xlsx: str):
    pred_df = standardize_columns(pd.read_excel(pred_path))
    gt_df = standardize_columns(pd.read_excel(gt_path))

    pred_grouped, pred_expanded, pred_summary = build_duplicate_rows(pred_df, "pred")
    gt_grouped, gt_expanded, gt_summary = build_duplicate_rows(gt_df, "gt")

    grouped_df = pd.concat([pred_grouped, gt_grouped], ignore_index=True)
    expanded_df = pd.concat([pred_expanded, gt_expanded], ignore_index=True)
    summary_df = pd.concat([pred_summary, gt_summary], ignore_index=True)

    output_dir = os.path.dirname(output_xlsx)
    os.makedirs(output_dir, exist_ok=True)

    with pd.ExcelWriter(output_xlsx, engine="openpyxl") as writer:
        summary_df.to_excel(writer, index=False, sheet_name="summary")
        grouped_df.to_excel(writer, index=False, sheet_name="duplicate_groups")
        expanded_df.to_excel(writer, index=False, sheet_name="duplicate_entity_ids")

    csv_base = os.path.splitext(output_xlsx)[0]
    summary_df.to_csv(f"{csv_base}_summary.csv", index=False, encoding="utf-8-sig")
    grouped_df.to_csv(f"{csv_base}_duplicate_groups.csv", index=False, encoding="utf-8-sig")
    expanded_df.to_csv(f"{csv_base}_duplicate_entity_ids.csv", index=False, encoding="utf-8-sig")

    print("重复条目检查完成。")
    print(f"输入: pred={pred_path}")
    print(f"输入: gt={gt_path}")
    print(f"输出Excel: {output_xlsx}")
    print(
        "输出CSV: "
        f"{csv_base}_summary.csv / "
        f"{csv_base}_duplicate_groups.csv / "
        f"{csv_base}_duplicate_entity_ids.csv"
    )
    print("\n各字段重复统计：")
    print(summary_df.to_string(index=False))


def run_batch(pred_paths: List[str], strict_mode: bool = False):
    total = len(pred_paths)
    if total == 0:
        print("未配置任何待处理的 pred 文件。")
        return

    success_count = 0
    failures = []

    for idx, pred_path in enumerate(pred_paths, start=1):
        print(f"\n{'=' * 70}")
        print(f"批处理进度: {idx}/{total}")
        print(f"pred: {pred_path}")
        print(f"{'=' * 70}")

        try:
            gt_path = derive_gt_path(pred_path)
            output_xlsx = derive_output_xlsx_path(pred_path)

            if not os.path.exists(pred_path):
                raise FileNotFoundError(f"pred 文件不存在：{pred_path}")
            if not os.path.exists(gt_path):
                raise FileNotFoundError(f"gt 文件不存在：{gt_path}")

            main(pred_path=pred_path, gt_path=gt_path, output_xlsx=output_xlsx)
            success_count += 1
        except Exception as e:
            failures.append((pred_path, str(e)))
            print(f"[FAILED] {pred_path} -> {e}")
            if strict_mode:
                raise

    print(f"\n批处理结束：成功 {success_count}/{total}，失败 {len(failures)}")
    if failures:
        print("失败详情：")
        for pred_path, err in failures:
            print(f"- {pred_path} | error={err}")


if __name__ == "__main__":
    # 批量入口：按 pred 文件自动推导 gt 与输出路径。
    # 规则：
    # 1) gt:  <项目名>-实验结果.xlsx -> <项目名>-ground_truth.xlsx
    # 2) 输出: <pred同目录>\重复条目\duplicate_entity_ids_report.xlsx
    PRED_PATHS = [
        r"",
    ]
    STRICT_MODE = False  # True: 任一文件失败即中止；False: 跳过失败文件继续处理

    run_batch(
        pred_paths=PRED_PATHS,
        strict_mode=STRICT_MODE,
    )

