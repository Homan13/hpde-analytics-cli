"""
Report rows: the computed content of a report, independent of where it is written.

A report builder (such as ``ReportGenerator.build_tt_report``) produces a
:class:`ReportTable`; a writer (such as ``excel_writer.write_excel``) turns it into a file.
Keeping the two apart means a new destination (another file format, a dashboarding
service, a view in the GUI) is a new writer, and report logic can be tested without any
file format library installed.
"""

from dataclasses import dataclass, field
from typing import Any, Dict, FrozenSet, List, Tuple


@dataclass(frozen=True)
class ReportTable:
    """A titled table of report rows, with values already in display form."""

    #: Report name, e.g. used as the worksheet title.
    title: str
    #: Column headers, in display order.
    columns: Tuple[str, ...]
    #: One tuple per row, aligned with ``columns``.
    rows: List[Tuple[Any, ...]] = field(default_factory=list)
    #: Columns holding short categorical values meant for pivoting and grouping (e.g.
    #: "Day Count"). Writers may present them differently, such as centered.
    categorical_columns: FrozenSet[str] = frozenset()

    def __post_init__(self) -> None:
        unknown = self.categorical_columns - set(self.columns)
        if unknown:
            raise ValueError(f"categorical_columns not in columns: {sorted(unknown)}")
        for i, row in enumerate(self.rows):
            if len(row) != len(self.columns):
                raise ValueError(f"row {i} has {len(row)} values for {len(self.columns)} columns")

    def as_dicts(self) -> List[Dict[str, Any]]:
        """Rows as dicts keyed by column header, e.g. for JSON."""
        return [dict(zip(self.columns, row)) for row in self.rows]
