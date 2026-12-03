"""CSV export of the Node / Member tables (2026-11-04).

Exports exactly what a table displays: the header labels, each cell's text
and the current row order (so a user's sort is kept).  Node coordinates are
therefore the 3-decimal display text, not the full source values.

* Encoding UTF-8 with a BOM (utf-8-sig), so Excel reads Unicode correctly.
* The csv module quotes commas, quotes and line breaks; values are not
  otherwise changed.
* The file is written to a temporary file in the same folder and then moved
  into place, so a failed export never leaves a partial file.
* Paths inside the protected folders or the project's _backups folder are
  refused.

Standard library only: no solver, no Qt import (the table is read through
its public QTableWidget methods).
"""
from __future__ import annotations

import csv
import os
import tempfile
from pathlib import Path
from typing import List, Optional, Sequence, Tuple

ENCODING = "utf-8-sig"
SUFFIX = ".csv"

_DESK = Path(r"C:\Users\Maria Arianna\Desktop")
_PROJECT = Path(__file__).resolve().parent
PROTECTED_DIRS: Tuple[Path, ...] = tuple(
    [_DESK / n for n in ("rev03", "rev03_BACKUP_2026-10-25_1200", "rev03_bridge_importer_dev",
                         "rev03_solver_adapter_dev", "rev03_verification",
                         "Structural_Project_References")]
    + [_PROJECT / "_backups"])


def table_snapshot(table) -> Tuple[List[str], List[List[str]]]:
    """Header labels and cell texts of a QTableWidget, in displayed row order.
    A cell without an item is exported as empty text."""
    cols = table.columnCount()
    heads = []
    for c in range(cols):
        it = table.horizontalHeaderItem(c)
        heads.append(it.text() if it is not None else "")
    rows = []
    for r in range(table.rowCount()):
        row = []
        for c in range(cols):
            it = table.item(r, c)
            row.append(it.text() if it is not None else "")
        rows.append(row)
    return heads, rows


def with_csv_suffix(path: str) -> str:
    """Add .csv when the name has no extension; any other extension is kept
    (and then refused by export_path_problem)."""
    return path + SUFFIX if path and not Path(path).suffix else path


def _key(p) -> str:
    return os.path.normcase(os.path.realpath(p))


def _inside(path_key: str, root_key: str) -> bool:
    try:
        return os.path.commonpath([path_key, root_key]) == root_key
    except ValueError:                       # different drives
        return False


def export_path_problem(path, protected: Sequence[Path] = PROTECTED_DIRS) -> Optional[str]:
    """Why this export path is not allowed, or None when it is.  The path is
    resolved first (relative parts, '..', links), and compared without case."""
    if not str(path).strip():
        return "No file name was given."
    p = Path(path)
    if p.suffix.lower() != SUFFIX:
        return f"The file name must end with {SUFFIX} (got {p.name!r})."
    target = _key(p)
    for root in protected:
        if _inside(target, _key(root)):
            return (f"{p} is inside the protected folder {root}. "
                    "Exports into protected folders are refused; choose another folder.")
    return None


def write_csv(path, headers: Sequence[str], rows: Sequence[Sequence[str]]) -> int:
    """Write headers + rows as CSV (UTF-8 with BOM).  Returns the number of
    data rows.  On any error the temporary file is removed, the target is left
    as it was, and the error is raised."""
    target = Path(path)
    fd, tmp = tempfile.mkstemp(prefix=f".{target.stem}.", suffix=".tmp", dir=str(target.parent))
    try:
        with os.fdopen(fd, "w", encoding=ENCODING, newline="") as f:
            w = csv.writer(f)
            w.writerow(headers)
            w.writerows(rows)
        os.replace(tmp, target)
    except BaseException:
        try:
            os.remove(tmp)
        except OSError:
            pass
        raise
    return len(rows)
