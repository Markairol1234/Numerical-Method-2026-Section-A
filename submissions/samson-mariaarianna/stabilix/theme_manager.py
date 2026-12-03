"""Centralized theme management for the Sydney Harbour Bridge dashboard.

Provides a single authoritative source for all application colours, stylesheets
and palettes for both Light Mode and Dark Mode.  Supports live theme switching
without restarting the application, persistence via QSettings, and theme-aware
helpers for custom-painted widgets and icons.

Semantic colour roles (instead of scattered hex values):

    window_background   - Main window / dialog background
    panel_background    - Side panels, docks, group boxes
    surface_background  - Raised surfaces (cards, inputs, tables)
    primary_text        - Main readable text on light surfaces
    secondary_text      - Secondary / muted text
    disabled_text       - Disabled / inactive text
    border              - Subtle borders and separators
    input_background    - Text fields, spin boxes, combo boxes
    button_background   - Default button fill
    button_hover        - Button hover fill
    button_pressed      - Button pressed fill
    accent              - Primary accent (active tab, selected row, focus ring)
    selection_background  - Selected item background
    success             - Success indicator
    warning             - Warning indicator
    error               - Error indicator
    tooltip_background  - Tooltip fill
    tooltip_text        - Tooltip text
"""

from __future__ import annotations

from typing import Callable
from PyQt6.QtCore import QObject, QSettings, pyqtSignal, Qt
from PyQt6.QtGui import QColor, QPalette, QFont
from PyQt6.QtWidgets import QApplication, QSplitter, QToolBar, QWidget

# ---------------------------------------------------------------------------
# Storage key
# ---------------------------------------------------------------------------
THEME_SETTINGS_ORG = "Sydney Harbour Bridge"
THEME_SETTINGS_APP = "Structural Dashboard"
THEME_SETTINGS_KEY = "theme/dark_mode"


# ---------------------------------------------------------------------------
# Light Mode palette (semantic roles -> hex colours)
# ---------------------------------------------------------------------------
# UI surfaces only. Model materials and result palettes are independent.
APPEARANCES = {
    "STABILIX Original": None,
    "Sage & Tomato": (
        ("#F7F5EF", "#9CAF88", "#FFFEFA", "#23301F", "#E8412C", "#D8E4CF", "#87967C"),
        ("#20271F", "#354331", "#293427", "#F7F5EF", "#FA7864", "#485E41", "#65745F"),
    ),
    "Espresso & Blue": (
        ("#F2E8DA", "#DDCDBB", "#FFF9F0", "#3B2418", "#3674A6", "#8EC5FF", "#AE9985"),
        ("#291C16", "#3B2418", "#402E24", "#F2E8DA", "#8EC5FF", "#354E63", "#786454"),
    ),
}

LIGHT_PALETTE = {
    # Backgrounds
    "window_background":   "#F2F5F8",
    "panel_background":    "#EAEEF3",
    "surface_background":  "#FFFFFF",
    "input_background":    "#FFFFFF",

    # Text
    "primary_text":        "#1A2B3C",
    "secondary_text":      "#4A5D6E",
    "disabled_text":       "#8A97A3",

    # Borders
    "border":              "#C9D2DA",

    # Buttons
    "button_background":   "#FFFFFF",
    "button_hover":        "#E8EEF4",
    "button_pressed":      "#D8E3EA",

    # Accent / selection
    "accent":              "#1575AE",
    "selection_background": "#D4E7F4",

    # Status indicators
    "success":             "#2E7D32",
    "warning":             "#B45309",
    "error":               "#C0392B",

    # Tooltips
    "tooltip_background":  "#FFF9E3",
    "tooltip_text":        "#3A3A3A",
}


# ---------------------------------------------------------------------------
# Dark Mode palette (semantic roles -> hex colours)
# ---------------------------------------------------------------------------
DARK_PALETTE = {
    # Backgrounds
    "window_background":   "#121820",
    "panel_background":    "#1A222C",
    "surface_background":  "#1E2833",
    "input_background":    "#161E28",

    # Text
    "primary_text":        "#E7EFF7",
    "secondary_text":      "#A9BACB",
    "disabled_text":       "#6B7680",

    # Borders
    "border":              "#3B5064",

    # Buttons
    "button_background":   "#202C3A",
    "button_hover":        "#2C4359",
    "button_pressed":      "#35536C",

    # Accent / selection
    "accent":              "#5DADE2",
    "selection_background": "#2C4359",

    # Status indicators
    "success":             "#4CAF50",
    "warning":             "#F0B429",
    "error":               "#E74C3C",

    # Tooltips
    "tooltip_background":  "#2C3E50",
    "tooltip_text":        "#E7EFF7",
}

# Aliases for backward compatibility with existing code that referenced
# bridge_ui_theme.py colour names.
LIGHT_ALIASES = {
    "RIBBON_BLUE":    LIGHT_PALETTE["accent"],
    "ACCENT_BLUE":    LIGHT_PALETTE["accent"],
    "RIBBON":         LIGHT_PALETTE["panel_background"],
    "WORKSPACE":      LIGHT_PALETTE["window_background"],
    "WORKFLOW_BLUE":  LIGHT_PALETTE["surface_background"],
    "SELECTED":       LIGHT_PALETTE["selection_background"],
    "TITLE":          LIGHT_PALETTE["panel_background"],
    "ACTIVE_TITLE":   LIGHT_PALETTE["selection_background"],
    "INK":            LIGHT_PALETTE["primary_text"],
    "MUTED":          LIGHT_PALETTE["secondary_text"],
    "LINE":           LIGHT_PALETTE["border"],
    "WHITE":          LIGHT_PALETTE["surface_background"],
    "DARK":           DARK_PALETTE["window_background"],
    "MEMBERS":        ("#15628a", "#a14f20", "#526a39", "#7b4e90", "#267b71", "#815e2d"),
    "COLUMN":         "#294e89",
    "AXES":           ("#b63831", "#277a44", "#315eaa"),
}

DARK_ALIASES = {
    "RIBBON_BLUE":    DARK_PALETTE["accent"],
    "ACCENT_BLUE":    DARK_PALETTE["accent"],
    "RIBBON":         DARK_PALETTE["panel_background"],
    "WORKSPACE":      DARK_PALETTE["window_background"],
    "WORKFLOW_BLUE":  DARK_PALETTE["surface_background"],
    "SELECTED":       DARK_PALETTE["selection_background"],
    "TITLE":          DARK_PALETTE["panel_background"],
    "ACTIVE_TITLE":   DARK_PALETTE["selection_background"],
    "INK":            DARK_PALETTE["primary_text"],
    "MUTED":          DARK_PALETTE["secondary_text"],
    "LINE":           DARK_PALETTE["border"],
    "WHITE":          DARK_PALETTE["surface_background"],
    "DARK":           DARK_PALETTE["window_background"],
    "MEMBERS":        ("#5188a4", "#b87958", "#82955f", "#a77dac", "#57978e", "#ac8b55"),
    "COLUMN":         "#6784ad",
    "AXES":           ("#b63831", "#277a44", "#315eaa"),
}

# VisPy viewport background colours (theme-dependent, not applied to Qt widgets)
VIEWPORT_BG_LIGHT = "#E7EBF0"
VIEWPORT_BG_DARK  = "#0B1220"


# ---------------------------------------------------------------------------
# Theme manager
# ---------------------------------------------------------------------------
class ThemeManager(QObject):
    """Singleton-ish theme manager.  Instantiate once and share the instance.

    Emits ``theme_changed(dark)`` whenever the theme is switched so that
    listeners (VisPy viewport, custom-painted widgets, icon factories) can
    update without recreating anything.
    """

    theme_changed = pyqtSignal(bool)  # True = dark, False = light

    _instance: "ThemeManager | None" = None
    _theme_manager_initialized = False

    def __new__(cls, *args, **kwargs):
        if cls._instance is None:
            cls._instance = super().__new__(cls)
        return cls._instance

    def __init__(self, parent: QObject | None = None):
        # PyQt requires QObject initialization before accessing instance attributes.
        cls = type(self)
        if cls._theme_manager_initialized:
            return
        super().__init__(parent)
        cls._theme_manager_initialized = True

        self._dark = False
        self._palette = LIGHT_PALETTE
        self._aliases = LIGHT_ALIASES
        self._viewport_bg = VIEWPORT_BG_LIGHT

        self.settings = QSettings(THEME_SETTINGS_ORG, THEME_SETTINGS_APP)

        # Restore the saved theme before anything is shown.  Default to Dark
        # Mode only when no preference has been saved.
        saved = self.settings.value("theme/appearance", "STABILIX Original")
        self.appearance = saved if saved in APPEARANCES else "STABILIX Original"
        self._restore_saved_theme()

    # ------------------------------------------------------------------ properties
    @property
    def is_dark(self) -> bool:
        return self._dark

    @property
    def palette(self) -> dict:
        return self._palette

    @property
    def aliases(self) -> dict:
        return self._aliases

    @property
    def viewport_bg(self) -> str:
        return self._viewport_bg

    def color(self, role: str) -> str:
        """Return the hex colour for a semantic role."""
        return self._palette.get(role, self._palette["primary_text"])

    def qcolor(self, role: str) -> QColor:
        """Return a QColor for a semantic role."""
        return QColor(self.color(role))

    # ------------------------------------------------------------------ theme switching
    def set_dark_mode(self, dark: bool, *, save: bool = True) -> None:
        """Switch to Dark (True) or Light (False) mode immediately.

        Emits ``theme_changed`` so listeners can repaint.  Does not touch the
        solver, model data, or camera.
        """
        if dark == self._dark:
            return
        self._dark = bool(dark)
        if self._dark:
            self._palette = DARK_PALETTE
            self._aliases = DARK_ALIASES
            self._viewport_bg = VIEWPORT_BG_DARK
        else:
            self._palette = LIGHT_PALETTE
            self._aliases = LIGHT_ALIASES
            self._viewport_bg = VIEWPORT_BG_LIGHT

        if save:
            self.settings.setValue(THEME_SETTINGS_KEY, self._dark)

        self._apply_appearance()
        self.theme_changed.emit(self._dark)

    def set_appearance(self, name):
        if name not in APPEARANCES:
            raise ValueError(name)
        self.appearance = name
        self.settings.setValue("theme/appearance", name)
        self._apply_appearance()

    def _apply_appearance(self):
        self._palette = DARK_PALETTE if self._dark else LIGHT_PALETTE
        self._aliases = DARK_ALIASES if self._dark else LIGHT_ALIASES
        scheme = APPEARANCES[self.appearance]
        if scheme is None:
            return
        window, panel, surface, ink, accent, selected, border = scheme[int(self._dark)]
        self._palette = dict(self._palette, window_background=window, panel_background=panel,
                             surface_background=surface, input_background=surface, primary_text=ink,
                             secondary_text=ink, border=border, button_background=surface,
                             button_hover=selected, button_pressed=panel, accent=accent,
                             selection_background=selected, tooltip_background=surface, tooltip_text=ink)
        self._aliases = dict(self._aliases, RIBBON_BLUE=accent, ACCENT_BLUE=accent, RIBBON=panel,
                             WORKSPACE=window, WORKFLOW_BLUE=surface, SELECTED=selected,
                             TITLE=panel, ACTIVE_TITLE=selected, INK=ink, MUTED=ink, LINE=border)

    def toggle_theme(self, *, save: bool = True) -> bool:
        """Toggle between light and dark.  Returns the new dark state."""
        new_dark = not self._dark
        self.set_dark_mode(new_dark, save=save)
        return new_dark

    # ------------------------------------------------------------------ persistence
    def _restore_saved_theme(self) -> None:
        """Read the saved theme preference and apply it (dark by default)."""
        value = self.settings.value(THEME_SETTINGS_KEY, None)
        dark = True  # default when nothing saved
        if value is not None:
            if isinstance(value, bool):
                dark = value
            else:
                try:
                    dark = str(value).strip().lower() in ("1", "true", "yes", "on")
                except Exception:
                    dark = True
        # Apply without re-saving (we just read it).
        self._dark = dark
        if self._dark:
            self._palette = DARK_PALETTE
            self._aliases = DARK_ALIASES
            self._viewport_bg = VIEWPORT_BG_DARK
        else:
            self._palette = LIGHT_PALETTE
            self._aliases = LIGHT_ALIASES
            self._viewport_bg = VIEWPORT_BG_LIGHT
        # Emit so early listeners can sync before the first show.
        self._apply_appearance()
        self.theme_changed.emit(self._dark)

    # ------------------------------------------------------------------ application
    def apply_to_application(self, app: QApplication) -> None:
        """Apply the full theme (stylesheet + palette) to the QApplication.

        Call once at startup and again after every theme switch.
        """
        app.setStyleSheet(self._build_stylesheet())
        app.setPalette(self._build_palette())
        app.setFont(QFont("Segoe UI", 9))

    def apply_to_window(self, window: QWidget) -> None:
        """Apply theme stylesheet + palette to a top-level window.

        Clears any conflicting widget-level stylesheets first so the central
        theme is authoritative.
        """
        self._clear_conflicting_stylesheets(window)
        window.setStyleSheet(self._build_stylesheet())
        window.setPalette(self._build_palette())
        window.setProperty("bridgeDarkMode", self._dark)
        window.style().unpolish(window)
        window.style().polish(window)
        window.update()

    # ------------------------------------------------------------------ internals
    def _build_stylesheet(self) -> str:
        """Build the central QSS for the current theme.

        Covers all standard Qt widgets used by the dashboard.  Uses semantic
        colour roles so the same QSS works for both themes.
        """
        p = self._palette
        mode = "dark" if self._dark else "light"
        return (
            self._build_stylesheet_part1()
            + self._build_stylesheet_part2()
            + self._build_stylesheet_part3()
        )

    def _build_stylesheet_part1(self) -> str:
        p = self._palette
        return f"""
        /* ================= Central theme: {{'dark' if self._dark else 'light'}} mode ================= */
        QMainWindow, QWidget {{
            background-color: {p['window_background']};
            color: {p['primary_text']};
        }}
        QStatusBar {{
            background-color: {p['panel_background']};
            color: {p['primary_text']};
            border-top: 1px solid {p['border']};
        }}
        QStatusBar::item {{ border: 0; }}
        QToolBar {{
            background-color: {p['panel_background']};
            border: none;
            border-bottom: 1px solid {p['border']};
            spacing: 3px;
            padding: 3px;
        }}
        QToolButton {{
            background: transparent;
            color: {p['primary_text']};
            border: none;
            border-radius: 0px;
            padding: 3px 6px;
            font-size: 10px;
            font-weight: normal;
            min-height: 0px;
        }}
        QToolButton:hover {{
            background: {p['button_hover']};
        }}
        QToolButton:pressed {{
            background: {p['button_pressed']};
        }}
        QToolButton:checked {{
            background: {p['selection_background']};
            color: {p['primary_text']};
        }}
        QToolButton:disabled {{
            color: {p['disabled_text']};
        }}
        QMenuBar {{
            background-color: {p['panel_background']};
            color: {p['primary_text']};
        }}
        QMenuBar::item:selected {{
            background-color: {p['selection_background']};
        }}
        QMenu {{
            background-color: {p['surface_background']};
            color: {p['primary_text']};
            border: 1px solid {p['border']};
        }}
        QMenu::item:selected {{
            background-color: {p['selection_background']};
            color: {p['primary_text']};
        }}
        QMenu::item:disabled {{
            color: {p['disabled_text']};
        }}
        QPushButton {{
            background-color: {p['button_background']};
            color: {p['primary_text']};
            border: 1px solid {p['border']};
            border-radius: 4px;
            padding: 4px 11px;
            min-height: 24px;
        }}
        QPushButton:hover {{
            background-color: {p['button_hover']};
            border-color: {p['accent']};
        }}
        QPushButton:pressed {{
            background-color: {p['button_pressed']};
        }}
        QPushButton:disabled {{
            background-color: {p['surface_background']};
            color: {p['disabled_text']};
            border-color: {p['border']};
        }}
        """

    def _build_stylesheet_part2(self) -> str:
        p = self._palette
        return f"""
        QLineEdit, QComboBox, QAbstractSpinBox, QTextEdit, QPlainTextEdit {{
            background-color: {p['input_background']};
            color: {p['primary_text']};
            border: 1px solid {p['border']};
            border-radius: 4px;
            padding: 4px 8px;
            min-height: 24px;
            selection-background-color: {p['accent']};
            selection-color: {p['primary_text']};
        }}
        QLineEdit:focus, QComboBox:focus, QAbstractSpinBox:focus, QTextEdit:focus, QPlainTextEdit:focus {{
            border-color: {p['accent']};
        }}
        QLineEdit:disabled, QComboBox:disabled, QAbstractSpinBox:disabled, QTextEdit:disabled, QPlainTextEdit:disabled {{
            color: {p['disabled_text']};
            background-color: {p['surface_background']};
        }}
        QComboBox QAbstractItemView, QTreeView, QListView, QTableView {{
            background-color: {p['surface_background']};
            color: {p['primary_text']};
            alternate-background-color: {p['panel_background']};
            selection-background-color: {p['selection_background']};
            selection-color: {p['primary_text']};
            border: 1px solid {p['border']};
        }}
        QTreeWidget, QTableWidget, QListWidget {{
            background-color: {p['surface_background']};
            color: {p['primary_text']};
            border: 1px solid {p['border']};
            alternate-background-color: {p['panel_background']};
            outline: 0;
        }}
        QTreeWidget::item, QTableWidget::item, QListWidget::item {{
            padding: 4px 8px;
            border: 0;
        }}
        QTreeWidget::item:selected, QTableWidget::item:selected, QListWidget::item:selected {{
            background-color: {p['selection_background']};
            color: {p['primary_text']};
        }}
        QTreeWidget::item:hover, QTableWidget::item:hover, QListWidget::item:hover {{
            background-color: {p['button_hover']};
        }}
        QHeaderView::section {{
            background-color: {p['panel_background']};
            color: {p['primary_text']};
            font-weight: bold;
            border: 0;
            border-bottom: 1px solid {p['border']};
            border-right: 1px solid {p['border']};
            padding: 3px 5px;
        }}
        QHeaderView::section:hover {{
            background-color: {p['button_hover']};
        }}
        QTabWidget::pane {{
            border: 1px solid {p['border']};
            background-color: {p['surface_background']};
        }}
        QTabBar::tab {{
            background-color: {p['panel_background']};
            color: {p['secondary_text']};
            padding: 6px 12px;
            border-top-left-radius: 4px;
            border-top-right-radius: 4px;
        }}
        QTabBar::tab:selected {{
            background-color: {p['surface_background']};
            color: {p['primary_text']};
            border-bottom: 2px solid {p['accent']};
        }}
        QTabBar::tab:hover {{
            background-color: {p['button_hover']};
        }}
        """

    def _build_stylesheet_part3(self) -> str:
        p = self._palette
        return f"""
        QGroupBox {{
            background-color: {p['panel_background']};
            color: {p['primary_text']};
            border: 1px solid {p['border']};
            border-radius: 4px;
            margin-top: 12px;
        }}
        QGroupBox::title {{
            subcontrol-origin: margin;
            left: 8px;
            padding: 0 4px;
            color: {p['primary_text']};
        }}
        QDockWidget {{
            color: {p['primary_text']};
        }}
        QDockWidget::title {{
            background-color: {p['panel_background']};
            color: {p['primary_text']};
            padding: 4px 8px;
            border: 1px solid {p['border']};
            border-bottom: 1px solid {p['border']};
            border-top-left-radius: 4px;
            border-top-right-radius: 4px;
        }}
        QDockWidget::close-button {{
            background-color: {p['button_background']};
            border: 1px solid {p['border']};
            border-radius: 2px;
        }}
        QDockWidget::close-button:hover {{
            background-color: {p['button_hover']};
        }}
        QScrollBar:vertical, QScrollBar:horizontal {{
            background-color: {p['panel_background']};
            border: 0;
        }}
        QScrollBar:vertical {{ width: 11px; }}
        QScrollBar:horizontal {{ height: 11px; }}
        QScrollBar::handle {{
            background-color: {p['border']};
            border-radius: 4px;
            margin: 2px;
        }}
        QScrollBar::handle:hover {{
            background-color: {p['secondary_text']};
        }}
        QScrollBar::add-line, QScrollBar::sub-line {{
            width: 0;
            height: 0;
        }}
        QSplitter::handle {{
            background-color: {p['border']};
            width: 2px;
            height: 2px;
        }}
        QSplitter::handle:hover {{
            background-color: {p['accent']};
        }}
        QToolTip {{
            background-color: {p['tooltip_background']};
            color: {p['tooltip_text']};
            border: 1px solid {p['border']};
            padding: 4px 6px;
        }}
        QProgressBar {{
            background-color: {p['surface_background']};
            border: 1px solid {p['border']};
            border-radius: 4px;
            text-align: center;
            color: {p['primary_text']};
        }}
        QProgressBar::chunk {{
            background-color: {p['accent']};
            border-radius: 4px;
        }}
        QRadioButton, QCheckBox {{
            color: {p['primary_text']};
            spacing: 6px;
        }}
        QRadioButton::indicator, QCheckBox::indicator {{
            width: 14px;
            height: 14px;
            border: 1px solid {p['border']};
            background-color: {p['input_background']};
            border-radius: 3px;
        }}
        QRadioButton::indicator:checked, QCheckBox::indicator:checked {{
            background-color: {p['accent']};
            border-color: {p['accent']};
        }}
        QRadioButton:disabled, QCheckBox:disabled {{
            color: {p['disabled_text']};
        }}
        """

    def _build_palette(self) -> QPalette:
        """Build a QPalette for the current theme."""
        p = self._palette
        pal = QPalette()

        c = lambda role: QColor(p[role])

        # Active / Normal groups
        pal.setColor(QPalette.ColorRole.Window, c("window_background"))
        pal.setColor(QPalette.ColorRole.WindowText, c("primary_text"))
        pal.setColor(QPalette.ColorRole.Text, c("primary_text"))
        pal.setColor(QPalette.ColorRole.PlaceholderText, c("secondary_text"))
        pal.setColor(QPalette.ColorRole.Button, c("button_background"))
        pal.setColor(QPalette.ColorRole.ButtonText, c("primary_text"))
        pal.setColor(QPalette.ColorRole.Base, c("input_background"))
        pal.setColor(QPalette.ColorRole.AlternateBase, c("panel_background"))
        pal.setColor(QPalette.ColorRole.Highlight, c("selection_background"))
        pal.setColor(QPalette.ColorRole.HighlightedText, c("primary_text"))
        pal.setColor(QPalette.ColorRole.ToolTipBase, c("tooltip_background"))
        pal.setColor(QPalette.ColorRole.ToolTipText, c("tooltip_text"))
        pal.setColor(QPalette.ColorRole.Link, c("accent"))

        # Disabled group
        disabled = c("disabled_text")
        for role in (
            QPalette.ColorRole.WindowText,
            QPalette.ColorRole.ButtonText,
            QPalette.ColorRole.Text,
        ):
            pal.setColor(QPalette.ColorGroup.Disabled, role, disabled)

        # Inactive group mirrors active
        for role in (
            QPalette.ColorRole.Window, QPalette.ColorRole.WindowText,
            QPalette.ColorRole.Text, QPalette.ColorRole.Button,
            QPalette.ColorRole.ButtonText, QPalette.ColorRole.Base,
            QPalette.ColorRole.AlternateBase, QPalette.ColorRole.Highlight,
            QPalette.ColorRole.HighlightedText,
        ):
            pal.setColor(QPalette.ColorGroup.Inactive, role,
                         pal.color(QPalette.ColorGroup.Normal, role))

        return pal

    def _clear_conflicting_stylesheets(self, window: QWidget) -> None:
        """Clear stylesheets on key child widgets so the central theme wins.

        Avoids accumulated per-widget stylesheets overriding the application
        theme.  Only clears widgets known to carry hardcoded styles in this
        codebase; custom widget painting is untouched.
        """
        app = QApplication.instance()
        if app is None:
            return
        app.setStyleSheet("")
        window.setStyleSheet("")
        for widget in window.findChildren(QToolBar):
            widget.setStyleSheet("")
        for widget in window.findChildren(QSplitter):
            widget.setStyleSheet("")

    def _clear_conflicting_stylesheets(self, window: QWidget) -> None:
        """Clear stylesheets on key child widgets so the central theme wins.

        Avoids accumulated per-widget stylesheets overriding the application
        theme.  Only clears widgets known to carry hardcoded styles in this
        codebase; custom widget painting is untouched.
        """
        app = QApplication.instance()
        if app is None:
            return
        app.setStyleSheet("")
        window.setStyleSheet("")
        for widget in window.findChildren(QToolBar):
            widget.setStyleSheet("")
        for widget in window.findChildren(QSplitter):
            widget.setStyleSheet("")


# ---------------------------------------------------------------------------
# Module-level convenience accessor
# ---------------------------------------------------------------------------
def get_theme_manager() -> ThemeManager:
    """Return the shared ThemeManager instance (creates it on first call)."""
    return ThemeManager()


# ---------------------------------------------------------------------------
# Backward-compatible wrappers for existing callers in bridge_ui_theme.py
# ---------------------------------------------------------------------------
def set_theme(window, dark: bool = False) -> None:
    """Backward-compatible: apply light/dark theme to a window.

    Delegates to ThemeManager so all callers share one source of truth.
    """
    mgr = get_theme_manager()
    mgr.set_dark_mode(dark)
    mgr.apply_to_window(window)


def apply_theme(window) -> None:
    """Backward-compatible: apply the current theme to a window."""
    mgr = get_theme_manager()
    mgr.apply_to_window(window)

