"""GUI smoke test for a machine that HAS PyQt6:   python main.py --guitest
Runs offscreen (no window needed), makes errors raise instead of being swallowed, and exercises the same paths as a user session:
solve (real worker thread), every view mode, member / node / full reports with the diagrams, the load editor, unit switching,
picking and exports.  Prints PASS/FAIL per step and exits non-zero on any failure; tracebacks are also written to diagnostics/."""
from __future__ import annotations

import os
import sys
import tempfile
import traceback


def run():
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PyQt6.QtCore import QPointF
    from PyQt6.QtWidgets import QApplication, QMessageBox
    from . import diagnostics
    from gg_solver.project import Project
    from gg_solver import export as X
    from .main_window import MainWindow
    from .structural_view import MODES
    from .dialogs import ReportDialog
    from .load_editor import LoadEditorDialog
    diagnostics.STRICT = True
    QMessageBox.warning = staticmethod(lambda *a, **k: None)              # never block on a modal box
    QMessageBox.information = staticmethod(lambda *a, **k: None)
    QMessageBox.question = staticmethod(lambda *a, **k: QMessageBox.StandardButton.Yes)
    app = QApplication.instance() or QApplication(sys.argv[:1])
    P = Project()
    results, ctx = [], {}

    def step(name):
        def deco(fn):
            try:
                msg = fn()
                results.append((name, True, msg or ""))
            except Exception:
                tb = traceback.format_exc()
                diagnostics.log_text(f"guitest step '{name}' failed\n{tb}")
                results.append((name, False, tb))
            return fn
        return deco

    @step("build main window (3D bridge)")
    def _():
        ctx["win"] = MainWindow(P, "3D")
        ctx["win"].resize(1200, 800)
        ctx["win"].show()
        return f"{len(P.model.members)} members"

    win = ctx.get("win")
    if win is None:
        return _finish(results)

    @step("solve in the background thread + automatic code check")
    def _():
        win.solve(then_check=True)
        win._worker.wait(120000)
        for _ in range(50):
            app.processEvents()
        assert P.combo_results and P.checks, f"no results after the worker finished (last error: {P.last_error})"
        return f"{len(P.combo_results)} combinations, {len(P.checks)} members checked"

    @step("paint every view mode")
    def _():
        key = P.result_keys()[3][0]
        for mode in MODES:
            win.view.set_mode(mode, key)
            assert not win.view.grab().isNull(), mode
        return f"{len(MODES)} modes"

    @step("pick a member and a node by mouse position")
    def _():
        v = win.view
        v.set_mode("undeformed")
        v.grab()
        g = v._geometry()
        nsx, nsy, sx, sy = v._last
        n = 120
        v.pick_mode = "member"
        hit = v._do_pick(QPointF(float((sx[n, 0] + sx[n, -1]) / 2), float((sy[n, 0] + sy[n, -1]) / 2)))
        assert hit and hit[0] == "member", hit
        v.pick_mode = "node"
        hit2 = v._do_pick(QPointF(float(nsx[40]), float(nsy[40])))
        assert hit2 and hit2[0] == "node", hit2
        v.pick_mode = "member"
        return f"member {hit[1]}, node {hit2[1]}"

    @step("member report dialog with the 8 diagrams (Envelope and a single combination)")
    def _():
        mid = max((k for k, c in P.checks.items() if c.supported), key=lambda k: P.checks[k].unity)
        out = []
        for loading in ("Envelope", P.result_keys()[12][0]):
            d = ReportDialog(P, "member", mid, win, loading)
            d.expanded.setChecked(True)
            html = d.browser.toHtml()
            assert len(d.browser.svgs) == 8, f"{len(d.browser.svgs)} diagrams"
            img = d.browser.loadResource(2, __import__("PyQt6.QtCore", fromlist=["QUrl"]).QUrl("diag0"))
            assert img is not None and not img.isNull(), "diagram image could not be rendered (QtSvg?)"
            assert "Unity check" in html and "<img" in html
            out.append(f"{len(html)} chars")
        return ", ".join(out)

    @step("node report and full report dialogs")
    def _():
        nid = next(iter(P.model.supports))
        assert "Displacements" in ReportDialog(P, "node", nid, win).browser.toHtml()
        assert "Calculation Report" in ReportDialog(P, "full", None, win).browser.toHtml()

    @step("load editor: add / edit / delete loads, cases and combinations")
    def _():
        dlg = LoadEditorDialog(P, win.view, win)
        cid = P.new_case("guitest", "L")
        dlg.refresh_all()
        dlg.n_case.setCurrentIndex(dlg.n_case.findData(cid))
        dlg.n_node.setText("10")
        dlg.n_f[1].setText("-5")
        dlg._add_nodal()
        dlg.m_case.setCurrentIndex(dlg.m_case.findData(cid))
        dlg.m_member.setText("5")
        dlg.m_w1.setText("3")
        dlg._add_member()
        dlg.k_name.setText("guitest combo")
        dlg.k_fac.setText(f"1.2*D, 1.0*case:{cid}")
        dlg._add_combo()
        assert len(P.model.cases[cid].loads) == 2 and P.is_stale()
        dlg.t_nodal.selectRow(0)
        dlg.n_f[1].setText("-7")
        dlg._upd_nodal()
        assert abs(P.model.cases[cid].loads[0].fy + 7) < 1e-9
        dlg.t_nodal.clearSelection()
        dlg.t_nodal.setCurrentCell(-1, -1)
        try:
            dlg._selected_row_data(dlg.t_nodal)
            raise AssertionError("no-selection error was swallowed")
        except ValueError:
            pass                                                       # reaches _run, which shows it to the user
        dlg._upd_nodal()                                               # must show a message, not crash
        dlg.t_nodal.selectRow(0)
        dlg._del_nodal()
        assert len(P.model.cases[cid].loads) == 1
        win._loads_changed()
        return "ok"

    @step("material selector lists the Excel database and applies a material to the selected members")
    def _():
        assert win.mat_combo.count() == 41, f"{win.mat_combo.count()} materials listed"
        mid = next(m.id for m in P.model.members.values() if m.group == "Tower")
        win.view.sel_members = {mid}
        win._member_selected(mid)
        win.mat_combo.setCurrentIndex(win.mat_combo.findData("A572 Gr.50"))
        win.apply_material()
        assert P.model.members[mid].material == "A572 Gr.50", P.model.members[mid].material
        assert P.is_stale()
        win.mat_group.setChecked(True)
        win.apply_material()
        assert all(m.material == "A572 Gr.50" for m in P.model.members.values() if m.group == "Tower")
        return "A572 Gr.50 applied to the member, then to its whole group"

    @step("solve again with the new loads, then switch units and reopen a report")
    def _():
        win.solve(then_check=True)
        win._worker.wait(120000)
        for _ in range(50):
            app.processEvents()
        assert not P.is_stale()
        for name in ("Imperial (kip, ft, in)", "Metric (N, mm)", "Metric (kN, m, mm)"):
            win._set_units(name)
            mid = next(iter(P.model.members))
            html = ReportDialog(P, "member", mid, win).browser.toHtml()
            assert len(html) > 2000
        return "ok"

    @step("modal analysis (background thread), mode-shape display, modal dialog, response-spectrum cases")
    def _():
        from .modal_dialog import ModalDialog
        win.run_modal(6)
        win._mworker.wait(120000)
        for _ in range(50):
            app.processEvents()
        assert P.modal is not None and not P.modal_stale(), f"no modal results (last error: {P.last_error})"
        win._show_mode(1)
        assert not win.view.grab().isNull()
        dlg = ModalDialog(P, win)
        assert dlg.t_modes.rowCount() == P.modal.n_modes
        P.enable_response_spectrum()
        win.solve(then_check=True)
        win._worker.wait(180000)
        for _ in range(50):
            app.processEvents()
        assert P.rsa_info and any(c.spectrum and c.id in P.case_results for c in P.model.cases.values()), f"RSA missing ({P.last_error})"
        return f"T1 = {P.modal.period[0]:.2f} s, RSX base shear {P.rsa_info['X'].base_shear:,.0f} kN"

    @step("exports (Excel, CSV, DXF, flat file, drawing PDF, report)")
    def _():
        t = tempfile.mkdtemp()
        X.export_results_excel(P, f"{t}/r.xlsx"); X.export_model_excel(P.model, f"{t}/m.xlsx"); X.export_results_csv(P, f"{t}/csv")
        X.export_dxf(P.model, f"{t}/m.dxf"); X.export_flat_file(P.model, f"{t}/m.flat"); X.export_drawing_set_pdf(P, f"{t}/d.pdf")
        X.export_report_html(P, f"{t}/r.html"); X.export_report_pdf(P, f"{t}/r.pdf")
        return t

    return _finish(results)


def _finish(results):
    bad = 0
    for name, ok, msg in results:
        print(("PASS  " if ok else "FAIL  ") + name + ("" if ok and not msg else "  ->  " + (msg if ok else "\n" + msg)))
        bad += (not ok)
    print(f"\nGUI smoke test: {len(results) - bad}/{len(results)} steps passed")
    return 1 if bad else 0
