
# ---- part 2: append _enable_analysis_controls + _install_analysis_tab ----
p = r"c:/Users/Job/1Final Project/bridge_dashboard_1.1.py"
addition = """

    # ------------------------------------------------------------- controls
    def _enable_analysis_controls(self):
        \"\"\"Re-enable the Solve / Validate / View Results controls that the
        geometry-only base dashboard disables, and re-point their wording.\"\"\"
        for act in self.findChildren(QAction):
            name = act.text().replace("&", "").strip()
            if bd._is_analysis_control(name) or "results" in name.lower():
                act.setEnabled(True)
                act.setToolTip("Run the integrated frame solver (v1.1)")

        for btn in self.findChildren(QPushButton):
            t = btn.text()
            if (bd._is_analysis_control(t)
                    or "solve model" in t.lower()
                    or "validate model" in t.lower()
                    or "view results" in t.lower()):
                btn.setEnabled(True)
                btn.setText(t.replace("  (disabled)", "").strip())

    # ---------------------------------------------------------- analysis tab
    def _install_analysis_tab(self):
        \"\"\"Add an 'Analysis & Results' tab next to the existing bridge tabs.\"\"\"
        tabs = self.right_tabs
        for i in range(tabs.count()):
            if tabs.tabText(i) == "Results":
                tabs.removeTab(i)
                break

        self.analysis_page = QWidget()
        layout = QVBoxLayout(self.analysis_page)
        layout.setContentsMargins(6, 6, 6, 6)

        note = QLabel(
            bd.NOT_VERIFIED +
            "\n\nSolver: frame3d_analysis_1.1 (direct stiffness method).  Same "
            "bridge geometry as the 3D view: 319 nodes / 852 members; PINNED "
            "bearings at nodes 204, 232, 262, 290 (documented assumption; "
            "source restraint is TBD).  Sections and materials are "
            "placeholders; no loads are defined, so a default static run "
            "gives a trivially zero solution.")
        note.setWordWrap(True)
        note.setStyleSheet("color: #f0b429; font-size: 11px;")
        layout.addWidget(note)

        controls = QHBoxLayout()
        self.analysis_run_btn = QPushButton("RUN STATIC ANALYSIS")
        self.analysis_run_btn.clicked.connect(self.solve_model)
        self.analysis_modal_btn = QPushButton("RUN MODAL ANALYSIS")
        self.analysis_modal_btn.clicked.connect(self._run_modal_clicked)
        modes_lbl = QLabel(" modes:")
        self.analysis_modes = QSpinBox()
        self.analysis_modes.setRange(1, 30)
        self.analysis_modes.setValue(5)
        self.analysis_modes.setToolTip("number of modes for the modal analysis")
        for w in (self.analysis_run_btn, self.analysis_modal_btn):
            controls.addWidget(w)
        controls.addWidget(modes_lbl)
        controls.addWidget(self.analysis_modes)
        controls.addStretch(1)
        layout.addLayout(controls)

        self.analysis_status = QLabel("Analysis not run yet.")
        self.analysis_status.setWordWrap(True)
        self.analysis_status.setStyleSheet("color: #9aa4b2;")
        layout.addWidget(self.analysis_status)

        self.analysis_browser = QTextBrowser()
        self.analysis_browser.setObjectName("analysisBrowser")
        self.analysis_browser.setStyleSheet(
            "QTextBrowser { font-family: Consolas, monospace; font-size: 11px; }")
        layout.addWidget(self.analysis_browser, 1)

        tabs.addTab(self.analysis_page, "Analysis & Results")
"""
with open(p, "a", encoding="utf-8") as f:
    f.write(addition)
print("part 2 appended:", len(addition), "chars")
