from __future__ import annotations

from copy import copy
from datetime import date
import os
from pathlib import Path
import tempfile
from typing import Iterable

from openpyxl import load_workbook

ROOT = Path(__file__).resolve().parents[1]
TEMPLATE_PATH = next(ROOT.glob("*.xlsx"))
STOCK_SHEET = "Stock Form"


def _clean(value) -> str:
    return "" if value is None else str(value).strip()


def _load_workbook(source, data_only: bool = False):
    if hasattr(source, "seek"):
        source.seek(0)
    return load_workbook(source, data_only=data_only)


def read_items_from_workbook(source) -> list[dict]:
    wb = _load_workbook(source, data_only=False)
    if STOCK_SHEET not in wb.sheetnames:
        raise ValueError(f"Workbook must contain a '{STOCK_SHEET}' sheet")
    ws = wb[STOCK_SHEET]
    items: dict[str, dict] = {}
    for row in ws.iter_rows(min_row=7, values_only=True):
        code, name, category, unit, description, *_rest = row[:9]
        ratio = row[8] if len(row) > 8 else None
        if code is None or name is None:
            continue
        key = _clean(code)
        items[key] = {
            "code": key,
            "item_name": _clean(name),
            "category": _clean(category),
            "unit": _clean(unit),
            "description": _clean(description),
            "ratio": float(ratio or 1),
        }
    return list(items.values())


def read_branches_from_workbook(source) -> list[dict]:
    wb = _load_workbook(source, data_only=True)
    if "Location ID" not in wb.sheetnames:
        return []
    ws = wb["Location ID"]
    branches = []
    for row in ws.iter_rows(min_row=2, values_only=True):
        location, branch, loc = row[:3]
        if not loc or not branch:
            continue
        branches.append({"branch_code": str(loc).strip(), "branch_name": str(branch).strip()})
    return branches


def read_template_items() -> list[dict]:
    return read_items_from_workbook(TEMPLATE_PATH)


def read_template_branches() -> list[dict]:
    return read_branches_from_workbook(TEMPLATE_PATH)


def _capture_row_style(ws, source_row: int, max_col: int = 10) -> list[dict]:
    styles = []
    for col in range(1, max_col + 1):
        src = ws.cell(source_row, col)
        styles.append(
            {
                "style": copy(src._style) if src.has_style else None,
                "font": copy(src.font),
                "fill": copy(src.fill),
                "border": copy(src.border),
                "alignment": copy(src.alignment),
                "number_format": src.number_format,
                "protection": copy(src.protection),
            }
        )
    return styles


def _apply_row_style(ws, styles: list[dict], target_row: int) -> None:
    for col, style in enumerate(styles, start=1):
        dst = ws.cell(target_row, col)
        if style["style"] is not None:
            dst._style = copy(style["style"])
        dst.font = copy(style["font"])
        dst.fill = copy(style["fill"])
        dst.border = copy(style["border"])
        dst.alignment = copy(style["alignment"])
        dst.number_format = style["number_format"]
        dst.protection = copy(style["protection"])


def _copy_row_style(ws, source_row: int, target_row: int, max_col: int = 10) -> None:
    for col in range(1, max_col + 1):
        src = ws.cell(source_row, col)
        dst = ws.cell(target_row, col)
        if src.has_style:
            dst._style = copy(src._style)
        dst.font = copy(src.font)
        dst.fill = copy(src.fill)
        dst.border = copy(src.border)
        dst.alignment = copy(src.alignment)
        dst.number_format = src.number_format
        dst.protection = copy(src.protection)


def export_stock_form(
    rows: Iterable[dict],
    branch_code: str,
    branch_name: str,
    head_name: str,
    nurse_name: str,
    export_date: date | None = None,
    uncounted_rows: Iterable[dict] | None = None,
) -> Path:
    wb = load_workbook(TEMPLATE_PATH)
    ws = wb[STOCK_SHEET]
    data_row_style = _capture_row_style(ws, 7)

    ws["B1"] = export_date or date.today()
    ws["B2"] = branch_name
    ws["B3"] = branch_code
    ws["B4"] = head_name
    ws["B5"] = nurse_name

    max_row = max(ws.max_row, 7)
    if max_row >= 7:
        ws.delete_rows(7, max_row - 6)

    for index, row in enumerate(rows, start=7):
        _apply_row_style(ws, data_row_style, index)
        ratio = row.get("ratio_snapshot") or row.get("ratio") or 1
        qty = row.get("last_quantity") or 0
        values = [
            row["code"],
            row["item_name"],
            row.get("category"),
            row.get("unit"),
            row.get("description"),
            row.get("last_quantity"),
            row.get("note"),
            row.get("expiration_date"),
            ratio,
            float(qty) * float(ratio),
        ]
        for col, value in enumerate(values, start=1):
            ws.cell(index, col).value = value

    if uncounted_rows is not None:
        if "Not Counted" in wb.sheetnames:
            del wb["Not Counted"]
        missing_ws = wb.create_sheet("Not Counted")
        headers = ["Code", "Item Name", "Category", "Unit", "Description", "Ratio"]
        missing_ws.append(headers)
        for cell in missing_ws[1]:
            cell.font = copy(ws["A6"].font)
            cell.fill = copy(ws["A6"].fill)
            cell.border = copy(ws["A6"].border)
            cell.alignment = copy(ws["A6"].alignment)
        for row in uncounted_rows:
            missing_ws.append(
                [
                    row.get("code"),
                    row.get("item_name"),
                    row.get("category"),
                    row.get("unit"),
                    row.get("description"),
                    row.get("ratio"),
                ]
            )
        widths = {"A": 13, "B": 44, "C": 26, "D": 12, "E": 18, "F": 12}
        for column, width in widths.items():
            missing_ws.column_dimensions[column].width = width

    out_dir = Path(tempfile.gettempdir()) / "inventory-exports" if os.environ.get("VERCEL") else ROOT / "exports"
    out_dir.mkdir(exist_ok=True)
    safe_branch = "".join(ch for ch in branch_code if ch.isalnum() or ch in ("-", "_")) or "branch"
    out_path = out_dir / f"stock-form-{safe_branch}-{date.today().isoformat()}.xlsx"
    wb.save(out_path)
    return out_path
