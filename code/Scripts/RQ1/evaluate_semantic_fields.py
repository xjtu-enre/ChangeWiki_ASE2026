import math
import os
import re
from pathlib import Path
from typing import Any, Dict, List, Tuple

import pandas as pd
from nltk.translate.bleu_score import SmoothingFunction, sentence_bleu

# Optional heavy dependencies are imported lazily with clearer error messages.

FIELD_ALIASES = {
    "entity_id": ["entity_id", "EntityID", "id"],
    "granularity": ["granularity", "Granularity", "粒度", "实体粒度"],
    "整体结论": ["整体结论"],
    "变更行为": ["变更行为"],
    "意图目的": ["意图目的"],
    "影响效果": ["影响效果"],
    "关联变更影响": ["关联变更影响", "变更关联影响"],
}

GRANULARITY_ALIASES = {
    "entity_id": ["entity_id", "EntityID", "id"],
    "granularity": ["granularity", "Granularity", "粒度", "实体粒度"],
}

EVAL_FIELDS = ["整体结论", "变更行为", "意图目的", "影响效果", "关联变更影响"]

CATEGORY_FILE = "File"
CATEGORY_CLASS = "calss/ClassDeclaration"
CATEGORY_FUNCTION = "Function/FunctionDeclaration"
CATEGORY_ALL = "all"

ENTITY_CATEGORY_LABELS = [CATEGORY_FILE, CATEGORY_CLASS, CATEGORY_FUNCTION]


def infer_entity_category(entity_id: str) -> str:
    """
    根据 entity_id 识别实体类别，尽量归并到三类：
    - File
    - Class, ClassDeclaration
    - Function, FunctionDeclaration
    未命中规则时返回 "Unknown"，便于后续排查。
    """
    text = normalize_text(entity_id).lower()
    if not text:
        return "Unknown"

    # 优先识别更具体的声明类型
    if (
        "classdeclaration" in text
        or re.search(r"(^|[\\/:#._\-])class($|[\\/:#._\-])", text)
    ):
        return CATEGORY_CLASS

    if (
        "functiondeclaration" in text
        or "methoddeclaration" in text
        or re.search(r"(^|[\\/:#._\-])(function|method)($|[\\/:#._\-])", text)
    ):
        return CATEGORY_FUNCTION

    if re.search(r"(^|[\\/:#._\-])file($|[\\/:#._\-])", text):
        return CATEGORY_FILE

    return "Unknown"


def normalize_granularity_category(granularity: str) -> str:
    """将 granularity 文本归并到统一三类标签。"""
    text = normalize_text(granularity).lower()
    if not text:
        return "Unknown"

    compact = re.sub(r"[\s_\-]+", "", text)

    if "classdeclaration" in compact or compact == "class" or compact.endswith("class"):
        return CATEGORY_CLASS
    if (
        "functiondeclaration" in compact
        or "methoddeclaration" in compact
        or compact == "function"
        or compact.endswith("function")
        or compact == "method"
        or compact.endswith("method")
    ):
        return CATEGORY_FUNCTION
    if compact == "file" or compact.endswith("file"):
        return CATEGORY_FILE

    if compact == "all":
        return CATEGORY_ALL

    if "class" in text:
        return CATEGORY_CLASS
    if "function" in text or "method" in text:
        return CATEGORY_FUNCTION
    if "file" in text:
        return CATEGORY_FILE

    return "Unknown"


def build_summary_from_detail(detail_df: pd.DataFrame, group_cols: List[str]) -> pd.DataFrame:
    rows = []
    grouped = detail_df.groupby(group_cols, dropna=False, sort=False)

    for keys, group in grouped:
        if not isinstance(keys, tuple):
            keys = (keys,)
        row = {col: key for col, key in zip(group_cols, keys)}

        valid_df = group[group["status"] != "skip_both_empty"]
        row.update(
            {
                "count_total": len(group),
                "count_valid": len(valid_df),
                "count_skip_both_empty": int((group["status"] == "skip_both_empty").sum()),
                "count_one_side_empty_zero": int((group["status"] == "one_side_empty_zero").sum()),
                "BLEU": valid_df["BLEU"].mean() if not valid_df.empty else None,
                "ROUGE-1": valid_df["ROUGE-1"].mean() if not valid_df.empty else None,
                "ROUGE-2": valid_df["ROUGE-2"].mean() if not valid_df.empty else None,
                "ROUGE-L": valid_df["ROUGE-L"].mean() if not valid_df.empty else None,
                "BERTScore-P": valid_df["BERTScore-P"].mean() if not valid_df.empty else None,
                "BERTScore-R": valid_df["BERTScore-R"].mean() if not valid_df.empty else None,
                "BERTScore-F1": valid_df["BERTScore-F1"].mean() if not valid_df.empty else None,
            }
        )
        rows.append(row)

    return pd.DataFrame(rows)


def require_package(import_name: str, install_hint: str):
    try:
        module = __import__(import_name, fromlist=["*"])
        return module
    except Exception as e:
        raise ImportError(
            f"缺少依赖包: {import_name}。请先安装：{install_hint}\n原始错误: {e}"
        ) from e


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
    rename_map = {}
    required_fields = ["entity_id"] + EVAL_FIELDS
    for logical_name in required_fields:
        aliases = FIELD_ALIASES[logical_name]
        col = find_column(df, aliases, logical_name)
        rename_map[col] = logical_name

    for alias in FIELD_ALIASES["granularity"]:
        if alias in df.columns:
            rename_map[alias] = "granularity"
            break

    out = df.rename(columns=rename_map).copy()
    keep_cols = ["entity_id"] + (["granularity"] if "granularity" in out.columns else []) + EVAL_FIELDS
    return out[keep_cols]


def check_unique_entity_id(df: pd.DataFrame, table_name: str):
    duplicated = df[df["entity_id"].duplicated(keep=False)].sort_values("entity_id")
    if not duplicated.empty:
        dup_ids = duplicated["entity_id"].astype(str).tolist()
        preview = ", ".join(dup_ids[:20])
        raise ValueError(
            f"{table_name} 中 entity_id 不唯一。重复示例：{preview}"
        )


def tokenize_zh(text: str, mode: str = "jieba") -> List[str]:
    text = normalize_text(text)
    if not text:
        return []
    if mode == "char":
        return [ch for ch in text if not ch.isspace()]
    jieba = require_package("jieba", "pip install jieba")
    return [tok.strip() for tok in jieba.cut(text) if tok.strip()]


def compute_bleu(pred: str, ref: str, token_mode: str = "jieba") -> float:
    pred_tokens = tokenize_zh(pred, token_mode)
    ref_tokens = tokenize_zh(ref, token_mode)
    if not pred_tokens or not ref_tokens:
        return 0.0
    smoothie = SmoothingFunction().method1
    return float(sentence_bleu([ref_tokens], pred_tokens, smoothing_function=smoothie))


def build_rouge_scorer(token_mode: str = "jieba"):
    scoring = require_package(
        "rouge_score.rouge_scorer", "pip install rouge-score jieba"
    )

    class WhitespaceTokenizer:
        # We pre-tokenize Chinese text and join by spaces, so ROUGE should split on spaces only.
        def tokenize(self, text: str):
            return text.split()

    return (
        scoring.RougeScorer(
            ["rouge1", "rouge2", "rougeL"],
            use_stemmer=False,
            tokenizer=WhitespaceTokenizer(),
        ),
        token_mode,
    )


def compute_rouge(pred: str, ref: str, rouge_scorer_tuple) -> Dict[str, float]:
    scorer, token_mode = rouge_scorer_tuple
    pred_tokens = tokenize_zh(pred, token_mode)
    ref_tokens = tokenize_zh(ref, token_mode)
    if not pred_tokens or not ref_tokens:
        return {"rouge1": 0.0, "rouge2": 0.0, "rougeL": 0.0}
    # rouge-score 按空格分词，因此这里先分词再 join
    pred_joined = " ".join(pred_tokens)
    ref_joined = " ".join(ref_tokens)
    scores = scorer.score(ref_joined, pred_joined)
    return {
        "rouge1": float(scores["rouge1"].fmeasure),
        "rouge2": float(scores["rouge2"].fmeasure),
        "rougeL": float(scores["rougeL"].fmeasure),
    }


def build_bert_scorer(model_type: str):
    bert_score = require_package(
        "bert_score",
        "pip install bert-score transformers torch sentencepiece",
    )
    torch = require_package("torch", "pip install torch")

    device = "cuda" if torch.cuda.is_available() else "cpu"
    if device == "cuda":
        gpu_name = torch.cuda.get_device_name(0)
        print(f"[DEBUG] BERTScore device: GPU ({gpu_name})")
    else:
        print("[DEBUG] BERTScore device: CPU")
    print(f"[DEBUG] BERTScore model: {model_type}")

    scorer = bert_score.BERTScorer(
        model_type=model_type,
        lang="zh",
        device=device,
        rescale_with_baseline=False,
    )
    return scorer


def compute_bert_scores_batch(pairs: List[Tuple[str, str]], bert_scorer: Any, batch_size: int):
    """
    返回与 pairs 等长的列表，每个元素是 {bert_p, bert_r, bert_f1}
    规则：
    - pred/ref 都为空：返回 None，后续聚合时跳过
    - 一边为空：直接记 0
    - 两边都非空：调用 BERTScore
    """
    print(f"[DEBUG] BERTScore batch_size: {batch_size}")

    results: List[Dict[str, float]] = [None] * len(pairs)
    valid_indices = []
    cands = []
    refs = []

    for idx, (pred, ref) in enumerate(pairs):
        pred = normalize_text(pred)
        ref = normalize_text(ref)
        if not pred and not ref:
            results[idx] = None
        elif not pred or not ref:
            results[idx] = {"bert_p": 0.0, "bert_r": 0.0, "bert_f1": 0.0}
        else:
            valid_indices.append(idx)
            cands.append(pred)
            refs.append(ref)

    if valid_indices:
        print(f"[DEBUG] BERTScore valid pairs: {len(valid_indices)} / {len(pairs)}")
        P, R, F1 = bert_scorer.score(
            cands,
            refs,
            batch_size=batch_size,
            verbose=True,
        )
        for local_i, global_i in enumerate(valid_indices):
            results[global_i] = {
                "bert_p": float(P[local_i].item()),
                "bert_r": float(R[local_i].item()),
                "bert_f1": float(F1[local_i].item()),
            }
    else:
        print("[DEBUG] BERTScore skipped: no non-empty pred/ref pairs in this field")

    return results


def evaluate_field(aligned_df: pd.DataFrame, field: str, token_mode: str, bert_scorer: Any, bert_batch_size: int):
    rouge_scorer_tuple = build_rouge_scorer(token_mode)
    detail_rows = []
    bert_pairs = []

    for _, row in aligned_df.iterrows():
        pred = normalize_text(row[f"{field}_pred"])
        ref = normalize_text(row[f"{field}_ref"])
        bert_pairs.append((pred, ref))

    unique_pred_sentences = {pred for pred, _ in bert_pairs if pred}
    unique_ref_sentences = {ref for _, ref in bert_pairs if ref}
    unique_all_sentences = unique_pred_sentences | unique_ref_sentences
    print(
        f"[DEBUG] 字段「{field}」唯一句子数: "
        f"pred={len(unique_pred_sentences)}, ref={len(unique_ref_sentences)}, all={len(unique_all_sentences)}"
    )

    bert_scores = compute_bert_scores_batch(bert_pairs, bert_scorer=bert_scorer, batch_size=bert_batch_size)

    for i, (_, row) in enumerate(aligned_df.iterrows()):
        entity_id = row["entity_id"]
        entity_category = normalize_text(row.get("entity_category", "")) or infer_entity_category(entity_id)
        pred = normalize_text(row[f"{field}_pred"])
        ref = normalize_text(row[f"{field}_ref"])

        both_empty = (pred == "" and ref == "")
        if both_empty:
            bleu = None
            rouge1 = None
            rouge2 = None
            rougeL = None
            bert_p = None
            bert_r = None
            bert_f1 = None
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
                "entity_id": entity_id,
                "granularity": entity_category,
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
    summary = build_summary_from_detail(detail_df, group_cols=["field"]).iloc[0].to_dict()

    return summary, detail_df


def evaluate_all(
    pred_path: str,
    gt_path: str,
    output_path: str,
    token_mode: str = "jieba",
    bert_model: str = "bert-base-chinese",
    bert_batch_size: int = 16,
):
    pred_df = pd.read_excel(pred_path)
    gt_df = pd.read_excel(gt_path)

    pred_df = standardize_columns(pred_df)
    gt_df = standardize_columns(gt_df)

    pred_df["entity_id"] = pred_df["entity_id"].map(lambda x: normalize_text(x))
    gt_df["entity_id"] = gt_df["entity_id"].map(lambda x: normalize_text(x))

    check_unique_entity_id(pred_df, "实验结果表")
    check_unique_entity_id(gt_df, "ground truth 表")

    aligned_df = pd.merge(
        pred_df,
        gt_df,
        on="entity_id",
        how="inner",
        suffixes=("_pred", "_ref"),
    )

    if aligned_df.empty:
        raise ValueError("按 entity_id 对齐后没有任何重合样本，请检查两个表中的 entity_id。")

    if "granularity_pred" in aligned_df.columns or "granularity_ref" in aligned_df.columns:
        aligned_df["entity_category"] = aligned_df.apply(
            lambda r: normalize_text(r.get("granularity_pred", ""))
            or normalize_text(r.get("granularity_ref", ""))
            or infer_entity_category(r["entity_id"]),
            axis=1,
        )
    elif "granularity" in aligned_df.columns:
        aligned_df["entity_category"] = aligned_df.apply(
            lambda r: normalize_text(r.get("granularity", "")) or infer_entity_category(r["entity_id"]),
            axis=1,
        )
    else:
        aligned_df["entity_category"] = aligned_df["entity_id"].map(infer_entity_category)

    bert_scorer = build_bert_scorer(bert_model)

    detail_dfs = []

    for field in EVAL_FIELDS:
        _, detail_df = evaluate_field(
            aligned_df=aligned_df,
            field=field,
            token_mode=token_mode,
            bert_scorer=bert_scorer,
            bert_batch_size=bert_batch_size,
        )
        detail_dfs.append(detail_df)

    detail_df = pd.concat(detail_dfs, ignore_index=True)
    detail_df["granularity"] = detail_df["granularity"].map(normalize_granularity_category)

    summary_by_granularity_field_df = build_summary_from_detail(
        detail_df,
        group_cols=["granularity", "field"],
    )
    summary_all_df = build_summary_from_detail(detail_df, group_cols=["field"])
    summary_all_df.insert(0, "granularity", CATEGORY_ALL)

    summary_df = pd.concat([summary_by_granularity_field_df, summary_all_df], ignore_index=True)

    requested_pairs = [
        (g, f)
        for g in (ENTITY_CATEGORY_LABELS + [CATEGORY_ALL])
        for f in EVAL_FIELDS
    ]
    requested_df = pd.DataFrame(requested_pairs, columns=["granularity", "field"])
    summary_df = requested_df.merge(summary_df, on=["granularity", "field"], how="left")

    count_cols = [
        "count_total",
        "count_valid",
        "count_skip_both_empty",
        "count_one_side_empty_zero",
    ]
    for col in count_cols:
        summary_df[col] = summary_df[col].fillna(0).astype(int)

    category_order = {name: i for i, name in enumerate(ENTITY_CATEGORY_LABELS + [CATEGORY_ALL])}
    field_order = {name: i for i, name in enumerate(EVAL_FIELDS)}
    summary_df = summary_df.sort_values(
        by=["granularity", "field"],
        key=lambda s: s.map(
            lambda x: category_order.get(x, len(category_order))
            if s.name == "granularity"
            else field_order.get(x, len(field_order))
        ),
    ).reset_index(drop=True)

    # 额外输出一张对齐表，便于人工检查
    aligned_export = aligned_df.copy()

    with pd.ExcelWriter(output_path, engine="openpyxl") as writer:
        summary_df.to_excel(writer, index=False, sheet_name="summary")
        detail_df.to_excel(writer, index=False, sheet_name="details")
        aligned_export.to_excel(writer, index=False, sheet_name="aligned_pairs")

    csv_base = os.path.splitext(output_path)[0]
    summary_df.to_csv(f"{csv_base}_summary.csv", index=False, encoding="utf-8-sig")
    detail_df.to_csv(f"{csv_base}_details.csv", index=False, encoding="utf-8-sig")
    aligned_export.to_csv(f"{csv_base}_aligned_pairs.csv", index=False, encoding="utf-8-sig")

    print("评估完成。")
    print(f"对齐样本数: {len(aligned_df)}")
    print(f"Excel 输出: {output_path}")
    print(
        "CSV 输出: "
        f"{csv_base}_summary.csv / "
        f"{csv_base}_details.csv / "
        f"{csv_base}_aligned_pairs.csv"
    )
    print("\n按粒度+字段平均结果：")
    print(summary_df.to_string(index=False))


def evaluate_many(
    pred_paths,
    gt_path: str,
    output_root_dir: str,
    token_mode: str = "jieba",
    bert_model: str = "bert-base-chinese",
    bert_batch_size: int = 16,
    output_filename: str = "RQ1-evaluation_result.xlsx",
    expand_pred_dirs: bool = False,
    recursive_scan: bool = False,
):
    """
    批量评估多个预测文件：
    - 每个预测文件在 output_root_dir 下创建同名子目录
    - 每个子目录内输出 1 个 Excel + 3 个 CSV
    """
    if isinstance(pred_paths, (str, Path)):
        raw_inputs = [str(pred_paths)]
    else:
        raw_inputs = [str(p) for p in pred_paths]

    if not raw_inputs:
        raise ValueError("pred_paths 为空，请至少提供一个预测文件路径。")

    pred_list = []
    for raw in raw_inputs:
        candidate = Path(raw)

        if candidate.is_dir():
            if not expand_pred_dirs:
                raise ValueError(
                    "pred_paths 中包含目录，但 expand_pred_dirs=False。"
                    f" 请开启 expand_pred_dirs 后重试：{raw}"
                )

            pattern = "**/*.xlsx" if recursive_scan else "*.xlsx"
            matched = sorted(p for p in candidate.glob(pattern) if p.is_file())
            if not matched:
                raise ValueError(
                    f"目录中未找到 .xlsx 文件: {raw}"
                    f" (recursive_scan={recursive_scan})"
                )
            pred_list.extend(str(p) for p in matched)
        else:
            pred_list.append(str(candidate))

    # 保持顺序去重，避免重复评估同一文件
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
        )


if __name__ == "__main__":
    # 直接在这里修改参数，便于在 PyCharm 中右键运行。
    PRED_PATHS = []
    GT_PATH = r""
    OUTPUT_ROOT_DIR = r""
    TOKEN_MODE = "jieba"  # 可选: "jieba" 或 "char"
    BERT_MODEL = "bert-base-chinese"
    BERT_BATCH_SIZE = 16
    EXPAND_PRED_DIRS = True
    RECURSIVE_SCAN = False

    evaluate_many(
        pred_paths=PRED_PATHS,
        gt_path=GT_PATH,
        output_root_dir=OUTPUT_ROOT_DIR,
        token_mode=TOKEN_MODE,
        bert_model=BERT_MODEL,
        bert_batch_size=BERT_BATCH_SIZE,
        expand_pred_dirs=EXPAND_PRED_DIRS,
        recursive_scan=RECURSIVE_SCAN,
    )
