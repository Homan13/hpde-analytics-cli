"""
Excel writer: turns a ReportTable into a styled .xlsx worksheet.
"""

from typing import Any

from hpde_analytics_cli.utils.report_table import ReportTable

try:
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
    from openpyxl.utils import get_column_letter

    OPENPYXL_AVAILABLE = True
except ImportError:
    OPENPYXL_AVAILABLE = False

#: Widest a column is auto-sized to, in characters.
MAX_COLUMN_WIDTH = 50


def write_excel(table: ReportTable, output_path: str) -> str:
    """
    Write ``table`` to ``output_path`` as a single worksheet.

    Bold white-on-blue headers, thin borders on every cell, categorical columns centered,
    columns sized to their content, and the header row frozen.

    Returns:
        ``output_path``

    Raises:
        ImportError: if openpyxl is not installed
    """
    if not OPENPYXL_AVAILABLE:
        raise ImportError(
            "openpyxl is required for Excel export. Install with: pip install openpyxl"
        )

    wb = Workbook()
    ws = wb.active
    ws.title = table.title

    thin = Side(style="thin")
    border = Border(left=thin, right=thin, top=thin, bottom=thin)
    header_font = Font(bold=True, color="FFFFFF")
    header_fill = PatternFill(start_color="4472C4", end_color="4472C4", fill_type="solid")
    header_alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
    centered = Alignment(horizontal="center")

    for col, header in enumerate(table.columns, 1):
        cell = ws.cell(row=1, column=col, value=header)
        cell.font = header_font
        cell.fill = header_fill
        cell.alignment = header_alignment
        cell.border = border

    center_cols = {
        col for col, header in enumerate(table.columns, 1) if header in table.categorical_columns
    }
    for row_num, row in enumerate(table.rows, 2):
        for col, value in enumerate(row, 1):
            cell = ws.cell(row=row_num, column=col, value=value)
            cell.border = border
            if col in center_cols:
                cell.alignment = centered

    for col, header in enumerate(table.columns, 1):
        width = max([len(header)] + [_display_len(row[col - 1]) for row in table.rows])
        ws.column_dimensions[get_column_letter(col)].width = min(width + 2, MAX_COLUMN_WIDTH)

    ws.freeze_panes = "A2"
    wb.save(output_path)
    return output_path


def _display_len(value: Any) -> int:
    """Length of a cell value as shown; empty cells count as zero."""
    return len(str(value)) if value else 0
