"""Qt ribbon and workspace for the live bridge dashboard."""
import csv

import qtawesome as qta
from PyQt6.QtCore import QEvent, QPoint, Qt, QSignalBlocker, QSize, QTimer
from PyQt6.QtGui import QAction, QActionGroup, QColor, QPalette, QPen
from PyQt6.QtWidgets import (
    QApplication, QAbstractItemView, QCompleter, QDialog, QFileDialog, QFrame, QHeaderView, QHBoxLayout, QLabel, QLineEdit, QListWidget,
    QListWidgetItem, QMenu, QMessageBox, QMdiArea, QMdiSubWindow, QProxyStyle, QPushButton,
    QScrollArea, QStackedWidget, QStyle, QStyleOptionTitleBar, QTabBar, QTabWidget, QTableWidget, QTableWidgetItem, QToolBar,
    QToolButton, QVBoxLayout, QWidget,
)

import bridge_ui_theme as theme
from rendering.fixed_viewport import FixedViewportRegion, client_rect, float_tool_docks
from sydney_bridge_icon_pack.icon_registry import icon as bridge_icon

TABS = ("File", "Geometry", "View", "Specification", "Loading",
        "Analysis and Design", "Utilities", "Appearance", "A1 Landscape Final Poster")
ICONS = QStyle.StandardPixmap

COMMAND_ICONS = {
    "Fit Camera": "fit_view", "Reset Camera": "reset_view", "Isometric": "isometric", "Top": "top",
    "Front": "front", "Side": "side", "Left": "side", "Rear": "front", "Bottom": "top",
    "3D Model": "model", "Realistic 3D Model": "isometric", "Structural Groups": "member_groups",
    "Model Explorer": "explorer", "Model Information": "file", "Show Nodes": "tables", "Show Members": "tables",
    "Analysis Results": "results", "Analysis & Results": "results", "Inspect Structural Results": "results",
    "Member Diagrams": "fa6s.chart-line", "Displacement, Deflection and Drift": "fa6s.arrows-left-right",
    "Coordinated Drawing Sheets": "fa6s.compass-drafting",
    "Automatic Calculation Report": "fa6s.file-lines",
    "Independent Solver Validation": "diagnostics", "Validate Model": "diagnostics",
    "Building Response and Equilibrium": "fa6s.scale-balanced", "Analyze Static": "analysis", "Run Modal": "fa6s.wave-square",
    "Support Conditions": "fa6s.anchor", "Member Properties": "fa6s.ruler-combined", "Node Properties": "select",
    "Load Assignment": "fa6s.weight-hanging", "Load Cases and Combinations": "fa6s.layer-group",
    "Loads": "fa6s.arrow-down", "Export Bridge GLB": "fa6s.file-export", "Full-screen View": "fa6s.expand",
    "Float 3D View": "fa6s.window-restore", "Pan Mode": "fa6s.hand", "Zoom Mode": "fa6s.magnifying-glass",
    "Connection Symbols": "fa6s.circle-nodes", "Connection Report": "fa6s.diagram-project", "Display Units": "fa6s.ruler",
    "Grid": "fa6s.table-cells", "Exit": "fa6s.right-from-bracket",
    "Show Console": "fa6s.terminal", "Refresh Visualization": "fa6s.rotate",
    "Cascade": "fa6s.window-restore", "Tile Horizontal": "fa6s.table-columns",
    "Tile Vertical": "fa6s.table-cells-large",
    "Perspective": "isometric", "Orthographic": "front", "Restore Layout": "restore_display",
}


def tool_icon(key):
    return qta.icon(key, color=theme.RIBBON_BLUE) if key.startswith("fa6s.") else bridge_icon(key)


def panel(parent=None, name="", layout=QHBoxLayout):
    widget = QWidget(parent)
    widget.setObjectName(name)
    if name:
        widget.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
    box = layout(widget)
    box.setContentsMargins(0, 0, 0, 0)
    box.setSpacing(0)
    return widget, box


class BridgeRibbon(QWidget):
    def __init__(self, window):
        super().__init__(window)
        self.window = window
        self.commands = {}
        menu_bar = window.menuBar()
        for menu_action in menu_bar.actions():
            menu = menu_action.menu()
            if menu is not None:
                for action in menu.actions():
                    if not action.isSeparator():
                        self.register(action)
        for bar in window.findChildren(QToolBar):
            for button in bar.findChildren(QPushButton):
                if button.text() and button.text() not in self.commands:
                    self.proxy(button)
            bar.hide()
            bar.toggleViewAction().setVisible(False)
        self.commands["Reload Model"].setIcon(self.icon(ICONS.SP_BrowserReload))
        for name, icon in (
            ("Isometric", ICONS.SP_ComputerIcon), ("Top", ICONS.SP_ArrowUp),
            ("Front", ICONS.SP_ArrowRight), ("Side", ICONS.SP_ArrowLeft),
            ("Reset Camera", ICONS.SP_BrowserReload), ("Pan Mode", ICONS.SP_ArrowRight),
            ("Zoom Mode", ICONS.SP_FileDialogDetailedView),
            ("Float 3D View", ICONS.SP_TitleBarNormalButton),
            ("Refresh Visualization", ICONS.SP_BrowserReload),
            ("Connection Symbols", ICONS.SP_FileDialogListView),
            ("Connection Report", ICONS.SP_FileIcon),
            ("Member Properties", ICONS.SP_FileDialogDetailedView),
            ("Support Conditions", ICONS.SP_DriveHDIcon), ("Loads", ICONS.SP_ArrowDown),
            ("Analysis & Results", ICONS.SP_FileDialogInfoView),
            ("Model Explorer", ICONS.SP_DirIcon),
            ("Save Model", ICONS.SP_DialogSaveButton),
            ("Open Project", ICONS.SP_DialogOpenButton),
            ("Load Model", ICONS.SP_DirOpenIcon),
            ("Undo", ICONS.SP_ArrowBack), ("Redo", ICONS.SP_ArrowForward),
            ("Analyze Static", ICONS.SP_MediaPlay), ("Run Modal", ICONS.SP_MediaPlay),
            ("3D Model", ICONS.SP_ComputerIcon), ("Fit Camera", ICONS.SP_DesktopIcon),
        ):
            glyph = COMMAND_ICONS.get(name)
            self.commands[name].setIcon(tool_icon(glyph) if glyph else self.icon(icon))
        self.register(window.node_conn_dock.toggleViewAction())
        self.register(window.load_assignment_dock.toggleViewAction())
        for name,dock in (("Member Properties",window.props_dock),("Node Properties",window.node_conn_dock),
                          ("Support Conditions",window.sup_dock)):
            action = self.commands[name]
            action.triggered.disconnect()
            action.setEnabled(True)
            action.triggered.connect(lambda checked,n=name,d=dock:self.open_specification(n,d,checked))
            dock.visibilityChanged.connect(action.setChecked)
        self.commands['Analyze Static'].setText('Calculate Structural Effects')
        menu_bar.hide()
        menu_bar.setParent(self)
        units = self.commands['Display Units']
        units.triggered.disconnect(window.focus_unit_selector)
        units.setStatusTip('Show the live geometry units')
        units.triggered.connect(lambda: window.statusBar().showMessage('Live geometry units: metres'))
        self.build_header()
        loads = window.load_assignment
        self.add_command('Load Cases and Combinations', lambda: self.toggle_panel(window.load_assignment_dock, loads.tabs,
                         loads.tabs.widget(1), lambda: self.show_load_cases(loads)))
        self.add_command('Inspect Structural Results', self.show_structural_results)
        self.add_command('Member Diagrams', lambda: self.toggle_panel(window.load_assignment_dock, loads.tabs,
                                                                      loads.diagrams.page, loads.diagrams.open))
        self.add_command('Displacement, Deflection and Drift', lambda: self.toggle_panel(window.analysis_dock,
                         window.analysis_tabs, window.displacements_page, window.displacement_workspace.open))
        self.add_command('Building Response and Equilibrium', lambda: self.toggle_panel(window.analysis_dock,
                         window.analysis_tabs, window.response_workspace.page, window.response_workspace.open))
        self.add_command('Independent Solver Validation',window.solver_validation.open)
        self.add_command('Automatic Calculation Report',window.calculation_report.open)
        self.add_command('Coordinated Drawing Sheets',window.drawing_sheets.open)
        for name,dock,tabs,page in (
            ("Load Cases and Combinations",window.load_assignment_dock,loads.tabs,loads.tabs.widget(1)),
            ("Member Diagrams",window.load_assignment_dock,loads.tabs,loads.diagrams.page),
            ("Displacement, Deflection and Drift",window.analysis_dock,window.analysis_tabs,window.displacements_page),
            ("Building Response and Equilibrium",window.analysis_dock,window.analysis_tabs,window.response_workspace.page),
            ("Independent Solver Validation",window.analysis_dock,window.analysis_tabs,window.solver_validation),
        ):
            self.bind_context_action(name,dock,tabs,page)
        self.hidden_aliases = {"Load Model","Solve Model","Refresh Model","View Visualization","Show Whole Structure"}
        self.build_pages()
        self.tabs.setCurrentIndex(TABS.index("View"))

    def show_structural_results(self):
        panel = self.window.load_assignment
        dock = self.window.load_assignment_dock
        page = panel.tabs.widget(3 if panel.special.envelope is not None else 2)
        def open_page():
            dock.show()
            panel.tabs.setCurrentWidget(page)
        self.toggle_panel(dock,panel.tabs,page,open_page)

    def show_load_cases(self,panel):
        self.window.load_assignment_dock.show()
        panel.tabs.setCurrentIndex(1)

    def open_specification(self,name,dock,checked):
        if not checked:
            dock.hide()
            return
        viewport = self.window.structural_viewport
        model = self.window.model
        if name == "Member Properties":
            member = viewport._selected_member
            if member not in model.members:
                member = next(iter(model.members),None)
            if member is not None:
                dock.widget().select_member(member)
        else:
            node = viewport._selected_node
            if node not in model.nodes:
                nodes = model.supports if name == "Support Conditions" and model.supports else model.nodes
                node = next(iter(nodes),None)
            if node is not None:
                dock.widget().select_node(node)
        dock.show()
        dock.raise_()

    def bind_context_action(self, name, dock, tabs, page):
        action = self.commands[name]
        action.setCheckable(True)
        def sync(*_):
            action.setChecked(dock.isVisible() and tabs.currentWidget() is page)
        dock.visibilityChanged.connect(sync)
        tabs.currentChanged.connect(sync)
        sync()

    @staticmethod
    def toggle_panel(dock, tabs, page, show):
        if dock.isVisible() and tabs.currentWidget() is page:
            dock.hide()
        else:
            show()

    def icon(self, standard):
        return self.style().standardIcon(standard)

    def register(self, action):
        self.window.addAction(action)
        self.commands[action.text()] = action
        glyph = COMMAND_ICONS.get(action.text())
        if glyph:
            action.setIcon(tool_icon(glyph))
        return action

    def proxy(self, source):
        action = QAction(source.icon(), source.text(), self.window)
        action.setToolTip(source.toolTip())
        action.setCheckable(source.isCheckable())
        action.setChecked(source.isChecked())
        action.setEnabled(source.isEnabled())
        action.triggered.connect(source.click)
        source.toggled.connect(action.setChecked)
        source.installEventFilter(self)
        source.bridge_ribbon_action = action
        return self.register(action)

    def eventFilter(self, watched, event):
        if event.type() == QEvent.Type.EnabledChange:
            watched.bridge_ribbon_action.setEnabled(watched.isEnabled())
        return super().eventFilter(watched, event)

    def build_header(self):
        box = QVBoxLayout(self)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(0)
        self.header, header = panel(self, "ribbonHeader", QVBoxLayout)
        box.addWidget(self.header)

        quick, quick_row = panel(self.header)
        quick_row.setContentsMargins(6, 2, 4, 2)
        quick_row.setSpacing(2)
        from editors.load_calculation_dialog import BridgeAnimation
        quick_row.addWidget(BridgeAnimation(quick, compact=True))
        for name in ("Save Model", "Open Project", "Undo", "Redo"):
            quick_row.addWidget(self.button(name, icon_only=True))
        quick_menu = QMenu(self)
        quick_menu.addActions([self.commands[name] for name in ("Reload Model", "Fit Camera", "Model Information")])
        quick_button = QToolButton()
        quick_button.setIcon(self.icon(ICONS.SP_ArrowDown))
        quick_button.setToolTip("More quick commands")
        quick_button.setAccessibleName(quick_button.toolTip())
        quick_button.setMenu(quick_menu)
        quick_button.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        quick_row.addWidget(quick_button)
        title = QLabel(self.window.windowTitle())
        title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        counterweight = QWidget()
        counterweight.setFixedWidth(quick.sizeHint().width())
        title_row, title_layout = panel(self.header)
        title_layout.addWidget(quick)
        title_layout.addWidget(title, 1)
        title_layout.addWidget(counterweight)
        header.addWidget(title_row)

        bar, row = panel(self.header)
        row.setContentsMargins(6, 0, 6, 0)
        row.setSpacing(4)
        self.tabs = QTabBar()
        self.tabs.setObjectName("ribbonTabs")
        self.tabs.setExpanding(False)
        for name in TABS:
            self.tabs.addTab(name)
        row.addWidget(self.tabs)
        row.addStretch()
        help_menu = QMenu(self)
        help_menu.addActions([self.commands["About"], self.commands["Solver Scope"]])
        help_button = QToolButton()
        help_button.setIcon(self.icon(ICONS.SP_DialogHelpButton))
        help_button.setToolTip("Help")
        help_button.setAccessibleName("Help")
        help_button.setMenu(help_menu)
        help_button.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        row.addWidget(help_button)
        self.search = QLineEdit()
        self.search.setPlaceholderText("Search commands")
        self.search.setAccessibleName("Search commands")
        self.search.setClearButtonEnabled(True)
        self.search.setMaximumWidth(200)
        self.search.returnPressed.connect(self.run_search)
        row.addWidget(self.search)
        header.addWidget(bar)

        self.pages = QStackedWidget()
        self.pages.setObjectName("ribbonPages")
        self.pages.setFixedHeight(108)
        box.addWidget(self.pages)
        self.tabs.currentChanged.connect(self.pages.setCurrentIndex)

    def run_search(self):
        query = self.search.text().strip().casefold()
        for name,action in self.commands.items():
            if name not in self.hidden_aliases and action.isEnabled() and query == action.text().casefold():
                action.trigger()
                self.search.clear()
                break

    def update_search(self):
        completer = QCompleter(sorted({action.text() for name,action in self.commands.items()
                                       if name not in self.hidden_aliases and action.isEnabled()}), self.search)
        completer.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        completer.setFilterMode(Qt.MatchFlag.MatchContains)
        self.search.setCompleter(completer)

    def button(self, name, *, large=False, icon_only=False):
        button = QToolButton()
        button.setDefaultAction(self.commands[name])
        button.setAutoRaise(True)
        button.setAccessibleName(self.commands[name].text())
        button.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        style = Qt.ToolButtonStyle.ToolButtonTextBesideIcon
        if icon_only:
            style = Qt.ToolButtonStyle.ToolButtonIconOnly
        elif large:
            style = Qt.ToolButtonStyle.ToolButtonTextUnderIcon
        button.setToolButtonStyle(style)
        if large:
            button.setMinimumSize(62, 64)
        else:
            button.setMinimumHeight(22)
        size = 24 if large else 16
        button.setIconSize(QSize(size, size))
        return button

    def build_pages(self):
        self.groups = {}
        for name in TABS:
            scroll = QScrollArea(self.pages)
            scroll.setFrameShape(QFrame.Shape.NoFrame)
            scroll.setWidgetResizable(True)
            scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
            widget, box = panel()
            box.setContentsMargins(6, 3, 6, 3)
            box.setSpacing(5)
            box.addStretch()
            scroll.setWidget(widget)
            self.pages.addWidget(scroll)
            self.groups[name] = box
        for page,label,names in (
            ("File","Project",("Open Project","Save Model","Reload Model")),
            ("File","Session",("Exit",)),
            ("Geometry","Model",("Model Explorer","Model Information","Undo","Redo")),
            ("Specification","Properties",("Member Properties","Node Properties","Support Conditions")),
            ("Loading","Load tools",("Load Assignment","Load Cases and Combinations","Loads")),
            ("Analysis and Design","Run",("Run Modal",)),
            ("Analysis and Design","Results",("Inspect Structural Results","Member Diagrams","Displacement, Deflection and Drift","Analysis & Results","Analysis Results")),
            ("Analysis and Design","Checks",("Validate Model","Building Response and Equilibrium","Independent Solver Validation")),
            ("Analysis and Design","Reports",("Automatic Calculation Report","Coordinated Drawing Sheets")),
            ("Utilities","Tools",("Show Console","Connection Report","Display Units")),
        ):
            self.command_group(page,label,names)
        self.featured("Analysis and Design","Analyze Static","Run Analysis")
        from editors.result_palette_dialog import open_palette

        self.add_command("Result Colors",lambda:open_palette(self.window),ICONS.SP_DialogApplyButton)
        self.featured("Utilities","Result Colors","Result Colors")
        self.add_command("Open Poster Designer",self.open_poster,ICONS.SP_FileDialogContentsView)
        self.featured("A1 Landscape Final Poster","Open Poster Designer","Open Designer")
        self.update_search()

    def open_poster(self):
        from editors.poster_workspace import PosterWorkspace

        window = self.window
        if not hasattr(window,"poster_workspace"):
            window.poster_workspace = PosterWorkspace(window)
        window.poster_workspace.open()

    def command_group(self, page, label, names, *, large=()):
        group, column = panel(layout=QVBoxLayout)
        column.setContentsMargins(4, 0, 4, 0)
        tools, row = panel(group)
        row.setSpacing(4)
        for name in large:
            row.addWidget(self.button(name, large=True))
        available = [name for name in names if name in self.commands]
        for start in range(0, len(available), 3):
            stack, buttons = panel(tools, layout=QVBoxLayout)
            for name in available[start:start + 3]:
                buttons.addWidget(self.button(name), alignment=Qt.AlignmentFlag.AlignLeft)
            buttons.addStretch()
            row.addWidget(stack)
        column.addWidget(tools, 1, Qt.AlignmentFlag.AlignTop)
        caption = QLabel(label)
        caption.setAlignment(Qt.AlignmentFlag.AlignCenter)
        caption.setStyleSheet("font-size: 10px;")
        column.addWidget(caption)
        separator = QFrame()
        separator.setFrameShape(QFrame.Shape.VLine)
        bar = self.groups[page]
        bar.insertWidget(bar.count() - 1, group)
        bar.insertWidget(bar.count() - 1, separator)

    def featured(self, page, name, label):
        action = self.commands[name]
        button = self.button(name,large=True)
        button.setObjectName("illustratedTool")
        button.setText(label)
        button.setToolTip(action.toolTip() or action.text())
        group = self.groups[page]
        group.insertWidget(0,button)

    def add_command(self, name, callback, icon=None, *, checkable=False):
        action = QAction(name, self.window)
        if icon is not None:
            action.setIcon(self.icon(icon))
        action.setCheckable(checkable)
        action.triggered.connect(callback)
        return self.register(action)


WORKFLOWS = ("Modeling", "Properties and Supports", "Loading", "Analysis", "Results")
PAGES = (
    ("Geometry", "Modeling", "Geometry", None),
    ("Properties", "Properties and Supports", "Specification", "Member Properties"),
    ("Materials", "Properties and Supports", "Specification", "Member Properties"),
    ("Specifications", "Properties and Supports", "Specification", "Node Properties"),
    ("Supports", "Properties and Supports", "Specification", "Support Conditions"),
    ("Loading", "Loading", "Loading", "Load Assignment"),
    ("Analysis", "Analysis", "Analysis and Design", "Analysis & Results"),
    ("Results", "Results", "Analysis and Design", "Analysis & Results"),
)


class BridgeWorkspace(QWidget):
    def __init__(self, window, ribbon, phase):
        super().__init__(window)
        self.window = window
        self.ribbon = ribbon
        self.phase = phase
        original = window.takeCentralWidget()
        original.setParent(self)
        if phase >= 4:
            original.hide()
        box = QHBoxLayout(self)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(0)
        self.workflow_panel = self.build_workflows()
        work, column = panel(self, layout=QVBoxLayout)
        self.viewport_workspace = work
        box.addWidget(work, 1)
        self.workflow_strip = self.build_pages()
        self.workflow_window = QDialog(window, Qt.WindowType.Tool)
        self.workflow_window.setWindowTitle("Workflows")
        workflow_layout = QVBoxLayout(self.workflow_window)
        workflow_layout.addWidget(self.workflow_strip)
        workflow_layout.addWidget(self.workflow_panel)
        self.workflow_window.finished.connect(lambda: self.ribbon.commands["Workflows"].setChecked(False))
        if phase < 4:
            column.addWidget(original, 1)
        else:
            from rendering.solid_bridge_view import SolidBridgeView
            from editors.viewport_tools import MaterialTakeOff, ViewportTools

            views = QTabWidget()
            views.setTabsClosable(False)
            views.setMovable(False)
            self.model_views = views
            analytical_page = QWidget()
            analytical_layout = QVBoxLayout(analytical_page)
            analytical_layout.setContentsMargins(0,0,0,0)
            analytical_layout.setSpacing(0)
            analytical_layout.addWidget(self.build_mdi(),1)
            views.addTab(analytical_page, "3D Model")
            solid = SolidBridgeView(window)
            self.solid_bridge = solid
            views.addTab(solid, "Model")
            self.material_window = QDialog(window, Qt.WindowType.Tool)
            self.material_window.setWindowTitle("Material Take-Off")
            material_layout = QVBoxLayout(self.material_window)
            material_layout.addWidget(MaterialTakeOff(window.model))
            material_button = QToolButton()
            material_button.setText("Material Take-Off")
            material_button.clicked.connect(self.material_window.show)
            views.setCornerWidget(material_button, Qt.Corner.TopRightCorner)
            self.viewport_tools = ViewportTools(self)
            views.setStyleSheet("QTabWidget::pane { border: 0; } QTabBar::tab { min-height: 22px; }")
            def place_viewport_tools(index, notify=True):
                if index>1:
                    return
                target = analytical_layout if index==0 else solid.layout()
                target.insertWidget(0,self.viewport_tools.top)
                target.addWidget(self.viewport_tools.bottom)
                target.addWidget(self.viewport_tools.legend)
                if notify:
                    self.viewport_tools.change_view()

            self._place_viewport_tools = place_viewport_tools
            views.currentChanged.connect(place_viewport_tools)
            place_viewport_tools(0)
            column.addWidget(views, 1)
            self.viewport_region = FixedViewportRegion(window, (
                (window.structural_viewport.native, window.center_layout),
                (solid.canvas.native, solid.viewport_layout),
            ))
            self.viewport_lock_timer = QTimer(self)
            self.viewport_lock_timer.setSingleShot(True)
            self.viewport_lock_timer.timeout.connect(self.lock_viewport)
        window.setCentralWidget(self)
        window.addDockWidget(Qt.DockWidgetArea.LeftDockWidgetArea, window.left_dock)
        window.left_dock.hide()
        window.node_conn_dock.hide()
        window.load_assignment_dock.hide()
        if phase >= 4:
            float_tool_docks(window)
        self.install_view_commands()
        for action, dock in (
            (window.act_left, window.left_dock), (window.act_props, window.props_dock),
            (window.act_sup, window.sup_dock), (window.act_load, window.load_dock),
            (window.act_analysis, window.analysis_dock),
        ):
            dock.visibilityChanged.connect(action.setChecked)
        self.context_docks = (window.left_dock,window.props_dock,window.sup_dock,window.load_dock,
                              window.load_assignment_dock,window.node_conn_dock,window.analysis_dock)
        for dock in self.context_docks:
            dock.visibilityChanged.connect(lambda visible, panel=dock: self.context_visible(panel,visible))
        if phase >= 5:
            self.build_tables()
        if phase >= 6:
            self.build_status()
        if phase >= 7:
            self.polish_viewport()
        self.ribbon.update_search()

    def showEvent(self, event):
        super().showEvent(event)
        self.schedule_viewport_lock()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.schedule_viewport_lock()
        self.sync_viewport_width()

    def sync_viewport_width(self):
        region = getattr(self, "viewport_region", None)
        if region is None or region.rect is None:
            return
        width = max(1, self.contentsRect().width() - self.viewport_horizontal_margins)
        if width == region.rect.width():
            return
        region.rect.setWidth(width)
        for native, _ in region.layouts:
            native.setFixedWidth(width)

    def schedule_viewport_lock(self):
        if (hasattr(self, "viewport_region") and self.viewport_region.rect is None
                and not getattr(self, "_measuring_viewport", False)):
            self.viewport_lock_timer.start(120)

    def lock_viewport(self):
        region = self.viewport_region
        if region.rect is not None or not self.isVisible() or getattr(self, "_measuring_viewport", False):
            return
        self._measuring_viewport = True
        self.viewport_workspace.setFixedHeight(self.height())
        self.layout().setAlignment(self.viewport_workspace, Qt.AlignmentFlag.AlignTop)
        self.layout().activate()
        current = self.model_views.currentIndex()
        page_geometry = self.model_views.currentWidget().geometry()
        rects = []
        for index, (native, _) in enumerate(region.layouts):
            page = self.model_views.widget(index)
            page.setGeometry(page_geometry)
            self._place_viewport_tools(index, notify=False)
            page.layout().setGeometry(page.rect())
            if index == 0:
                self.place_windows()
                parent = native.parentWidget()
                parent.layout().setGeometry(parent.rect())
            rects.append(client_rect(native, self.window))
        self._place_viewport_tools(current, notify=False)
        shared = rects[0].intersected(rects[1]).intersected(self.window.rect())
        self.viewport_horizontal_margins = self.contentsRect().width() - shared.width()
        region.lock(shared, rects)
        self._measuring_viewport = False

    def build_workflows(self):
        widget, column = panel(self, "workflow", QVBoxLayout)
        widget.setFixedWidth(220)
        header, row = panel(widget, "workflowHeader")
        row.setContentsMargins(8, 0, 3, 0)
        row.addWidget(QLabel("Workflows"), 1)
        pin = QToolButton()
        pin.setIcon(self.ribbon.icon(ICONS.SP_TitleBarShadeButton))
        pin.setToolTip("Show or collapse workflows")
        pin.setAccessibleName(pin.toolTip())
        pin.setCheckable(True)
        pin.setChecked(True)
        row.addWidget(pin)
        column.addWidget(header)
        self.workflows = QListWidget()
        self.workflows.setObjectName("workflowList")
        icons = (ICONS.SP_DirHomeIcon, ICONS.SP_FileDialogDetailedView, ICONS.SP_ArrowDown,
                 ICONS.SP_MediaPlay, ICONS.SP_FileDialogContentsView)
        for title, icon in zip(WORKFLOWS, icons):
            self.workflows.addItem(QListWidgetItem(self.ribbon.icon(icon), title))
        self.workflows.setCurrentRow(0)
        self.workflows.currentRowChanged.connect(self.choose_workflow)
        column.addWidget(self.workflows, 1)

        def show_workflows(visible):
            self.workflows.setVisible(visible)
            widget.setFixedWidth(220 if visible else header.sizeHint().width())

        pin.toggled.connect(show_workflows)
        return widget

    def install_view_commands(self):
        ribbon = self.ribbon
        for name,method,angles in (
            ("Fit Camera","fit_camera",None),("Reset Camera","reset_camera",(-30,27)),
            ("Isometric","set_isometric_view",(-30,27)),("Front","set_front_view",(0,0)),
            ("Rear","set_back_view",(180,0)),("Left","set_left_view",(-90,0)),
            ("Side","set_right_view",(90,0)),("Top","set_top_view",(0,90)),
            ("Bottom","set_bottom_view",(0,-90))):
            callback = lambda _,m=method,a=angles:self.active_camera(m,a)
            if name in ribbon.commands:
                action = ribbon.commands[name]
                action.triggered.disconnect()
                action.triggered.connect(callback)
            else:
                ribbon.add_command(name,callback)
        for name,callback in (("3D Model",self.show_analytical),
                              ("Refresh Visualization",self.refresh_view)):
            action = ribbon.commands[name]
            action.triggered.disconnect()
            action.triggered.connect(callback)
        ribbon.commands["3D Model"].setText("Analytical Model")
        ribbon.commands["Open Project"].setStatusTip("Open a live solver project from JSON")
        ribbon.commands["Analysis Results"].setStatusTip("Open the live analysis summary")
        if hasattr(self,"solid_bridge"):
            ribbon.add_command("Realistic 3D Model",lambda: self.model_views.setCurrentWidget(self.solid_bridge))
            modes = QActionGroup(ribbon)
            presentation = self.solid_bridge.presentation
            for index, name in enumerate(("Architectural View", "Structural View")):
                action = ribbon.add_command(name, lambda checked, mode=index: self.show_model_mode(mode),
                                            ICONS.SP_ComputerIcon, checkable=True)
                modes.addAction(action)
                action.setChecked(index == presentation.mode_index)
                presentation.mode_changed.connect(lambda current, mode=index, item=action:
                                                  item.setChecked(current == mode))
            ribbon.add_command("Structural Groups",self.open_groups)
            ribbon.add_command("Export Bridge GLB",self.solid_bridge.export_glb)
            ribbon.command_group("File","Export",("Export Bridge GLB",))
            self.model_views.currentChanged.connect(self.update_view_actions)
        ribbon.add_command("Orthographic",lambda: self.set_projection(0.))
        ribbon.add_command("Perspective",lambda: self.set_projection(35.))
        ribbon.add_command("Workflows", self.toggle_workflows,checkable=True)
        full = ribbon.add_command("Full-screen View", self.set_full_screen,checkable=True)
        full.setShortcut("F11")
        ribbon.command_group("View", "3D View", ("Top", "Front", "Side"),
                             large=("Grid", "Isometric"))
        ribbon.command_group("View", "Model Display",
                             ("Architectural View", "Structural View", "Structural Groups",
                              "Refresh Visualization", "Connection Symbols"),
                             large=tuple(name for name in ("3D Model", "Realistic 3D Model")
                                         if name in ribbon.commands))
        ribbon.command_group("View", "Camera", ("Reset Camera", "Pan Mode", "Zoom Mode",
                             "Rear", "Left", "Bottom", "Orthographic", "Perspective"),
                             large=("Fit Camera",))
        workspace_commands = ("Full-screen View","Workflows")
        if not hasattr(self,"model_views"):
            workspace_commands = ("Float 3D View",*workspace_commands)
        else:
            self.update_view_actions()
        ribbon.command_group("View","Workspace",workspace_commands)
        if hasattr(self, "mdi"):
            ribbon.command_group("View", "Windows", ("Show Nodes", "Show Members",
                                 "Cascade", "Tile Horizontal", "Tile Vertical", "Restore Layout"))

    def active_view(self):
        solid = getattr(self,"solid_bridge",None)
        return solid if solid is not None and self.model_views.currentWidget() is solid else self.window.structural_viewport

    def active_camera(self, method, angles):
        view = self.active_view()
        standard = {"set_isometric_view":"ISO","set_front_view":"-XZ","set_back_view":"XZ",
                    "set_left_view":"YZ","set_right_view":"-YZ","set_top_view":"XY","set_bottom_view":"-XY"}
        tools = getattr(self,"viewport_tools",None)
        if tools is not None and method=="reset_camera":
            tools.reset_camera()
        elif tools is not None and method in standard:
            tools.orient(standard[method],view)
        elif view is getattr(self,"solid_bridge",None):
            if method=="reset_camera":
                view.view.camera.roll = 0.
            view.camera(angles)
        else:
            getattr(view,method)()

    def set_projection(self, fov):
        view = self.active_view()
        if view is getattr(self,"solid_bridge",None):
            view.projection.setCurrentIndex(1 if fov else 0)
        else:
            view.view.camera.fov = fov

    def open_groups(self):
        self.model_views.setCurrentWidget(self.solid_bridge)
        self.solid_bridge.groups_button.showMenu()

    def show_model_mode(self, index):
        assets = self.solid_bridge.blender_assets
        if assets.enabled:
            assets.load_cache(assets.key())
        self.model_views.setCurrentWidget(self.solid_bridge)
        self.solid_bridge.presentation.set_mode(index)
        name = ("Architectural View", "Structural View")[index]
        self.ribbon.commands[name].setChecked(True)

    def update_view_actions(self):
        analytical = self.model_views.currentIndex()==0
        self.ribbon.commands["Float 3D View"].setEnabled(False)
        self.ribbon.commands["Grid"].setEnabled(self.model_views.currentIndex() < 2)
        mode = self.solid_bridge.presentation.mode_index
        for index, name in enumerate(("Architectural View", "Structural View")):
            self.ribbon.commands[name].setChecked(index == mode)
        for name in ("Pan Mode","Zoom Mode","Connection Symbols"):
            self.ribbon.commands[name].setEnabled(analytical)
        self.ribbon.update_search()

    def show_analytical(self):
        if hasattr(self,"model_views"):
            self.show_child(self.windows[0])
        else:
            self.window.structural_viewport.canvas.update()

    def refresh_view(self):
        self.active_view().canvas.update()

    def toggle_workflows(self, visible):
        if visible:
            self.workflow_window.show()
            self.workflow_window.raise_()
        else:
            self.workflow_window.hide()

    def set_full_screen(self, enabled):
        if enabled:
            self.was_maximized = self.window.isMaximized()
            self.window.showFullScreen()
        elif getattr(self,"was_maximized",False):
            self.window.showMaximized()
        else:
            self.window.showNormal()

    def context_visible(self, dock, visible):
        if not visible or dock.isFloating():
            return
        area = self.window.dockWidgetArea(dock)
        if area == Qt.DockWidgetArea.NoDockWidgetArea:
            return
        for other in self.context_docks:
            if other is not dock and other.isVisible() and not other.isFloating() and self.window.dockWidgetArea(other)==area:
                other.hide()

    def build_pages(self):
        strip, row = panel(self, "pageStrip")
        row.setContentsMargins(8, 0, 4, 0)
        row.setSpacing(6)
        self.workflow_caption = QLabel(WORKFLOWS[0])
        row.addWidget(self.workflow_caption)
        self.page_tabs = QTabBar()
        self.page_tabs.setObjectName("pageTabs")
        self.page_tabs.setExpanding(False)
        for title, _, _, _ in PAGES:
            self.page_tabs.addTab(title)
        self.page_tabs.currentChanged.connect(self.choose_page)
        row.addWidget(self.page_tabs, 1)
        return strip

    def choose_workflow(self, index):
        if index >= 0:
            target = next(i for i, page in enumerate(PAGES) if page[1] == WORKFLOWS[index])
            if target == self.page_tabs.currentIndex():
                self.choose_page(target)
            else:
                self.page_tabs.setCurrentIndex(target)

    def choose_page(self, index):
        _, workflow, tab, command = PAGES[index]
        with QSignalBlocker(self.workflows):
            self.workflows.setCurrentRow(WORKFLOWS.index(workflow))
        self.workflow_caption.setText(workflow)
        self.ribbon.tabs.setCurrentIndex(TABS.index(tab))
        if hasattr(self, "status_workflow"):
            self.status_workflow.setText(workflow)
            self.context_hint = f"{PAGES[index][0]} tools"
            self.status_hint.setText(self.context_hint)
            self.window.statusBar().clearMessage()
        if command:
            action = self.ribbon.commands[command]
            if not action.isChecked():
                action.trigger()
        if workflow in ("Analysis", "Results"):
            self.window.analysis_tabs.setCurrentIndex(int(workflow == "Results"))

    def build_mdi(self):
        self.mdi = QMdiArea()
        self.mdi.setBackground(QColor(theme.WORKSPACE))
        self.mdi.viewport().installEventFilter(self)
        self.layout_timer = QTimer(self)
        self.layout_timer.setSingleShot(True)
        self.layout_timer.timeout.connect(self.place_windows)
        self.mdi_style = ChildWindowStyle("Fusion")
        self.mdi_style.setParent(self.mdi)
        self.windows = []
        self.arrangement = "default"
        self.startup_fit = True
        self.initial_fit_timer = QTimer(self)
        self.initial_fit_timer.setSingleShot(True)
        self.initial_fit_timer.timeout.connect(self.fit_first_frame)
        for title, widget, icon in (
            ("Whole Structure", self.window.center_panel, ICONS.SP_ComputerIcon),
            ("Nodes", QWidget(), ICONS.SP_FileDialogDetailedView),
            ("Members", QWidget(), ICONS.SP_FileDialogDetailedView),
        ):
            primary = not self.windows
            if primary:
                child = QMdiSubWindow()
                child.setWindowFlags(Qt.WindowType.SubWindow | Qt.WindowType.FramelessWindowHint)
                child.setStyle(self.mdi_style)
                child.setWidget(widget)
                self.mdi.addSubWindow(child)
            else:
                child = QDialog(self.window, Qt.WindowType.Tool)
                table_layout = QVBoxLayout(child)
                table_layout.setContentsMargins(0, 0, 0, 0)
                table_layout.addWidget(widget)
                child.content = widget
            child.setWindowTitle(title)
            child.setWindowIcon(self.ribbon.icon(icon))
            child.installEventFilter(self)
            child.setVisible(not self.windows)
            self.windows.append(child)
            self.ribbon.add_command(f"Show {title}", lambda checked, w=child: self.show_child(w), icon)
        self.mdi.setActiveSubWindow(self.windows[0])
        for title, mode, icon in (
            ("Cascade", "cascade", ICONS.SP_TitleBarNormalButton),
            ("Tile Horizontal", "horizontal", ICONS.SP_TitleBarMaxButton),
            ("Tile Vertical", "vertical", ICONS.SP_TitleBarMaxButton),
            ("Restore Layout", "default", ICONS.SP_BrowserReload),
        ):
            self.ribbon.add_command(title, lambda checked, m=mode: self.arrange(m), icon)
        self.queue_window_layout()
        return self.mdi

    def fit_first_frame(self):
        vp = self.window.structural_viewport
        if self.startup_fit and vp.native.isVisible() and min(vp.view.size)>140:
            self.startup_fit = False
            if not vp.view.camera.user_navigated:
                vp.fit_camera()
                vp.view.camera.starting_pose = vp.view.camera.get_state()

    def queue_window_layout(self, *_args):
        self.layout_timer.start(0)

    def eventFilter(self, watched, event):
        if getattr(self,"windows",()) and watched is self.windows[0]:
            if event.type()==QEvent.Type.Close:
                event.ignore()
                return True
            if event.type()==QEvent.Type.WindowStateChange and watched.isMinimized():
                QTimer.singleShot(0,watched.showNormal)
        if (event.type() == QEvent.Type.Resize and watched is self.mdi.viewport()
                or event.type() in (QEvent.Type.Show,QEvent.Type.Hide) and watched in getattr(self,"windows",())):
            self.queue_window_layout()
        return super().eventFilter(watched, event)

    def show_child(self, child):
        if child is self.windows[0]:
            self.model_views.setCurrentIndex(0)
            self.mdi.setActiveSubWindow(child)
        elif child.isVisible() and not child.isMinimized():
            child.hide()
            self.place_windows()
            return
        child.showNormal()
        if child is self.windows[0]:
            child.widget().show()
        child.raise_()
        self.place_windows()

    def arrange(self, mode):
        self.arrangement = mode
        if mode=="default":
            for child in self.windows[1:]:
                child.hide()
            return
        for child in self.windows[1:]:
            child.showNormal()
        self.place_windows()

    def place_windows(self):
        width, height = self.mdi.viewport().width(), self.mdi.viewport().height()
        structure = self.windows[0]
        structure.setGeometry(0, 0, width, height)
        if self.startup_fit:
            self.initial_fit_timer.start(100)
        tables = [child for child in self.windows[1:] if child.isVisible() and not child.isMinimized()]
        if not tables:
            return
        origin = self.mdi.viewport().mapToGlobal(QPoint())
        for i, child in enumerate(tables):
            if self.arrangement == "horizontal":
                y = height * i // len(tables)
                child.setGeometry(origin.x(), origin.y()+y, width, height*(i+1)//len(tables)-y)
            elif self.arrangement == "vertical":
                x = width * i // len(tables)
                child.setGeometry(origin.x()+x, origin.y(), width*(i+1)//len(tables)-x, height)
            elif self.arrangement == "cascade":
                offset = 22*(i+1)
                child.setGeometry(origin.x()+offset, origin.y()+offset, width*3//5, height*3//5)
            else:
                side = min(340, max(270, width // 3))
                y = height*i//len(tables)
                child.setGeometry(origin.x()+width-side, origin.y()+y, side, height*(i+1)//len(tables)-y)
            child.raise_()

    def build_tables(self):
        self.nodes = ModelTable(("Node", "X\nm", "Y\nm", "Z\nm"))
        self.members = ModelTable(("Member", "Node A", "Node B", "Section", "Group"))
        self.nodes.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        for column, width in enumerate((62, 56, 56, 68)):
            self.members.setColumnWidth(column, width)
        for child, table in zip(self.windows[1:], (self.nodes, self.members)):
            body = child.content
            body_box = QVBoxLayout(body)
            body_box.setContentsMargins(0, 0, 0, 0)
            body_box.addWidget(table)
        viewport = self.window.structural_viewport
        for table, callback in ((self.nodes, viewport.select_node), (self.members, viewport.select_member)):
            table.itemSelectionChanged.connect(lambda t=table, f=callback: t.select_in_view(f))
        self.refresh_timer = QTimer(self)
        self.refresh_timer.setSingleShot(True)
        self.refresh_timer.timeout.connect(self.refresh_tables)
        self.window.model.add_listener(self.queue_refresh)
        self.refresh_tables()

    def queue_refresh(self, *_args, **_kwargs):
        self.refresh_timer.start(0)

    def refresh_tables(self):
        model = self.window.model
        self.nodes.replace_rows((node.node_id, *node.coords()) for node in model.nodes.values())
        self.members.replace_rows((m.id, m.node_i, m.node_j, m.section, m.group)
                                  for m in model.members.values())
        if hasattr(self, "status_model"):
            self.refresh_status()

    def build_status(self):
        bar = self.window.statusBar()
        self.context_hint = "Select a node or member to inspect it"
        self.status_hint = QLabel(self.context_hint)
        bar.addPermanentWidget(self.status_hint, 1)
        bar.messageChanged.connect(lambda text: self.status_hint.setText(text or self.context_hint))
        self.status_workflow = QLabel(WORKFLOWS[0])
        self.status_model = QLabel()
        self.status_case = QLabel()
        units = QLabel("Geometry units  m")
        units.setToolTip("Coordinates in the live model are in metres.")
        for label, stretch in ((self.status_workflow, 0), (self.status_model, 0),
                               (self.status_case, 0), (units, 0)):
            label.setObjectName("statusField")
            bar.addPermanentWidget(label, stretch)
        panel = self.window.load_assignment
        panel.selection.currentIndexChanged.connect(self.refresh_status)
        bar.clearMessage()
        self.refresh_status()

    def refresh_status(self):
        model = self.window.model
        panel = self.window.load_assignment
        state = self.window.model_checks.state
        self.status_model.setText(
            f"{len(model.nodes)} nodes  /  {len(model.members)} members   ·  {state}")
        panel = self.window.load_assignment
        self.status_case.setText(panel.selection.currentText())
        self.status_case.setToolTip(panel.selection.currentText())
        self.status_model.setToolTip("Existing bridge analytical model")

    def polish_viewport(self):
        self.viewport = self.window.structural_viewport
        self.viewport.member_color = theme.member_color
        self.viewport.fit_occupancy = .82
        self.viewport.view.camera.azimuth = -35
        self.viewport._draw_members()
        from theme_manager import APPEARANCES
        picker = QToolButton(self.ribbon)
        picker.setText("Interface palette")
        picker.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        menu = QMenu(picker)
        choices = QActionGroup(menu)
        for name in APPEARANCES:
            action = menu.addAction(name.replace("&", "&&"))
            action.setCheckable(True)
            choices.addAction(action)
            action.setChecked(name == self.window._theme_mgr.appearance)
            action.triggered.connect(lambda checked, value=name: self.choose_appearance(value))
        picker.setMenu(menu)
        self.ribbon.groups["Appearance"].insertWidget(0, picker)
        modes = QActionGroup(self.ribbon)
        for name, dark, icon in (("Dark Mode", True, "fa6s.moon"), ("Light Mode", False, "fa6s.sun")):
            action = self.ribbon.add_command(name, lambda checked, value=dark: checked and self.set_dark_mode(value),
                                             checkable=True)
            action.setIcon(qta.icon(icon, color="#6598ca"))
            modes.addAction(action)
            self.ribbon.featured("Appearance", name, name)
        dark = self.window._theme_mgr.is_dark
        self.ribbon.commands["Dark Mode" if dark else "Light Mode"].setChecked(True)
        self.ribbon.command_group("View", "Appearance", ("Light Mode", "Dark Mode"))
        self.set_viewport_dark(dark)

    def choose_appearance(self, name):
        manager = self.window._theme_mgr
        manager.set_appearance(name)
        theme.apply_theme(self.window)
        manager.apply_to_application(QApplication.instance())
        self.mdi.setBackground(QColor(theme.WORKSPACE))

    def set_dark_mode(self, dark):
        theme.set_theme(self.window, dark)
        if hasattr(self,"mdi"):
            self.mdi.setBackground(QColor(theme.WORKSPACE))
            self.mdi.viewport().update()
        if hasattr(self,"solid_bridge"):
            self.solid_bridge.presentation.update_background()
        self.set_viewport_dark(dark)

    def set_viewport_dark(self, dark):
        self.viewport.member_color = theme.dark_member_color if dark else theme.member_color
        self.viewport._draw_members()
        self.window.load_assignment.update_label_color()
        self.viewport.canvas.update()



class ChildWindowStyle(QProxyStyle):
    def drawComplexControl(self, control, option, painter, widget=None):
        if control != QStyle.ComplexControl.CC_TitleBar:
            super().drawComplexControl(control, option, painter, widget)
            return
        title = QStyleOptionTitleBar(option)
        active = bool(title.state & QStyle.StateFlag.State_Active)
        color = QColor(theme.ACTIVE_TITLE if active else theme.TITLE)
        for group in (QPalette.ColorGroup.Active, QPalette.ColorGroup.Inactive):
            for role in (QPalette.ColorRole.Highlight, QPalette.ColorRole.Window,
                         QPalette.ColorRole.Button, QPalette.ColorRole.Mid):
                title.palette.setColor(group, role, color)
            for role in (QPalette.ColorRole.HighlightedText, QPalette.ColorRole.WindowText):
                title.palette.setColor(group, role, QColor(theme.INK))
        super().drawComplexControl(control, title, painter, widget)
        close = QStyle.SubControl.SC_TitleBarCloseButton
        if active and title.subControls & close:
            rect = self.subControlRect(control, title, close, widget).adjusted(1, 2, -1, -2)
            painter.save()
            painter.fillRect(rect, QColor(theme.RIBBON_BLUE if title.activeSubControls & close else theme.ACCENT_BLUE))
            painter.setPen(QPen(QColor(theme.WHITE), 1.5))
            x, y = rect.center().x(), rect.center().y()
            painter.drawLine(x - 3, y - 3, x + 3, y + 3)
            painter.drawLine(x - 3, y + 3, x + 3, y - 3)
            painter.restore()


class NumericItem(QTableWidgetItem):
    def __init__(self, value):
        super().__init__(f"{value:.3f}" if isinstance(value, float) else str(value))
        self.setData(Qt.ItemDataRole.UserRole, value)
        self.setTextAlignment((Qt.AlignmentFlag.AlignRight if isinstance(value, float)
                              else Qt.AlignmentFlag.AlignHCenter) | Qt.AlignmentFlag.AlignVCenter)

    def __lt__(self, other):
        return self.data(Qt.ItemDataRole.UserRole) < other.data(Qt.ItemDataRole.UserRole)


class ModelTable(QTableWidget):
    def __init__(self, headers):
        super().__init__(0, len(headers))
        self.headers = headers
        self.setHorizontalHeaderLabels(headers)
        self.verticalHeader().hide()
        self.verticalHeader().setDefaultSectionSize(19)
        self.horizontalHeader().setMinimumSectionSize(38)
        self.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        self.horizontalHeader().setStretchLastSection(True)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOn)
        self.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.setAlternatingRowColors(False)
        self.setSortingEnabled(True)
        self.sortItems(0, Qt.SortOrder.AscendingOrder)
        for column, header in enumerate(headers):
            self.setColumnWidth(column, 62 if "\n" in header or "Node" in header else 78)
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.customContextMenuRequested.connect(self.context_menu)

    def select_in_view(self, callback):
        row = self.currentRow()
        if self.selectedItems() and row >= 0:
            callback(self.item(row, 0).data(Qt.ItemDataRole.UserRole))

    def replace_rows(self, rows):
        selected = self.item(self.currentRow(), 0) if self.selectedItems() else None
        key = selected.data(Qt.ItemDataRole.UserRole) if selected else None
        with QSignalBlocker(self):
            self.setSortingEnabled(False)
            self.clearContents()
            rows = list(rows)
            self.setRowCount(len(rows))
            for index, row in enumerate(rows):
                for column, value in enumerate(row):
                    item = NumericItem(value) if isinstance(value, (int, float)) else QTableWidgetItem(str(value))
                    if isinstance(value, str):
                        item.setToolTip(value)
                    self.setItem(index, column, item)
            self.setSortingEnabled(True)
            for row in range(self.rowCount()):
                if self.item(row, 0).data(Qt.ItemDataRole.UserRole) == key:
                    self.selectRow(row)
                    break

    def context_menu(self, point):
        menu = QMenu(self)
        menu.addAction("Export CSV…", self.export_csv)
        menu.exec(self.viewport().mapToGlobal(point))

    def export_csv(self):
        path, _ = QFileDialog.getSaveFileName(self, "Export CSV", "", "CSV (*.csv)")
        if not path:
            return
        try:
            with open(path, "w", encoding="utf-8", newline="") as stream:
                writer = csv.writer(stream)
                writer.writerow([header.replace("\n", " ") for header in self.headers])
                for row in range(self.rowCount()):
                    items = [self.item(row, index) for index in range(self.columnCount())]
                    writer.writerow([item.data(Qt.ItemDataRole.UserRole) if isinstance(item, NumericItem)
                                     else item.text() for item in items])
        except OSError as error:
            QMessageBox.warning(self, "CSV export failed", str(error))
