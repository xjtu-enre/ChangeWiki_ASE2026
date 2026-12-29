import csv
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Set, Tuple

from openpyxl import Workbook, load_workbook


SUPPORTED_SUFFIXES = {".csv", ".xlsx"}
DEFAULT_DIRECTORY_ALIASES = ["变更目录", "目录", "change_directory", "变更路径"]


@dataclass
class TableData:
    headers: List[str]
    rows: List[Dict[str, object]]


def normalize_text(value: object) -> str:
    if value is None:
        return ""
    text = str(value).strip()
    if text.lower() == "nan":
        return ""
    return text


def normalize_directory_key(value: object) -> Optional[str]:
    text = normalize_text(value)
    if not text:
        return None
    # Normalize all separator variants to one slash style and collapse repeats.
    normalized = re.sub(r"[\\/]+", r"\\", text)
    # Treat trailing separators as equivalent, e.g. "cef" == "cef\\".
    normalized = normalized.rstrip("\\")
    normalized = normalized.strip().lower()
    return normalized if normalized else None


def find_column_by_aliases(headers: Sequence[str], aliases: Sequence[str]) -> Optional[str]:
    existing = {str(h).strip().lower(): h for h in headers}
    for alias in aliases:
        hit = existing.get(alias.strip().lower())
        if hit is not None:
            return hit
    return None


def ensure_supported(path: Path) -> None:
    if path.suffix.lower() not in SUPPORTED_SUFFIXES:
        raise ValueError(f"不支持的文件类型: {path}. 目前仅支持: {sorted(SUPPORTED_SUFFIXES)}")


def read_csv_table(path: Path) -> TableData:
    with path.open("r", encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        headers = list(reader.fieldnames or [])
        rows = [dict(row) for row in reader]
    return TableData(headers=headers, rows=rows)


def read_xlsx_table(path: Path) -> TableData:
    workbook = load_workbook(path, data_only=True)
    ws = workbook.active
    if ws.max_row < 1:
        return TableData(headers=[], rows=[])

    headers = ["" if cell.value is None else str(cell.value) for cell in ws[1]]
    rows: List[Dict[str, object]] = []
    for row_values in ws.iter_rows(min_row=2, values_only=True):
        row_dict = {headers[idx]: row_values[idx] for idx in range(len(headers))}
        rows.append(row_dict)
    return TableData(headers=headers, rows=rows)


def read_table(path: Path) -> TableData:
    ensure_supported(path)
    if path.suffix.lower() == ".csv":
        return read_csv_table(path)
    return read_xlsx_table(path)


def write_csv_table(path: Path, table: TableData) -> None:
    with path.open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=table.headers)
        writer.writeheader()
        for row in table.rows:
            writer.writerow({h: row.get(h, "") for h in table.headers})


def write_xlsx_table(path: Path, table: TableData) -> None:
    workbook = Workbook()
    ws = workbook.active
    if table.headers:
        ws.append(table.headers)
    for row in table.rows:
        ws.append([row.get(h, None) for h in table.headers])
    workbook.save(path)


def write_table(path: Path, table: TableData) -> None:
    if path.suffix.lower() == ".csv":
        write_csv_table(path, table)
    else:
        write_xlsx_table(path, table)


def discover_input_files(input_dir: Path) -> List[Path]:
    # 仅处理输入目录下的 csv/xlsx 文件，跳过 Excel 临时文件。
    files = [
        p.resolve()
        for p in input_dir.iterdir()
        if p.is_file() and p.suffix.lower() in SUPPORTED_SUFFIXES and not p.name.startswith("~$")
    ]
    files.sort(key=lambda p: p.name.lower())
    return files


def validate_paths(ground_truth: Path, input_dir: Path) -> None:
    if not ground_truth.exists():
        raise FileNotFoundError(f"ground truth 文件不存在: {ground_truth}")
    ensure_supported(ground_truth)

    if not input_dir.exists():
        raise FileNotFoundError(f"输入文件夹不存在: {input_dir}")
    if not input_dir.is_dir():
        raise ValueError(f"输入路径不是文件夹: {input_dir}")


def load_allowed_directories(
    ground_truth_path: Path,
    directory_aliases: Sequence[str],
) -> Tuple[Set[str], str, Dict[str, int]]:
    table = read_table(ground_truth_path)
    directory_column = find_column_by_aliases(table.headers, directory_aliases)
    if not directory_column:
        raise ValueError(
            f"ground truth 文件缺少变更目录列，可接受列名: {list(directory_aliases)}"
        )

    allowed_keys: Set[str] = set()
    directory_order: Dict[str, int] = {}
    for row in table.rows:
        key = normalize_directory_key(row.get(directory_column))
        if key is not None:
            if key not in directory_order:
                directory_order[key] = len(directory_order)
            allowed_keys.add(key)

    if not allowed_keys:
        raise ValueError("ground truth 中没有可用的变更目录。")

    return allowed_keys, directory_column, directory_order


def filter_rows_by_change_directory(
    table: TableData,
    directory_aliases: Sequence[str],
    allowed_keys: Set[str],
    directory_order: Dict[str, int],
) -> Tuple[TableData, int, int, str]:
    directory_column = find_column_by_aliases(table.headers, directory_aliases)
    if not directory_column:
        raise ValueError(
            f"输入文件缺少变更目录列，可接受列名: {list(directory_aliases)}"
        )

    original_count = len(table.rows)
    filtered_rows_with_order: List[Tuple[int, int, Dict[str, object]]] = []
    hit_directory_keys: Set[str] = set()

    for idx, row in enumerate(table.rows):
        key = normalize_directory_key(row.get(directory_column))
        if key in allowed_keys:
            order_idx = directory_order.get(key, len(directory_order))
            filtered_rows_with_order.append((order_idx, idx, row))
            hit_directory_keys.add(key)

    filtered_rows_with_order.sort(key=lambda x: (x[0], x[1]))
    filtered_rows = [row for _, _, row in filtered_rows_with_order]

    return (
        TableData(headers=table.headers, rows=filtered_rows),
        original_count,
        len(hit_directory_keys),
        directory_column,
    )


def build_output_path(output_dir: Path, input_file: Path) -> Path:
    return output_dir / f"{input_file.stem}_filtered{input_file.suffix.lower()}"


def run_filtering(
    ground_truth: str,
    input_dir: str,
    output_dir: str,
    directory_aliases: Optional[Sequence[str]] = None,
    strict: bool = False,
) -> None:
    ground_truth_path = Path(ground_truth).expanduser().resolve()
    input_dir_path = Path(input_dir).expanduser().resolve()
    output_dir_path = Path(output_dir).expanduser().resolve()

    active_aliases = tuple(directory_aliases or DEFAULT_DIRECTORY_ALIASES)

    validate_paths(ground_truth_path, input_dir_path)
    input_files = discover_input_files(input_dir_path)
    if not input_files:
        raise ValueError(f"输入文件夹中没有可处理的 csv/xlsx 文件: {input_dir_path}")

    output_dir_path.mkdir(parents=True, exist_ok=True)

    allowed_keys, gt_directory_column, directory_order = load_allowed_directories(
        ground_truth_path, active_aliases
    )
    print(f"ground truth 目录列: {gt_directory_column}")
    print(f"ground truth 可用变更目录数量: {len(allowed_keys)}")

    success_count = 0
    failures: List[Tuple[Path, str]] = []

    for input_file in input_files:
        try:
            table = read_table(input_file)
            filtered_table, original_count, hit_count, input_directory_column = filter_rows_by_change_directory(
                table=table,
                directory_aliases=active_aliases,
                allowed_keys=allowed_keys,
                directory_order=directory_order,
            )
            output_path = build_output_path(output_dir_path, input_file)
            write_table(output_path, filtered_table)

            print(
                f"[OK] {input_file.name}: {original_count} -> {len(filtered_table.rows)} "
                f"| 命中目录数: {hit_count} | 输入目录列: {input_directory_column} | 输出: {output_path}"
            )
            success_count += 1
        except Exception as exc:  # pylint: disable=broad-except
            error_msg = str(exc)
            failures.append((input_file, error_msg))
            print(f"[FAILED] {input_file.name}: {error_msg}")
            if strict:
                raise

    print("\n处理完成。")
    print(f"成功文件数: {success_count}")
    print(f"失败文件数: {len(failures)}")
    if failures:
        for failed_file, reason in failures:
            print(f"- {failed_file} | error={reason}")


if __name__ == "__main__":
    # 直接在这里写参数，然后运行脚本即可。
    GROUND_TRUTH_FILE = r""
    INPUT_DIR = r""
    OUTPUT_DIR = r""
    DIRECTORY_ALIASES = ["变更目录", "目录", "change_directory", "变更路径"]
    STRICT_MODE = False

    run_filtering(
        ground_truth=GROUND_TRUTH_FILE,
        input_dir=INPUT_DIR,
        output_dir=OUTPUT_DIR,
        directory_aliases=DIRECTORY_ALIASES,
        strict=STRICT_MODE,
    )

