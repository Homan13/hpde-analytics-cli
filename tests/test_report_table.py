"""
Tests for ReportTable and the Excel writer.
"""

from unittest.mock import patch

import pytest
from openpyxl import load_workbook

from hpde_analytics_cli.utils.excel_writer import MAX_COLUMN_WIDTH, write_excel
from hpde_analytics_cli.utils.report_table import ReportTable


def _table(**overrides):
    values = dict(
        title="Sample",
        columns=("Name", "Group"),
        rows=[("Ann", "Max"), ("Bo", "")],
        categorical_columns=frozenset({"Group"}),
    )
    values.update(overrides)
    return ReportTable(**values)


class TestReportTable:
    def test_as_dicts(self):
        assert _table().as_dicts() == [
            {"Name": "Ann", "Group": "Max"},
            {"Name": "Bo", "Group": ""},
        ]

    def test_rejects_misaligned_row(self):
        with pytest.raises(ValueError, match="row 1"):
            _table(rows=[("Ann", "Max"), ("Bo",)])

    def test_rejects_unknown_categorical_column(self):
        with pytest.raises(ValueError, match="Missing"):
            _table(categorical_columns=frozenset({"Missing"}))


class TestWriteExcel:
    def test_layout_and_styles(self, tmp_path):
        path = str(tmp_path / "out.xlsx")

        assert write_excel(_table(), path) == path

        ws = load_workbook(path).active
        assert ws.title == "Sample"
        assert ws.freeze_panes == "A2"
        assert [c.value for c in ws[1]] == ["Name", "Group"]
        assert ws["A1"].font.b is True
        assert ws["B2"].alignment.horizontal == "center"  # categorical
        assert ws["A2"].alignment.horizontal is None
        assert ws["B3"].value is None  # empty string cell
        assert ws.column_dimensions["A"].width == len("Name") + 2

    def test_width_capped(self, tmp_path):
        path = str(tmp_path / "out.xlsx")
        write_excel(_table(rows=[("x" * 200, "Max")]), path)

        assert load_workbook(path).active.column_dimensions["A"].width == MAX_COLUMN_WIDTH

    @patch("hpde_analytics_cli.utils.excel_writer.OPENPYXL_AVAILABLE", False)
    def test_requires_openpyxl(self, tmp_path):
        with pytest.raises(ImportError, match="openpyxl"):
            write_excel(_table(), str(tmp_path / "out.xlsx"))
