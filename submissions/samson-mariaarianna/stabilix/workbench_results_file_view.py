"""RESULTS panel support for analysis results files (2026-11-06).

AnalysisResultsPanel extends workbench_results_view.ResultsPanel (unchanged) so the
same RESULTS dock can show either the existing demo / solver-response displacements
(solver-frame columns) or an accepted `bridge-analysis-results/2` file (bridge-frame
columns, source file line, synthetic banner, diagnostics).  Everything shown comes
from an accepted workbench_results_file.FileResult; stored values stay SI.
"""
from __future__ import annotations

from typing import Dict, Optional

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QLabel, QTableWidget, QTableWidgetItem

import workbench_results as wr
import workbench_results_file as wrf
import workbench_results_view as wrv
import workbench_tables as wt
from workbench_theme import ALERT, MUTED, STEEL

_UNIT = ("m", "m", "m", "rad", "rad", "rad")
REACTION_COLUMNS = ("Support node", "FX (kN)", "FY (kN)", "FZ (kN)", "|F| (kN)", "MX (kN·m)", "MY (kN·m)",
                    "MZ (kN·m)")                      # same as workbench_reactions.COLUMNS (no NumPy import here)
MAX_DIAG_LINES = 6
SYNTHETIC_BANNER_STYLE = f"background: {ALERT}; color: #ffffff; font-weight: 700; padding: 5px 6px;"
SYNTHETIC_BANNER_TIP = ("Computed on a synthetic / benchmark geometry file, not on the "
                        "bridge source. Not a bridge analysis.")
REVISED_BANNER_STYLE = f"background: {STEEL}; color: #ffffff; font-weight: 700; padding: 5px 6px;"
REVISED_BANNER_TIP = ("Computed on an approved conceptual revised bridge geometry (identity: exact file "
                      "SHA-256 and geometry digest). Hypothetical sections, assumed materials, supports "
                      "and connections; not verified as-built; not an NSCP 2015 compliance check.")


def _set_columns(t: QTableWidget, columns, tip: str) -> None:
    if [t.horizontalHeaderItem(c).text() if t.horizontalHeaderItem(c) else None
            for c in range(t.columnCount())] != list(columns):
        t.setHorizontalHeaderLabels(list(columns))
    for c in range(1, len(columns)):
        t.horizontalHeaderItem(c).setToolTip(tip)


def fill_file_table(t: QTableWidget, fr: wrf.FileResult) -> Dict[int, QTableWidgetItem]:
    """One row per node, bridge-frame components; sort keys are the stored SI values."""
    d = fr.displacement
    rows = []
    for n in sorted(d.values):
        v = d.values[n]
        cells = [(str(n), n, "")]
        for k in range(6):
            cells.append((wrf.component_text(fr, n, k), v[k],
                          f"{wrf.COMPONENT_LABELS[wrf.DISP_ORDER[k]]} = {v[k]!r} {_UNIT[k]} "
                          f"(from {fr.path})"))
        cells.insert(4, (wr.fmt_mm(d.magnitude[n]), d.magnitude[n],
                         f"|U| = √(UX² + UY² + UZ²) = {d.magnitude[n]!r} m "
                         f"(computed by the workbench from the file)"))
        rows.append((n, cells))
    return wt._fill(t, rows)


class AnalysisResultsPanel(wrv.ResultsPanel):
    """Content of the RESULTS dock: demo / solver responses and analysis result files."""

    def __init__(self):
        self.file_result: Optional[wrf.FileResult] = None
        super().__init__()                                    # calls clear()
        lay = self.layout()
        self.kind_banner = QLabel(wrf.KIND_LABEL[wrf.KIND_SYNTHETIC])
        self.kind_banner.setObjectName("resultsSyntheticBanner")
        self.kind_banner.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.kind_banner.setWordWrap(True)
        self.kind_banner.setStyleSheet(SYNTHETIC_BANNER_STYLE)
        self.kind_banner.setToolTip(SYNTHETIC_BANNER_TIP)
        lay.insertWidget(lay.indexOf(self.demo_banner) + 1, self.kind_banner)
        self.source_label = QLabel("")
        self.source_label.setObjectName("resultsSource")
        self.source_label.setWordWrap(True)
        self.source_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.source_label.setStyleSheet(f"color: {MUTED}; padding: 0px 2px 2px 2px;")
        lay.insertWidget(lay.indexOf(self.caption) + 1, self.source_label)
        self.diag_label = QLabel("")
        self.diag_label.setObjectName("resultsDiagnostics")
        self.diag_label.setWordWrap(True)
        self.diag_label.setStyleSheet("padding: 0px 2px 3px 2px;")
        lay.insertWidget(lay.indexOf(self.source_label) + 1, self.diag_label)
        # 2026-11-07: support reactions (computed values; hidden until Results > Reactions)
        self.reactions_title = QLabel("SUPPORT REACTIONS")
        self.reactions_title.setObjectName("reactionsTitle")
        self.reactions_title.setWordWrap(True)
        self.reactions_title.setStyleSheet(f"color: {STEEL}; font-weight: 700; padding: 6px 2px 2px 2px;")
        lay.addWidget(self.reactions_title)
        self.reactions_table = QTableWidget(0, len(REACTION_COLUMNS))
        self.reactions_table.setObjectName("reactionsTable")
        self.reactions_table.setHorizontalHeaderLabels(list(REACTION_COLUMNS))
        self.reactions_table.verticalHeader().setVisible(False)
        self.reactions_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.reactions_table.setMinimumHeight(150)
        lay.addWidget(self.reactions_table)
        self.reactions_note = QLabel("")
        self.reactions_note.setObjectName("reactionsNote")
        self.reactions_note.setWordWrap(True)
        self.reactions_note.setStyleSheet(f"color: {MUTED}; padding: 0px 2px 3px 2px;")
        lay.addWidget(self.reactions_note)
        self.clear_reactions()
        self._hide_file_widgets()

    def _hide_file_widgets(self) -> None:
        for name in ("kind_banner", "source_label", "diag_label"):
            w = getattr(self, name, None)
            if w is not None:
                w.setText("" if name != "kind_banner" else w.text())
                w.setVisible(False)

    # existing path (demo / solver responses): solver-frame columns, as before
    def set_result(self, result: wr.DisplacementResult) -> Dict[int, QTableWidgetItem]:
        self.file_result = None
        self._hide_file_widgets()
        _set_columns(self.table, wr.COLUMNS, wr.FRAME_NOTE)
        self.summary.setToolTip(wr.ACCEPTED_TIP)
        return super().set_result(result)

    def set_file_result(self, fr: wrf.FileResult) -> Dict[int, QTableWidgetItem]:
        if not fr.accepted:
            raise ValueError("only an accepted FileResult can be displayed")
        self.file_result = fr
        _set_columns(self.table, wrf.COLUMNS, wrf.FRAME_NOTE)
        items = fill_file_table(self.table, fr)
        if not self._sized:
            wt.initial_column_widths(self.table, wrv.NUMERIC_COLUMNS)
            self._sized = True
        self.demo_banner.setVisible(False)
        if fr.is_revised:                                     # 2026-11-07: conceptual revised bridge
            self.kind_banner.setText(wrf.kind_text(fr))
            self.kind_banner.setStyleSheet(REVISED_BANNER_STYLE)
            self.kind_banner.setToolTip(REVISED_BANNER_TIP)
        else:
            self.kind_banner.setText(wrf.KIND_LABEL[wrf.KIND_SYNTHETIC])
            self.kind_banner.setStyleSheet(SYNTHETIC_BANNER_STYLE)
            self.kind_banner.setToolTip(SYNTHETIC_BANNER_TIP)
        self.kind_banner.setVisible(fr.is_synthetic or fr.is_revised)
        self.summary.setText(wrf.summary_text(fr))
        self.summary.setToolTip(wrf.ACCEPTED_TIP + " " + fr.disclaimer)
        self.caption.setText((f"{wrf.KIND_LABEL[wrf.KIND_SYNTHETIC]}. " if fr.is_synthetic else
                              f"{wrf.kind_text(fr)}. " if fr.is_revised else "") + wrf.FRAME_NOTE)
        self.source_label.setText(wrf.source_text(fr))
        self.source_label.setToolTip(f"Results file SHA-256: {fr.sha256}\nDefinitions: {fr.definitions} "
                                     f"(SHA-256 {fr.definitions_sha256})")
        self.source_label.setVisible(True)
        lines = wrf.diagnostics_lines(fr)
        if lines:
            shown = lines[:MAX_DIAG_LINES]
            more = len(lines) - len(shown)
            self.diag_label.setText(f"Diagnostics ({len(lines)}):\n" + "\n".join(shown)
                                    + (f"\n… {more} more (see the Diagnostics panel)" if more else ""))
        else:
            self.diag_label.setText("Diagnostics: none recorded in the file.")
        self.diag_label.setVisible(True)
        self.count.setText(f"{len(fr.values)} nodes")
        return items

    # --- support reactions (2026-11-07) ---------------------------------------------------
    def set_reactions(self, rows, title: str, note: str) -> None:
        """Fill the reactions table with COMPUTED values (rows from workbench_reactions.table)."""
        t = self.reactions_table
        t.setRowCount(len(rows))
        for r, (label, cells) in enumerate(rows):
            first = QTableWidgetItem(label)
            first.setData(wt.ID_ROLE, int(label) if label.isdigit() else None)
            if not label.isdigit():
                f = first.font()
                f.setBold(True)
                first.setFont(f)
            t.setItem(r, 0, first)
            for c, (text, value) in enumerate(cells, start=1):
                it = QTableWidgetItem(text)
                it.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                if value is not None:
                    it.setData(wt.SORT_ROLE, value)
                    unit = "N*m" if c >= 5 else "N"
                    it.setToolTip(f"{REACTION_COLUMNS[c]} = {value!r} {unit} (computed value, bridge frame)")
                t.setItem(r, c, it)
        t.resizeColumnsToContents()
        self.reactions_title.setText(title)
        self.reactions_note.setText(note)
        for w in (self.reactions_title, self.reactions_table, self.reactions_note):
            w.setVisible(True)

    def clear_reactions(self) -> None:
        self.reactions_table.setRowCount(0)
        self.reactions_title.setText("SUPPORT REACTIONS")
        self.reactions_note.setText("")
        for w in (self.reactions_title, self.reactions_table, self.reactions_note):
            w.setVisible(False)

    @property
    def reactions_shown(self) -> bool:
        return self.reactions_table.rowCount() > 0 and not self.reactions_table.isHidden()

    def clear(self) -> None:
        self.file_result = None
        if hasattr(self, "reactions_table"):
            self.clear_reactions()
        self._hide_file_widgets()
        if hasattr(self, "table"):
            _set_columns(self.table, wr.COLUMNS, wr.FRAME_NOTE)
        super().clear()


# ---------------------------------------------------------------- Selection panel
def panel_html(fr: Optional[wrf.FileResult], node: int) -> str:
    if fr is None or not fr.accepted or node not in fr.values:
        return ""
    d = fr.displacement
    title = ("DISPLACEMENT — SYNTHETIC BENCHMARK" if fr.is_synthetic
             else f"DISPLACEMENT — CONCEPTUAL REVISED BRIDGE MODEL ({fr.revision})" if fr.is_revised
             else "DISPLACEMENT — ANALYSIS RESULT FILE")
    out = [wt._sec(title)]
    if fr.is_synthetic:
        out.append(f'<p class="row"><span class="un">{wt._esc(wrf.KIND_LABEL[wrf.KIND_SYNTHETIC])}</span></p>')
    elif fr.is_revised:
        out.append(f'<p class="row"><span class="un">{wt._esc(wrf.kind_text(fr))}</span></p>')
    out.append(wt._row("Load case:", f"{fr.case_id} · {wrf.state_text(fr)}"))
    v = d.values[node]
    for k in range(6):
        out.append(wt._row(f"{wrf.COMPONENT_LABELS[wrf.DISP_ORDER[k]]} =",
                           wrf.component_text(fr, node, k) + (" mm" if k < 3 else " mrad")))
        if k == 2:
            out.append(wt._row("|U| =", f"{wr.fmt_mm(d.magnitude[node])} mm "
                                        f"(rank {d.rank[node]} of {len(d.values)})"))
    out.append(f'<p class="note">{wt._esc(wrf.FRAME_NOTE)} Source: {wt._esc(fr.path)}. SI values: '
               f'{wt._esc(", ".join(f"{wrf.DISP_ORDER[k]} {v[k]!r}" for k in range(6)))} (m, rad).</p>')
    return "".join(out)
