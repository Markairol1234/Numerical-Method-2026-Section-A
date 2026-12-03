"""Signed filled force diagrams in member-local planes."""
import numpy as np

from rendering.result_palette import action,rgb


def force_ribbon(start, end, length, normal, profile, component, scale, peak):
    """Join solver ordinates to the baseline and keep station discontinuities open."""
    faces, colors, lines, line_colors = [], [], [], []
    direction = (end-start) / length
    prior = None
    tone = rgb(action(component))
    for stations, actions in profile:
        values = actions[:, component].copy()
        values[np.abs(values) < peak * 1e-12] = 0.
        base = start + stations[:,None]*direction
        trace = base + values[:,None]*scale*normal
        if prior is not None and prior[1] != values[0]:
            lines.extend((prior[0], trace[0]))
            line_colors.extend(((*tone,.9),)*2)
        prior = trace[-1], values[-1]
        for i, (left, right) in enumerate(zip(values, values[1:])):
            t0,t1 = trace[i:i+2]
            b0,b1 = base[i:i+2]
            if left == 0 and right == 0:
                continue
            # The recovery includes exact zero stations. This guards floating-point
            # remnants at a root without allowing a crossed ribbon quad.
            strips = [(b0,b1,t0,t1,left if left else right)]
            if (left < 0 < right) or (right < 0 < left):
                center = b0 + (b1-b0) * abs(left) / (abs(left)+abs(right))
                strips = [(b0,center,t0,center,left),(center,b1,center,t1,right)]
            for s0,s1,p0,p1,value in strips:
                tint = tone if value >= 0 else tuple(c*.62 for c in tone)
                if np.any(s0 != p0):
                    faces.append((s0,s1,p0))
                    colors.append((*tint,.26))
                if np.any(s1 != p1):
                    faces.append((p0,s1,p1))
                    colors.append((*tint,.26))
                lines.extend((p0,p1))
                line_colors.extend(((*tint,.96),)*2)
    return faces, colors, lines, line_colors
