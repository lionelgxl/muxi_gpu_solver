"""三个应用共用的输入输出和错误处理。"""

from __future__ import annotations

import csv
import json
import math
from pathlib import Path


class AppError(Exception):
    """输入、求解或校验失败。message 直接给用户看。"""

    def __init__(self, message: str, **info):
        super().__init__(message)
        self.info = info


def repo_root() -> Path:
    return Path(__file__).resolve().parents[1]


def norm_id(value):
    if isinstance(value, bool):
        raise AppError(f"不能把布尔值当作编号：{value}")
    if isinstance(value, int):
        return value
    text = str(value).strip()
    if text == "":
        raise AppError("编号是空的")
    if text[0] in "+-" and text[1:].isdigit() or text.isdigit():
        return int(text)
    return text


def read_table(path: Path, required: list[str]) -> list[dict]:
    if not path.is_file():
        raise AppError(f"缺少输入文件：{path}")
    with path.open(newline="", encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        if reader.fieldnames is None:
            raise AppError(f"{path} 没有表头")
        missing = [name for name in required if name not in reader.fieldnames]
        if missing:
            raise AppError(f"{path} 缺少字段：{', '.join(missing)}")
        rows = []
        for row in reader:
            if row is None or all(not str(value or "").strip() for value in row.values()):
                continue
            rows.append({key: (value.strip() if isinstance(value, str) else value) for key, value in row.items()})
    if not rows:
        raise AppError(f"{path} 没有数据行")
    return rows


def read_json(path: Path) -> dict:
    if not path.is_file():
        raise AppError(f"缺少输入文件：{path}")
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise AppError(f"{path} 不是合法 JSON：{exc}") from exc
    if not isinstance(data, dict):
        raise AppError(f"{path} 必须是 JSON 对象")
    return data


def write_json(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def write_table(path: Path, fieldnames: list[str], rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames, lineterminator="\n")
        writer.writeheader()
        for row in rows:
            writer.writerow({name: row.get(name, "") for name in fieldnames})


def fresh_output(out: Path, source: Path) -> Path:
    if out.expanduser().is_symlink():
        raise AppError(f"输出路径不能是符号链接：{out}")
    out = out.expanduser().resolve()
    source = source.expanduser().resolve()
    home = Path.home().resolve()
    if out == Path("/") or out == home or len(out.parts) < 3:
        raise AppError(f"拒绝使用输出目录：{out}")
    if out == source or out in source.parents or source in out.parents:
        raise AppError(f"输出目录 {out} 会覆盖输入 {source}")
    if out.exists():
        if out.is_symlink() or not out.is_dir():
            raise AppError(f"输出路径必须是目录：{out}")
        if any(out.iterdir()):
            raise AppError(f"输出目录非空，拒绝覆盖：{out}；请使用平台/算例/新运行编号")
    out.mkdir(parents=True, exist_ok=True)
    return out


def parse_kv_text(text: str) -> dict[str, str]:
    found = {}
    for line in text.splitlines():
        if ":" not in line:
            continue
        key, value = line.split(":", 1)
        found[key.strip()] = value.strip()
    return found


def read_number_lines(path: Path) -> list[float]:
    if not path.is_file():
        raise AppError(f"求解器没有写下解文件：{path}")
    values = []
    for line_no, line in enumerate(path.read_text(encoding="utf-8", errors="replace").splitlines(), 1):
        text = line.strip()
        if not text:
            continue
        try:
            value = float(text)
            if not math.isfinite(value):
                raise AppError(f"{path}:{line_no} 不是有限数值")
            values.append(value)
        except ValueError as exc:
            raise AppError(f"{path}:{line_no} 不是数值") from exc
    if not values:
        raise AppError(f"解文件是空的：{path}")
    return values


def check_tol(scale: float, reported_residual: float | None) -> float:
    """校验阈值取求解残差的放大值和数据尺度的较小相对量。"""
    residual = 0.0 if reported_residual is None else abs(reported_residual)
    return max(1e-5, min(1e-2, max(10.0 * residual, 1e-6 * max(abs(scale), 1.0))))
