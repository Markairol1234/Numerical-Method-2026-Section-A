# ---- part 3a: append solve_model + helpers ----
p = r"c:/Users/Job/1Final Project/bridge_dashboard_1.1.py"
addition = """

    # --------------------------------------------------------------- solve
    def solve_model(self):
        \"\"\"Run the integrated frame3d_analysis_1.1 static solve and show the
        report, and also call the base dashboard's Solve Model handler.\"\"\"
        try:
            self._get_solver_model()
            self._build_static_report()
        except Exception as exc:  # noqa: BLE001
            self.analysis_status.setText("ERROR: " + str(exc))
            self.analysis_browser.setText("ERROR: " + str(exc) + "\\n")
            self._notify("Analysis error", str(exc))
            return

        report = self._static_results
        lines = []
        lines.append("STATIC ANALYSIS - Sydney Harbour Bridge (frame solver v1.1)")
        lines.append("=" * 78)
        lines.append("Nodes: " + str(report["nodes"]) + ", Members: " + str(report["members"]) + ", DOF: " + str(report["dof"]))
        lines.append("Supports: " + ", ".join(str(n) for n in sorted(self._solver.SUPPORTS)))
        lines.append("")
        lines.append("Nodal displacements (global, m / rad)")
        lines.append("-" * 78)
        if report["U"] is not None:
            for i, n in enumerate(report["node_ids"]):
                row = report["U"][6 * i:6 * i + 6]
                lines.append("  Node " + str(n).rjust(4) + ": " + " ".join(
                    ("%+.6e" % v) for v in row))
        else:
            lines.append("  (no displacements computed)")
        lines.append("")
        lines.append("Support reactions (global, N / N.m)")
        lines.append("-" * 78)
        if report["reactions"] is not None:
            for n in sorted(self._solver.SUPPORTS):
                idx = report["index"][n]
                row = report["reactions"][6 * idx:6 * idx + 6]
                lines.append("  Node " + str(n).rjust(4) + ": " + " ".join(
                    ("%+.6e" % v) for v in row))
        lines.append("")
        lines.append("Member axial forces (tension positive, N)")
        lines.append("-" * 78)
        if report["members"] is not None:
            for m in report["members"]:
                lines.append("  Mem " + str(m["id"]).rjust(4) + ": " + ("%+.6e" % m.get("axial", 0.0)))
        lines.append("")
        lines.append("Extreme member forces (axial, N)")
        lines.append("-" * 78)
        if report["members"] is not None:
            axial = [abs(m.get("axial", 0.0)) for m in report["members"]]
            if axial:
                ext = max(axial)
                worst = axial.index(ext)
                lines.append("  Largest |N| = %.6e N (member %d)" % (ext, report["members"][worst]["id"]))
        lines.append("")
        lines.append("EQUILIBRIUM: " + ("OK" if report.get("equilibrium_ok") else "CHECK"))
        lines.append("")

        self.analysis_browser.setText("\\n".join(lines))
        self.analysis_status.setText(
            "Done - " + str(report["nodes"]) + " nodes, " + str(report["members"]) + " members, " + str(report["dof"]) + " DOF")
        self.statusBar().showMessage("Static analysis done - " + bd.STATUS_BANNER)

        # Also run the base dashboard's own (disabled) Solve Model handler.
        try:
            super().solve_model()
        except Exception:  # noqa: BLE001 - best effort
            pass

    def _base_solve(self):
        \"\"\"Call the base dashboard's Solve Model handler so the window's UI
        reflects the analysis.\"\"\"
        try:
            super().solve_model()
        except Exception:  # noqa: BLE001
            pass

    def _run_modal_clicked(self):
        n_modes = self.analysis_modes.value()
        try:
            self._modal_lines = self._run_modal(n_modes=n_modes)
        except Exception as exc:  # noqa: BLE001
            self.analysis_status.setText("ERROR: " + str(exc))
            self.analysis_browser.setText("ERROR: " + str(exc) + "\\n")
            self._notify("Modal analysis error", str(exc))
            return
        self.analysis_browser.insertPlainText(
            "\\n" + "\\n".join(self._modal_lines[-20:]) if self._modal_lines else "")
        self.analysis_status.setText("Modal analysis done - " + str(n_modes) + " modes")
        self.statusBar().showMessage("Modal done - " + bd.STATUS_BANNER)

    def _run_modal(self, n_modes=5):
        \"\"\"Run modal analysis and return the lines for display.\"\"\"
        solver = self._solver
        node_ids, index, members = self._get_solver_model()
        freqs, shapes = solver.modal(node_ids, index, members, n_modes)
        lines = []
        lines.append("MODAL ANALYSIS (consistent mass, member mass only)")
        lines.append("-" * 78)
        lines.append("Mode          Freq (Hz)      Period (s)")
        for i, f in enumerate(freqs, 1):
            period = 1.0 / f if f > 0 else float("inf")
            lines.append("%5d  %14.4f  %14.4f" % (i, f, period))
        return lines

    def _get_solver_model(self):
        \"\"\"Return the cached frame solver model, building it once.\"\"\"
        if self._solver_model is None:
            self._solver_model = _load_bridge_solver_model()
        return self._solver_model
"""
with open(p, "a", encoding="utf-8") as f:
    f.write(addition)
print("part 3a appended:", len(addition), "chars")
