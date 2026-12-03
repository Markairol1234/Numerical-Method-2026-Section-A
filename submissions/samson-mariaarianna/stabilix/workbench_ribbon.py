"""Compact ribbon and workflow bar for the bridge workbench (Phase 1).

Original styling with standard Qt icons; inspired by, but not copying,
commercial structural-analysis software.  Every command is either
AVAILABLE (wired to working code, enabled) or UNAVAILABLE (disabled, with
a tooltip stating what is required).  There are no enabled placeholders.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Callable, Dict, List, Optional, Sequence, Tuple

from PyQt6.QtCore import QSize, Qt
from PyQt6.QtWidgets import (QButtonGroup, QFrame, QHBoxLayout, QLabel, QStyle,
                             QTabWidget, QToolButton, QVBoxLayout, QWidget)

RIBBON_TABS = ("File", "Model", "View", "Select", "Display", "Analysis", "Results", "Help")
WORKFLOW_STEPS = ("Bridge Model", "Geometry", "Sections", "Materials", "Supports",
                  "Loads", "Analysis", "Results")
UNAVAILABLE_PREFIX = "Unavailable — "


@dataclass
class Command:
    label: str
    icon: str                       # QStyle.StandardPixmap name
    slot: Optional[Callable] = None  # None -> unavailable
    tip: str = ""
    checkable: bool = False

    @property
    def available(self) -> bool:
        return self.slot is not None


class RibbonGroup(QFrame):
    def __init__(self, title: str, commands: Sequence[Command], style):
        super().__init__()
        self.setObjectName("ribbonGroup")
        outer = QVBoxLayout(self)
        outer.setContentsMargins(4, 2, 4, 0)
        outer.setSpacing(0)
        row = QHBoxLayout()
        row.setSpacing(2)
        self.buttons: List[QToolButton] = []
        for c in commands:
            b = QToolButton()
            b.setText(c.label)
            b.setIcon(style.standardIcon(getattr(QStyle.StandardPixmap, c.icon)))
            b.setIconSize(QSize(20, 20))
            b.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextUnderIcon)
            b.setAutoRaise(True)
            b.setCheckable(c.checkable)
            b.setProperty("available", c.available)
            if c.available:
                b.setToolTip(c.tip or c.label)
                if c.checkable:
                    b.toggled.connect(c.slot)
                else:
                    b.clicked.connect(lambda _=False, s=c.slot: s())
            else:
                b.setEnabled(False)
                b.setToolTip(UNAVAILABLE_PREFIX + (c.tip or "requires data not yet provided"))
            row.addWidget(b)
            self.buttons.append(b)
        outer.addLayout(row)
        cap = QLabel(title)
        cap.setObjectName("ribbonGroupTitle")
        cap.setAlignment(Qt.AlignmentFlag.AlignHCenter)
        outer.addWidget(cap)


class Ribbon(QTabWidget):
    """spec: {tab: [(group title, [Command, ...]), ...]}"""

    def __init__(self, spec: Dict[str, List[Tuple[str, List[Command]]]], style):
        super().__init__()
        self.setObjectName("ribbon")
        self.setDocumentMode(True)
        self.buttons: Dict[str, QToolButton] = {}
        for tab in RIBBON_TABS:
            page = QWidget()
            lay = QHBoxLayout(page)
            lay.setContentsMargins(4, 2, 4, 2)
            lay.setSpacing(6)
            for title, cmds in spec.get(tab, []):
                g = RibbonGroup(title, cmds, style)
                lay.addWidget(g)
                for c, b in zip(cmds, g.buttons):
                    self.buttons[f"{tab}/{c.label}"] = b
            lay.addStretch(1)
            self.addTab(page, tab)
        self.setFixedHeight(104)

    def insert_group(self, tab: str, widget: QWidget, position: int) -> None:
        """Insert a custom group widget (e.g. the view-cube grid) into a tab."""
        page = self.widget(RIBBON_TABS.index(tab))
        page.layout().insertWidget(position, widget)


class WorkflowBar(QFrame):
    """Second navigation row.  Steps without data are disabled with a reason."""

    def __init__(self, enabled: Dict[str, Callable], reasons: Dict[str, str]):
        super().__init__()
        self.setObjectName("workflowBar")
        lay = QHBoxLayout(self)
        lay.setContentsMargins(6, 2, 6, 2)
        lay.setSpacing(2)
        self.group = QButtonGroup(self)
        self.group.setExclusive(True)
        self.buttons: Dict[str, QToolButton] = {}
        for i, step in enumerate(WORKFLOW_STEPS):
            b = QToolButton()
            b.setText(f"{i + 1}  {step}")
            b.setCheckable(True)
            b.setObjectName("workflowStep")
            if step in enabled:
                b.setToolTip(f"{step}: available")
                b.clicked.connect(lambda _=False, s=enabled[step]: s())
            else:
                b.setEnabled(False)
                b.setToolTip(UNAVAILABLE_PREFIX + reasons.get(step, "not yet available"))
            self.group.addButton(b)
            lay.addWidget(b)
            self.buttons[step] = b
            if i < len(WORKFLOW_STEPS) - 1:
                arrow = QLabel("›")
                arrow.setObjectName("workflowArrow")
                lay.addWidget(arrow)
        lay.addStretch(1)
        self.setFixedHeight(34)
