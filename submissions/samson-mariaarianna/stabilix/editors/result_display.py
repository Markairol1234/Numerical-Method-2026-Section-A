"""Display settings for numerical results."""
RESULT_FONT_PT = 8
VIEWPORT_RESULT_FONT_SIZE = 6
VIEWPORT_RESULT_FONT = "Segoe UI Light"
VIEWPORT_RESULT_INK = (0.12, 0.24, 0.31, .86)
VIEWPORT_RESULT_INK_DARK = (0.78, 0.88, 0.96, .9)


def result_number(value, *, signed=False):
    """Keep three decimals and preserve small nonzero results."""
    spec = ".3e" if 0 < abs(value) < 0.001 else ".3f"
    return format(value, ("+" if signed else "") + spec)


def fixed_result_number(value, *, signed=False):
    """Display a fixed three-place value without a negative zero."""
    return format(0.0 if abs(value) < .0005 else value, "+.3f" if signed else ".3f")


FORCE_DISPLAY_UNITS = {"kN", "kN/m", "kN\u00b7m", "kPa"}


def display_value(value, units):
    return value / 1000 if units in FORCE_DISPLAY_UNITS else value


def result_vector(values, *, force=False, formatter=result_number):
    return "(" + ", ".join(formatter(value / 1000 if force else value, signed=True) for value in values) + ")"


def compact_result_font(*widgets):
    for widget in widgets:
        widget.setStyleSheet(widget.styleSheet() + f"\nfont-size: {RESULT_FONT_PT}pt;")
