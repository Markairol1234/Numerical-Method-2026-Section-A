"""World-aligned procedural floor for the analytical VisPy viewport."""
from __future__ import annotations

import math
from typing import Dict, Sequence, Tuple

import numpy as np

from vispy import gloo
from vispy.scene.visuals import create_visual_node
from vispy.visuals import Visual

# ---------------------------------------------------------------------------
# Theme colours (hex).  Kept here (not scattered) so both themes share one
# source of truth; the viewport converts hex -> RGBA float.
# ---------------------------------------------------------------------------
GRID_COLORS_LIGHT = {
    "minor":  "#CBD5E1",
    "major":  "#ADBCCF",
    "axis_x": "#B63831",
    "axis_y": "#277A44",
    "axis_z": "#315EAA",
}
GRID_COLORS_DARK = {
    "minor":  "#37465A",
    "major":  "#4B5C71",
    "axis_x": "#D9534F",
    "axis_y": "#4CAF50",
    "axis_z": "#5B8DEF",
}


def _hex_to_rgba(value: str, alpha: float = 1.0) -> Tuple[float, float, float, float]:
    """Convert ``#rrggbb`` to an RGBA float tuple."""
    value = value.lstrip("#")
    r = int(value[0:2], 16) / 255.0
    g = int(value[2:4], 16) / 255.0
    b = int(value[4:6], 16) / 255.0
    return (r, g, b, float(alpha))


def grid_palette(dark: bool) -> Dict[str, Tuple[float, float, float, float]]:
    """Return the grid colour set (RGBA floats) for the active theme."""
    src = GRID_COLORS_DARK if dark else GRID_COLORS_LIGHT
    return {key: _hex_to_rgba(val) for key, val in src.items()}


# ---------------------------------------------------------------------------
# Spacing selection
# ---------------------------------------------------------------------------
def nice_step(span: float, target_divisions: float = 40.0) -> float:
    """Pick a 1/2/5 x 10^k step giving roughly ``target_divisions`` intervals.

    The result is always >= 1e-6 so degenerate (zero-span) models stay safe.
    """
    span = float(span)
    if span <= 0.0 or not math.isfinite(span):
        return 1.0
    raw = span / max(target_divisions, 1.0)
    if raw <= 0.0:
        return 1.0
    exp = math.floor(math.log10(raw))
    base = 10.0 ** exp
    frac = raw / base
    if frac < 1.5:
        nice = 1.0
    elif frac < 3.0:
        nice = 2.0
    elif frac < 7.0:
        nice = 5.0
    else:
        nice = 10.0
    return max(nice * base, 1e-6)


_VERTEX_SHADER = """
attribute vec2 a_clip;
varying vec4 v_near;
varying vec4 v_far;
varying float v_angle_fade;

void main() {
    // Interpolate homogeneous world points and divide in the fragment shader.
    v_near = $to_world(vec4(a_clip, -1.0, 1.0));
    v_far = $to_world(vec4(a_clip, 0.9, 1.0));
    vec4 center_near = $to_world(vec4(0.0, 0.0, -1.0, 1.0));
    vec4 center_far = $to_world(vec4(0.0, 0.0, 0.9, 1.0));
    vec3 forward = normalize(center_far.xyz / center_far.w - center_near.xyz / center_near.w);
    v_angle_fade = smoothstep(0.0, 0.22, -forward.z);
    gl_Position = vec4(a_clip, 0.0, 1.0);
}
"""

_FRAGMENT_SHADER = """
varying vec4 v_near;
varying vec4 v_far;
varying float v_angle_fade;
uniform float u_z;
uniform float u_step;
uniform float u_interval;
uniform float u_opacity;
uniform vec4 u_minor;
uniform vec4 u_major;

float line_coverage(vec2 world, vec2 footprint, float spacing, float width) {
    vec2 offset = abs(fract(world / spacing + 0.5) - 0.5) * spacing;
    vec2 pixels = offset / footprint;
    vec2 coverage = 1.0 - smoothstep(vec2(width - 0.35), vec2(width + 0.35), pixels);
    // Suppress lines whose spacing projects to just a few pixels.
    coverage *= 1.0 - smoothstep(vec2(0.2), vec2(0.55), footprint / spacing);
    return max(coverage.x, coverage.y);
}

vec4 grid_color(vec2 world, vec2 footprint, float spacing) {
    float minor = line_coverage(world, footprint, spacing, 0.55) * u_minor.a * 0.75;
    float major = line_coverage(world, footprint, spacing * u_interval, 0.65) * u_major.a * 0.9;
    return mix(vec4(u_minor.rgb * minor, minor), vec4(u_major.rgb, 1.0), major);
}

void main() {
    vec3 near_point = v_near.xyz / v_near.w;
    vec3 ray = v_far.xyz / v_far.w - near_point;
    float dz = ray.z / max(length(ray), 1e-10);
    // Bound the division in derivative quads straddling the horizon.
    float safe_dz = (dz < 0.0 ? -1.0 : 1.0) * max(abs(dz), 1e-5);
    float distance_to_floor = (u_z - near_point.z) / safe_dz;
    vec2 world = near_point.xy + normalize(ray).xy * distance_to_floor;
    vec2 dx = dFdx(world);
    vec2 dy = dFdy(world);
    vec2 footprint = max(sqrt(dx * dx + dy * dy), vec2(u_step * 1e-6));
    float pixel_size = max(footprint.x, footprint.y);
    float factor = max(u_interval, 2.0);
    float level = max(0.0, log(max(4.0 * pixel_size / u_step, 1.0)) / log(factor));
    float spacing = u_step * pow(factor, floor(level));
    vec4 color = mix(grid_color(world, footprint, spacing),
                     grid_color(world, footprint, spacing * factor), smoothstep(0.0, 1.0, fract(level)));
    // Draw the top of the floor only so it disappears when orbiting beneath it.
    if (distance_to_floor <= 0.0 || dz >= -1e-5 || color.a <= 1e-5 || v_angle_fade <= 0.0)
        discard;
    float horizon_fade = smoothstep(0.025, 0.26, -dz);
    gl_FragColor = vec4(color.rgb / color.a, color.a * u_opacity * horizon_fade * v_angle_fade);
}
"""


class BlueprintFloorVisual(Visual):
    """Draw a world XY plane by intersecting each camera ray in one pass."""

    def __init__(self):
        super().__init__(vcode=_VERTEX_SHADER, fcode=_FRAGMENT_SHADER)
        self.shared_program["a_clip"] = gloo.VertexBuffer(
            np.array([[-1, -1], [1, -1], [-1, 1], [1, 1]], dtype=np.float32)
        )
        self._draw_mode = "triangle_strip"
        self.set_gl_state("translucent", depth_test=False, depth_mask=False)
        self.freeze()

    def _prepare_transforms(self, view):
        view.view_program.vert["to_world"] = view.get_transform("render", "visual")

    def set_plane(self, z, spacing, interval):
        self.shared_program["u_z"] = float(z)
        self.shared_program["u_step"] = float(spacing)
        self.shared_program["u_interval"] = float(interval)
        self.update()

    def set_palette(self, palette, opacity):
        self.shared_program["u_minor"] = palette["minor"]
        self.shared_program["u_major"] = palette["major"]
        self.shared_program["u_opacity"] = float(opacity)
        self.update()


BlueprintFloor = create_visual_node(BlueprintFloorVisual)


def triad_vertices(origin: Sequence[float], length: float) -> np.ndarray:
    """Return X/Y/Z axis segment vertices anchored at ``origin``."""
    o = np.asarray(origin, dtype=np.float64)
    return np.array(
        [
            o, o + [length, 0.0, 0.0],
            o, o + [0.0, length, 0.0],
            o, o + [0.0, 0.0, length],
        ],
        dtype=np.float64,
    ).reshape(-1, 3)
