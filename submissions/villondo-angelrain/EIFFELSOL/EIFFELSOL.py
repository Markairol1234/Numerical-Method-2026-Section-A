"""NUMSOL Eiffel Tower Model Studio — Rev 5.1 load-case integration.

This revision carries the Rev 4.1 load-case catalogue into the Rev 5.1
approval-gated FEM workflow. It does NOT invent load magnitudes.

Required input:
  NUMSOL_PRESENTATION_PACK/analysis_inputs/nodal_loads.csv
  columns: load_case,node_id,fx_n,fy_n,fz_n

Each of the 12 cases must have explicit nodal-load rows in that file before
it can be analyzed. Combination rows must be prepared and reviewed separately;
this launcher does not silently infer the dead-load (D) definition or create
LRFD/ASD force vectors.
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import os
import sys
from pathlib import Path

os.environ.setdefault(
    "QTWEBENGINE_CHROMIUM_FLAGS",
    "--use-gl=angle --ignore-gpu-blocklist --enable-webgl",
)

from PyQt6.QtCore import QObject, pyqtSlot, QUrl, pyqtSignal
from PyQt6.QtGui import QAction
from PyQt6.QtPrintSupport import QPrinter
from PyQt6.QtWidgets import (
    QApplication, QMainWindow, QMessageBox, QStatusBar, QFileDialog,
    QInputDialog, QDialog, QFormLayout, QLineEdit, QCheckBox, QComboBox,
    QDialogButtonBox, QDoubleSpinBox, QSpinBox, QMenu,
)
from PyQt6.QtWebEngineWidgets import QWebEngineView
from PyQt6.QtWebEngineCore import (
    QWebEngineSettings,
    QWebEngineProfile,
)
from PyQt6.QtWebChannel import QWebChannel


PROJECT_DIR = Path(__file__).resolve().parent
GENERATOR_PATH = PROJECT_DIR / "Rev4_Eiffel_Tower_Dashboard_Cleanup.py"
HTML_PATH = PROJECT_DIR / "Cube_FEM_Studio_Dashboard.html"

PACK_DIR = PROJECT_DIR / "NUMSOL_PRESENTATION_PACK"
SOLVER_PATH = PACK_DIR / "solver" / "numsol_3d_truss.py"
ANALYSIS_DIR = PACK_DIR / "analysis_inputs"
LOAD_CASES_FILE = ANALYSIS_DIR / "nodal_loads.csv"

# IDs and labels are transcribed from the Rev 4.1 selector.
LOAD_CASES = {
    "LC1": "Load Case 1 - DEAD / SELF WEIGHT",
    "LC2": "Load Case 2 - ROOF DEAD",
    "LC3": "Load Case 3 - ROOF LIVE",
    "LC4": "Load Case 4 - ROOF BEAM CENTER LOAD",
    "LC5": "Load Case 5 - WIND X",
    "LC6": "Load Case 6 - WIND Z",
    "LC7": "Load Case 7 - SEISMIC X",
    "LC8": "Load Case 8 - SEISMIC Z",
    "LC9": "Load Case 9 - TEMPERATURE +15C",
    "C1": "LRFD Combination 1 - 1.4D",
    "ASD13": "ASD Combination 13 - D",
    "ASD15": "ASD Combination 15 - D",
}
DEFAULT_LOAD_CASE = "LC1"


def load_solver():
    """Import the approval-gated solver from the presentation pack."""
    if not SOLVER_PATH.is_file():
        raise FileNotFoundError(f"Solver not found: {SOLVER_PATH}")
    spec = importlib.util.spec_from_file_location("numsol_3d_truss", SOLVER_PATH)
    if spec is None or spec.loader is None:
        raise ImportError(f"Cannot load solver module: {SOLVER_PATH}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def assigned_load_cases():
    """Return load-case IDs present in nodal_loads.csv; missing file means none.

    A missing load file must not prevent the visualization dashboard from opening.
    Analysis remains blocked by run_assigned_analysis until reviewed inputs exist.
    """
    if not LOAD_CASES_FILE.is_file():
        return []
    import pandas as pd

    df = pd.read_csv(LOAD_CASES_FILE)
    required_columns = {"load_case", "node_id", "fx_n", "fy_n", "fz_n"}
    missing_columns = required_columns - set(df.columns)
    if missing_columns:
        raise ValueError(
            "nodal_loads.csv is missing required columns: "
            + ", ".join(sorted(missing_columns))
        )
    return sorted(
        df["load_case"].astype(str).str.strip().dropna().unique().tolist()
    )


def validate_load_case_catalog():
    """Check load-case coverage without making the dashboard depend on the CSV."""
    present = set(assigned_load_cases())
    missing = [case_id for case_id in LOAD_CASES if case_id not in present]
    unknown = sorted(present - set(LOAD_CASES))
    return {
        "file_exists": LOAD_CASES_FILE.is_file(),
        "file_path": str(LOAD_CASES_FILE),
        "present": sorted(present),
        "missing": missing,
        "unknown": unknown,
    }


def run_assigned_analysis(load_case: str = DEFAULT_LOAD_CASE):
    """Run one selected case through the existing solver approval gates."""
    load_case = str(load_case).strip()
    if load_case not in LOAD_CASES:
        raise ValueError(
            f"Unknown load case {load_case!r}. Valid IDs: "
            + ", ".join(LOAD_CASES)
        )

    catalog = validate_load_case_catalog()
    if load_case in catalog["missing"]:
        raise ValueError(
            f"{load_case} ({LOAD_CASES[load_case]}) has no explicit rows in "
            f"{LOAD_CASES_FILE}. Missing cases: {', '.join(catalog['missing'])}. "
            "No loads have been fabricated."
        )

    solver = load_solver()
    frames = solver.read_inputs()
    solver.production_approval_gate(load_case)
    nodes, members, sections, materials, restraints, loads = frames
    members = solver.apply_assignment_queue(members)

    try:
        disp, react, mem, summary = solver.solve_from_frames(
            nodes, members, sections, materials, restraints, loads, load_case
        )
        def table_records(value):
            if hasattr(value, "to_dict"):
                try:
                    return value.to_dict(orient="records")
                except TypeError:
                    return value.to_dict()
            if hasattr(value, "tolist"):
                return value.tolist()
            return value

        return {
            "status": "SOLVED",
            "load_case": load_case,
            "load_case_name": LOAD_CASES[load_case],
            "summary": table_records(summary),
            "displacements": table_records(disp),
            "reactions": table_records(react),
            "member_results": table_records(mem),
        }
    except ValueError as exc:
        return {
            "status": "WITHHELD",
            "load_case": load_case,
            "load_case_name": LOAD_CASES[load_case],
            "reason": (
                "Structural result withheld by the solver: "
                + str(exc)
                + " (educational — see ANALYSIS_READINESS.md)"
            ),
        }


def load_generator():
    if not GENERATOR_PATH.is_file():
        raise FileNotFoundError(
            f"Dashboard generator not found: {GENERATOR_PATH}"
        )
    spec = importlib.util.spec_from_file_location(
        "numsol_dashboard_generator", GENERATOR_PATH
    )
    if spec is None or spec.loader is None:
        raise ImportError(f"Cannot load dashboard generator: {GENERATOR_PATH}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def install_webchannel_bridge(html_path: Path):
    """Ensure the Rev 4.1 case selector exists and connect it to the solver."""
    import re

    html = html_path.read_text(encoding="utf-8")
    option_markup = (
        '<div class="control-section-title">Load Case Selector</div>\\n'
        '<div class="control-row" style="flex-direction:column;align-items:stretch;gap:6px;">\\n'
        '<select id="activeLoadCase" style="width:100%;">'
        + "".join(
            f'<option value="{case_id}">{label}</option>'
            for case_id, label in LOAD_CASES.items()
        )
        + '</select>\\n'
        '<button type="button" onclick="runAnalysis()" '
        'style="padding:7px 10px;border-radius:7px;cursor:pointer;">'
        'Run Selected Load Case</button>\\n</div>'
    )
    selector_pattern = re.compile(
        r"<select\s+[^>]*id=['\"]activeLoadCase['\"][^>]*>.*?</select>",
        re.IGNORECASE | re.DOTALL,
    )
    if selector_pattern.search(html):
        html = selector_pattern.sub(
            '<select id="activeLoadCase" style="width:100%;">'
            + "".join(
                f'<option value="{case_id}">{label}</option>'
                for case_id, label in LOAD_CASES.items()
            )
            + '</select>',
            html,
            count=1,
        )
    elif 'id="control-panel-card"' in html:
        html = html.replace(
            '<div id="control-panel-card">',
            '<div id="control-panel-card">\\n' + option_markup,
            1,
        )
    else:
        html = html.replace("</body>", option_markup + "\\n</body>", 1)

    bridge_script = r"""
<script src="qrc:///qtwebchannel/qwebchannel.js"></script>
<script>
(function () {
  function connectNUMSOLBridge() {
    if (!window.qt || typeof QWebChannel === "undefined") {
      window.setTimeout(connectNUMSOLBridge, 50);
      return;
    }
    new QWebChannel(qt.webChannelTransport, function (channel) {
      window.numsolBridge = channel.objects.numsolBridge;
      window.runAnalysis = function () {
        const selector = document.getElementById("activeLoadCase");
        const selectedCase = selector ? selector.value : "LC1";
        window.numsolBridge.runAnalysis(selectedCase);
      };
      const selector = document.getElementById("activeLoadCase");
      if (selector) {
        const valid = new Set(Object.keys(window.numsolLoadCaseNames || {}));
        // Keep the Rev 4.1 selector options; Python validates the selected ID.
        selector.title = "Selected case is sent to the Rev 5.1 FEM solver when Run Analysis is clicked.";
      }
    });
  }
  connectNUMSOLBridge();
})();
</script>
"""
    if "window.numsolBridge" not in html:
        if "</body>" in html:
            html = html.replace("</body>", bridge_script + "\n</body>", 1)
        else:
            html += bridge_script
        html_path.write_text(html, encoding="utf-8")


class SolverBridge(QObject):
    status_changed = pyqtSignal(str)
    result_ready = pyqtSignal(str)

    @pyqtSlot(str)
    def runAnalysis(self, load_case):
        try:
            result = run_assigned_analysis(load_case)
            if result["status"] == "SOLVED":
                summary = result.get("summary", {})
                max_disp = summary.get("max_resultant_displacement_m")
                message = (
                    f"{load_case}: SOLVED"
                    + (f" | max resultant displacement = {max_disp:g} m"
                       if isinstance(max_disp, (int, float)) else "")
                )
            else:
                message = f"{load_case}: WITHHELD — {result.get('reason', '')}"
        except Exception as exc:
            message = f"{load_case}: NOT RUN — {exc}"
        self.status_changed.emit(message)
        self.result_ready.emit(json.dumps(result if 'result' in locals() else {
            "status": "NOT_RUN", "load_case": str(load_case), "reason": message
        }, default=str))


class PrintGraphicsDialog(QDialog):
    """Drawing-set settings based on the supplied Print Graphics reference."""
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Print Graphics: Drawing Set")
        self.setMinimumWidth(390)
        form = QFormLayout(self)
        self.paper = QComboBox(); self.paper.addItems(["A1", "A2", "A3", "A4"])
        self.prefix = QLineEdit("SK-")
        self.first_sheet = QSpinBox(); self.first_sheet.setRange(1, 9999); self.first_sheet.setValue(1)
        self.font_size = QDoubleSpinBox(); self.font_size.setRange(0.5, 20); self.font_size.setValue(2.5)
        self.date = QCheckBox(); self.date.setChecked(True)
        self.comment = QLineEdit()
        self.scale_text = QDoubleSpinBox(); self.scale_text.setRange(0.1, 20); self.scale_text.setValue(1.0)
        self.scale_symbols = QDoubleSpinBox(); self.scale_symbols.setRange(0.1, 20); self.scale_symbols.setValue(1.0)
        self.drawing_scale = QLineEdit()
        self.sections = QLineEdit()
        self.member_tags = QComboBox(); self.member_tags.addItems(["id", "name", "omit"])
        self.far_face = QComboBox(); self.far_face.addItems(["omit", "show"])
        self.general = QCheckBox(); self.general.setChecked(True)
        self.elevations = QCheckBox(); self.elevations.setChecked(True)
        self.cross_sections = QCheckBox(); self.cross_sections.setChecked(True)
        self.plans = QCheckBox(); self.plans.setChecked(True)
        for label, widget in [
            ("Paper size", self.paper), ("Sketch Prefix", self.prefix),
            ("Sketch # (first sheet)", self.first_sheet), ("Font Size (title block, mm)", self.font_size),
            ("Date and Time", self.date), ("Comment (title block)", self.comment),
            ("Scale Factor: Text", self.scale_text), ("Scale Factor: Symbols, Diagrams", self.scale_symbols),
            ("Drawing scale 1s (blank = chosen from extents)", self.drawing_scale),
            ("Section stations, X in metres (blank = automatic)", self.sections),
            ("Member tags", self.member_tags), ("Far face of a symmetric structure", self.far_face),
            ("Sheet: General arrangement", self.general), ("Sheet: Part elevations", self.elevations),
            ("Sheet: Cross-sections", self.cross_sections), ("Sheet: Plans", self.plans),
        ]: form.addRow(label, widget)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept); buttons.rejected.connect(self.reject); form.addRow(buttons)

    def settings(self):
        return {"paper_size": self.paper.currentText(), "sketch_prefix": self.prefix.text(),
                "first_sheet": self.first_sheet.value(), "font_size_mm": self.font_size.value(),
                "include_date_time": self.date.isChecked(), "comment": self.comment.text(),
                "scale_text": self.scale_text.value(), "scale_symbols": self.scale_symbols.value(),
                "drawing_scale": self.drawing_scale.text(), "section_stations": self.sections.text(),
                "member_tags": self.member_tags.currentText(), "far_face": self.far_face.currentText(),
                "sheets": {"general_arrangement": self.general.isChecked(),
                           "part_elevations": self.elevations.isChecked(),
                           "cross_sections": self.cross_sections.isChecked(), "plans": self.plans.isChecked()}}


def build_parser():
    parser = argparse.ArgumentParser(
        description="NUMSOL Rev 5.1 Eiffel Tower solver load-case runner"
    )
    parser.add_argument(
        "--analyze", action="store_true",
        help="run one selected load case without opening the GUI",
    )
    parser.add_argument(
        "--load-case", choices=tuple(LOAD_CASES), default=DEFAULT_LOAD_CASE,
        help="load case ID to analyze (default: LC1)",
    )
    parser.add_argument(
        "--list-load-cases", action="store_true",
        help="list the Rev 4.1 case catalogue and input coverage",
    )
    return parser


def main() -> int:
    args, qt_args = build_parser().parse_known_args()

    if args.list_load_cases:
        try:
            coverage = validate_load_case_catalog()
        except Exception as exc:
            print(json.dumps({"error": str(exc), "catalogue": LOAD_CASES}, indent=2))
            return 2
        print(json.dumps({
            "catalogue": LOAD_CASES,
            "input_coverage": coverage,
            "note": (
                "Presence in nodal_loads.csv confirms only that rows exist; "
                "it does not approve load magnitudes, combinations, or design basis."
            ),
        }, indent=2))
        return 0

    if args.analyze:
        try:
            result = run_assigned_analysis(args.load_case)
            print(json.dumps(result, indent=2, default=str))
            return 0 if result["status"] == "SOLVED" else 2
        except Exception as exc:
            print(json.dumps({
                "status": "NOT_RUN",
                "load_case": args.load_case,
                "load_case_name": LOAD_CASES[args.load_case],
                "reason": str(exc),
            }, indent=2))
            return 2

    app = QApplication([sys.argv[0], *qt_args])
    app.setApplicationName("NUMSOL Eiffel Tower Model Studio")
    settings = QWebEngineProfile.defaultProfile().settings()
    settings.setAttribute(QWebEngineSettings.WebAttribute.WebGLEnabled, True)
    settings.setAttribute(
        QWebEngineSettings.WebAttribute.LocalContentCanAccessRemoteUrls, True
    )
    settings.setAttribute(
        QWebEngineSettings.WebAttribute.LocalContentCanAccessFileUrls, True
    )

    try:
        generator = load_generator()
        generator.generate_interactive_ui(str(HTML_PATH))
        install_webchannel_bridge(HTML_PATH)
    except Exception as exc:
        QMessageBox.critical(
            None, "NUMSOL Model Input Error",
            f"Dashboard/load-case setup failed:\n\n{exc}\n\n"
            "Check the generator, model CSV files, and analysis_inputs/nodal_loads.csv."
        )
        return 1

    # Load-case coverage is diagnostic only: a missing nodal_loads.csv must
    # never block opening the model/dashboard visualization.
    coverage = validate_load_case_catalog()

    window = QMainWindow()
    window.setWindowTitle("NUMSOL — Eiffel Tower Model Studio | Rev 5.2.1")
    window.resize(1500, 950)
    window.last_result = None
    window.current_project = None

    view = QWebEngineView(window)
    channel = QWebChannel(view.page())
    bridge = SolverBridge()
    channel.registerObject("numsolBridge", bridge)
    view.page().setWebChannel(channel)
    view.load(QUrl.fromLocalFile(str(HTML_PATH.resolve())))
    window.setCentralWidget(view)

    status = QStatusBar(window)
    missing = coverage["missing"]
    if not coverage["file_exists"]:
        status.showMessage(
            "DASHBOARD READY — nodal_loads.csv not found; structural analysis is disabled until reviewed loads are supplied."
        )
    elif missing:
        status.showMessage(
            "DASHBOARD READY — load-case rows missing: " + ", ".join(missing)
        )
    else:
        status.showMessage(
            "12 load-case IDs found in nodal_loads.csv; engineering approval "
            "and solver checks still apply."
        )
    bridge.status_changed.connect(status.showMessage)
    bridge.result_ready.connect(lambda payload: setattr(window, "last_result", json.loads(payload)))
    window.setStatusBar(status)

    # Native desktop menus keep the existing web dashboard intact.
    def info(title, body): QMessageBox.information(window, title, body)
    def open_project():
        path, _ = QFileDialog.getOpenFileName(window, "Open Project / Dashboard", str(PROJECT_DIR),
                                              "Project files (*.html *.json *.csv *.py);;All files (*.*)")
        if path:
            window.current_project = Path(path)
            if path.lower().endswith(('.html', '.htm')): view.load(QUrl.fromLocalFile(str(Path(path).resolve())))
            else: info("Project selected", f"Selected file:\n{path}\n\nThe active dashboard remains open.")
    def save_dashboard():
        path, _ = QFileDialog.getSaveFileName(window, "Save Dashboard", str(HTML_PATH), "HTML Dashboard (*.html)")
        if path:
            Path(path).write_text(HTML_PATH.read_text(encoding='utf-8'), encoding='utf-8')
            info("Saved", f"Dashboard saved to:\n{path}")
    def save_as(): save_dashboard()
    def append_data():
        path, _ = QFileDialog.getOpenFileName(window, "Append CSV Data", str(PROJECT_DIR), "CSV files (*.csv)")
        if not path: return
        try:
            import pandas as pd
            target = LOAD_CASES_FILE if Path(path).name == LOAD_CASES_FILE.name else ANALYSIS_DIR / Path(path).name
            ANALYSIS_DIR.mkdir(parents=True, exist_ok=True)
            incoming = pd.read_csv(path)
            if target.exists():
                existing = pd.read_csv(target); incoming = pd.concat([existing, incoming], ignore_index=True)
            incoming.to_csv(target, index=False)
            info("Append complete", f"Data appended/saved to:\n{target}")
        except Exception as exc: QMessageBox.critical(window, "Append failed", str(exc))
    def import_file():
        path, _ = QFileDialog.getOpenFileName(window, "Import Input File", str(PROJECT_DIR),
                                              "Input files (*.csv *.json *.xlsx);;All files (*.*)")
        if path: info("Import", f"Selected input file:\n{path}\n\nUse Append to merge CSV rows into the analysis input file.")
    def export_json():
        if not window.last_result:
            info("No results", "Run a load case first. Only solver-produced results can be exported."); return
        path, _ = QFileDialog.getSaveFileName(window, "Export Result", "NUMSOL_result.json", "JSON (*.json)")
        if path: Path(path).write_text(json.dumps(window.last_result, indent=2, default=str), encoding="utf-8")
    def export_excel():
        if not window.last_result:
            info("No results", "Run a load case first. Only solver-produced results can be exported."); return
        path, _ = QFileDialog.getSaveFileName(window, "Export Excel Result", "NUMSOL_result.xlsx", "Excel Workbook (*.xlsx)")
        if not path: return
        try:
            from openpyxl import Workbook
            from openpyxl.styles import Font, PatternFill, Alignment
            wb = Workbook(); ws = wb.active; ws.title = "Solver Result"
            ws.append(["NUMSOL Eiffel Tower Model Studio — Solver Result"]); ws.append([])
            for k, v in window.last_result.items():
                if isinstance(v, list) and v and isinstance(v[0], dict):
                    data_ws = wb.create_sheet(k[:31].replace("/", "-"))
                    headers = list(v[0].keys()); data_ws.append(headers)
                    for record in v: data_ws.append([record.get(h, "") for h in headers])
                    for cell in data_ws[1]: cell.font = Font(bold=True)
                    data_ws.freeze_panes = "A2"; data_ws.auto_filter.ref = data_ws.dimensions
                    for col in data_ws.columns:
                        data_ws.column_dimensions[col[0].column_letter].width = min(40, max(12, max(len(str(c.value or '')) for c in col)+2))
                elif isinstance(v, dict):
                    ws.append([k, ""]);
                    for sk, sv in v.items(): ws.append([sk, str(sv)])
                else: ws.append([k, str(v)])
            for cell in ws[1]: cell.font = Font(bold=True, size=14)
            for col in ws.columns:
                ws.column_dimensions[col[0].column_letter].width = min(55, max(14, max(len(str(c.value or '')) for c in col)+2))
            meta = wb.create_sheet("Export Notes"); meta.append(["Note", "This workbook contains only values returned by the Rev 5.1 solver."])
            meta.append(["Approval", "A SOLVED status does not replace engineering review or design approval."])
            wb.save(path); info("Excel exported", f"Workbook saved to:\n{path}")
        except Exception as exc: QMessageBox.critical(window, "Excel export failed", str(exc))
    def export_pdf():
        if not window.last_result:
            info("No results", "Run a load case first. Only solver-produced results can be exported."); return
        path, _ = QFileDialog.getSaveFileName(window, "Export PDF Result", "NUMSOL_result.pdf", "PDF (*.pdf)")
        if not path: return
        try:
            from reportlab.lib.pagesizes import A4
            from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle
            from reportlab.lib import colors
            from reportlab.lib.styles import getSampleStyleSheet
            doc = SimpleDocTemplate(path, pagesize=A4); styles = getSampleStyleSheet(); story = []
            story += [Paragraph("NUMSOL — Eiffel Tower Model Studio", styles['Title']),
                      Paragraph("Finite Element Solver Result Report", styles['Heading2']), Spacer(1, 12)]
            rows = [["Field", "Value"]]
            for k, v in window.last_result.items():
                if isinstance(v, dict):
                    rows.append([k, ""])
                    rows.extend([["  "+str(sk), str(sv)] for sk, sv in v.items()])
                else: rows.append([str(k), str(v)])
            table = Table(rows, colWidths=[150, 350]); table.setStyle(TableStyle([
                ('BACKGROUND',(0,0),(-1,0),colors.HexColor('#24364b')), ('TEXTCOLOR',(0,0),(-1,0),colors.white),
                ('GRID',(0,0),(-1,-1),0.35,colors.grey), ('VALIGN',(0,0),(-1,-1),'TOP'),
                ('FONTNAME',(0,0),(-1,0),'Helvetica-Bold'), ('ROWBACKGROUNDS',(0,1),(-1,-1),[colors.white,colors.whitesmoke])]))
            story += [table, Spacer(1, 14), Paragraph("Engineering note: This report reproduces the solver response. It is not a stamped design document or independent engineering approval.", styles['Italic'])]
            doc.build(story); info("PDF exported", f"Report saved to:\n{path}")
        except Exception as exc: QMessageBox.critical(window, "PDF export failed", str(exc))
    def print_graphics():
        dialog = PrintGraphicsDialog(window)
        if dialog.exec() != QDialog.DialogCode.Accepted: return
        settings = dialog.settings()
        path, _ = QFileDialog.getSaveFileName(window, "Save Drawing Set PDF", "NUMSOL_Drawing_Set.pdf", "PDF (*.pdf)")
        if not path: return
        # Print the currently displayed dashboard to PDF; options are retained in a sidecar.
        printer = QPrinter(QPrinter.PrinterMode.HighResolution); printer.setOutputFormat(QPrinter.OutputFormat.PdfFormat); printer.setOutputFileName(path)
        view.page().printToPdf(path)
        Path(path + ".settings.json").write_text(json.dumps(settings, indent=2), encoding='utf-8')
        info("Drawing PDF requested", f"Dashboard PDF: {path}\nDrawing-set settings: {path}.settings.json\n\nNote: the current dashboard renderer supplies the visible drawing. The selected sheet filters and CAD-specific drawing scales are saved as settings but are not yet interpreted by the HTML renderer.")
    def validation_report():
        checks = []
        for label, file in [("Dashboard generator", GENERATOR_PATH), ("FEM solver", SOLVER_PATH), ("Load input CSV", LOAD_CASES_FILE)]:
            checks.append(f"{'PASS' if file.is_file() else 'MISSING'} — {label}: {file}")
        try:
            coverage_now = validate_load_case_catalog()
            checks.append(f"{'PASS' if coverage_now['file_exists'] else 'MISSING'} — Load input file: {coverage_now['file_path']}")
            checks.append(f"PASS — Load cases present: {', '.join(coverage_now['present']) or 'none'}")
            checks.append(f"MISSING — Load cases: {', '.join(coverage_now['missing']) or 'none'}")
            checks.append(f"UNKNOWN — Load cases: {', '.join(coverage_now['unknown']) or 'none'}")
        except Exception as exc: checks.append(f"FAIL — Load input validation: {exc}")
        checks.append("NOTE — Presence of load rows does not verify magnitudes, combinations, material properties, or design basis.")
        QMessageBox.information(window, "Validation Report (RISA verification problems)", "\n\n".join(checks))
    def about(): info("About", "NUMSOL — Eiffel Tower Model Studio\nRev 5.2.1 | PyQt6 + Three.js dashboard\nApproval-gated educational FEM workflow")
    def context_help(): info("Context Help", "Use the active dashboard controls to inspect the model. Select a load case and run analysis. Export is enabled after a solver result is returned.")
    def capability_audit(): info("Capability Audit", "Available in this launcher: dashboard display, load-case selection, approval-gated analysis, validation report, PDF result export, Excel result export, JSON export, and dashboard PDF printing. CAD-specific drawing sheet generation remains dependent on the dashboard generator.")

    file_menu = window.menuBar().addMenu("File")
    for label, callback in [("New", lambda: info("New", "Start a new project by preparing a separate project folder and model input set.")),
                            ("Open...", open_project), ("Retrieve Backup...", lambda: info("Retrieve Backup", "Choose a backup project using File → Open.")),
                            ("Save", save_dashboard), ("Save As...", save_as), ("Append...", append_data), ("Import", import_file)]:
        act = QAction(label, window); act.triggered.connect(callback); file_menu.addAction(act)
    export_menu = file_menu.addMenu("Export")
    for label, callback in [("PDF Result...", export_pdf), ("Excel Result...", export_excel), ("JSON Result...", export_json)]:
        act = QAction(label, window); act.triggered.connect(callback); export_menu.addAction(act)
    print_menu = file_menu.addMenu("Print")
    act = QAction("Graphics / Drawing Set...", window); act.triggered.connect(print_graphics); print_menu.addAction(act)
    for label, callback in [("Application Settings", lambda: info("Application Settings", "Dashboard and solver paths are defined relative to this launcher file.")), ("Exit", window.close)]:
        act = QAction(label, window); act.triggered.connect(callback); file_menu.addAction(act)
    help_menu = window.menuBar().addMenu("Help")
    for label, callback in [("Help Contents", context_help), ("Context Help (current ribbon tab)", context_help),
                            ("Capability Audit (MABE vs RISA-3D)", capability_audit),
                            ("Validation Report (RISA verification problems)...", validation_report), ("About", about)]:
        act = QAction(label, window); act.triggered.connect(callback); help_menu.addAction(act)

    window.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
