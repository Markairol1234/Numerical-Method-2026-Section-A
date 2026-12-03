"""HTML reports: member detail report (code check + diagrams), node report, full calculation report.
SVG diagrams are generated in pure Python. svg_mode='inline' embeds <svg> (browser / Save HTML);
svg_mode='img' emits <img src='diagN'> and returns the SVG strings so a Qt dialog can render them as image resources."""
from __future__ import annotations

import datetime
import html
from typing import Dict, List, Tuple

import numpy as np

from . import combos as C, codecheck as CC, nscp2015 as N

CSS = ("body{font-family:Segoe UI,Arial,sans-serif;font-size:10pt;color:#111}h1{font-size:15pt}h2{font-size:12pt;margin-top:14px}"
       "table{border-collapse:collapse}td,th{border:1px solid #bbb;padding:3px 7px;text-align:right}th{background:#eee}"
       "td.l,th.l{text-align:left}.pass{color:#0a7a2f;font-weight:bold}.fail{color:#c00;font-weight:bold}.na{color:#777}"
       ".warn{color:#a05a00}.small{font-size:8.5pt;color:#444}")


def e(s):
    return html.escape(str(s))


def fmt(v, nd=1):
    if v is None:
        return "-"
    if isinstance(v, float) and (v != v):
        return "nan"
    if isinstance(v, float) and v == float("inf"):
        return "inf"
    return f"{v:,.{nd}f}"


def _res_class(r):
    return {"PASS": "pass", "FAIL": "fail"}.get(r, "na")


DIAG_W, DIAG_H = 330, 176


def _fit(text, max_chars):
    text = str(text)
    return text if len(text) <= max_chars else text[:max_chars - 1] + "\u2026"


def diagram_svg(x, vmax, vmin, title, unit, fmtnd=1, W=DIAG_W, H=DIAG_H, labels=("", ""), xunit="m"):
    """Filled envelope diagram (max and min curves) like the instructor's member report.
    The card is split into FOUR RESERVED BANDS so that text can never overlap text or curves:
      title band (top) | max-value labels | plot area | min-value labels (bottom)."""
    x = np.asarray(x, float)
    vmax, vmin = np.asarray(vmax, float), np.asarray(vmin, float)
    L = max(x[-1] - x[0], 1e-9)
    top = max(float(vmax.max()), float(vmin.max()), 0.0)
    bot = min(float(vmax.min()), float(vmin.min()), 0.0)
    span = max(top - bot, 1e-12)
    ml, mr = 10, 10                                    # side margins
    y_title, y_top1, y_top2 = 14, 28, 38               # title, max value, max combination
    p_top, p_bot = 46, H - 36                          # plot area
    y_bot1, y_bot2 = H - 24, H - 13                    # min value, min combination
    px = lambda xv: ml + (xv - x[0]) / L * (W - ml - mr)
    py = lambda v: p_top + (top - v) / span * (p_bot - p_top)
    z = py(0.0)
    chars = int((W - 2 * ml) / 3.9)                    # ~3.9 px per character at font-size 7

    def poly(v, fill):
        pts = " ".join(f"{px(a):.1f},{py(b):.1f}" for a, b in zip(x, v))
        return (f'<polygon points="{px(x[0]):.1f},{z:.1f} {pts} {px(x[-1]):.1f},{z:.1f}" fill="{fill}" fill-opacity="0.55" '
                f'stroke="#2b6cb0" stroke-width="1"/>')

    s = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}">',
         f'<rect x="0.5" y="0.5" width="{W - 1}" height="{H - 1}" fill="white" stroke="#ccc"/>',
         f'<text x="{ml}" y="{y_title}" font-size="10" font-family="Arial" fill="#222">{e(_fit(f"{title} ({unit})", int((W - 2 * ml) / 5.2)))}</text>',
         f'<rect x="{ml}" y="{p_top}" width="{W - ml - mr}" height="{p_bot - p_top}" fill="#fafafa" stroke="#e2e2e2" stroke-width="0.5"/>',
         poly(vmax, "#9ec5ee"), poly(vmin, "#c9dff5"),
         f'<line x1="{ml}" y1="{z:.1f}" x2="{W - mr}" y2="{z:.1f}" stroke="#555" stroke-width="1"/>']

    def label(v, arr, kind, y1, y2, combo):
        if abs(v) < 1e-12:
            return
        i = int(np.argmax(arr) if kind == "max" else np.argmin(arr))
        xx = min(max(px(x[i]), 62), W - 62)
        s.append(f'<text x="{xx:.1f}" y="{y1}" font-size="8.5" font-family="Arial" text-anchor="middle" fill="#111">{e(fmt(v, fmtnd))} at {x[i]:.2f} {e(xunit)}</text>')
        if combo:
            s.append(f'<text x="{xx:.1f}" y="{y2}" font-size="7" font-family="Arial" text-anchor="middle" fill="#666">{e(_fit(combo, chars))}</text>')
        s.append(f'<circle cx="{px(x[i]):.1f}" cy="{py(v):.1f}" r="2" fill="#c53030"/>')

    label(top, vmax if vmax.max() >= vmin.max() else vmin, "max", y_top1, y_top2, labels[0])
    label(bot, vmax if vmax.min() <= vmin.min() else vmin, "min", y_bot1, y_bot2, labels[1])
    s.append("</svg>")
    return "".join(s)


FORCE_Q = {"N": "force", "Vy": "force", "Vz": "force", "T": "moment", "My": "moment", "Mz": "moment", "v": "small_length", "w": "small_length"}
QNAME = {"N": "A  Axial force", "Vy": "Vy  Shear force (local y)", "Vz": "Vz  Shear force (local z)", "T": "T  Torsional moment",
         "My": "My  Bending moment (y-y)", "Mz": "Mz  Bending moment (z-z)", "v": "Dy  Deflection (local y)", "w": "Dz  Deflection (local z)"}


def resolve_loading(project, loading):
    """loading: None | 'Envelope' | 'case:<id>' | 'combo:<label>'  ->  (results {label: Result}, description, key or None)."""
    if loading in (None, "Envelope"):
        res = project.combo_results or {f"Case {k}: {project.model.cases[k].name}": r for k, r in project.case_results.items()}
        return res, f"Envelope of {len(res)} " + ("combinations" if project.combo_results else "load cases"), None
    r = project.result_for(loading)
    if r is None:
        raise KeyError(f"no results for '{loading}'")
    label = dict(project.result_keys()).get(loading, loading)
    return {label: r}, label, loading


def _case_factors(project, key):
    if key is None:
        return None
    kind, _, val = key.partition(":")
    if kind == "case":
        return {int(val): 1.0}
    t = next((t for t in project.combo_table if t["label"] == val), None)
    return dict(t.get("case_factors", {})) if t else {}


def _member_load_rows(project, mid, key):
    model, u = project.model, project.units
    fac = _case_factors(project, key)
    if fac is None:
        return None
    rows = []
    for cid, f in fac.items():
        c = model.cases.get(cid)
        if c is None:
            continue
        if c.self_weight_factor:
            rows.append((c.name, f, "self-weight", "-Y (global)", f"{c.self_weight_factor:g} x unit weight x A"))
        for l in c.loads:
            if l.kind in ("udl", "point") and l.member == mid:
                w = l.magnitude * l.direction_factor
                if l.kind == "point":
                    rows.append((c.name, f, "point load", f"{l.direction} ({l.coord})", f"{u.fmt('force', w)} at {l.location * 100:.1f}% of L"))
                elif l.magnitude_end is not None:
                    rows.append((c.name, f, "linear load", f"{l.direction} ({l.coord})",
                                 f"{u.fmt('dist_force', w)} -> {u.fmt('dist_force', l.magnitude_end * l.direction_factor)} from {l.start * 100:.0f}% to {l.end * 100:.0f}% of L"))
                else:
                    rows.append((c.name, f, "uniform load", f"{l.direction} ({l.coord}){' projected' if l.projected else ''}",
                                 f"{u.fmt('dist_force', w)} from {l.start * 100:.0f}% to {l.end * 100:.0f}% of L"))
            elif l.kind == "temperature" and (l.members is None or mid in l.members):
                rows.append((c.name, f, "temperature", "axial", u.fmt("temperature", l.temperature_change)))
    return rows


def _scaled(env, q, mult, u):
    sc = u.scale(FORCE_Q[q]) / (mult if FORCE_Q[q] in ("force", "moment") else 1.0)
    return env["x"] * u.scale("length"), env["max"] * sc, env["min"] * sc


def _diagrams(project, results, mid, mult, svg_mode, images):
    u = project.units
    cells = []
    for q in ("N", "Vy", "Vz", "T", "My", "Mz", "v", "w"):
        env = C.envelope(results, q, members=[mid])[mid]
        x, vmax, vmin = _scaled(env, q, mult, u)
        nd = 3 if q in ("v", "w") and u.small == "in" else (2 if q in ("v", "w") else 1)
        svg = diagram_svg(x, vmax, vmin, QNAME[q], u.label(FORCE_Q[q]), nd, labels=(env["max_combo"][int(np.argmax(env["max"]))], env["min_combo"][int(np.argmin(env["min"]))]), xunit=u.label("length"))
        if svg_mode == "img":
            name = f"diag{len(images)}"
            images[name] = svg
            cells.append(f"<td style='border:none;padding:3px'><img src='{name}' width='330' height='176'></td>")
        else:
            cells.append(f"<td style='border:none;padding:3px'>{svg}</td>")
    return "<table style='border:none'>" + "".join("<tr>" + "".join(cells[i:i + 3]) + "</tr>" for i in range(0, len(cells), 3)) + "</table>"


def _statics_table(project, results, mid, mult):
    """Member equilibrium: diagram value at x = L must equal the end force the solver computed from K*u + fixed-end forces."""
    u = project.units
    (label, res), = results.items()
    mr = res.members[mid]
    F = np.asarray(mr.end_forces) / mult
    pairs = [("N", "Axial N", mr.N[-1] / mult, F[6]), ("Vy", "Shear Vy", mr.Vy[-1] / mult, -F[7]), ("Vz", "Shear Vz", mr.Vz[-1] / mult, -F[8]),
             ("T", "Torsion T", mr.T[-1] / mult, F[9]), ("My", "Moment My", mr.My[-1] / mult, -F[10]), ("Mz", "Moment Mz", mr.Mz[-1] / mult, F[11])]
    scale = max(1e-9, max(float(np.max(np.abs(a))) for a in (mr.N, mr.Vy, mr.Vz)) / mult, max(float(np.max(np.abs(a))) for a in (mr.T, mr.My, mr.Mz)) / mult)
    rows = ["<tr><th class='l'>Quantity at x = L</th><th>From diagram (loads + i-end forces)</th><th>From j-end force (stiffness)</th><th>Difference</th><th>Result</th></tr>"]
    for q, name, a, b in pairs:
        qq = FORCE_Q[q]
        ok = abs(a - b) <= 1e-6 * scale + 1e-9
        rows.append(f"<tr><td class='l'>{name}</td><td>{u.fmt(qq, a, 4)}</td><td>{u.fmt(qq, b, 4)}</td><td>{u.fmt(qq, a - b, 6, unit=False)}</td>"
                    f"<td class='{'pass' if ok else 'fail'}'>{'OK' if ok else 'CHECK'}</td></tr>")
    return "<table>" + "".join(rows) + "</table>"


def member_report(project, mid, expanded=False, svg_mode="inline", method=None, loading="Envelope"):
    """-> (html, images).  loading = 'Envelope' or a result key ('case:<id>' / 'combo:<label>'), exactly like the instructor's 'Loading' selector."""
    model, u = project.model, project.units
    m = model.members[mid]
    images: Dict[str, str] = {}
    results, ldesc, key = resolve_loading(project, loading) if (project.case_results or project.combo_results) else ({}, "no results", None)
    L = model.member_length(m)
    ni, nj = model.nodes[m.i], model.nodes[m.j]
    sec, mat = model.sections[m.section], model.materials[m.material]
    mult = m.mult or 1.0
    P = [f"<html><head><meta charset='utf-8'><style>{CSS}</style></head><body>", "<h1>Member Detail Report</h1>"]
    P.append("<table><tr><th class='l'>Label</th><td class='l'>%s-%d</td><th class='l'>Group</th><td class='l'>%s</td></tr>"
             "<tr><th class='l'>I node</th><td class='l'>N%d (%s, %s, %s)</td><th class='l'>J node</th><td class='l'>N%d (%s, %s, %s)</td></tr>"
             "<tr><th class='l'>Length</th><td class='l'>%s</td><th class='l'>Kind</th><td class='l'>%s%s</td></tr>"
             "<tr><th class='l'>Section</th><td class='l'>%s</td><th class='l'>Material</th><td class='l'>%s</td></tr>"
             "<tr><th class='l'>Loading</th><td class='l' colspan='3'>%s</td></tr></table>" %
             (e((m.group or "MEMBER").upper()), mid, e(m.group), m.i, *(u.fmt("length", v, 2, unit=False) for v in (ni.x, ni.y, ni.z)), m.j,
              *(u.fmt("length", v, 2, unit=False) for v in (nj.x, nj.y, nj.z)), u.fmt("length", L, 3), e(m.kind),
              f" (x{mult:g} lumped: forces divided by {mult:g} for design)" if mult != 1 else "", e(m.section), e(m.material), e(ldesc)))
    P.append("<h2>Section and material properties</h2><table>"
             f"<tr><th class='l'>A</th><td>{u.fmt('area', sec.A)}</td><th class='l'>Iz (strong)</th><td>{u.fmt('inertia', sec.Iz)}</td><th class='l'>Iy (weak)</th><td>{u.fmt('inertia', sec.Iy)}</td><th class='l'>J</th><td>{u.fmt('inertia', sec.torsion_J())}</td></tr>"
             f"<tr><th class='l'>E</th><td>{u.fmt('stress', mat.E)}</td><th class='l'>G</th><td>{u.fmt('stress', mat.G)}</td><th class='l'>Fy</th><td>{u.fmt('stress', mat.fy)}</td><th class='l'>Fu</th><td>{u.fmt('stress', mat.fu)}</td></tr>"
             f"<tr><th class='l'>unit weight</th><td>{u.fmt('unit_weight', mat.gamma)}</td><th class='l'>weight</th><td>{u.fmt('force', mat.gamma * sec.A * L)}</td>"
             f"<th class='l'>nu</th><td>{mat.nu:g}</td><th class='l'>alpha</th><td>{mat.alpha:.3g} /{u.label('temperature')[-1]}</td></tr>"
             f"<tr><th class='l'>material</th><td colspan='7' class='l'>{e(mat.label)} ({e(mat.category)}) - {e(mat.source)}</td></tr></table>")
    if not results:
        P.append("<p class='warn'><b>No results yet.</b> Solve the model (Analysis &gt; Solve, F5): this report fills in automatically.</p></body></html>")
        return "".join(P), images
    # ---- applied loads
    rows = _member_load_rows(project, mid, key)
    P.append("<h2>Applied loads on this member</h2>")
    if rows is None:
        P.append("<p class='small'>Envelope: every combination is considered; select one in the 'Loading' list to see its load factors and member loads.</p>")
    elif not rows:
        P.append("<p class='small'>No member load in this case/combination (the member is loaded through its end nodes).</p>")
    else:
        P.append("<table><tr><th class='l'>Load case</th><th>Factor</th><th class='l'>Type</th><th class='l'>Direction</th><th class='l'>Value</th></tr>" +
                 "".join(f"<tr><td class='l'>{e(a)}</td><td>{f:g}</td><td class='l'>{e(t)}</td><td class='l'>{e(d)}</td><td class='l'>{e(v)}</td></tr>" for a, f, t, d, v in rows) + "</table>")
    # ---- end forces (single loading) and extreme values
    qs = ("N", "Vy", "Vz", "T", "My", "Mz")
    if key is not None:
        mr = next(iter(results.values())).members[mid]
        P.append("<h2>End forces and moments (internal-force sign convention, same as the diagrams)</h2><table><tr><th class='l'>End</th>" +
                 "".join(f"<th>{q} [{u.label(FORCE_Q[q])}]</th>" for q in qs) + "</tr>")
        for nm, idx in (("I (x = 0)", 0), ("J (x = L)", -1)):
            P.append(f"<tr><td class='l'>{nm}</td>" + "".join(f"<td>{u.fmt(FORCE_Q[q], float(getattr(mr, q)[idx]) / mult, 3, unit=False)}</td>" for q in qs) + "</tr>")
        P.append("</table>")
    rows = ["<tr><th class='l'>Quantity</th><th>Max</th><th>at x</th><th class='l'>Combination / case</th><th>Min</th><th>at x</th><th class='l'>Combination / case</th></tr>"]
    for q in qs + ("v", "w"):
        env = C.envelope(results, q, members=[mid])[mid]
        x, vmax, vmin = _scaled(env, q, mult, u)
        i, j = int(np.argmax(vmax)), int(np.argmin(vmin))
        lab = u.label(FORCE_Q[q])
        rows.append(f"<tr><td class='l'>{QNAME[q]} [{lab}]</td><td>{fmt(float(vmax[i]), 3)}</td><td>{u.fmt('length', env['x'][i], 2, unit=False)}</td><td class='l small'>{e(env['max_combo'][i][:46])}</td>"
                    f"<td>{fmt(float(vmin[j]), 3)}</td><td>{u.fmt('length', env['x'][j], 2, unit=False)}</td><td class='l small'>{e(env['min_combo'][j][:46])}</td></tr>")
    P.append(f"<h2>Internal forces and deflections: extreme values (x in {u.label('length')})</h2><table>" + "".join(rows) + "</table>"
             "<p class='small'>Axial: N(x) = -F<sub>x,i</sub> - &int;q<sub>x</sub>dx; shear: V(x) = V<sub>i</sub> - &int;q dx; moment: M(x) = M<sub>i</sub> + &int;V dx; "
             "deflection = end-displacement (Hermite) interpolation + fixed-fixed particular solution of the span loads (Euler-Bernoulli).</p>")
    if key is not None:
        P.append("<h2>Member equilibrium check</h2>" + _statics_table(project, results, mid, mult) +
                 "<p class='small'>Both columns are computed independently (diagram: loads + i-end forces; stiffness: K&middot;u + fixed-end forces at the j end): they must agree.</p>")
    # ---- code check
    mc = None
    if project.combo_results and key is None:
        mc = project.checks.get(mid)
        if mc is None or project.checks_stale():
            mc = project.check_member(mid, method)
    else:
        meth = method or (project.method_of.get(key.split(":", 1)[1], project.method) if key and key.startswith("combo:") else project.method)
        mc = CC.check_member(model, mid, results, meth)
        if key is None:
            mc.loading = f"Envelope of {len(results)} load cases (no combinations)"
    if mc is None or not mc.supported:
        P.append(f"<h2>Code check</h2><p class='na'>{e(mc.note if mc else 'not available')}</p>")
    else:
        cls = _res_class(mc.result)
        P.append(f"<h2>Code check ({CC.CLAUSE}): {e(mc.method)}</h2><p><b>Unity check (demand/capacity) {mc.unity:.3f}</b> <span class='{cls}'>{mc.result}</span> &nbsp; governing: {e(mc.governing)} &nbsp; "
                 f"<span class='small'>{e(mc.loading)}; governing combination: {e(mc.governing_combo)}</span></p>")
        if mc.note:
            P.append(f"<p class='small'>{e(mc.note)}</p>")
        rows = ["<tr><th class='l'>Limit state</th><th>Required</th><th>Available</th><th>Unity check</th><th>Result</th><th class='l'>Clause</th></tr>"]
        for ls in mc.limit_states:
            rq = u.fmt(ls.qty, ls.required, 2) if ls.available else "-"
            av = u.fmt(ls.qty, ls.available, 2) if ls.available else "-"
            rows.append(f"<tr><td class='l'>{e(ls.name)}</td><td>{rq}</td><td>{av}</td><td>{ls.unity:.3f}</td><td class='{_res_class(ls.result)}'>{ls.result}</td><td class='l small'>{e(ls.clause)}</td></tr>")
        P.append("<table>" + "".join(rows) + "</table>")
        if mc.deflection:
            d = mc.deflection
            P.append(f"<p><b>Max deflection ratio</b> L/y = {fmt(d['L/y'], 0)}, L/z = {fmt(d['L/z'], 0)} <span class='small'>(relative to the chord between the deflected ends; "
                     f"limit L/{d['limit']:.0f} is a user setting, not an NSCP value)</span></p>")
        if expanded:
            for ls in mc.limit_states:
                if ls.steps:
                    P.append(f"<h2>{e(ls.name)}</h2><table style='text-align:left'>" + "".join(f"<tr><td class='l'>{e(s)}</td></tr>" for s in ls.steps) + "</table>")
            conv = lambda d_: "".join(f"<tr><th class='l'>{e(k)}</th><td>{fmt(u.convert_tagged(v[0], v[1])[0], 3)} {e(u.convert_tagged(v[0], v[1])[1])}</td></tr>" for k, v in d_.items())
            P.append("<h2>Input</h2><table>" + conv(mc.inputs) + "</table><h2>Intermediate values</h2><table>" + conv(mc.intermediate) + "</table>")
        for w in mc.warnings:
            P.append(f"<p class='warn'>WARNING: {e(w)}</p>")
        P.append("<p class='small'>Simplifications: K = 1.0, Lb = member length, tension rupture on Ae = Ag, no second-order (B1/B2) amplification; NSCP 2015 adopts AISC 360-10 "
                 "but the instructor-approved NSCP copy has not been checked clause by clause.</p>")
    P.append("<h2>Diagrams</h2>" + _diagrams(project, results, mid, mult, svg_mode, images) + "</body></html>")
    return "".join(P), images


def node_report(project, nid, svg_mode="inline", loading="Envelope"):
    model, u = project.model, project.units
    n, sup = model.nodes[nid], model.supports.get(nid)
    conn = [mid for mid, m in model.members.items() if nid in (m.i, m.j)]
    results, ldesc, key = resolve_loading(project, loading) if (project.case_results or project.combo_results) else ({}, "no results", None)
    P = [f"<html><head><meta charset='utf-8'><style>{CSS}</style></head><body><h1>Node Report: N{nid}</h1>",
         f"<table><tr><th class='l'>Coordinates</th><td class='l'>({u.fmt('length', n.x, 3, unit=False)}, {u.fmt('length', n.y, 3, unit=False)}, {u.fmt('length', n.z, 3, unit=False)}) {u.label('length')}</td></tr>"
         f"<tr><th class='l'>Support</th><td class='l'>{e(sup.restraint) if sup else 'none (free node)'} {e(sup.note) if sup else ''}</td></tr>"
         f"<tr><th class='l'>Connected members</th><td class='l'>{', '.join(map(str, conn[:30]))}{' ...' if len(conn) > 30 else ''}</td></tr>"
         f"<tr><th class='l'>Loading</th><td class='l'>{e(ldesc)}</td></tr></table>"]
    rows = []                                                    # applied nodal loads (all cases, or the selected loading with its factors)
    fac = _case_factors(project, key)
    for cid, c in model.cases.items():
        if fac is not None and cid not in fac:
            continue
        for l in c.loads:
            if l.kind == "nodal" and l.node == nid:
                f = 1.0 if fac is None else fac[cid]
                vals = [(nm, q, v) for nm, q, v in (("Fx", "force", l.fx), ("Fy", "force", l.fy), ("Fz", "force", l.fz), ("Mx", "moment", l.mx), ("My", "moment", l.my), ("Mz", "moment", l.mz)) if v]
                rows.append(f"<tr><td class='l'>{e(c.name)}</td><td>{f:g}</td><td class='l'>" + ", ".join(f"{nm} = {u.fmt(q, v)}" for nm, q, v in vals) + "</td></tr>")
    P.append("<h2>Applied nodal loads</h2>" + ("<table><tr><th class='l'>Load case</th><th>Factor</th><th class='l'>Components</th></tr>" + "".join(rows) + "</table>" if rows else "<p class='small'>No nodal load is applied at this node.</p>"))
    if not results:
        P.append("<p class='warn'><b>No results yet.</b> Solve the model (Analysis &gt; Solve, F5): this report fills in automatically.</p></body></html>")
        return "".join(P), {}
    names = ("UX", "UY", "UZ", "RX", "RY", "RZ")
    rows = ["<tr><th class='l'>Component</th><th>Max</th><th class='l'>Combination / case</th><th>Min</th><th class='l'>Combination / case</th></tr>"]
    for k, nm in enumerate(names):
        if model.dimension == "2D" and k in (2, 3, 4):
            continue
        q = "small_length" if k < 3 else "rotation"
        env = C.displacement_envelope(results, k)[nid]
        rows.append(f"<tr><td class='l'>{nm} [{u.label(q)}]</td><td>{fmt(u.to_display(q, env['max']), 4)}</td><td class='l small'>{e(env['max_combo'][:44])}</td>"
                    f"<td>{fmt(u.to_display(q, env['min']), 4)}</td><td class='l small'>{e(env['min_combo'][:44])}</td></tr>")
    P.append("<h2>Displacements and rotations</h2><table>" + "".join(rows) + "</table>")
    if sup:
        rows = ["<tr><th class='l'>Reaction</th><th>Max</th><th class='l'>Combination / case</th><th>Min</th><th class='l'>Combination / case</th></tr>"]
        for k, nm in enumerate(("Fx", "Fy", "Fz", "Mx", "My", "Mz")):
            q = "force" if k < 3 else "moment"
            env = C.reaction_envelope(results, k)[nid]
            rows.append(f"<tr><td class='l'>{nm} [{u.label(q)}]</td><td>{fmt(u.to_display(q, env['max']), 3)}</td><td class='l small'>{e(env['max_combo'][:44])}</td>"
                        f"<td>{fmt(u.to_display(q, env['min']), 3)}</td><td class='l small'>{e(env['min_combo'][:44])}</td></tr>")
        P.append("<h2>Support reactions</h2><table>" + "".join(rows) + "</table>")
    P.append("</body></html>")
    return "".join(P), {}


def full_report(project, include_members=None):
    """Automatic calculation report (PDF p.17 items): identity, units, assumptions, loads, cases/combinations, results,
    governing checks, warnings, validation evidence, limits."""
    model, u = project.model, project.units
    now = datetime.datetime.now().strftime("%Y-%m-%d %H:%M")
    p = [f"<html><head><meta charset='utf-8'><style>{CSS}</style></head><body><h1>Calculation Report - {e(model.name)}</h1>",
         f"<p class='small'>Generated {now}. Model revision {model.revision}. Dimension: <b>{model.dimension}</b>. "
         f"Display units: {u!r}; the solver works in m, kN, kPa; global Y up. Results are {'STALE (model changed since the last solve)' if project.is_stale() else 'current'}.</p>",
         "<h2>1. Formulation and idealization</h2><p>3D/2D linear-elastic small-displacement direct-stiffness analysis of frames and trusses "
         "(Euler-Bernoulli, 6 DOF/node), member releases, consistent member loads, rigid diaphragms, equal-DOF links, and tension-stiffening "
         "(geometric stiffness) of cables/hangers from statical dead-load tension. Linear superposition of cases only inside these assumptions.</p><ul>"]
    p += [f"<li>{e(a)}</li>" for a in model.assumptions] + ["</ul>"]
    p.append(f"<h2>2. Model</h2><p>{len(model.nodes)} nodes, {len(model.members)} members, {len(model.supports)} supports, {len(model.links)} links.</p>")
    take = {}
    for m in model.members.values():
        sec = model.sections[m.section]
        d = take.setdefault((m.group, m.section), [0, 0.0, 0.0])
        d[0] += 1
        L = model.member_length(m)
        d[1] += L
        d[2] += model.materials[m.material].gamma * sec.A * L
    rows = [f"<tr><th class='l'>Group</th><th class='l'>Section</th><th>Count</th><th>Length [{u.label('length')}]</th><th>Weight [{u.label('force')}]</th></tr>"]
    for (g, s), (n, L, W) in sorted(take.items()):
        rows.append(f"<tr><td class='l'>{e(g)}</td><td class='l'>{e(s)}</td><td>{n}</td><td>{fmt(u.to_display('length', L), 1)}</td><td>{fmt(u.to_display('force', W), 0)}</td></tr>")
    p.append("<table>" + "".join(rows) + "</table>")
    p.append("<h2>3. Load cases</h2><table><tr><th class='l'>ID</th><th class='l'>Name</th><th class='l'>Category</th><th class='l'>Description</th><th class='l'>Basis</th></tr>")
    for c in model.cases.values():
        basis = "UNVERIFIED code constants" if not c.verified else ("dead-load state" if c.initial_state else "user / assumed")
        p.append(f"<tr><td class='l'>{c.id}</td><td class='l'>{e(c.name)}</td><td class='l'>{c.category}</td><td class='l'>{e(c.description)[:90]}</td><td class='l'>{basis}</td></tr>")
    p.append("</table>")
    if project.combo_table:
        p.append("<h2>4. Load combinations (explicit factors)</h2><table><tr><th class='l'>Combination</th><th class='l'>Method</th><th class='l'>Factors</th><th class='l'>Verified</th></tr>")
        for t in project.combo_table[:80]:
            f = ", ".join(f"{v:g} x {e(k)}" for k, v in t["factors"].items())
            p.append(f"<tr><td class='l'>{e(t['label'][:60])}</td><td class='l'>{t['method']}</td><td class='l small'>{f}</td><td>{'yes' if t['verified'] else 'NO'}</td></tr>")
        p.append(f"</table><p class='small'>{len(project.combo_table)} combinations in total; factors are from the REV4 list (ASCE 7-10 type), flagged UNVERIFIED until compared with the approved NSCP 2015 copy.</p>")
    if project.combo_results:
        p.append("<h2>5. Results</h2>")
        rows = [f"<tr><th class='l'>Support node</th><th>Fy max [{u.label('force')}]</th><th class='l'>combo</th><th>Fy min [{u.label('force')}]</th><th class='l'>combo</th></tr>"]
        for n, env in list(C.reaction_envelope(project.combo_results, 1).items())[:40]:
            rows.append(f"<tr><td class='l'>N{n}</td><td>{fmt(u.to_display('force', env['max']), 0)}</td><td class='l small'>{e(env['max_combo'][:36])}</td><td>{fmt(u.to_display('force', env['min']), 0)}</td><td class='l small'>{e(env['min_combo'][:36])}</td></tr>")
        p.append("<h3>Vertical reactions (envelope)</h3><table>" + "".join(rows) + "</table>")
        env = C.displacement_envelope(project.combo_results, 1)
        worst = max(env.items(), key=lambda kv: max(abs(kv[1]["max"]), abs(kv[1]["min"])))
        p.append(f"<p>Largest vertical displacement: node N{worst[0]}, {u.fmt('small_length', max(worst[1]['max'], worst[1]['min'], key=abs), 1)}.</p>")
        eq = max((r.equilibrium.get("relative_force", 0.0) for r in project.case_results.values()), default=0.0)
        p.append(f"<p>Global equilibrium (force) residual, worst case: {eq:.1e} (relative).</p>")
    if project.checks:
        s = CC.summary(project.checks)
        p.append(f"<h2>6. Code check ({CC.CLAUSE}: {project.method})</h2><p>{s['checked']} members checked, {s['pass']} pass, <b>{s['fail']} fail</b>, "
                 f"{s['not_checked']} not checked (equivalent / unsupported sections). Maximum unity {s['max_unity']:.2f}.</p>")
        worst = sorted((c for c in project.checks.values() if c.supported), key=lambda c: -c.unity)[:25]
        p.append("<table><tr><th>Member</th><th class='l'>Group</th><th class='l'>Section</th><th>Unity</th><th class='l'>Governing</th><th class='l'>Result</th></tr>")
        for c in worst:
            p.append(f"<tr><td>{c.member}</td><td class='l'>{e(model.members[c.member].group)}</td><td class='l'>{e(c.section)}</td><td>{c.unity:.2f}</td><td class='l'>{e(c.governing)}</td><td class='{_res_class(c.result)}'>{c.result}</td></tr>")
        p.append("</table>")
    md = project.modal
    if md is not None and not project.modal_stale():
        p.append(f"<h2>7. Modal analysis and response spectrum</h2><p>Mass source: {e(md.mass_description)} - total {u.fmt('force', md.mass_total * 9.80665, 0)} of weight "
                 f"({md.mass_total:,.1f} t) lumped at {md.n_mass_nodes} nodes. {md.n_modes} modes, lumped translational mass without rotational inertia, stiffness of the model "
                 f"including the dead-load cable tension (geometric stiffness); massless DOFs condensed exactly.</p>")
        rows = ["<tr><th>Mode</th><th>T [s]</th><th>f [Hz]</th><th>Mass X [%]</th><th>Mass Y [%]</th><th>Mass Z [%]</th><th>Cum. X [%]</th><th>Cum. Y [%]</th><th>Cum. Z [%]</th></tr>"]
        for k in range(min(md.n_modes, 30)):
            rows.append(f"<tr><td>{k + 1}</td><td>{md.period[k]:.4f}</td><td>{md.freq[k]:.4f}</td>" + "".join(f"<td>{100 * md.ratio[d][k]:.2f}</td>" for d in "XYZ") +
                        "".join(f"<td>{100 * md.cum_ratio[d][k]:.2f}</td>" for d in "XYZ") + "</tr>")
        p.append("<table>" + "".join(rows) + "</table>")
        if project.rsa_info:
            s_ = project.spectrum
            Ca, Cv = s_.coefficients()
            rows = [f"<tr><th class='l'>Direction</th><th>Modes</th><th>Mass of the modes [%]</th><th>CQC base shear, unscaled [{u.label('force')}]</th><th>Scale</th><th>Base shear [{u.label('force')}]</th></tr>"]
            for d, i in project.rsa_info.items():
                rows.append(f"<tr><td class='l'>RS{d}</td><td>{i.n_modes}</td><td>{100 * i.mass_ratio:.1f}</td><td>{u.to_display('force', i.base_shear_unscaled):,.1f}</td><td>{i.scale_factor:g}</td><td>{u.to_display('force', i.base_shear):,.1f}</td></tr>")
            p.append(f"<h3>Response spectrum (CQC, damping {s_.damping:.0%})</h3><p>Z = {s_.Z:g}, soil {e(s_.soil)}, Na = {s_.Na:g}, Nv = {s_.Nv:g} gives Ca = {Ca:g}, Cv = {Cv:g}; I = {s_.I:g}, "
                     f"R = {s_.R:g}, scale {s_.scale:g}. Spectrum Sa/g: Ca + 1.5 Ca T/T0 for T &le; T0 = 0.2 Ts, 2.5 Ca up to Ts = Cv/(2.5 Ca), Cv/T beyond. "
                     "<b>UNVERIFIED</b> against the approved NSCP 2015 copy. CQC gives magnitudes: the +/- cases RSX, RSY, RSZ are alternatives in the E combinations; "
                     "no 100%+30% orthogonal combination, no accidental torsion.</p><table>" + "".join(rows) + "</table>")
    for mid in (include_members if include_members is not None else project.report_members):
        body, _ = member_report(project, mid, expanded=True)
        p.append("<hr/>" + body.split("<body>", 1)[1].rsplit("</body>", 1)[0])
    warns = sorted({w for r in project.case_results.values() for w in r.warnings})
    p.append("<h2>Warnings, validation evidence and limits</h2><ul>" + "".join(f"<li class='warn'>{e(w)}</li>" for w in warns) + "</ul>")
    p.append("<p>Validation: run <code>python -m gg_solver.benchmarks</code> (independent closed-form references, invalid-model tests, refinement, "
             "the professor's HSS28x0.750 example) and attach validation_report.md. Tolerances are proposed and need instructor approval.</p>")
    un = N.unverified_items()
    p.append(f"<p class='warn'>{len(un)} NSCP 2015 register items are still UNVERIFIED (see nscp2015.register_table()). NSCP building wind/seismic provisions do not cover "
             "suspension bridges; bridge wind uses ASSUMED drag coefficients. Visualization-only elements (sky, water, Fort Point, traffic, camber) are not part of the analysis.</p>")
    p.append("</body></html>")
    return "".join(p)
