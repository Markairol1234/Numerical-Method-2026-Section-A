"""One-shot generator: rebuild the INPUT -- YOUR MODEL section of
frame3d_analysis.py from the Sydney Harbour Bridge source data
(sydney_harbour_bridge/nodes.csv, members.csv, supports.csv) -- the exact
data pipeline that bridge_dashboard.py / bridge_viewer run on.

Writes frame3d_analysis.py in place.  Run from this folder:

    python _gen_bridge_input.py
"""
from __future__ import annotations

import csv
from pathlib import Path

HERE = Path(__file__).resolve().parent
DATA = HERE.parent / "sydney_harbour_bridge"
TARGET = HERE / "frame3d_analysis.py"
SUPPORT_NODES = (204, 232, 262, 290)


def load_csv(name):
    with (DATA / name).open(newline="", encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


nodes = load_csv("nodes.csv")
members = load_csv("members.csv")
supports = load_csv("supports.csv")

# ---- node records ----------------------------------------------------
node_pos = {}
for r in nodes:
    node_pos[int(r["node_id"])] = (float(r["x_m"]), float(r["y_m"]), float(r["z_m"]))
assert sorted(node_pos) == list(range(1, len(node_pos) + 1)) and len(node_pos) == 319

# ---- member records, grouped as in the source ------------------------
member_rows = []
for r in members:
    member_rows.append((int(r["member_id"]), int(r["start_node"]),
                        int(r["end_node"]), r["group"]))
assert len(member_rows) == 852

support_ids = [int(r["node_id"]) for r in supports]
assert support_ids == list(SUPPORT_NODES), support_ids

# ---- build the replacement INPUT section -----------------------------
parts = []
parts.append(
    "# SYDNEY HARBOUR BRIDGE -- CONCEPTUAL GEOMETRY (m), as used by the\n"
    "# bridge_dashboard.py / bridge_importer / bridge_viewer pipeline.\n"
    "#\n"
    "# Source: sydney_harbour_bridge/  (nodes.csv, members.csv, supports.csv,\n"
    "# model_metadata.json, validation.json) -- read read-only, unchanged.\n"
    "#   * classification in source: \"Landmark-specific conceptual geometry,\n"
    "#     NOT AS-BUILT / NOT ANALYSIS READY\".\n"
    "#   * 319 nodes, 852 members, 11 member groups, 4 support LOCATIONS.\n"
    "#   * X along the bridge (arch span x = 0-503 m), Y transverse, Z vertical\n"
    "#     (approximate water-level datum) -- source convention.\n"
    "#   * member section_id and material_id are \"UNASSIGNED\" for every member,\n"
    "#     so the SECTIONS and MATERIALS below are PLACEHOLDER values only\n"
    "#     (steel-like) so this frame template can parse and run.  They are not\n"
    "#     verified and the results are NOT analysis-grade (same GEOMETRY ONLY /\n"
    "#     NOT ANALYSIS READY status as the dashboard).\n"
    "#   * support restraints are \"TBD\" (CONCEPTUAL_SUPPORT_LOCATION_ONLY); the\n"
    "#     supports below are modelled as PINNED (translations fixed, rotations\n"
    "#     free) - a documented ASSUMPTION for a two-hinged arch, not source data.\n"
    "#   * no loads, load combinations or force units exist anywhere in the source."
)

parts.append("")
parts.append("# --- Materials:  name -> (E, G, density) -----------------------------")
parts.append('# PLACEHOLDER ONLY -- source material_id is "UNASSIGNED".')
parts.append("MATERIALS = {")
parts.append('    "UNASSIGNED": (200e9, 77e9, 7850.0),')
parts.append("}")

parts.append("")
parts.append("# --- Sections:  name -> (A, Iy, Iz, J) -------------------------------")
parts.append('# PLACEHOLDER ONLY -- source section_id is "UNASSIGNED" for all members.')
parts.append("SECTIONS = {")
parts.append("    #             A         Iy          Iz          J")
parts.append('    "UNASSIGNED": (8.0e-3,   1.5e-4,     4.0e-5,     6.0e-7),')
parts.append("}")

parts.append("")
parts.append("# --- Nodes:  id -> (x, y, z) -----------------------------------------")
parts.append("# 319 nodes from nodes.csv (source coordinates, m, unchanged).")
parts.append("NODES = {")
for nid in sorted(node_pos):
    x, y, z = node_pos[nid]
    parts.append(f"    {nid}: ({x!r}, {y!r}, {z!r}),")
parts.append("}")

parts.append("")
parts.append("# --- Members:  id -> (node_i, node_j, section, material, beta_deg) ---")
parts.append("# 852 members from members.csv, grouped as in the source.  Sections and")
parts.append('# materials are the "UNASSIGNED" placeholders above; beta = 0.')
parts.append("MEMBERS = {")
for g in sorted({r[3] for r in member_rows}):
    rows_g = [r for r in member_rows if r[3] == g]
    parts.append(f"    # {g} ({len(rows_g)})")
    for mid, ni, nj, grp in rows_g:
        parts.append(f'    {mid}: ({ni}, {nj}, "UNASSIGNED", "UNASSIGNED", 0.0),')
parts.append("}")
parts.append("")
parts.append("# --- Member releases (optional):  id -> (release_i, release_j) -------")
parts.append("# None defined in the source: connection fixity / member end releases")
parts.append("# are not specified, so all joints are rigid in this input.")
parts.append("RELEASES = {")
parts.append("}")

parts.append("")
parts.append("# --- Supports:  node -> 6 flags (UX, UY, UZ, RX, RY, RZ); 1 = fixed --")
parts.append('# Source: supports.csv lists nodes 204, 232, 262, 290, restraint "TBD".')
parts.append("# ASSUMPTION (documented, not source data): PINNED bearings at the four")
parts.append("# arch springing points (two-hinged arch), coordinates:")
for sid in SUPPORT_NODES:
    x, y, z = node_pos[sid]
    parts.append(f"#   node {sid:>3} = ({x!r}, {y!r}, {z!r})")
parts.append("FIXED = (1, 1, 1, 1, 1, 1)")
parts.append("PINNED = (1, 1, 1, 0, 0, 0)")
parts.append("SUPPORTS = {")
for sid in SUPPORT_NODES:
    parts.append(f"    {sid}: PINNED,")
parts.append("}")

parts.append("")
parts.append("# --- Nodal loads:  node -> (FX, FY, FZ, MX, MY, MZ), global axes -----")
parts.append("# No loads are defined in the source (force units are not defined).")
parts.append("NODAL_LOADS = {")
parts.append("}")

parts.append("")
parts.append("# --- Uniform member loads:  list of (member, wx, wy, wz, system) -----")
parts.append('# Intensity per unit length of member. system = "global" or "local".')
parts.append("# No member loads are defined in the source.")
parts.append("UNIFORM_LOADS = [")
parts.append("]")

parts.append("")
parts.append("# --- Point loads on members:  list of (member, a, Px, Py, Pz, system) --")
parts.append("# a = distance from node i. Forces only (no applied moments).")
parts.append("# No member point loads are defined in the source.")
parts.append("POINT_LOADS = [")
parts.append("]")

parts.append("")
parts.append("# --- Self weight:  include member self weight as a gravity load? -----")
parts.append("# Disabled: material densities are unverified placeholders.")
parts.append("SELF_WEIGHT = False")
parts.append("GRAVITY = 9.80665")

parts.append("")
parts.append("# --- Modal analysis:  number of modes (0 to skip) --------------------")
parts.append("# Disabled: modal analysis needs verified stiffness and mass.")
parts.append("N_MODES = 0")

new_block = "\n".join(parts) + "\n"

# ---- splice into the target file -------------------------------------
text = TARGET.read_text(encoding="utf-8")
lines = text.splitlines(keepends=True)

ex_idx = next(i for i, ln in enumerate(lines)
              if ln.strip().startswith("# Example:"))
modes_idx = next(i for i, ln in enumerate(lines)
                 if ln.strip() == "N_MODES = 5")

head = "".join(lines[:ex_idx])
tail = "".join(lines[modes_idx + 1:])
TARGET.write_text(head + new_block + tail, encoding="utf-8")

print(f"replaced lines {ex_idx + 1}..{modes_idx} of {TARGET.name}")
print(f"nodes: {len(node_pos)} | members: {len(member_rows)} | supports: {support_ids}")
print("support coords:", {sid: node_pos[sid] for sid in SUPPORT_NODES})
print("groups:", {r[3] for r in member_rows})
print("OK - section written")