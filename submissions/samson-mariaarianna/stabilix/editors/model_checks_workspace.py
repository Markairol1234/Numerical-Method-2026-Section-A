"""Support, integrity and result validity controls for the live dashboard."""
from datetime import datetime

from PyQt6.QtCore import QTimer
from PyQt6.QtWidgets import (QComboBox,QDoubleSpinBox,QHBoxLayout,QLabel,QMessageBox,
                             QPushButton,QTabWidget,QVBoxLayout,QWidget)

from core.model_checks import Finding, catalog_findings, fingerprint, flags_ok, inspect_model, release_kind, safe_aliases, support_kind
from core.structural_model import DOF_NAMES
from editors.result_display import compact_result_font


class ModelChecksWorkspace:
    def __init__(self, window):
        from editors.load_assignment import table

        self.window = window
        self.model = window.model
        self.findings = []
        self.mode = None
        self.options = None
        self.accepted = None
        self.failed_reason = ""
        self.failure_key = None
        self.current_fingerprint = fingerprint(self.model)
        self.preflight_cache = None
        self.page = QWidget()
        layout = QVBoxLayout(self.page)
        self.summary = QLabel()
        self.summary.setWordWrap(True)
        layout.addWidget(self.summary)
        bar = QHBoxLayout()
        layout.addLayout(bar)
        for name, action in (("Check model",self.check),("Review warnings",lambda:self.filter("WARNING")),
                             ("Review errors",lambda:self.filter("ERROR")),("Apply safe corrections",self.correct),
                             ("Recheck model",self.check),("Run analysis",window._run_static)):
            button = QPushButton(name)
            button.clicked.connect(action)
            bar.addWidget(button)
        self.tolerance = QDoubleSpinBox()
        self.tolerance.setDecimals(7)
        self.tolerance.setRange(.0000001,1.)
        self.tolerance.setValue(.00001)
        self.tolerance.setSuffix(" m")
        self.tolerance.valueChanged.connect(self.tolerance_changed)
        bar.addWidget(QLabel("Coincidence tolerance"))
        bar.addWidget(self.tolerance)
        self.tabs = QTabWidget()
        layout.addWidget(self.tabs,1)
        self.severity = QComboBox()
        self.severity.addItems(("All","PASS","WARNING","ERROR","NOT VERIFIED"))
        self.severity.currentTextChanged.connect(self.fill_findings)
        layout.insertWidget(2,self.severity)
        self.tables = {}
        for label,headers in (
            ("Findings",("Severity","Area","Finding")),
            ("Supports",("Support / joint","Idealization",*DOF_NAMES,"Status")),
            ("Releases",("Member","I / J joints","I released local DOFs","J released local DOFs","I/J idealization","Axes","Status / detail")),
            ("Correction log",("Member","Property","Before","After","Reason","Recheck"))):
            grid = table(headers)
            grid.setAlternatingRowColors(True)
            grid.horizontalHeader().setStretchLastSection(True)
            compact_result_font(grid,grid.horizontalHeader())
            self.tables[label] = grid
            self.tabs.addTab(grid,label)
        self.tables["Supports"].cellClicked.connect(lambda row,_: self.pick("Supports",row))
        self.tables["Releases"].cellClicked.connect(lambda row,_: self.pick("Releases",row))
        window.analysis_tabs.addTab(self.page,"Supports and Model Checks")
        self.model.add_listener(self.changed)
        window.load_assignment.selection.currentIndexChanged.connect(self.context_changed)
        window.modes_spin.valueChanged.connect(self.modal_option_changed)
        self.poll = QTimer(window)
        self.poll.timeout.connect(self.detect_direct_edit)
        self.poll.start(1000)
        self.update_status()

    def history(self):
        return self.model.model_check_history

    def open(self):
        self.window.analysis_dock.show()
        self.window.analysis_tabs.setCurrentWidget(self.page)
        self.check()

    def changed(self, operation, **_):
        self.current_fingerprint = fingerprint(self.model)
        self.preflight_cache = None
        self.failed_reason = ""
        self.failure_key = None
        self.accepted = None
        if operation=="load_model":
            self.mode = None
            self.options = None
        self.findings = []
        self.fill_findings()
        for name in ("Supports","Releases"):
            self.tables[name].setRowCount(0)
        self.update_status("Model or load inputs changed. Run Check model to refresh diagnostics.")

    def detect_direct_edit(self):
        if fingerprint(self.model) != self.current_fingerprint:
            self.model._notify("analysis_fingerprint_changed")

    def context_changed(self,*_):
        self.mode, self.options = "static", None
        self.update_status()

    def modal_option_changed(self, count):
        if self.mode == "modal" and count!=self.options:
            self.options = count
            self.window._mark_outdated()
            self.update_status("Modal settings changed.")

    def selection_key(self):
        return ("modal",self.options) if self.mode=="modal" else ("static",self.window.load_assignment.selection.currentData())

    def key_name(self,key):
        if key[0]=="modal":
            return f"Modal · {key[1]} requested modes"
        selection = key[1]
        return f"{selection[0]} {selection[1] or 'direct loads'}" if selection else "No selected load set"

    def beginning(self,mode="static",options=None):
        self.mode,self.options = mode,options
        self.failed_reason = ""
        self.failure_key = None
        self.accepted = None
        self.update_status("Analysis running.")

    def success(self,key,stamp):
        self.accepted = stamp,key
        self.history()["last_success"] = {"fingerprint":stamp,"revision":self.model.revision,
                                          "analysis":self.key_name(key),
                                          "time":datetime.now().astimezone().isoformat(timespec="seconds")}
        self.failed_reason = ""
        self.failure_key = None
        self.update_status()

    def select_cached(self,key,stamp):
        self.mode,self.options = "static",None
        self.accepted = stamp,key
        if self.failure_key == key:
            self.failed_reason = ""
            self.failure_key = None
        self.update_status()

    def failure(self,key,reason):
        self.failed_reason = reason
        self.failure_key = key
        self.update_status()

    def update_status(self,note=""):
        from editors.load_assignment import fill

        last = self.history().get("last_success")
        key = self.selection_key()
        stamp = fingerprint(self.model,*key)
        if self.failure_key==key:
            state, reason = "FAILED", self.failed_reason
        elif self.accepted==(stamp,key):
            state, reason = "CURRENT","Fingerprint matches the selected result."
        elif last:
            state, reason = "STALE","No current in-memory result matches this model and selected analysis."
        else:
            state, reason = "NOT ANALYZED","No successful analysis recorded."
        history = (f" | Last successful revision {last['revision']} · {last['analysis']} · {last['time']}"
                   f" | fingerprint {last['fingerprint'][:12]}" if last else "")
        self.summary.setText(f"{state} · Revision {self.model.revision} | {self.key_name(key)} | {reason}{history}\n{note}")
        self.state = state
        workspace = getattr(self.window,"workspace",None)
        if workspace is not None and hasattr(workspace,"status_model"):
            workspace.refresh_status()
        fill(self.tables["Correction log"], self.history().get("corrections",[]))

    def gate(self,snapshot,numerical=True):
        stamp = fingerprint(snapshot)
        key = (stamp,self.tolerance.value(),numerical)
        if self.preflight_cache is not None and self.preflight_cache[0]==key:
            findings = self.preflight_cache[1]
        else:
            findings = inspect_model(snapshot,key[1],numerical=numerical)
            self.preflight_cache = key,findings
        if any(issue.severity=="ERROR" for issue in findings):
            self.findings = findings
            self.filter("ERROR")
            self.window.analysis_dock.show()
            self.window.analysis_tabs.setCurrentWidget(self.page)
            return next(issue.message for issue in findings if issue.severity=="ERROR")
        return None

    def tolerance_changed(self,*_):
        self.preflight_cache = None
        self.findings = []
        self.fill_findings()
        self.update_status("Tolerance changed. Run Check model to refresh diagnostics.")

    def check(self):
        self.detect_direct_edit()
        busy = self.window.analysis_runner.is_busy()
        self.findings = inspect_model(self.model,self.tolerance.value(),numerical=not busy)
        self.findings.extend(catalog_findings(self.model))
        if busy:
            self.findings.append(Finding("NOT VERIFIED","Stiffness","Run Recheck model after the current analysis finishes."))
        self.fill_findings()
        self.fill_entities()
        counts = {level:sum(f.severity==level for f in self.findings) for level in ("ERROR","WARNING","PASS","NOT VERIFIED")}
        incident = {nid for m in self.model.members.values() for nid in (m.node_i,m.node_j) if nid in self.model.nodes}
        self.update_status(f"{len(self.model.nodes)} joints ({len(incident)} incident) | {len(self.model.members)} members"
                           " | " + " · ".join(f"{count} {label}" for label,count in counts.items()))

    def filter(self,severity):
        self.tabs.setCurrentWidget(self.tables["Findings"])
        self.severity.setCurrentText(severity)
        self.fill_findings()

    def fill_findings(self,*_):
        from editors.load_assignment import fill
        severity = self.severity.currentText()
        fill(self.tables["Findings"],((f.severity,f.area,f.message)
             for f in self.findings if severity in ("All",f.severity)))

    def fill_entities(self):
        from editors.load_assignment import fill

        model = self.model
        fill(self.tables["Supports"],((n,support_kind(flags),*((["Fixed" if f else "Free" for f in flags]
                if flags_ok(flags) else ["—"]*6)), "PASS" if flags_ok(flags) and n in model.nodes and any(flags)
                else "WARNING" if flags_ok(flags) and n in model.nodes else "ERROR") for n,flags in sorted(model.supports.items())))
        def released(flags):
            return "/".join(n.lower() for n,f in zip(DOF_NAMES,flags) if f) or "None" if flags_ok(flags) else str(flags)
        fill(self.tables["Releases"],((m.id,f"{m.node_i} / {m.node_j}",released(m.effective_releases("i")),released(m.effective_releases("j")),
             f"{release_kind(m.releases_i)} / {release_kind(m.releases_j)}","Local · beta (deg) " + str(m.beta),
             "ERROR · malformed local flags" if not all(map(flags_ok,(m.releases_i,m.releases_j)))
             else "WARNING · fully released end" if all(m.releases_i) or all(m.releases_j) else "PASS · flags valid")
             for m in sorted(model.members.values(),key=lambda member:member.id)))

    def pick(self,name,row):
        item = self.tables[name].item(row,0)
        if item is not None:
            viewport = self.window.structural_viewport
            (viewport.select_node if name=="Supports" else viewport.select_member)(int(item.text()))

    def correct(self):
        proposed = safe_aliases(self.model)
        if not proposed:
            QMessageBox.information(self.page,"Safe corrections","No unambiguous property aliases are available.")
            return
        preview = "\n".join(f"Member {mid} {field}  {old!r} → {new!r}" for mid,field,old,new in proposed)
        prompt = QMessageBox(self.page)
        prompt.setWindowTitle("Review safe corrections")
        prompt.setText(f"Apply {len(proposed)} exact case or whitespace aliases to existing property names?")
        prompt.setDetailedText(preview)
        prompt.setStandardButtons(QMessageBox.StandardButton.Apply|QMessageBox.StandardButton.Cancel)
        prompt.setDefaultButton(QMessageBox.StandardButton.Cancel)
        if prompt.exec()!=QMessageBox.StandardButton.Apply:
            return
        log = self.history().setdefault("corrections",[])
        for mid,field,old,new in proposed:
            self.model.set_member_properties(mid,**{field:new})
            matches = getattr(self.model.members[mid],field)==new
            log.append((mid,field,old,new,"Unique case/whitespace match in existing library","Reference verified" if matches else "CHECK"))
        self.check()
