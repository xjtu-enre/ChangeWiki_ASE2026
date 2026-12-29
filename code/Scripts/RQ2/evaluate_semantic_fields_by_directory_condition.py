import os
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple

import pandas as pd

from evaluate_semantic_fields import (
    build_bert_scorer,
    build_rouge_scorer,
    compute_bert_scores_batch,
    compute_bleu,
    compute_rouge,
    normalize_text,
)

GROUP_KEY = "变更目录"
EVAL_FIELDS = ["变更点描述", "变更概况", "变更原因", "类型", "影响", "建议"]
DERIVED_EVAL_FIELDS = ["condition"]
SCORE_FIELDS = EVAL_FIELDS + DERIVED_EVAL_FIELDS
MATCHING_RESULT_COLUMNS = [
    "pair_id",
    "group_key",
    "gt_index",
    "pred_index",
    "变更目录_ref",
    "变更目录_pred",
    "目录一致",
    "match_method",
    "match_score",
    "desc_exact_match",
    "desc_similarity",
    "condition_similarity",
    "变更点描述_ref",
    "变更点描述_pred",
    "变更概况_ref",
    "变更概况_pred",
]

FIELD_ALIASES = {
    "变更目录": ["变更目录", "目录", "change_directory", "变更路径"],
    "变更点描述": ["变更点描述", "变更点"],
    "变更概况": ["变更概况"],
    "变更原因": ["变更原因", "原因"],
    "类型": ["类型"],
    "影响": ["影响"],
    "建议": ["建议"],
}


def load_table(path: str) -> pd.DataFrame:
    file_path = Path(path)
    if not file_path.exists():
        raise FileNotFoundError(f"文件不存在: {path}")

    suffix = file_path.suffix.lower()
    if suffix in {".xlsx", ".xls"}:
        return pd.read_excel(file_path)
    if suffix == ".csv":
        for encoding in ("utf-8-sig", "utf-8", "gb18030", "gbk"):
            try:
                return pd.read_csv(file_path, encoding=encoding)
            except UnicodeDecodeError:
                continue
        raise ValueError(f"无法读取 CSV 编码: {path}")

    raise ValueError(f"不支持的文件格式: {path} (仅支持 .xlsx/.xls/.csv)")


def find_column(df: pd.DataFrame, aliases: List[str], logical_name: str) -> str:
    existing = {str(c).strip(): c for c in df.columns}
    for alias in aliases:
        if alias in existing:
            return existing[alias]
    raise KeyError(f"未找到列“{logical_name}”，可接受列名：{aliases}；当前列名：{list(df.columns)}")


def normalize_directory_key(x: Any) -> str:
    text = normalize_text(x)
    text = text.replace("/", "\\")
    while "\\\\" in text:
        text = text.replace("\\\\", "\\")
    return text.strip().strip("\\/").lower()


def standardize_columns_for_directory_mode(df: pd.DataFrame) -> pd.DataFrame:
    rename_map = {}
    required = [GROUP_KEY] + EVAL_FIELDS
    for logical_name in required:
        aliases = FIELD_ALIASES.get(logical_name, [logical_name])
        col = find_column(df, aliases, logical_name)
        rename_map[col] = logical_name

    out = df.rename(columns=rename_map).copy()
    keep_cols = [GROUP_KEY] + EVAL_FIELDS
    out = out[keep_cols]

    for col in keep_cols:
        out[col] = out[col].map(normalize_text)

    out["_group_key"] = out[GROUP_KEY].map(normalize_directory_key)
    out = out[out["_group_key"] != ""].copy()
    return out


def _concat_text_fields(row: pd.Series, fields: List[str], sep: str = "；") -> str:
    parts = []
    for field in fields:
        value = normalize_text(row.get(field, ""))
        if value:
            parts.append(value)
    return sep.join(parts)


def add_derived_eval_fields(df: pd.DataFrame) -> pd.DataFrame:
    out = df.copy()
    out["condition"] = out.apply(lambda r: _concat_text_fields(r, ["变更点描述", "变更概况"]), axis=1)
    out["condition"] = out["condition"].map(normalize_text)
    return out


def _progress(iterable: Iterable, total: int, desc: str):
    try:
        tqdm_auto = __import__("tqdm.auto", fromlist=["tqdm"])
        return tqdm_auto.tqdm(iterable, total=total, desc=desc)
    except Exception:
        return iterable


def _batch_bert_f1_pairs(
    text_pairs: List[Tuple[str, str]],
    bert_scorer: Any,
    bert_batch_size: int,
) -> List[float]:
    if not text_pairs:
        return []

    normalized_pairs = [(normalize_text(a), normalize_text(b)) for a, b in text_pairs]
    dedup_pairs: List[Tuple[str, str]] = list(dict.fromkeys(normalized_pairs))
    pair_to_score: Dict[Tuple[str, str], float] = {}

    bert_scores = compute_bert_scores_batch(dedup_pairs, bert_scorer=bert_scorer, batch_size=bert_batch_size)
    for pair, score_item in zip(dedup_pairs, bert_scores):
        if score_item is None:
            pair_to_score[pair] = 0.0
        else:
            pair_to_score[pair] = float(score_item.get("bert_f1") or 0.0)

    return [pair_to_score[pair] for pair in normalized_pairs]


def _match_group_rows_gt_first(
    pred_group: pd.DataFrame,
    gt_group: pd.DataFrame,
    bert_scorer: Any,
    bert_batch_size: int,
) -> List[Dict[str, Any]]:
    # GT 主导一对一匹配：优先 exact(变更点描述)，否则按语义相似度匹配。
    unmatched_pred = list(range(len(pred_group)))
    out_rows: List[Dict[str, Any]] = []

    for gt_i in range(len(gt_group)):
        gt_row = gt_group.iloc[gt_i]
        if not unmatched_pred:
            out_rows.append(
                {
                    "gt_i": gt_i,
                    "pred_i": None,
                    "match_rule": "same_dir_no_candidate",
                    "desc_exact_match": False,
                    "desc_similarity": 0.0,
                    "condition_similarity": 0.0,
                    "final_score": 0.0,
                }
            )
            continue

        gt_desc = normalize_text(gt_row["变更点描述"])
        exact_candidates = [
            pred_i
            for pred_i in unmatched_pred
            if gt_desc == normalize_text(pred_group.iloc[pred_i]["变更点描述"])
        ]
        pool = exact_candidates if exact_candidates else unmatched_pred

        gt_condition = normalize_text(gt_row["condition"])
        desc_pairs = []
        condition_pairs = []
        for pred_i in pool:
            pred_row = pred_group.iloc[pred_i]
            desc_pairs.append((gt_desc, normalize_text(pred_row["变更点描述"])))
            condition_pairs.append((gt_condition, normalize_text(pred_row["condition"])))

        desc_scores = _batch_bert_f1_pairs(desc_pairs, bert_scorer=bert_scorer, bert_batch_size=bert_batch_size)
        condition_scores = _batch_bert_f1_pairs(condition_pairs, bert_scorer=bert_scorer, bert_batch_size=bert_batch_size)

        best_pred_i: Optional[int] = None
        best_score = -1.0
        best_desc = 0.0
        best_condition = 0.0
        match_rule = ""

        for idx, pred_i in enumerate(pool):
            desc_sim = float(desc_scores[idx])
            condition_sim = float(condition_scores[idx])

            if exact_candidates:
                score = condition_sim
                rule = "exact_desc_then_condition"
            else:
                score = 0.85 * desc_sim + 0.15 * condition_sim
                rule = "desc_semantic_then_condition"

            if score > best_score:
                best_score = score
                best_pred_i = pred_i
                best_desc = desc_sim
                best_condition = condition_sim
                match_rule = rule

        if best_pred_i is None:
            out_rows.append(
                {
                    "gt_i": gt_i,
                    "pred_i": None,
                    "match_rule": "same_dir_no_candidate",
                    "desc_exact_match": False,
                    "desc_similarity": 0.0,
                    "condition_similarity": 0.0,
                    "final_score": 0.0,
                }
            )
            continue

        unmatched_pred.remove(best_pred_i)
        pred_row = pred_group.iloc[best_pred_i]
        out_rows.append(
            {
                "gt_i": gt_i,
                "pred_i": int(best_pred_i),
                "match_rule": match_rule,
                "desc_exact_match": bool(gt_desc == normalize_text(pred_row["变更点描述"])),
                "desc_similarity": round(best_desc, 6),
                "condition_similarity": round(best_condition, 6),
                "final_score": round(float(best_score), 6),
            }
        )

    return out_rows


def _row_to_pair(
    pair_id: int,
    group_key: str,
    pred_row: Optional[pd.Series],
    ref_row: Optional[pd.Series],
    match_score: Optional[float],
    match_method: str,
    gt_index: Optional[int] = None,
    pred_index: Optional[int] = None,
    desc_exact_match: Optional[bool] = None,
    desc_similarity: Optional[float] = None,
    condition_similarity: Optional[float] = None,
    directory_equal: Optional[bool] = None,
) -> Dict[str, Any]:
    out = {
        "pair_id": pair_id,
        "group_key": group_key,
        "gt_index": gt_index,
        "pred_index": pred_index,
        "变更目录_pred": normalize_text(pred_row[GROUP_KEY]) if pred_row is not None else "",
        "变更目录_ref": normalize_text(ref_row[GROUP_KEY]) if ref_row is not None else "",
        "match_score": match_score,
        "match_method": match_method,
        "目录一致": directory_equal,
        "desc_exact_match": desc_exact_match,
        "desc_similarity": desc_similarity,
        "condition_similarity": condition_similarity,
    }

    for field in SCORE_FIELDS:
        out[f"{field}_pred"] = normalize_text(pred_row[field]) if pred_row is not None else ""
        out[f"{field}_ref"] = normalize_text(ref_row[field]) if ref_row is not None else ""

    return out


def align_by_change_directory(
    pred_df: pd.DataFrame,
    gt_df: pd.DataFrame,
    bert_scorer: Any,
    bert_batch_size: int,
    include_unshared_dirs: bool,
) -> pd.DataFrame:
    pred_groups = {k: v.reset_index(drop=True) for k, v in pred_df.groupby("_group_key", sort=False)}
    gt_groups = {k: v.reset_index(drop=True) for k, v in gt_df.groupby("_group_key", sort=False)}

    # 与目录版本保持一致：按 GT 目录顺序匹配，忽略预测中额外目录。
    all_keys = list(gt_groups.keys())

    rows: List[Dict[str, Any]] = []
    pair_id = 1

    for key in _progress(all_keys, total=len(all_keys), desc="[Align] match within directory"):
        pred_group = pred_groups.get(key, pd.DataFrame(columns=pred_df.columns))
        gt_group = gt_groups.get(key, pd.DataFrame(columns=gt_df.columns))

        if len(gt_group) == 0:
            continue

        matched_rows = _match_group_rows_gt_first(
            pred_group=pred_group,
            gt_group=gt_group,
            bert_scorer=bert_scorer,
            bert_batch_size=bert_batch_size,
        )

        for item in matched_rows:
            gt_i = int(item["gt_i"])
            pred_i = item["pred_i"]
            ref_row = gt_group.iloc[gt_i]
            pred_row = pred_group.iloc[int(pred_i)] if pred_i is not None else None

            rows.append(
                _row_to_pair(
                    pair_id=pair_id,
                    group_key=key,
                    pred_row=pred_row,
                    ref_row=ref_row,
                    match_score=float(item["final_score"]),
                    match_method=str(item["match_rule"]),
                    gt_index=gt_i,
                    pred_index=int(pred_i) if pred_i is not None else None,
                    desc_exact_match=bool(item["desc_exact_match"]),
                    desc_similarity=float(item["desc_similarity"]),
                    condition_similarity=float(item["condition_similarity"]),
                    directory_equal=(
                        normalize_directory_key(ref_row[GROUP_KEY]) == normalize_directory_key(pred_row[GROUP_KEY])
                        if pred_row is not None
                        else True
                    ),
                )
            )
            pair_id += 1

    aligned_df = pd.DataFrame(rows)
    if aligned_df.empty:
        raise ValueError("按“变更目录”对齐后无样本，请检查两表目录值。")
    return aligned_df


def build_directory_count_mismatch_df(
    pred_df: pd.DataFrame,
    gt_df: pd.DataFrame,
    include_unshared_dirs: bool,
) -> pd.DataFrame:
    pred_counts = pred_df.groupby("_group_key", dropna=False).size().to_dict()
    gt_counts = gt_df.groupby("_group_key", dropna=False).size().to_dict()

    pred_name_samples = (
        pred_df.groupby("_group_key", dropna=False)[GROUP_KEY].first().to_dict()
    )
    gt_name_samples = (
        gt_df.groupby("_group_key", dropna=False)[GROUP_KEY].first().to_dict()
    )

    # 仅统计 GT 中存在的目录，预测侧额外目录在评估中会被忽略。
    all_keys = list(dict.fromkeys(gt_df["_group_key"].tolist()))

    rows: List[Dict[str, Any]] = []
    for key in all_keys:
        pred_count = int(pred_counts.get(key, 0))
        gt_count = int(gt_counts.get(key, 0))
        if pred_count == gt_count:
            continue

        mismatch_type = "pred_more" if pred_count > gt_count else "gt_more"

        rows.append(
            {
                "group_key": key,
                "变更目录_pred_sample": normalize_text(pred_name_samples.get(key, "")),
                "变更目录_gt_sample": normalize_text(gt_name_samples.get(key, "")),
                "pred_count": pred_count,
                "gt_count": gt_count,
                "count_diff": pred_count - gt_count,
                "abs_count_diff": abs(pred_count - gt_count),
                "mismatch_type": mismatch_type,
            }
        )

    mismatch_df = pd.DataFrame(rows)
    if mismatch_df.empty:
        return pd.DataFrame(
            columns=[
                "group_key",
                "变更目录_pred_sample",
                "变更目录_gt_sample",
                "pred_count",
                "gt_count",
                "count_diff",
                "abs_count_diff",
                "mismatch_type",
            ]
        )

    return mismatch_df.sort_values(
        by=["abs_count_diff", "group_key"], ascending=[False, True]
    ).reset_index(drop=True)


def evaluate_field(
    aligned_df: pd.DataFrame,
    field: str,
    token_mode: str,
    bert_scorer: Any,
    bert_batch_size: int,
) -> Tuple[Dict[str, Any], pd.DataFrame]:
    rouge_scorer_tuple = build_rouge_scorer(token_mode)
    detail_rows = []
    bert_pairs = []

    for _, row in aligned_df.iterrows():
        pred = normalize_text(row[f"{field}_pred"])
        ref = normalize_text(row[f"{field}_ref"])
        bert_pairs.append((pred, ref))

    bert_scores = compute_bert_scores_batch(bert_pairs, bert_scorer=bert_scorer, batch_size=bert_batch_size)

    for i, (_, row) in enumerate(aligned_df.iterrows()):
        pred = normalize_text(row[f"{field}_pred"])
        ref = normalize_text(row[f"{field}_ref"])

        both_empty = pred == "" and ref == ""
        if both_empty:
            bleu = rouge1 = rouge2 = rougeL = None
            bert_p = bert_r = bert_f1 = None
            status = "skip_both_empty"
        else:
            bleu = compute_bleu(pred, ref, token_mode=token_mode)
            rouge_scores = compute_rouge(pred, ref, rouge_scorer_tuple)
            rouge1 = rouge_scores["rouge1"]
            rouge2 = rouge_scores["rouge2"]
            rougeL = rouge_scores["rougeL"]

            bert_item = bert_scores[i]
            if bert_item is None:
                bert_p = bert_r = bert_f1 = None
            else:
                bert_p = bert_item["bert_p"]
                bert_r = bert_item["bert_r"]
                bert_f1 = bert_item["bert_f1"]
            status = "ok" if pred and ref else "one_side_empty_zero"

        detail_rows.append(
            {
                "pair_id": row["pair_id"],
                "group_key": row["group_key"],
                "match_score": row["match_score"],
                "field": field,
                "pred": pred,
                "ref": ref,
                "status": status,
                "BLEU": bleu,
                "ROUGE-1": rouge1,
                "ROUGE-2": rouge2,
                "ROUGE-L": rougeL,
                "BERTScore-P": bert_p,
                "BERTScore-R": bert_r,
                "BERTScore-F1": bert_f1,
            }
        )

    detail_df = pd.DataFrame(detail_rows)
    valid_df = detail_df[detail_df["status"] != "skip_both_empty"].copy()

    count_skip_both_empty = sum(1 for s in detail_df["status"].tolist() if s == "skip_both_empty")
    count_one_side_empty_zero = sum(1 for s in detail_df["status"].tolist() if s == "one_side_empty_zero")

    summary = {
        "field": field,
        "count_total": len(detail_df),
        "count_valid": len(valid_df),
        "count_skip_both_empty": int(count_skip_both_empty),
        "count_one_side_empty_zero": int(count_one_side_empty_zero),
        "BLEU": valid_df["BLEU"].mean() if not valid_df.empty else None,
        "ROUGE-1": valid_df["ROUGE-1"].mean() if not valid_df.empty else None,
        "ROUGE-2": valid_df["ROUGE-2"].mean() if not valid_df.empty else None,
        "ROUGE-L": valid_df["ROUGE-L"].mean() if not valid_df.empty else None,
        "BERTScore-P": valid_df["BERTScore-P"].mean() if not valid_df.empty else None,
        "BERTScore-R": valid_df["BERTScore-R"].mean() if not valid_df.empty else None,
        "BERTScore-F1": valid_df["BERTScore-F1"].mean() if not valid_df.empty else None,
    }
    return summary, detail_df


def evaluate_all(
    pred_path: str,
    gt_path: str,
    output_path: str,
    token_mode: str = "jieba",
    bert_model: str = "bert-base-chinese",
    bert_batch_size: int = 16,
    include_unshared_dirs: bool = True,
):
    pred_df = load_table(pred_path)
    gt_df = load_table(gt_path)

    pred_df = standardize_columns_for_directory_mode(pred_df)
    gt_df = standardize_columns_for_directory_mode(gt_df)

    pred_df = add_derived_eval_fields(pred_df)
    gt_df = add_derived_eval_fields(gt_df)

    bert_scorer = build_bert_scorer(bert_model)

    aligned_df = align_by_change_directory(
        pred_df=pred_df,
        gt_df=gt_df,
        bert_scorer=bert_scorer,
        bert_batch_size=bert_batch_size,
        include_unshared_dirs=include_unshared_dirs,
    )
    directory_count_mismatch_df = build_directory_count_mismatch_df(
        pred_df=pred_df,
        gt_df=gt_df,
        include_unshared_dirs=include_unshared_dirs,
    )

    summary_rows = []
    detail_dfs = []
    for field in _progress(SCORE_FIELDS, total=len(SCORE_FIELDS), desc="[Eval] fields"):
        summary, detail_df = evaluate_field(
            aligned_df=aligned_df,
            field=field,
            token_mode=token_mode,
            bert_scorer=bert_scorer,
            bert_batch_size=bert_batch_size,
        )
        summary_rows.append(summary)
        detail_dfs.append(detail_df)

    summary_df = pd.DataFrame(summary_rows)
    details_df = pd.concat(detail_dfs, ignore_index=True)
    matching_results_df = aligned_df.reindex(columns=MATCHING_RESULT_COLUMNS)

    with pd.ExcelWriter(output_path, engine="openpyxl") as writer:
        summary_df.to_excel(writer, index=False, sheet_name="summary")
        details_df.to_excel(writer, index=False, sheet_name="details")
        aligned_df.to_excel(writer, index=False, sheet_name="aligned_pairs")
        matching_results_df.to_excel(writer, index=False, sheet_name="matching_results")
        directory_count_mismatch_df.to_excel(
            writer, index=False, sheet_name="directory_count_mismatch"
        )

    csv_base = os.path.splitext(output_path)[0]
    summary_df.to_csv(f"{csv_base}_summary.csv", index=False, encoding="utf-8-sig")
    details_df.to_csv(f"{csv_base}_details.csv", index=False, encoding="utf-8-sig")
    aligned_df.to_csv(f"{csv_base}_aligned_pairs.csv", index=False, encoding="utf-8-sig")
    matching_results_df.to_csv(f"{csv_base}_matching_results.csv", index=False, encoding="utf-8-sig")
    directory_count_mismatch_df.to_csv(
        f"{csv_base}_directory_count_mismatch.csv", index=False, encoding="utf-8-sig"
    )

    print("评估完成。")
    print(f"对齐样本数: {len(aligned_df)}")
    print(f"目录行数不一致数: {len(directory_count_mismatch_df)}")
    print(f"Excel 输出: {output_path}")
    print(
        "CSV 输出: "
        f"{csv_base}_summary.csv / "
        f"{csv_base}_details.csv / "
        f"{csv_base}_aligned_pairs.csv / "
        f"{csv_base}_matching_results.csv / "
        f"{csv_base}_directory_count_mismatch.csv"
    )


def evaluate_many(
    pred_paths,
    gt_path: str,
    output_root_dir: str,
    token_mode: str = "jieba",
    bert_model: str = "bert-base-chinese",
    bert_batch_size: int = 16,
    include_unshared_dirs: bool = True,
    output_filename: str = "RQ1-evaluation_result.xlsx",
    expand_pred_dirs: bool = True,
    recursive_scan: bool = False,
):
    if isinstance(pred_paths, (str, Path)):
        raw_inputs = [str(pred_paths)]
    else:
        raw_inputs = [str(p) for p in pred_paths]

    if not raw_inputs:
        raise ValueError("pred_paths 为空，请至少提供一个预测文件路径或目录路径。")

    pred_list = []
    for raw in raw_inputs:
        candidate = Path(raw)
        if candidate.is_dir():
            if not expand_pred_dirs:
                raise ValueError(
                    "pred_paths 中包含目录，但 expand_pred_dirs=False。"
                    f" 请开启 expand_pred_dirs 后重试：{raw}"
                )

            if recursive_scan:
                matched = sorted(
                    p
                    for p in candidate.rglob("*")
                    if p.is_file() and p.suffix.lower() in {".csv", ".xlsx", ".xls"}
                )
            else:
                matched = sorted(
                    p
                    for p in candidate.glob("*")
                    if p.is_file() and p.suffix.lower() in {".csv", ".xlsx", ".xls"}
                )

            if not matched:
                raise ValueError(
                    f"目录中未找到表格文件(.csv/.xlsx/.xls): {raw}"
                    f" (recursive_scan={recursive_scan})"
                )
            pred_list.extend(str(p) for p in matched)
        else:
            pred_list.append(str(candidate))

    pred_list = list(dict.fromkeys(pred_list))

    root = Path(output_root_dir)
    root.mkdir(parents=True, exist_ok=True)

    used_subdirs = set()
    for i, pred_path in enumerate(pred_list, start=1):
        pred_file = Path(pred_path)
        if not pred_file.exists():
            raise FileNotFoundError(f"预测文件不存在: {pred_path}")

        base_name = pred_file.stem or f"pred_{i}"
        subdir_name = base_name
        suffix = 2
        while subdir_name in used_subdirs:
            subdir_name = f"{base_name}_{suffix}"
            suffix += 1
        used_subdirs.add(subdir_name)

        output_dir = root / subdir_name
        output_dir.mkdir(parents=True, exist_ok=True)
        output_path = output_dir / output_filename

        print(f"\n[INFO] ({i}/{len(pred_list)}) 开始评估: {pred_path}")
        print(f"[INFO] 输出目录: {output_dir}")

        evaluate_all(
            pred_path=str(pred_file),
            gt_path=gt_path,
            output_path=str(output_path),
            token_mode=token_mode,
            bert_model=bert_model,
            bert_batch_size=bert_batch_size,
            include_unshared_dirs=include_unshared_dirs,
        )


def main():
    # 直接在这里修改参数，便于在 IDE 中右键运行。
    PRED_PATH = r""
    GT_PATH = r""
    OUTPUT_ROOT_DIR = r""
    OUTPUT_FILENAME = ""

    TOKEN_MODE = "jieba"  # 可选: "jieba" 或 "char"
    BERT_MODEL = "bert-base-chinese"
    BERT_BATCH_SIZE = 16
    INCLUDE_UNSHARED_DIRS = True
    EXPAND_PRED_DIRS = True
    RECURSIVE_SCAN = False

    print("[INFO] 当前评估参数：")
    print(f"[INFO] pred_input={PRED_PATH} (可为单文件或目录；目录模式自动扫描 .csv/.xlsx/.xls)")
    print(f"[INFO] gt_path={GT_PATH}")
    print(f"[INFO] output_root_dir={OUTPUT_ROOT_DIR}")
    print(f"[INFO] output_filename={OUTPUT_FILENAME}")
    print(f"[INFO] token_mode={TOKEN_MODE}")
    print(f"[INFO] bert_model={BERT_MODEL}")
    print(f"[INFO] bert_batch_size={BERT_BATCH_SIZE}")
    print(f"[INFO] include_unshared_dirs={INCLUDE_UNSHARED_DIRS}")
    print(f"[INFO] expand_pred_dirs={EXPAND_PRED_DIRS}")
    print(f"[INFO] recursive_scan={RECURSIVE_SCAN}")

    evaluate_many(
        pred_paths=PRED_PATH,
        gt_path=GT_PATH,
        output_root_dir=OUTPUT_ROOT_DIR,
        token_mode=TOKEN_MODE,
        bert_model=BERT_MODEL,
        bert_batch_size=BERT_BATCH_SIZE,
        include_unshared_dirs=INCLUDE_UNSHARED_DIRS,
        output_filename=OUTPUT_FILENAME,
        expand_pred_dirs=EXPAND_PRED_DIRS,
        recursive_scan=RECURSIVE_SCAN,
    )


if __name__ == "__main__":
    main()

