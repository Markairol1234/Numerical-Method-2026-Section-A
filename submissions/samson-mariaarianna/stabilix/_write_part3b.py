# ---- part 3b: append _build_static_report + diagnostics + main ----
p = r"c:/Users/Job/1Final Project/bridge_dashboard_1.1.py"
addition = """

    def _build_static_report(self):
        \"\"\"Run the static solver and cache the report dict.\"\"\"
        solver = self._solver
        node_ids, index, members = self._get_solver_model()
        U, reactions, F, fixed = solver.linear_static(node_ids, index, members)

        # Provide axial force per member: axial = N_j (tension positive)
        for m in members:
            m["axial"] = m["end_forces"][6]

        ndof = 6 * len(node_ids)
        coords = np.array([solver.NODES[n] for n in node_ids])
        total = F + reactions
        force = total.reshape(-1, 6)[:, :3].sum(axis=0)
        moment = (total.reshape(-1, 6)[:, 3:].sum(axis=0)
                  + np.cross(coords, total.reshape(-1, 6)[:, :3]).sum(axis=0))
        scale = max(float(np.abs(F).max()), 1.0)
        equilibrium_ok = bool(max(float(np.abs(force).max()),
                                  float(np.abs(moment).max())) < 1e-6 * scale * max(1.0, float(np.abs(coords).max())))

        self._static_results = {
            "node_ids": node_ids,
            "index": index,
            "members": members,
            "U": U,
            "reactions": reactions,
            "F": F,
            "fixed": fixed,
            "nodes": len(node_ids),
            "members": len(members),
            "dof": ndof,
            "equilibrium_ok": equilibrium_ok,
        }

    # ----------------------------------------------------------- diagnostics
    def _update_diagnostics_line(self):
        solver = self._solver
        node_ids, index, members = self._get_solver_model()
        n_mem = len(members)
        un_sec = sum(1 for m in members if m.get("sec") == "UNASSIGNED")
        un_mat = sum(1 for m in members if m.get("mat") == "UNASSIGNED")
        out = [
            ("STATUS", "GEOMETRY + FRAME ANALYSIS (importer status "
                       + str(solver.MODEL_STATUS) + ")"),
            ("WARNING", "Sections UNASSIGNED for " + str(un_sec) + " of " + str(n_mem) + " members"),
            ("WARNING", "Materials UNASSIGNED for " + str(un_mat) + " of " + str(n_mem) + " members"),
            ("WARNING", "Support restraints TBD at " + str(len(solver.SUPPORTS)) + " locations "
                         "(nodes " + ", ".join(str(n) for n in sorted(solver.SUPPORTS)) + ")"),
            ("WARNING", "No loads defined; force units not defined"),
            ("WARNING", "Connection fixity / member end releases not specified in source "
                         "- all joints rigid"),
            ("INFO", solver.COVERAGE),
            ("INFO", "Units: metres (from metadata); vertical axis Z inferred from metadata"),
            ("INFO", "Solve / Validate / View Results enabled - integrated "
                     "frame3d_analysis_1.1 solver"),
        ]
        for issue in solver.MODEL_ISSUES:
            out.append((issue.severity, "importer " + issue.check + ": " + issue.message))
        self.diagnostics_list.clear()
        for sev, text in out:
            item = QListWidgetItem("[" + sev + "] " + text)
            item.setForeground(QColor(solver.DIAG_COLOURS.get(sev, "#c9d1d9")))
            item.setSizeHint(QSize(0, 20))
            self.diagnostics_list.addItem(item)
        self.diagnostics_list.setMinimumHeight(90)

    # --------------------------------------------------------------- close
    def closeEvent(self, event):
        super().closeEvent(event)


def main(argv=None) -> int:
    p = argparse.ArgumentParser(
        description="REV03 dashboard - Sydney Harbour Bridge geometry + frame analysis")
    p.add_argument("--auto-close", type=float, default=0.0,
                   help="close the window after N seconds (for checks)")
    args = p.parse_args(argv)
    app = QApplication.instance() or QApplication(sys.argv)
    app.setApplicationName("REV03 Bridge Geometry + Analysis Dashboard")
    window = BridgeDashboard11()
    window.showMaximized()
    if args.auto_close > 0:
        QTimer.singleShot(int(args.auto_close * 1000), window.close)
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
"""
with open(p, "a", encoding="utf-8") as f:
    f.write(addition)
print("part 3b appended:", len(addition), "chars")
