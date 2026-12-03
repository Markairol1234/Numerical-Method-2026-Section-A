"""Central theme for the bridge workbench (Phase 2.4: Midnight Steel + White Canvas).

All UI colours live here.  Not themed on purpose (owned by the viewer or
meaningful): the white 3D canvas, member-group colours, the magenta 3D
selection highlight, and the orange / red warning colours.
"""
from __future__ import annotations

import sys

# ---------------------------------------------------------------- palette
NAVY = "#17263C"          # midnight navy: ribbon tab strip, status bar, title bar
STEEL = "#294766"         # steel blue: structural accents, selected rows, headings
SIGNAL = "#3D8BBA"        # signal blue: active tab / step underline, focus
COOL = "#E8EDF3"          # cool gray: side panels, headers, workflow bar
WHITE = "#FFFFFF"         # 3D viewport, tables, ribbon command area
TEXT = "#263445"          # deep slate: text on light surfaces
MUTED = "#64748B"         # slate gray: secondary text (on white only: 4.7:1)
BORDER = "#D5DAE2"        # borders and separators

# Neutral helpers (tints of the palette, not new hues)
BORDER_STRONG = "#B8C2CF"
ON_NAVY = "#C9D4E2"       # inactive text on navy (10:1)
NAVY_HOVER = "#22364F"    # navy lifted for hover
DISABLED = "#8E99A8"      # disabled text (2.9:1 on white, visibly dimmed)
ROW_ALT = "#F6F8FA"
GRID = "#E7EBF0"
PRESSED = "#D5DAE2"

# Warnings (unchanged since Phase 2.1; must stay recognisable)
WARN = "#9A5B00"          # orange-brown (4.6:1 on cool gray)
ALERT = "#A3312A"         # red (badge: white text 6.9:1)

# ---------------------------------------------------------------- roles
ACCENT = STEEL            # selection colour (white text 9.6:1) and structural accent
HEADER = COOL             # dock titles, in-dock section headers, table headers
RIBBON_TABS_BG = NAVY
RIBBON_CMD_BG = WHITE
WORKFLOW_BG = COOL
STEP_ACTIVE_BG = WHITE
STEP_ACTIVE_LINE = SIGNAL
STATUS_BG = NAVY
PANEL_BG = COOL           # side-panel surfaces around the white data widgets
SELECT_BG, SELECT_FG = STEEL, WHITE

# Earlier names kept so existing code keeps working
HEADER_2 = COOL
PANEL = WHITE
WORKSPACE = WHITE
ACCENT_HOVER = COOL
ACCENT_SOFT = BORDER

STYLE = f"""
QMainWindow, QWidget {{ background: {WHITE}; color: {TEXT};
    font-family: "Segoe UI"; font-size: 12px; }}
QToolTip {{ background: {NAVY}; color: {WHITE}; border: 1px solid {STEEL}; padding: 4px 6px; }}

/* ribbon: midnight tab strip, white command area */
QTabWidget#ribbon {{ background: {NAVY}; }}
QTabWidget#ribbon::pane {{ border: 0; border-bottom: 1px solid {BORDER}; background: {RIBBON_CMD_BG}; }}
QTabWidget#ribbon > QTabBar {{ background: {NAVY}; }}
QTabWidget#ribbon > QTabBar::tab {{ padding: 5px 16px; background: {NAVY}; color: {ON_NAVY};
    border: 0; border-bottom: 3px solid transparent; margin-right: 1px; }}
QTabWidget#ribbon > QTabBar::tab:hover {{ background: {NAVY_HOVER}; color: {WHITE}; }}
QTabWidget#ribbon > QTabBar::tab:selected {{ background: {NAVY}; color: {WHITE}; font-weight: 600;
    border-bottom: 3px solid {SIGNAL}; }}
QTabWidget#ribbon > QStackedWidget, QTabWidget#ribbon > QStackedWidget > QWidget {{
    background: {RIBBON_CMD_BG}; }}
QFrame#ribbonGroup {{ background: {RIBBON_CMD_BG}; border-right: 1px solid {BORDER}; }}
QLabel#ribbonGroupTitle {{ color: {MUTED}; font-size: 10px; background: transparent; }}
QToolButton {{ background: transparent; color: {TEXT}; padding: 2px 6px; border-radius: 3px;
    border: 1px solid transparent; }}
QToolButton:hover:enabled {{ background: {COOL}; border-color: {BORDER_STRONG}; }}
QToolButton:pressed {{ background: {PRESSED}; border-color: {STEEL}; }}
QToolButton:checked {{ background: {COOL}; }}
QToolButton:focus {{ border-color: {SIGNAL}; }}
QToolButton:disabled {{ color: {DISABLED}; }}
QToolButton[currentView="true"] {{ background: {COOL}; border: 1px solid {BORDER_STRONG};
    border-bottom: 2px solid {SIGNAL}; }}
QToolButton#viewCube {{ padding: 0px; border: 1px solid transparent; border-radius: 2px; }}
QToolButton#viewCube:hover:enabled {{ background: {COOL}; border-color: {BORDER_STRONG}; }}
QToolButton#viewCube:pressed {{ background: {PRESSED}; border-color: {STEEL}; }}
QToolButton#viewCube[currentView="true"] {{ background: {COOL}; border: 1px solid {SIGNAL}; }}
QToolButton#displayToggle:checked {{ background: {COOL}; border: 1px solid {BORDER_STRONG};
    border-bottom: 2px solid {SIGNAL}; }}
QToolButton[groupsHidden="true"] {{ color: {WARN}; font-weight: 600; }}
QMenu#groupMenu {{ background: {WHITE}; border: 1px solid {BORDER_STRONG}; }}
QListWidget#groupList {{ background: {WHITE}; border: 1px solid {BORDER}; }}
QListWidget#groupList::item {{ padding: 2px 4px; }}
QListWidget#groupList::item:hover {{ background: {COOL}; }}
QPushButton#showAllGroups {{ background: {COOL}; color: {NAVY}; border: 1px solid {BORDER_STRONG};
    padding: 3px 10px; font-weight: 600; }}
QPushButton#showAllGroups:hover:enabled {{ border-color: {SIGNAL}; }}
QPushButton#showAllGroups:disabled {{ color: {DISABLED}; }}
QDialog#integrityDialog {{ background: {WHITE}; }}
QLabel#integritySummary {{ color: {NAVY}; font-weight: 600; padding: 4px 2px; }}
QLabel#integrityNote {{ color: {MUTED}; padding: 4px 2px; }}
QDialog#readinessDialog {{ background: {WHITE}; }}
QLabel#readinessOverall {{ font-weight: 700; font-size: 13px; padding: 6px 8px;
    background: {COOL}; border: 1px solid {BORDER_STRONG}; border-left: 4px solid {WARN}; }}
QLabel#readinessWarning {{ color: {ALERT}; font-weight: 600; padding: 4px 2px; }}
QTabWidget#integrityTabs::pane {{ border: 1px solid {BORDER}; top: -1px; }}
QTabWidget#integrityTabs > QTabBar::tab {{ padding: 5px 14px; background: {COOL}; color: {TEXT};
    border: 1px solid {BORDER}; border-bottom: 0; margin-right: 2px; }}
QTabWidget#integrityTabs > QTabBar::tab:selected {{ background: {WHITE}; color: {NAVY};
    font-weight: 600; border-top: 2px solid {SIGNAL}; }}

/* workflow bar: cool gray; active step white with a signal-blue underline */
QFrame#workflowBar {{ background: {WORKFLOW_BG}; border-bottom: 1px solid {BORDER}; }}
QToolButton#workflowStep {{ padding: 3px 10px; font-weight: normal; color: {TEXT};
    border: 1px solid transparent; border-bottom: 3px solid transparent; border-radius: 0; }}
QToolButton#workflowStep:hover:enabled {{ background: {WHITE}; border-color: transparent;
    border-bottom: 3px solid {BORDER_STRONG}; }}
QToolButton#workflowStep:checked {{ background: {STEP_ACTIVE_BG}; color: {NAVY}; font-weight: 700;
    border-left: 1px solid {BORDER}; border-right: 1px solid {BORDER};
    border-bottom: 3px solid {STEP_ACTIVE_LINE}; }}
QToolButton#workflowStep:focus {{ border-top: 1px solid {SIGNAL}; }}
QToolButton#workflowStep:disabled {{ color: {DISABLED}; font-weight: normal; }}
QLabel#workflowArrow {{ color: {DISABLED}; background: transparent; }}

/* docks: cool-gray headers, navy text, steel accent; cool-gray bodies */
QDockWidget {{ color: {NAVY}; font-weight: 600; }}
QDockWidget::title {{ background: {HEADER}; padding: 4px 8px; text-align: left;
    border-bottom: 1px solid {BORDER}; border-left: 3px solid {STEEL}; }}
QDockWidget::close-button {{ background: {STEEL}; border: 1px solid {STEEL}; border-radius: 2px; }}
QDockWidget::close-button:hover {{ background: {SIGNAL}; border-color: {SIGNAL}; }}
QDockWidget::close-button:pressed {{ background: {NAVY}; }}
QDockWidget > QWidget, QDockWidget QSplitter, QDockWidget QSplitter > .QFrame {{
    background: {PANEL_BG}; font-weight: normal; }}

/* in-dock section headers (Node / Member table, Selection) */
QWidget#panelHeader {{ background: {HEADER}; border-bottom: 1px solid {BORDER}; }}

/* data widgets stay white */
QTreeWidget, QTableWidget, QTextBrowser, QLineEdit {{ background: {WHITE};
    border: 1px solid {BORDER}; outline: 0; }}
QListWidget {{ border: 1px solid {BORDER}; outline: 0; }}
QLineEdit {{ padding: 3px 6px; border-radius: 2px; }}
QLineEdit:focus, QTreeWidget:focus, QTableWidget:focus {{ border-color: {SIGNAL}; }}
QTreeWidget::item {{ padding: 1px 2px; }}
QTreeWidget::item:hover, QTableWidget::item:hover {{ background: {COOL}; color: {TEXT}; }}
QTreeWidget::item:selected, QTreeWidget::item:selected:!active,
QTableWidget::item:selected, QTableWidget::item:selected:!active {{
    background: {ACCENT}; color: #ffffff; }}
QTableWidget {{ alternate-background-color: {ROW_ALT}; gridline-color: {GRID}; }}
QTableWidget::item {{ padding: 0 3px; border: 0; }}
QHeaderView {{ background: {HEADER}; }}
QHeaderView::section {{ background: {HEADER}; color: {NAVY}; padding: 3px 5px;
    border: 0; border-right: 1px solid {BORDER}; border-bottom: 2px solid {STEEL};
    font-weight: 600; }}
QHeaderView::section:hover {{ background: {BORDER}; }}
QScrollBar:vertical, QScrollBar:horizontal {{ background: {COOL}; border: 0; }}
QScrollBar:vertical {{ width: 11px; }}
QScrollBar:horizontal {{ height: 11px; }}
QScrollBar::handle {{ background: {BORDER_STRONG}; border-radius: 4px; margin: 2px; }}
QScrollBar::handle:hover {{ background: {STEEL}; }}
QScrollBar::add-line, QScrollBar::sub-line {{ width: 0; height: 0; }}
QSplitter::handle:vertical {{ background: {BORDER}; border-top: 1px solid {BORDER_STRONG};
    border-bottom: 1px solid {BORDER_STRONG}; margin: 0 40px; }}
QSplitter::handle:hover, QSplitter::handle:pressed {{ background: {SIGNAL}; }}

/* panel headings */
QLabel#panelTitle {{ color: {NAVY}; font-size: 11px; font-weight: 700; padding: 4px 2px;
    background: transparent; letter-spacing: 0.5px; }}
QLabel#panelCount {{ color: {STEEL}; font-size: 11px; padding: 4px 2px; background: transparent; }}
QToolButton#clearSelection {{ color: {STEEL}; padding: 1px 6px; font-weight: 600; }}
QToolButton#clearSelection:disabled {{ color: {DISABLED}; font-weight: normal; }}

/* viewport (canvas itself stays white, set by the viewer) */
QLabel#viewportHeader {{ background: {WHITE}; color: {ALERT}; font-weight: 600;
    padding: 4px 8px; border-bottom: 1px solid {BORDER}; }}
QLabel#legend, QLabel#viewportHelp {{ background: {WHITE}; padding: 2px 8px; }}
QLabel#viewportHelp {{ color: {MUTED}; font-size: 11px; border-top: 1px solid {GRID}; }}

/* status bar: midnight; the geometry-only badge stays red */
QStatusBar {{ background: {STATUS_BG}; color: {ON_NAVY}; }}
QStatusBar::item {{ border: 0; }}
QStatusBar QSizeGrip {{ background: transparent; }}
QStatusBar QLabel {{ background: transparent; color: {ON_NAVY}; padding: 0 8px; }}
QStatusBar QLabel#statusBadge {{ background: {ALERT}; color: #ffffff; font-weight: 700; }}
"""

# Selection-panel rich text (QTextBrowser, white background)
PANEL_CSS = ("<style>"
             f"body {{ font-family: 'Segoe UI'; color: {TEXT}; }}"
             f".kind {{ color: {MUTED}; font-size: 10px; font-weight: 600; }}"
             f".oid {{ color: {NAVY}; font-size: 15px; font-weight: 600; }}"
             f".sec {{ color: {STEEL}; font-size: 10px; font-weight: 700; margin-top: 5px;"
             " margin-bottom: 0px; }"
             ".row { margin-top: 0px; margin-bottom: 0px; }"
             f".lab {{ color: {MUTED}; }}"
             f".val {{ color: {TEXT}; }}"
             f".un {{ color: {WARN}; font-weight: 600; }}"
             f".note {{ color: {MUTED}; font-style: italic; margin-top: 1px; margin-bottom: 0px; }}"
             f"a {{ color: {STEEL}; font-weight: 600; text-decoration: underline; }}"
             "</style>")


# ---------------------------------------------------------------- contrast
def contrast(fg: str, bg: str) -> float:
    """WCAG 2.x contrast ratio between two #RRGGBB colours."""
    def lum(h):
        def ch(v):
            v /= 255
            return v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4
        r, g, b = (int(h[i:i + 2], 16) for i in (1, 3, 5))
        return 0.2126 * ch(r) + 0.7152 * ch(g) + 0.0722 * ch(b)
    a, b = sorted((lum(fg), lum(bg)), reverse=True)
    return (a + 0.05) / (b + 0.05)


# ---------------------------------------------------------------- title bar
# Windows 11 (build 22000+) DWM window attributes.  Native title bar kept:
# only its colours change, so dragging, resizing and caption buttons are the
# system's own.  Earlier Windows versions ignore the call (non-zero HRESULT).
DWMWA_USE_IMMERSIVE_DARK_MODE = 20
DWMWA_CAPTION_COLOR = 35
DWMWA_TEXT_COLOR = 36
CAPTION_BG, CAPTION_TEXT = NAVY, WHITE


def _colorref(hex_color: str) -> int:
    r, g, b = (int(hex_color[i:i + 2], 16) for i in (1, 3, 5))
    return r | (g << 8) | (b << 16)               # COLORREF = 0x00BBGGRR


def apply_title_bar(hwnd: int) -> dict:
    """Ask DWM for a midnight caption with light text and light caption
    buttons (immersive dark mode).  Returns {attribute: HRESULT} (0 = S_OK);
    empty on non-Windows.  Never raises."""
    if sys.platform != "win32" or not hwnd:
        return {}
    try:
        import ctypes
        from ctypes import wintypes
        dwm = ctypes.windll.dwmapi
        out = {}
        for name, attr, value in (("dark_mode", DWMWA_USE_IMMERSIVE_DARK_MODE, 1),
                                  ("caption", DWMWA_CAPTION_COLOR, _colorref(CAPTION_BG)),
                                  ("text", DWMWA_TEXT_COLOR, _colorref(CAPTION_TEXT))):
            v = wintypes.DWORD(value)
            out[name] = dwm.DwmSetWindowAttribute(wintypes.HWND(hwnd), attr,
                                                  ctypes.byref(v), ctypes.sizeof(v))
        return out
    except Exception:  # noqa: BLE001 - cosmetic only
        return {}


apply_light_title_bar = apply_title_bar     # Phase 2.3 name


def read_caption_color(hwnd: int):
    """COLORREF currently set for the caption, or None (Windows may not
    support reading it back)."""
    if sys.platform != "win32" or not hwnd:
        return None
    try:
        import ctypes
        from ctypes import wintypes
        v = wintypes.DWORD(0)
        hr = ctypes.windll.dwmapi.DwmGetWindowAttribute(wintypes.HWND(hwnd), DWMWA_CAPTION_COLOR,
                                                        ctypes.byref(v), ctypes.sizeof(v))
        return v.value if hr == 0 else None
    except Exception:  # noqa: BLE001
        return None
