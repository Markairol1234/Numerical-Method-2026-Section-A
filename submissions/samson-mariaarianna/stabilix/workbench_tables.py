"""Node / Member tables and selection helpers for the bridge workbench (Phase 2).

Every value shown comes from the imported model (workbench_core.BridgeData).
Section and material columns show the source value, which is UNASSIGNED for
all 852 members.  Nothing here computes or assigns engineering properties.
"""
from __future__ import annotations

import re
from typing import Dict, Optional, Tuple

import numpy as np
from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QAbstractItemView, QHeaderView, QTableWidget, QTableWidgetItem

ID_ROLE = Qt.ItemDataRole.UserRole            # object ID, on column 0 of every row
SORT_ROLE = Qt.ItemDataRole.UserRole + 1      # numeric sort key

NODE_COLUMNS = ("Node ID", "X (m)", "Y (m)", "Z (m)")
MEMBER_COLUMNS = ("Member ID", "Start Node", "End Node", "Member Group", "Section", "Material")

HIGHLIGHT = (1.0, 0.0, 1.0, 1.0)              # magenta
DIM_ALPHA = 0.25

Key = Tuple[str, int]                          # ("node" | "member", id)
_LABEL = re.compile(r"^(Node|Member) (\d+)\b")


class SortItem(QTableWidgetItem):
    """Display text with a numeric sort key, so 10 sorts after 9."""

    def __init__(self, text: str, key):
        super().__init__(text)
        self.setData(SORT_ROLE, key)
        self.setFlags(Qt.ItemFlag.ItemIsSelectable | Qt.ItemFlag.ItemIsEnabled)

    def __lt__(self, other):
        a, b = self.data(SORT_ROLE), other.data(SORT_ROLE)
        if a is None or b is None:
            return super().__lt__(other)
        return a < b


def make_table(columns) -> QTableWidget:
    t = QTableWidget(0, len(columns))
    t.setHorizontalHeaderLabels(list(columns))
    t.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
    t.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
    t.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
    t.setAlternatingRowColors(True)
    t.setWordWrap(False)
    t.setTextElideMode(Qt.TextElideMode.ElideRight)
    t.setHorizontalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
    t.verticalHeader().setVisible(False)
    t.verticalHeader().setMinimumSectionSize(18)
    t.verticalHeader().setDefaultSectionSize(21)
    h = t.horizontalHeader()
    h.setVisible(True)
    h.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
    h.setStretchLastSection(True)
    h.setHighlightSections(False)
    h.setMinimumSectionSize(40)
    return t


# Horizontal space a cell uses besides its text: stylesheet item padding
# (2 x 3 px) + Qt's item text margins (2 x 3 px).  Phase 2.2 fix: the first
# 2.2 build padded by exactly this much and values were elided ("107.7...").
CELL_OVERHEAD = 12


def initial_column_widths(t: QTableWidget, numeric_columns, pad: int = CELL_OVERHEAD + 8):
    """One-off sizing after the first fill: max(bold header, widest value) + pad.
    Measured from the text (Qt's resize-to-contents reserves ~50 px per header
    for padding and the sort arrow).  The last column is left to stretch.
    Not called on selection or reload, so user-resized widths are kept.
    Numeric headers are right-aligned to match their values.
    Returns the natural width of every column (used to size the dock)."""
    from PyQt6.QtGui import QFontMetrics
    hf = t.horizontalHeader().font()
    hf.setBold(True)
    fm_h, fm = QFontMetrics(hf), QFontMetrics(t.font())
    last = t.columnCount() - 1
    widths = []
    for c in range(t.columnCount()):
        it = t.horizontalHeaderItem(c)
        widest = max((fm.horizontalAdvance(t.item(r, c).text()) for r in range(t.rowCount())
                      if t.item(r, c) is not None), default=0)
        width = max(widest, fm_h.horizontalAdvance(it.text() if it else "")) + pad
        widths.append(width)
        if c < last:
            t.setColumnWidth(c, width)
        else:
            # Last column stretches to fill.  (Phase 2.1 used the header-wide
            # minimum section size here, which forced EVERY column to this width.)
            t.setColumnWidth(c, width)
        if it is not None:
            it.setTextAlignment((Qt.AlignmentFlag.AlignRight if c in numeric_columns
                                 else Qt.AlignmentFlag.AlignLeft) | Qt.AlignmentFlag.AlignVCenter)
    return widths


def table_width_for(t: QTableWidget, column_widths) -> int:
    """Outer width a table needs to show all columns without a horizontal
    scrollbar: columns + vertical scrollbar + frame."""
    return (sum(column_widths) + t.verticalScrollBar().sizeHint().width()
            + 2 * t.frameWidth() + 2)


def _fill(t: QTableWidget, rows) -> Dict[int, QTableWidgetItem]:
    """rows: [(id, [(text, sort_key, tooltip), ...])].  Returns {id: column-0 item}."""
    t.setSortingEnabled(False)                 # no re-sorting while filling
    t.clearContents()
    t.setRowCount(len(rows))
    out = {}
    for r, (oid, cells) in enumerate(rows):
        for c, (text, key, tip) in enumerate(cells):
            it = SortItem(text, key)
            if tip:
                it.setToolTip(tip)
            if c == 0:
                it.setData(ID_ROLE, oid)
                out[oid] = it
            if isinstance(key, (int, float)):
                it.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            t.setItem(r, c, it)
    t.setSortingEnabled(True)
    t.sortItems(0, Qt.SortOrder.AscendingOrder)
    return out


def fill_node_table(t: QTableWidget, data) -> Dict[int, QTableWidgetItem]:
    rows = []
    for nid in sorted(data.node_rows):
        n = data.node_rows[nid]
        rows.append((nid, [(str(nid), nid, "")] +
                     [(f"{n[a]:.3f}", float(n[a]), f"{a.upper()} = {n[a]!r} m (source value)")
                      for a in ("x", "y", "z")]))
    return _fill(t, rows)


def fill_member_table(t: QTableWidget, data) -> Dict[int, QTableWidgetItem]:
    rows = []
    for mid in sorted(data.member_rows):
        m = data.member_rows[mid]
        rows.append((mid, [(str(mid), mid, ""), (str(m["start"]), m["start"], ""),
                           (str(m["end"]), m["end"], ""),
                           (m["group"] or "UNGROUPED", m["group"] or "", ""),
                           (m["section_id"], m["section_id"], "Source value; not verified"),
                           (m["material_id"], m["material_id"], "Source value; not verified")]))
    return _fill(t, rows)


def row_id(t: QTableWidget) -> Optional[int]:
    """ID of the selected row (read from the item, so it is correct after sorting)."""
    sel = t.selectionModel().selectedRows(0) if t.selectionModel() else []
    if not sel:
        return None
    it = t.item(sel[0].row(), 0)
    return None if it is None else it.data(ID_ROLE)


def label_key(label: str) -> Optional[Key]:
    """Explorer leaf label -> ("node"|"member", id); headers -> None."""
    m = _LABEL.match(label)
    return (m.group(1).lower(), int(m.group(2))) if m else None


def valid_key(data, key) -> bool:
    if not (isinstance(key, tuple) and len(key) == 2 and isinstance(key[1], int)
            and not isinstance(key[1], bool)):
        return False
    kind, oid = key
    return (kind == "node" and oid in data.node_rows) or \
           (kind == "member" and oid in data.member_rows)


def member_highlight_colors(base: np.ndarray, member_index: int) -> np.ndarray:
    """Copy of the per-vertex colours: others dimmed, the member magenta."""
    cols = base.copy()
    cols[:, 3] = DIM_ALPHA
    cols[2 * member_index:2 * member_index + 2] = HIGHLIGHT
    return cols


def node_members(data, nid: int):
    return sorted(m for m, r in data.member_rows.items() if nid in (r["start"], r["end"]))


def describe(data, key: Optional[Key]) -> str:
    """Selection-properties text, from source data only."""
    if key is None:
        return ("No selection.\n\nSelect a node or member in the explorer or in a table.")
    kind, oid = key
    if kind == "node":
        n = data.node_rows[oid]
        conn = node_members(data, oid)
        lines = [f"NODE {oid}",
                 f"X = {n['x']:.6f} m", f"Y = {n['y']:.6f} m", f"Z = {n['z']:.6f} m",
                 f"Connected members ({len(conn)}): {', '.join(map(str, conn)) or 'none'}"]
        if oid in data.supports:
            lines.append("Support LOCATION — restraint TBD (not assigned)")
        return "\n".join(lines)
    m = data.member_rows[oid]
    return "\n".join([f"MEMBER {oid}",
                      f"Start node: {m['start']}    End node: {m['end']}",
                      f"Group: {m['group'] or 'UNGROUPED'}",
                      f"Geometric length: {m['length']:.3f} m (from node coordinates)",
                      f"Section: {m['section_id']} (not verified)",
                      f"Material: {m['material_id']} (not verified)",
                      "No forces, stresses or results exist (geometry only)."])


# ---------------------------------------------------------------- panel HTML
# Same wording as describe() (one "Label: value" per line, so the plain text
# of the panel is unchanged), grouped into sections for readability.
from workbench_theme import PANEL_CSS as _CSS  # noqa: E402  (central theme)


def _esc(s) -> str:
    return str(s).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def _row(label: str, value: str, cls: str = "val") -> str:
    return (f'<p class="row"><span class="lab">{_esc(label)}</span> '
            f'<span class="{cls}">{_esc(value)}</span></p>')


def _sec(title: str) -> str:
    return f'<p class="sec">{_esc(title)}</p>'


def _status_cls(v: str) -> str:
    return "un" if v == "UNASSIGNED" else "val"


def describe_html(data, key: Optional[Key], hidden_note: Optional[str] = None,
                  inspector=None) -> str:
    """Rich-text selection properties; source data only.  hidden_note (Phase
    3.2) says the object is hidden in the 3D view by a display setting.
    inspector (Phase 3.3, workbench_inspect.ModelInspector) adds connectivity
    links, endpoint coordinates and the computed length."""
    html = (_inspect_html(data, key, inspector) if inspector is not None and key is not None
            else _describe_html(data, key))
    if key is not None and hidden_note:
        # directly under the object's title, so it is visible without scrolling
        cut = html.index("</p>", len(_CSS)) + len("</p>")
        note = _sec("DISPLAY") + f'<p class="row"><span class="un">{_esc(hidden_note)}</span></p>'
        html = html[:cut] + note + html[cut:]
    return html


def _describe_html(data, key: Optional[Key]) -> str:
    if key is None:
        return (_CSS + '<p class="row"><span class="oid">No selection.</span></p>'
                '<p class="note">Select a node or member in the explorer or in a table.</p>')
    kind, oid = key
    out = [_CSS, f'<p class="row"><span class="oid">{kind.upper()} {oid}</span></p>']
    if kind == "node":
        n = data.node_rows[oid]
        conn = node_members(data, oid)
        out += [_sec("COORDINATES (SOURCE PRECISION)"), _row("X =", f"{n['x']:.6f} m"),
                _row("Y =", f"{n['y']:.6f} m"), _row("Z =", f"{n['z']:.6f} m"),
                _sec("CONNECTIVITY"),
                _row(f"Connected members ({len(conn)}):", ", ".join(map(str, conn)) or "none")]
        if oid in data.supports:
            out += [_sec("SUPPORT"),
                    _row("Support LOCATION —", "restraint TBD (not assigned)", "un")]
        out += [_sec("RESULTS"),
                '<p class="note">No structural response results exist (geometry only).</p>']
        return "".join(out)
    m = data.member_rows[oid]
    out += [_sec("CONNECTIVITY"),
            f'<p class="row"><span class="lab">Start node:</span> <span class="val">'
            f'{m["start"]}</span> &nbsp;&middot;&nbsp; <span class="lab">End node:</span> '
            f'<span class="val">{m["end"]}</span></p>',
            _row("Group:", m["group"] or "UNGROUPED"),
            _sec("GEOMETRY (FROM NODE COORDINATES)"),
            _row("Geometric length:", f"{m['length']:.3f} m"),
            _sec("PROPERTIES (NOT VERIFIED)"),
            _row("Section:", m["section_id"], _status_cls(m["section_id"])),
            _row("Material:", m["material_id"], _status_cls(m["material_id"])),
            _sec("RESULTS"),
            '<p class="note">No forces, stresses or results exist; displacements and other '
            'results are unavailable.</p>']
    return "".join(out)


# ---------------------------------------------------------------- Phase 3.3
def _link(kind: str, oid) -> str:
    return f'<a href="{kind}:{oid}">{_esc(oid)}</a>'


def _xyz(c) -> str:
    return f"X {c[0]:.3f}, Y {c[1]:.3f}, Z {c[2]:.3f}"


def _inspect_html(data, key: Key, insp) -> str:
    """Selection panel with read-only inspection (connectivity, endpoints,
    computed length).  Section headings separate source properties from
    computed values; integrity findings live in Model > Data Integrity."""
    kind, oid = key
    u = insp.unit_symbol
    out = [_CSS, f'<p class="row"><span class="oid">{kind.upper()} {oid}</span></p>']
    if kind == "node":
        info = insp.node_info(oid)
        if info is None:
            return "".join(out + [_row("Status:", "not found in the inspected node data", "un")])
        x, y, z = info["coords"]
        out.append(_sec("COORDINATES (SOURCE PRECISION)"))
        if info["finite"]:
            out += [_row("X =", f"{x:.6f} {u}"), _row("Y =", f"{y:.6f} {u}"), _row("Z =", f"{z:.6f} {u}")]
        else:
            out.append(_row("Coordinates:", f"non-finite in the source data {info['coords']!r}", "un"))
        conn = info["members"]
        out.append(_sec("CONNECTIVITY (FROM MEMBER ENDPOINTS)"))
        if conn:
            out.append(f'<p class="row"><span class="lab">Connected members ({len(conn)}):</span> '
                       + ", ".join(_link("member", m) for m in conn) + "</p>")
        else:
            out.append(_row("Connected members (0):", "none — no member references this node", "un"))
        if oid in getattr(data, "supports", ()):
            out += [_sec("SUPPORT"), _row("Support LOCATION —", "restraint TBD (not assigned)", "un")]
        out += [_sec("RESULTS"),
                '<p class="note">No structural response results exist (geometry only).</p>']
        return "".join(out)
    info = insp.member_info(oid)
    if info is None:
        return "".join(out + [_row("Status:", "not found in the inspected member data", "un")])
    st, en = info["start"], info["end"]
    out += [_sec("CONNECTIVITY"),
            f'<p class="row"><span class="lab">Start node:</span> <span class="val">{_link("node", st["id"])}'
            f'</span> &nbsp;&middot;&nbsp; <span class="lab">End node:</span> '
            f'<span class="val">{_link("node", en["id"])}</span></p>',
            _row("Group:", info["group"] or "UNGROUPED"),
            _sec("ENDPOINTS (SOURCE COORDINATES)")]
    for label, e in (("Start", st), ("End", en)):
        if e["status"] == "ok":
            out.append(_row(f"{label} {e['id']}:", _xyz(e["coords"])))
        else:
            out.append(_row(f"{label} {e['id']}:", e["text"], "un"))
    out.append(_sec("GEOMETRY (COMPUTED FROM ENDPOINTS)"))
    if info["length"] is not None:
        out.append(_row("Geometric length:", f"{info['length']:.3f} {u}",
                        "un" if info["length_status"] else "val"))
        if info["length_status"]:
            out.append(_row("Status:", info["length_status"], "un"))
    else:
        out.append(_row("Geometric length:", info["length_status"], "un"))
    out.append(f'<p class="note">L = √(Δx² + Δy² + Δz²) from unrounded source coordinates; '
               f'units: {_esc(insp.units_label)}</p>')
    out += [_sec("PROPERTIES (NOT VERIFIED)"),
            _row("Section:", info["section"], _status_cls(info["section"])),
            _row("Material:", info["material"], _status_cls(info["material"])),
            _sec("RESULTS"),
            '<p class="note">No forces, stresses or results exist; displacements and other '
            'results are unavailable.</p>']
    return "".join(out)
