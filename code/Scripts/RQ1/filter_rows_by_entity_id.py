import csv
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Sequence, Set, Tuple

from openpyxl import Workbook, load_workbook


SUPPORTED_SUFFIXES = {".csv", ".xlsx"}


@dataclass
class TableData:
    headers: List[str]
    rows: List[Dict[str, object]]


def normalize_id(value: object) -> Optional[str]:
    if value is None:
        return None
    text = str(value).strip()
    return text if text else None


def find_column(headers: Sequence[str], target: str) -> Optional[str]:
    target_normalized = target.strip().lower()
    for header in headers:
        if header.strip().lower() == target_normalized:
            return header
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


def load_ground_truth_ids(ground_truth_path: Path, id_column_name: str) -> Set[str]:
    table = read_table(ground_truth_path)
    id_column = find_column(table.headers, id_column_name)
    if not id_column:
        raise ValueError(f"ground truth 文件缺少列: {id_column_name}")

    result: Set[str] = set()
    for row in table.rows:
        normalized = normalize_id(row.get(id_column))
        if normalized is not None:
            result.add(normalized)

    if not result:
        raise ValueError("ground truth 中没有可用的 entity_id。")

    return result


def filter_rows_by_ids(table: TableData, id_column_name: str, allowed_ids: Set[str]) -> Tuple[TableData, int]:
    id_column = find_column(table.headers, id_column_name)
    if not id_column:
        raise ValueError(f"输入文件缺少列: {id_column_name}")

    original_count = len(table.rows)
    filtered_rows = []
    for row in table.rows:
        normalized = normalize_id(row.get(id_column))
        if normalized in allowed_ids:
            filtered_rows.append(row)

    return TableData(headers=table.headers, rows=filtered_rows), original_count


def build_output_path(output_dir: Path, input_file: Path) -> Path:
    return output_dir / f"{input_file.stem}_filtered{input_file.suffix.lower()}"


def validate_paths(ground_truth: Path, input_files: Iterable[Path]) -> None:
    if not ground_truth.exists():
        raise FileNotFoundError(f"ground truth 文件不存在: {ground_truth}")
    ensure_supported(ground_truth)

    missing = [str(p) for p in input_files if not p.exists()]
    if missing:
        raise FileNotFoundError("以下输入文件不存在:\n" + "\n".join(missing))

    unsupported = [str(p) for p in input_files if p.suffix.lower() not in SUPPORTED_SUFFIXES]
    if unsupported:
        raise ValueError("以下输入文件类型不支持:\n" + "\n".join(unsupported))


def run_filtering(
    ground_truth: str,
    inputs: Sequence[str],
    output_dir: str,
    id_column: str = "entity_id",
    strict: bool = False,
) -> None:
    ground_truth_path = Path(ground_truth).expanduser().resolve()
    input_files = [Path(p).expanduser().resolve() for p in inputs]
    output_dir_path = Path(output_dir).expanduser().resolve()

    validate_paths(ground_truth_path, input_files)
    output_dir_path.mkdir(parents=True, exist_ok=True)

    allowed_ids = load_ground_truth_ids(ground_truth_path, id_column)
    print(f"ground truth 可用 {id_column} 数量: {len(allowed_ids)}")

    success_count = 0
    failures: List[Tuple[Path, str]] = []

    for input_file in input_files:
        try:
            table = read_table(input_file)
            filtered_table, original_count = filter_rows_by_ids(table, id_column, allowed_ids)
            output_path = build_output_path(output_dir_path, input_file)
            write_table(output_path, filtered_table)

            print(
                f"[OK] {input_file.name}: {original_count} -> {len(filtered_table.rows)} | 输出: {output_path}"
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
    INPUT_FILES = [
        r""
    ]
    OUTPUT_DIR = r""
    ID_COLUMN = "entity_id"
    STRICT_MODE = False

    run_filtering(
        ground_truth=GROUND_TRUTH_FILE,
        inputs=INPUT_FILES,
        output_dir=OUTPUT_DIR,
        id_column=ID_COLUMN,
        strict=STRICT_MODE,
    )

