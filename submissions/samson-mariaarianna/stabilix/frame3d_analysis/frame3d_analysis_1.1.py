"""
frame3d_analysis_1.1.py -- 3D frame analysis by the direct stiffness method
========================================================================

Version 1.1 (Sydney Harbour Bridge input):
  The INPUT -- YOUR MODEL section below contains the SYDNEY HARBOUR BRIDGE
  conceptual geometry, generated from the sydney_harbour_bridge/ source
  files (nodes.csv, members.csv, supports.csv, model_metadata.json,
  validation.json) -- the same read-only data pipeline used by
  bridge_dashboard.py / bridge_importer / bridge_viewer.

  As in the dashboard, this is GEOMETRY ONLY / NOT ANALYSIS READY:
    * sections and materials are placeholders ("UNASSIGNED" in the source);
    * the 4 supports (nodes 204, 232, 262, 290) are modelled as PINNED,
      a documented ASSUMPTION (source restraint = "TBD");
    * no loads, combinations or force units are defined; modal analysis is
      switched off (N_MODES = 0).

  (Version 1.0 was the one-storey, one-bay steel frame example -- see
  frame3d_analysis.py.pre_bridge.bak.)

A single-file starting point for your own structural models. It does:

* linear static analysis of 3D frames (and trusses, as frames with
  pinned members -- see "Member releases" below)
* nodal loads, uniform member loads, concentrated member loads
* support reactions, member end forces, and an equilibrium check
* optional modal analysis (natural frequencies and mode shapes)

Requirements:  numpy, scipy          pip install numpy scipy
Run:           python frame3d_analysis_1.1.py

HOW TO USE IT
-------------
Edit only the section marked "INPUT -- YOUR MODEL". Everything below it
is the solver, which you are welcome to read, step through and modify:
that is the point of giving it to you as one file.

UNITS
-----
The script does no unit conversion. Use one consistent set throughout.
SI is used in the example:  m, N, Pa (N/m^2), kg/m^3.
Results then come out in m, rad, N, N*m.

GLOBAL AXES
-----------
Z is vertical (up). Gravity loads are therefore negative Z.

LOCAL MEMBER AXES (same convention as My Free Solver)
-----------------------------------------------------
* x_local runs from node i to node j.
* For a non-vertical member:   y_local = Z x x_local  (horizontal),
                                z_local = x_local x y_local.
  So for a horizontal beam, z_local points UP and y_local is horizontal.
* For a vertical member, the global X axis replaces Z as the reference.
* A roll angle beta (degrees) rotates y_local toward z_local about x_local.

SECTION PROPERTIES
------------------
    A    area
    Iz   second moment about z_local  -> bending in the x-y plane
    Iy   second moment about y_local  -> bending in the x-z plane
    J    torsion constant (Saint-Venant)

For a horizontal beam with the default axes, vertical bending is the
x-z plane, so the beam's STRONG axis inertia goes in Iy.
(In My Free Solver's section tables this is the property called "Ix";
the AISC axis names do not match member local axes.)

DEGREES OF FREEDOM
------------------
Six per node, in this order:  UX, UY, UZ, RX, RY, RZ

SIGN CONVENTION FOR MEMBER END FORCES
-------------------------------------
End forces are reported in local axes as the force the NODE applies
to the MEMBER, positive in the +local direction:

    [N1, Vy1, Vz1, T1, My1, Mz1,   N2, Vy2, Vz2, T2, My2, Mz2]

So a member in TENSION has N1 < 0 and N2 > 0. The script also prints
the engineering axial force (tension positive) separately.
"""

import numpy as np
from scipy.sparse import coo_matrix
from scipy.sparse.linalg import spsolve
from scipy.linalg import eigh

# =====================================================================
# INPUT -- YOUR MODEL
# =====================================================================
# frame3d_analysis_1.1.py -- SYDNEY HARBOUR BRIDGE model input.
# SYDNEY HARBOUR BRIDGE -- CONCEPTUAL GEOMETRY (m), as used by the
# bridge_dashboard.py / bridge_importer / bridge_viewer pipeline.
#
# Source: sydney_harbour_bridge/  (nodes.csv, members.csv, supports.csv,
# model_metadata.json, validation.json) -- read read-only, unchanged.
#   * classification in source: "Landmark-specific conceptual geometry,
#     NOT AS-BUILT / NOT ANALYSIS READY".
#   * 319 nodes, 852 members, 11 member groups, 4 support LOCATIONS.
#   * X along the bridge (arch span x = 0-503 m), Y transverse, Z vertical
#     (approximate water-level datum) -- source convention.
#   * member section_id and material_id are "UNASSIGNED" for every member,
#     so the SECTIONS and MATERIALS below are PLACEHOLDER values only
#     (steel-like) so this frame template can parse and run.  They are not
#     verified and the results are NOT analysis-grade (same GEOMETRY ONLY /
#     NOT ANALYSIS READY status as the dashboard).
#   * support restraints are "TBD" (CONCEPTUAL_SUPPORT_LOCATION_ONLY); the
#     supports below are modelled as PINNED (translations fixed, rotations
#     free) - a documented ASSUMPTION for a two-hinged arch, not source data.
#   * no loads, load combinations or force units exist anywhere in the source.

# --- Materials:  name -> (E, G, density) -----------------------------
# PLACEHOLDER ONLY -- source material_id is "UNASSIGNED".
MATERIALS = {
    "UNASSIGNED": (200e9, 77e9, 7850.0),
}

# --- Sections:  name -> (A, Iy, Iz, J) -------------------------------
# PLACEHOLDER ONLY -- source section_id is "UNASSIGNED" for all members.
SECTIONS = {
    #             A         Iy          Iz          J
    "UNASSIGNED": (8.0e-3,   1.5e-4,     4.0e-5,     6.0e-7),
}

# --- Nodes:  id -> (x, y, z) -----------------------------------------
# 319 nodes from nodes.csv (source coordinates, m, unchanged).
NODES = {
    1: (0.0, -24.5, 52.0),
    2: (17.964286, -24.5, 52.0),
    3: (35.928571, -24.5, 52.0),
    4: (53.892857, -24.5, 52.0),
    5: (71.857143, -24.5, 52.0),
    6: (89.821429, -24.5, 52.0),
    7: (107.785714, -24.5, 52.0),
    8: (125.75, -24.5, 52.0),
    9: (143.714286, -24.5, 52.0),
    10: (161.678571, -24.5, 52.0),
    11: (179.642857, -24.5, 52.0),
    12: (197.607143, -24.5, 52.0),
    13: (215.571429, -24.5, 52.0),
    14: (233.535714, -24.5, 52.0),
    15: (251.5, -24.5, 52.0),
    16: (269.464286, -24.5, 52.0),
    17: (287.428571, -24.5, 52.0),
    18: (305.392857, -24.5, 52.0),
    19: (323.357143, -24.5, 52.0),
    20: (341.321429, -24.5, 52.0),
    21: (359.285714, -24.5, 52.0),
    22: (377.25, -24.5, 52.0),
    23: (395.214286, -24.5, 52.0),
    24: (413.178571, -24.5, 52.0),
    25: (431.142857, -24.5, 52.0),
    26: (449.107143, -24.5, 52.0),
    27: (467.071429, -24.5, 52.0),
    28: (485.035714, -24.5, 52.0),
    29: (503.0, -24.5, 52.0),
    30: (0.0, -18.62, 52.0),
    31: (17.964286, -18.62, 52.0),
    32: (35.928571, -18.62, 52.0),
    33: (53.892857, -18.62, 52.0),
    34: (71.857143, -18.62, 52.0),
    35: (89.821429, -18.62, 52.0),
    36: (107.785714, -18.62, 52.0),
    37: (125.75, -18.62, 52.0),
    38: (143.714286, -18.62, 52.0),
    39: (161.678571, -18.62, 52.0),
    40: (179.642857, -18.62, 52.0),
    41: (197.607143, -18.62, 52.0),
    42: (215.571429, -18.62, 52.0),
    43: (233.535714, -18.62, 52.0),
    44: (251.5, -18.62, 52.0),
    45: (269.464286, -18.62, 52.0),
    46: (287.428571, -18.62, 52.0),
    47: (305.392857, -18.62, 52.0),
    48: (323.357143, -18.62, 52.0),
    49: (341.321429, -18.62, 52.0),
    50: (359.285714, -18.62, 52.0),
    51: (377.25, -18.62, 52.0),
    52: (395.214286, -18.62, 52.0),
    53: (413.178571, -18.62, 52.0),
    54: (431.142857, -18.62, 52.0),
    55: (449.107143, -18.62, 52.0),
    56: (467.071429, -18.62, 52.0),
    57: (485.035714, -18.62, 52.0),
    58: (503.0, -18.62, 52.0),
    59: (0.0, 0.0, 52.0),
    60: (17.964286, 0.0, 52.0),
    61: (35.928571, 0.0, 52.0),
    62: (53.892857, 0.0, 52.0),
    63: (71.857143, 0.0, 52.0),
    64: (89.821429, 0.0, 52.0),
    65: (107.785714, 0.0, 52.0),
    66: (125.75, 0.0, 52.0),
    67: (143.714286, 0.0, 52.0),
    68: (161.678571, 0.0, 52.0),
    69: (179.642857, 0.0, 52.0),
    70: (197.607143, 0.0, 52.0),
    71: (215.571429, 0.0, 52.0),
    72: (233.535714, 0.0, 52.0),
    73: (251.5, 0.0, 52.0),
    74: (269.464286, 0.0, 52.0),
    75: (287.428571, 0.0, 52.0),
    76: (305.392857, 0.0, 52.0),
    77: (323.357143, 0.0, 52.0),
    78: (341.321429, 0.0, 52.0),
    79: (359.285714, 0.0, 52.0),
    80: (377.25, 0.0, 52.0),
    81: (395.214286, 0.0, 52.0),
    82: (413.178571, 0.0, 52.0),
    83: (431.142857, 0.0, 52.0),
    84: (449.107143, 0.0, 52.0),
    85: (467.071429, 0.0, 52.0),
    86: (485.035714, 0.0, 52.0),
    87: (503.0, 0.0, 52.0),
    88: (0.0, 18.62, 52.0),
    89: (17.964286, 18.62, 52.0),
    90: (35.928571, 18.62, 52.0),
    91: (53.892857, 18.62, 52.0),
    92: (71.857143, 18.62, 52.0),
    93: (89.821429, 18.62, 52.0),
    94: (107.785714, 18.62, 52.0),
    95: (125.75, 18.62, 52.0),
    96: (143.714286, 18.62, 52.0),
    97: (161.678571, 18.62, 52.0),
    98: (179.642857, 18.62, 52.0),
    99: (197.607143, 18.62, 52.0),
    100: (215.571429, 18.62, 52.0),
    101: (233.535714, 18.62, 52.0),
    102: (251.5, 18.62, 52.0),
    103: (269.464286, 18.62, 52.0),
    104: (287.428571, 18.62, 52.0),
    105: (305.392857, 18.62, 52.0),
    106: (323.357143, 18.62, 52.0),
    107: (341.321429, 18.62, 52.0),
    108: (359.285714, 18.62, 52.0),
    109: (377.25, 18.62, 52.0),
    110: (395.214286, 18.62, 52.0),
    111: (413.178571, 18.62, 52.0),
    112: (431.142857, 18.62, 52.0),
    113: (449.107143, 18.62, 52.0),
    114: (467.071429, 18.62, 52.0),
    115: (485.035714, 18.62, 52.0),
    116: (503.0, 18.62, 52.0),
    117: (0.0, 24.5, 52.0),
    118: (17.964286, 24.5, 52.0),
    119: (35.928571, 24.5, 52.0),
    120: (53.892857, 24.5, 52.0),
    121: (71.857143, 24.5, 52.0),
    122: (89.821429, 24.5, 52.0),
    123: (107.785714, 24.5, 52.0),
    124: (125.75, 24.5, 52.0),
    125: (143.714286, 24.5, 52.0),
    126: (161.678571, 24.5, 52.0),
    127: (179.642857, 24.5, 52.0),
    128: (197.607143, 24.5, 52.0),
    129: (215.571429, 24.5, 52.0),
    130: (233.535714, 24.5, 52.0),
    131: (251.5, 24.5, 52.0),
    132: (269.464286, 24.5, 52.0),
    133: (287.428571, 24.5, 52.0),
    134: (305.392857, 24.5, 52.0),
    135: (323.357143, 24.5, 52.0),
    136: (341.321429, 24.5, 52.0),
    137: (359.285714, 24.5, 52.0),
    138: (377.25, 24.5, 52.0),
    139: (395.214286, 24.5, 52.0),
    140: (413.178571, 24.5, 52.0),
    141: (431.142857, 24.5, 52.0),
    142: (449.107143, 24.5, 52.0),
    143: (467.071429, 24.5, 52.0),
    144: (485.035714, 24.5, 52.0),
    145: (503.0, 24.5, 52.0),
    146: (0.0, -24.5, 45.0),
    147: (17.964286, -24.5, 45.0),
    148: (35.928571, -24.5, 45.0),
    149: (53.892857, -24.5, 45.0),
    150: (71.857143, -24.5, 45.0),
    151: (89.821429, -24.5, 45.0),
    152: (107.785714, -24.5, 45.0),
    153: (125.75, -24.5, 45.0),
    154: (143.714286, -24.5, 45.0),
    155: (161.678571, -24.5, 45.0),
    156: (179.642857, -24.5, 45.0),
    157: (197.607143, -24.5, 45.0),
    158: (215.571429, -24.5, 45.0),
    159: (233.535714, -24.5, 45.0),
    160: (251.5, -24.5, 45.0),
    161: (269.464286, -24.5, 45.0),
    162: (287.428571, -24.5, 45.0),
    163: (305.392857, -24.5, 45.0),
    164: (323.357143, -24.5, 45.0),
    165: (341.321429, -24.5, 45.0),
    166: (359.285714, -24.5, 45.0),
    167: (377.25, -24.5, 45.0),
    168: (395.214286, -24.5, 45.0),
    169: (413.178571, -24.5, 45.0),
    170: (431.142857, -24.5, 45.0),
    171: (449.107143, -24.5, 45.0),
    172: (467.071429, -24.5, 45.0),
    173: (485.035714, -24.5, 45.0),
    174: (503.0, -24.5, 45.0),
    175: (0.0, 24.5, 45.0),
    176: (17.964286, 24.5, 45.0),
    177: (35.928571, 24.5, 45.0),
    178: (53.892857, 24.5, 45.0),
    179: (71.857143, 24.5, 45.0),
    180: (89.821429, 24.5, 45.0),
    181: (107.785714, 24.5, 45.0),
    182: (125.75, 24.5, 45.0),
    183: (143.714286, 24.5, 45.0),
    184: (161.678571, 24.5, 45.0),
    185: (179.642857, 24.5, 45.0),
    186: (197.607143, 24.5, 45.0),
    187: (215.571429, 24.5, 45.0),
    188: (233.535714, 24.5, 45.0),
    189: (251.5, 24.5, 45.0),
    190: (269.464286, 24.5, 45.0),
    191: (287.428571, 24.5, 45.0),
    192: (305.392857, 24.5, 45.0),
    193: (323.357143, 24.5, 45.0),
    194: (341.321429, 24.5, 45.0),
    195: (359.285714, 24.5, 45.0),
    196: (377.25, 24.5, 45.0),
    197: (395.214286, 24.5, 45.0),
    198: (413.178571, 24.5, 45.0),
    199: (431.142857, 24.5, 45.0),
    200: (449.107143, 24.5, 45.0),
    201: (467.071429, 24.5, 45.0),
    202: (485.035714, 24.5, 45.0),
    203: (503.0, 24.5, 45.0),
    204: (0.0, -18.62, 16.0),
    205: (17.964286, -18.62, 29.734184),
    206: (35.928571, -18.62, 42.45102),
    207: (53.892857, -18.62, 54.15051),
    208: (71.857143, -18.62, 64.832653),
    209: (89.821429, -18.62, 74.497449),
    210: (107.785714, -18.62, 83.144898),
    211: (125.75, -18.62, 90.775),
    212: (143.714286, -18.62, 97.387755),
    213: (161.678571, -18.62, 102.983163),
    214: (179.642857, -18.62, 107.561224),
    215: (197.607143, -18.62, 111.121939),
    216: (215.571429, -18.62, 113.665306),
    217: (233.535714, -18.62, 115.191327),
    218: (251.5, -18.62, 115.7),
    219: (269.464286, -18.62, 115.191327),
    220: (287.428571, -18.62, 113.665306),
    221: (305.392857, -18.62, 111.121939),
    222: (323.357143, -18.62, 107.561224),
    223: (341.321429, -18.62, 102.983163),
    224: (359.285714, -18.62, 97.387755),
    225: (377.25, -18.62, 90.775),
    226: (395.214286, -18.62, 83.144898),
    227: (413.178571, -18.62, 74.497449),
    228: (431.142857, -18.62, 64.832653),
    229: (449.107143, -18.62, 54.15051),
    230: (467.071429, -18.62, 42.45102),
    231: (485.035714, -18.62, 29.734184),
    232: (503.0, -18.62, 16.0),
    233: (0.0, -18.62, 73.3),
    234: (17.964286, -18.62, 81.661735),
    235: (35.928571, -18.62, 89.404082),
    236: (53.892857, -18.62, 96.527041),
    237: (71.857143, -18.62, 103.030612),
    238: (89.821429, -18.62, 108.914796),
    239: (107.785714, -18.62, 114.179592),
    240: (125.75, -18.62, 118.825),
    241: (143.714286, -18.62, 122.85102),
    242: (161.678571, -18.62, 126.257653),
    243: (179.642857, -18.62, 129.044898),
    244: (197.607143, -18.62, 131.212755),
    245: (215.571429, -18.62, 132.761224),
    246: (233.535714, -18.62, 133.690306),
    247: (251.5, -18.62, 134.0),
    248: (269.464286, -18.62, 133.690306),
    249: (287.428571, -18.62, 132.761224),
    250: (305.392857, -18.62, 131.212755),
    251: (323.357143, -18.62, 129.044898),
    252: (341.321429, -18.62, 126.257653),
    253: (359.285714, -18.62, 122.85102),
    254: (377.25, -18.62, 118.825),
    255: (395.214286, -18.62, 114.179592),
    256: (413.178571, -18.62, 108.914796),
    257: (431.142857, -18.62, 103.030612),
    258: (449.107143, -18.62, 96.527041),
    259: (467.071429, -18.62, 89.404082),
    260: (485.035714, -18.62, 81.661735),
    261: (503.0, -18.62, 73.3),
    262: (0.0, 18.62, 16.0),
    263: (17.964286, 18.62, 29.734184),
    264: (35.928571, 18.62, 42.45102),
    265: (53.892857, 18.62, 54.15051),
    266: (71.857143, 18.62, 64.832653),
    267: (89.821429, 18.62, 74.497449),
    268: (107.785714, 18.62, 83.144898),
    269: (125.75, 18.62, 90.775),
    270: (143.714286, 18.62, 97.387755),
    271: (161.678571, 18.62, 102.983163),
    272: (179.642857, 18.62, 107.561224),
    273: (197.607143, 18.62, 111.121939),
    274: (215.571429, 18.62, 113.665306),
    275: (233.535714, 18.62, 115.191327),
    276: (251.5, 18.62, 115.7),
    277: (269.464286, 18.62, 115.191327),
    278: (287.428571, 18.62, 113.665306),
    279: (305.392857, 18.62, 111.121939),
    280: (323.357143, 18.62, 107.561224),
    281: (341.321429, 18.62, 102.983163),
    282: (359.285714, 18.62, 97.387755),
    283: (377.25, 18.62, 90.775),
    284: (395.214286, 18.62, 83.144898),
    285: (413.178571, 18.62, 74.497449),
    286: (431.142857, 18.62, 64.832653),
    287: (449.107143, 18.62, 54.15051),
    288: (467.071429, 18.62, 42.45102),
    289: (485.035714, 18.62, 29.734184),
    290: (503.0, 18.62, 16.0),
    291: (0.0, 18.62, 73.3),
    292: (17.964286, 18.62, 81.661735),
    293: (35.928571, 18.62, 89.404082),
    294: (53.892857, 18.62, 96.527041),
    295: (71.857143, 18.62, 103.030612),
    296: (89.821429, 18.62, 108.914796),
    297: (107.785714, 18.62, 114.179592),
    298: (125.75, 18.62, 118.825),
    299: (143.714286, 18.62, 122.85102),
    300: (161.678571, 18.62, 126.257653),
    301: (179.642857, 18.62, 129.044898),
    302: (197.607143, 18.62, 131.212755),
    303: (215.571429, 18.62, 132.761224),
    304: (233.535714, 18.62, 133.690306),
    305: (251.5, 18.62, 134.0),
    306: (269.464286, 18.62, 133.690306),
    307: (287.428571, 18.62, 132.761224),
    308: (305.392857, 18.62, 131.212755),
    309: (323.357143, 18.62, 129.044898),
    310: (341.321429, 18.62, 126.257653),
    311: (359.285714, 18.62, 122.85102),
    312: (377.25, 18.62, 118.825),
    313: (395.214286, 18.62, 114.179592),
    314: (413.178571, 18.62, 108.914796),
    315: (431.142857, 18.62, 103.030612),
    316: (449.107143, 18.62, 96.527041),
    317: (467.071429, 18.62, 89.404082),
    318: (485.035714, 18.62, 81.661735),
    319: (503.0, 18.62, 73.3),
}

# --- Members:  id -> (node_i, node_j, section, material, beta_deg) ---
# 852 members from members.csv, grouped as in the source.  Sections and
# materials are the "UNASSIGNED" placeholders above; beta = 0.
MEMBERS = {
    # ARCH_CHORD (112)
    455: (204, 205, "UNASSIGNED", "UNASSIGNED", 0.0),
    456: (205, 206, "UNASSIGNED", "UNASSIGNED", 0.0),
    457: (206, 207, "UNASSIGNED", "UNASSIGNED", 0.0),
    458: (207, 208, "UNASSIGNED", "UNASSIGNED", 0.0),
    459: (208, 209, "UNASSIGNED", "UNASSIGNED", 0.0),
    460: (209, 210, "UNASSIGNED", "UNASSIGNED", 0.0),
    461: (210, 211, "UNASSIGNED", "UNASSIGNED", 0.0),
    462: (211, 212, "UNASSIGNED", "UNASSIGNED", 0.0),
    463: (212, 213, "UNASSIGNED", "UNASSIGNED", 0.0),
    464: (213, 214, "UNASSIGNED", "UNASSIGNED", 0.0),
    465: (214, 215, "UNASSIGNED", "UNASSIGNED", 0.0),
    466: (215, 216, "UNASSIGNED", "UNASSIGNED", 0.0),
    467: (216, 217, "UNASSIGNED", "UNASSIGNED", 0.0),
    468: (217, 218, "UNASSIGNED", "UNASSIGNED", 0.0),
    469: (218, 219, "UNASSIGNED", "UNASSIGNED", 0.0),
    470: (219, 220, "UNASSIGNED", "UNASSIGNED", 0.0),
    471: (220, 221, "UNASSIGNED", "UNASSIGNED", 0.0),
    472: (221, 222, "UNASSIGNED", "UNASSIGNED", 0.0),
    473: (222, 223, "UNASSIGNED", "UNASSIGNED", 0.0),
    474: (223, 224, "UNASSIGNED", "UNASSIGNED", 0.0),
    475: (224, 225, "UNASSIGNED", "UNASSIGNED", 0.0),
    476: (225, 226, "UNASSIGNED", "UNASSIGNED", 0.0),
    477: (226, 227, "UNASSIGNED", "UNASSIGNED", 0.0),
    478: (227, 228, "UNASSIGNED", "UNASSIGNED", 0.0),
    479: (228, 229, "UNASSIGNED", "UNASSIGNED", 0.0),
    480: (229, 230, "UNASSIGNED", "UNASSIGNED", 0.0),
    481: (230, 231, "UNASSIGNED", "UNASSIGNED", 0.0),
    482: (231, 232, "UNASSIGNED", "UNASSIGNED", 0.0),
    483: (233, 234, "UNASSIGNED", "UNASSIGNED", 0.0),
    484: (234, 235, "UNASSIGNED", "UNASSIGNED", 0.0),
    485: (235, 236, "UNASSIGNED", "UNASSIGNED", 0.0),
    486: (236, 237, "UNASSIGNED", "UNASSIGNED", 0.0),
    487: (237, 238, "UNASSIGNED", "UNASSIGNED", 0.0),
    488: (238, 239, "UNASSIGNED", "UNASSIGNED", 0.0),
    489: (239, 240, "UNASSIGNED", "UNASSIGNED", 0.0),
    490: (240, 241, "UNASSIGNED", "UNASSIGNED", 0.0),
    491: (241, 242, "UNASSIGNED", "UNASSIGNED", 0.0),
    492: (242, 243, "UNASSIGNED", "UNASSIGNED", 0.0),
    493: (243, 244, "UNASSIGNED", "UNASSIGNED", 0.0),
    494: (244, 245, "UNASSIGNED", "UNASSIGNED", 0.0),
    495: (245, 246, "UNASSIGNED", "UNASSIGNED", 0.0),
    496: (246, 247, "UNASSIGNED", "UNASSIGNED", 0.0),
    497: (247, 248, "UNASSIGNED", "UNASSIGNED", 0.0),
    498: (248, 249, "UNASSIGNED", "UNASSIGNED", 0.0),
    499: (249, 250, "UNASSIGNED", "UNASSIGNED", 0.0),
    500: (250, 251, "UNASSIGNED", "UNASSIGNED", 0.0),
    501: (251, 252, "UNASSIGNED", "UNASSIGNED", 0.0),
    502: (252, 253, "UNASSIGNED", "UNASSIGNED", 0.0),
    503: (253, 254, "UNASSIGNED", "UNASSIGNED", 0.0),
    504: (254, 255, "UNASSIGNED", "UNASSIGNED", 0.0),
    505: (255, 256, "UNASSIGNED", "UNASSIGNED", 0.0),
    506: (256, 257, "UNASSIGNED", "UNASSIGNED", 0.0),
    507: (257, 258, "UNASSIGNED", "UNASSIGNED", 0.0),
    508: (258, 259, "UNASSIGNED", "UNASSIGNED", 0.0),
    509: (259, 260, "UNASSIGNED", "UNASSIGNED", 0.0),
    510: (260, 261, "UNASSIGNED", "UNASSIGNED", 0.0),
    597: (262, 263, "UNASSIGNED", "UNASSIGNED", 0.0),
    598: (263, 264, "UNASSIGNED", "UNASSIGNED", 0.0),
    599: (264, 265, "UNASSIGNED", "UNASSIGNED", 0.0),
    600: (265, 266, "UNASSIGNED", "UNASSIGNED", 0.0),
    601: (266, 267, "UNASSIGNED", "UNASSIGNED", 0.0),
    602: (267, 268, "UNASSIGNED", "UNASSIGNED", 0.0),
    603: (268, 269, "UNASSIGNED", "UNASSIGNED", 0.0),
    604: (269, 270, "UNASSIGNED", "UNASSIGNED", 0.0),
    605: (270, 271, "UNASSIGNED", "UNASSIGNED", 0.0),
    606: (271, 272, "UNASSIGNED", "UNASSIGNED", 0.0),
    607: (272, 273, "UNASSIGNED", "UNASSIGNED", 0.0),
    608: (273, 274, "UNASSIGNED", "UNASSIGNED", 0.0),
    609: (274, 275, "UNASSIGNED", "UNASSIGNED", 0.0),
    610: (275, 276, "UNASSIGNED", "UNASSIGNED", 0.0),
    611: (276, 277, "UNASSIGNED", "UNASSIGNED", 0.0),
    612: (277, 278, "UNASSIGNED", "UNASSIGNED", 0.0),
    613: (278, 279, "UNASSIGNED", "UNASSIGNED", 0.0),
    614: (279, 280, "UNASSIGNED", "UNASSIGNED", 0.0),
    615: (280, 281, "UNASSIGNED", "UNASSIGNED", 0.0),
    616: (281, 282, "UNASSIGNED", "UNASSIGNED", 0.0),
    617: (282, 283, "UNASSIGNED", "UNASSIGNED", 0.0),
    618: (283, 284, "UNASSIGNED", "UNASSIGNED", 0.0),
    619: (284, 285, "UNASSIGNED", "UNASSIGNED", 0.0),
    620: (285, 286, "UNASSIGNED", "UNASSIGNED", 0.0),
    621: (286, 287, "UNASSIGNED", "UNASSIGNED", 0.0),
    622: (287, 288, "UNASSIGNED", "UNASSIGNED", 0.0),
    623: (288, 289, "UNASSIGNED", "UNASSIGNED", 0.0),
    624: (289, 290, "UNASSIGNED", "UNASSIGNED", 0.0),
    625: (291, 292, "UNASSIGNED", "UNASSIGNED", 0.0),
    626: (292, 293, "UNASSIGNED", "UNASSIGNED", 0.0),
    627: (293, 294, "UNASSIGNED", "UNASSIGNED", 0.0),
    628: (294, 295, "UNASSIGNED", "UNASSIGNED", 0.0),
    629: (295, 296, "UNASSIGNED", "UNASSIGNED", 0.0),
    630: (296, 297, "UNASSIGNED", "UNASSIGNED", 0.0),
    631: (297, 298, "UNASSIGNED", "UNASSIGNED", 0.0),
    632: (298, 299, "UNASSIGNED", "UNASSIGNED", 0.0),
    633: (299, 300, "UNASSIGNED", "UNASSIGNED", 0.0),
    634: (300, 301, "UNASSIGNED", "UNASSIGNED", 0.0),
    635: (301, 302, "UNASSIGNED", "UNASSIGNED", 0.0),
    636: (302, 303, "UNASSIGNED", "UNASSIGNED", 0.0),
    637: (303, 304, "UNASSIGNED", "UNASSIGNED", 0.0),
    638: (304, 305, "UNASSIGNED", "UNASSIGNED", 0.0),
    639: (305, 306, "UNASSIGNED", "UNASSIGNED", 0.0),
    640: (306, 307, "UNASSIGNED", "UNASSIGNED", 0.0),
    641: (307, 308, "UNASSIGNED", "UNASSIGNED", 0.0),
    642: (308, 309, "UNASSIGNED", "UNASSIGNED", 0.0),
    643: (309, 310, "UNASSIGNED", "UNASSIGNED", 0.0),
    644: (310, 311, "UNASSIGNED", "UNASSIGNED", 0.0),
    645: (311, 312, "UNASSIGNED", "UNASSIGNED", 0.0),
    646: (312, 313, "UNASSIGNED", "UNASSIGNED", 0.0),
    647: (313, 314, "UNASSIGNED", "UNASSIGNED", 0.0),
    648: (314, 315, "UNASSIGNED", "UNASSIGNED", 0.0),
    649: (315, 316, "UNASSIGNED", "UNASSIGNED", 0.0),
    650: (316, 317, "UNASSIGNED", "UNASSIGNED", 0.0),
    651: (317, 318, "UNASSIGNED", "UNASSIGNED", 0.0),
    652: (318, 319, "UNASSIGNED", "UNASSIGNED", 0.0),
    # ARCH_DIAGONAL (56)
    513: (204, 234, "UNASSIGNED", "UNASSIGNED", 0.0),
    516: (234, 206, "UNASSIGNED", "UNASSIGNED", 0.0),
    519: (206, 236, "UNASSIGNED", "UNASSIGNED", 0.0),
    522: (236, 208, "UNASSIGNED", "UNASSIGNED", 0.0),
    525: (208, 238, "UNASSIGNED", "UNASSIGNED", 0.0),
    528: (238, 210, "UNASSIGNED", "UNASSIGNED", 0.0),
    531: (210, 240, "UNASSIGNED", "UNASSIGNED", 0.0),
    534: (240, 212, "UNASSIGNED", "UNASSIGNED", 0.0),
    537: (212, 242, "UNASSIGNED", "UNASSIGNED", 0.0),
    540: (242, 214, "UNASSIGNED", "UNASSIGNED", 0.0),
    543: (214, 244, "UNASSIGNED", "UNASSIGNED", 0.0),
    546: (244, 216, "UNASSIGNED", "UNASSIGNED", 0.0),
    549: (216, 246, "UNASSIGNED", "UNASSIGNED", 0.0),
    552: (246, 218, "UNASSIGNED", "UNASSIGNED", 0.0),
    555: (218, 248, "UNASSIGNED", "UNASSIGNED", 0.0),
    558: (248, 220, "UNASSIGNED", "UNASSIGNED", 0.0),
    561: (220, 250, "UNASSIGNED", "UNASSIGNED", 0.0),
    564: (250, 222, "UNASSIGNED", "UNASSIGNED", 0.0),
    567: (222, 252, "UNASSIGNED", "UNASSIGNED", 0.0),
    570: (252, 224, "UNASSIGNED", "UNASSIGNED", 0.0),
    573: (224, 254, "UNASSIGNED", "UNASSIGNED", 0.0),
    576: (254, 226, "UNASSIGNED", "UNASSIGNED", 0.0),
    579: (226, 256, "UNASSIGNED", "UNASSIGNED", 0.0),
    582: (256, 228, "UNASSIGNED", "UNASSIGNED", 0.0),
    585: (228, 258, "UNASSIGNED", "UNASSIGNED", 0.0),
    588: (258, 230, "UNASSIGNED", "UNASSIGNED", 0.0),
    591: (230, 260, "UNASSIGNED", "UNASSIGNED", 0.0),
    594: (260, 232, "UNASSIGNED", "UNASSIGNED", 0.0),
    655: (262, 292, "UNASSIGNED", "UNASSIGNED", 0.0),
    658: (292, 264, "UNASSIGNED", "UNASSIGNED", 0.0),
    661: (264, 294, "UNASSIGNED", "UNASSIGNED", 0.0),
    664: (294, 266, "UNASSIGNED", "UNASSIGNED", 0.0),
    667: (266, 296, "UNASSIGNED", "UNASSIGNED", 0.0),
    670: (296, 268, "UNASSIGNED", "UNASSIGNED", 0.0),
    673: (268, 298, "UNASSIGNED", "UNASSIGNED", 0.0),
    676: (298, 270, "UNASSIGNED", "UNASSIGNED", 0.0),
    679: (270, 300, "UNASSIGNED", "UNASSIGNED", 0.0),
    682: (300, 272, "UNASSIGNED", "UNASSIGNED", 0.0),
    685: (272, 302, "UNASSIGNED", "UNASSIGNED", 0.0),
    688: (302, 274, "UNASSIGNED", "UNASSIGNED", 0.0),
    691: (274, 304, "UNASSIGNED", "UNASSIGNED", 0.0),
    694: (304, 276, "UNASSIGNED", "UNASSIGNED", 0.0),
    697: (276, 306, "UNASSIGNED", "UNASSIGNED", 0.0),
    700: (306, 278, "UNASSIGNED", "UNASSIGNED", 0.0),
    703: (278, 308, "UNASSIGNED", "UNASSIGNED", 0.0),
    706: (308, 280, "UNASSIGNED", "UNASSIGNED", 0.0),
    709: (280, 310, "UNASSIGNED", "UNASSIGNED", 0.0),
    712: (310, 282, "UNASSIGNED", "UNASSIGNED", 0.0),
    715: (282, 312, "UNASSIGNED", "UNASSIGNED", 0.0),
    718: (312, 284, "UNASSIGNED", "UNASSIGNED", 0.0),
    721: (284, 314, "UNASSIGNED", "UNASSIGNED", 0.0),
    724: (314, 286, "UNASSIGNED", "UNASSIGNED", 0.0),
    727: (286, 316, "UNASSIGNED", "UNASSIGNED", 0.0),
    730: (316, 288, "UNASSIGNED", "UNASSIGNED", 0.0),
    733: (288, 318, "UNASSIGNED", "UNASSIGNED", 0.0),
    736: (318, 290, "UNASSIGNED", "UNASSIGNED", 0.0),
    # ARCH_LATERAL (56)
    740: (204, 263, "UNASSIGNED", "UNASSIGNED", 0.0),
    742: (233, 292, "UNASSIGNED", "UNASSIGNED", 0.0),
    744: (205, 264, "UNASSIGNED", "UNASSIGNED", 0.0),
    746: (234, 293, "UNASSIGNED", "UNASSIGNED", 0.0),
    748: (206, 265, "UNASSIGNED", "UNASSIGNED", 0.0),
    750: (235, 294, "UNASSIGNED", "UNASSIGNED", 0.0),
    752: (207, 266, "UNASSIGNED", "UNASSIGNED", 0.0),
    754: (236, 295, "UNASSIGNED", "UNASSIGNED", 0.0),
    756: (208, 267, "UNASSIGNED", "UNASSIGNED", 0.0),
    758: (237, 296, "UNASSIGNED", "UNASSIGNED", 0.0),
    760: (209, 268, "UNASSIGNED", "UNASSIGNED", 0.0),
    762: (238, 297, "UNASSIGNED", "UNASSIGNED", 0.0),
    764: (210, 269, "UNASSIGNED", "UNASSIGNED", 0.0),
    766: (239, 298, "UNASSIGNED", "UNASSIGNED", 0.0),
    768: (211, 270, "UNASSIGNED", "UNASSIGNED", 0.0),
    770: (240, 299, "UNASSIGNED", "UNASSIGNED", 0.0),
    772: (212, 271, "UNASSIGNED", "UNASSIGNED", 0.0),
    774: (241, 300, "UNASSIGNED", "UNASSIGNED", 0.0),
    776: (213, 272, "UNASSIGNED", "UNASSIGNED", 0.0),
    778: (242, 301, "UNASSIGNED", "UNASSIGNED", 0.0),
    780: (214, 273, "UNASSIGNED", "UNASSIGNED", 0.0),
    782: (243, 302, "UNASSIGNED", "UNASSIGNED", 0.0),
    784: (215, 274, "UNASSIGNED", "UNASSIGNED", 0.0),
    786: (244, 303, "UNASSIGNED", "UNASSIGNED", 0.0),
    788: (216, 275, "UNASSIGNED", "UNASSIGNED", 0.0),
    790: (245, 304, "UNASSIGNED", "UNASSIGNED", 0.0),
    792: (217, 276, "UNASSIGNED", "UNASSIGNED", 0.0),
    794: (246, 305, "UNASSIGNED", "UNASSIGNED", 0.0),
    796: (218, 277, "UNASSIGNED", "UNASSIGNED", 0.0),
    798: (247, 306, "UNASSIGNED", "UNASSIGNED", 0.0),
    800: (219, 278, "UNASSIGNED", "UNASSIGNED", 0.0),
    802: (248, 307, "UNASSIGNED", "UNASSIGNED", 0.0),
    804: (220, 279, "UNASSIGNED", "UNASSIGNED", 0.0),
    806: (249, 308, "UNASSIGNED", "UNASSIGNED", 0.0),
    808: (221, 280, "UNASSIGNED", "UNASSIGNED", 0.0),
    810: (250, 309, "UNASSIGNED", "UNASSIGNED", 0.0),
    812: (222, 281, "UNASSIGNED", "UNASSIGNED", 0.0),
    814: (251, 310, "UNASSIGNED", "UNASSIGNED", 0.0),
    816: (223, 282, "UNASSIGNED", "UNASSIGNED", 0.0),
    818: (252, 311, "UNASSIGNED", "UNASSIGNED", 0.0),
    820: (224, 283, "UNASSIGNED", "UNASSIGNED", 0.0),
    822: (253, 312, "UNASSIGNED", "UNASSIGNED", 0.0),
    824: (225, 284, "UNASSIGNED", "UNASSIGNED", 0.0),
    826: (254, 313, "UNASSIGNED", "UNASSIGNED", 0.0),
    828: (226, 285, "UNASSIGNED", "UNASSIGNED", 0.0),
    830: (255, 314, "UNASSIGNED", "UNASSIGNED", 0.0),
    832: (227, 286, "UNASSIGNED", "UNASSIGNED", 0.0),
    834: (256, 315, "UNASSIGNED", "UNASSIGNED", 0.0),
    836: (228, 287, "UNASSIGNED", "UNASSIGNED", 0.0),
    838: (257, 316, "UNASSIGNED", "UNASSIGNED", 0.0),
    840: (229, 288, "UNASSIGNED", "UNASSIGNED", 0.0),
    842: (258, 317, "UNASSIGNED", "UNASSIGNED", 0.0),
    844: (230, 289, "UNASSIGNED", "UNASSIGNED", 0.0),
    846: (259, 318, "UNASSIGNED", "UNASSIGNED", 0.0),
    848: (231, 290, "UNASSIGNED", "UNASSIGNED", 0.0),
    850: (260, 319, "UNASSIGNED", "UNASSIGNED", 0.0),
    # ARCH_TRANSVERSE (58)
    739: (204, 262, "UNASSIGNED", "UNASSIGNED", 0.0),
    741: (233, 291, "UNASSIGNED", "UNASSIGNED", 0.0),
    743: (205, 263, "UNASSIGNED", "UNASSIGNED", 0.0),
    745: (234, 292, "UNASSIGNED", "UNASSIGNED", 0.0),
    747: (206, 264, "UNASSIGNED", "UNASSIGNED", 0.0),
    749: (235, 293, "UNASSIGNED", "UNASSIGNED", 0.0),
    751: (207, 265, "UNASSIGNED", "UNASSIGNED", 0.0),
    753: (236, 294, "UNASSIGNED", "UNASSIGNED", 0.0),
    755: (208, 266, "UNASSIGNED", "UNASSIGNED", 0.0),
    757: (237, 295, "UNASSIGNED", "UNASSIGNED", 0.0),
    759: (209, 267, "UNASSIGNED", "UNASSIGNED", 0.0),
    761: (238, 296, "UNASSIGNED", "UNASSIGNED", 0.0),
    763: (210, 268, "UNASSIGNED", "UNASSIGNED", 0.0),
    765: (239, 297, "UNASSIGNED", "UNASSIGNED", 0.0),
    767: (211, 269, "UNASSIGNED", "UNASSIGNED", 0.0),
    769: (240, 298, "UNASSIGNED", "UNASSIGNED", 0.0),
    771: (212, 270, "UNASSIGNED", "UNASSIGNED", 0.0),
    773: (241, 299, "UNASSIGNED", "UNASSIGNED", 0.0),
    775: (213, 271, "UNASSIGNED", "UNASSIGNED", 0.0),
    777: (242, 300, "UNASSIGNED", "UNASSIGNED", 0.0),
    779: (214, 272, "UNASSIGNED", "UNASSIGNED", 0.0),
    781: (243, 301, "UNASSIGNED", "UNASSIGNED", 0.0),
    783: (215, 273, "UNASSIGNED", "UNASSIGNED", 0.0),
    785: (244, 302, "UNASSIGNED", "UNASSIGNED", 0.0),
    787: (216, 274, "UNASSIGNED", "UNASSIGNED", 0.0),
    789: (245, 303, "UNASSIGNED", "UNASSIGNED", 0.0),
    791: (217, 275, "UNASSIGNED", "UNASSIGNED", 0.0),
    793: (246, 304, "UNASSIGNED", "UNASSIGNED", 0.0),
    795: (218, 276, "UNASSIGNED", "UNASSIGNED", 0.0),
    797: (247, 305, "UNASSIGNED", "UNASSIGNED", 0.0),
    799: (219, 277, "UNASSIGNED", "UNASSIGNED", 0.0),
    801: (248, 306, "UNASSIGNED", "UNASSIGNED", 0.0),
    803: (220, 278, "UNASSIGNED", "UNASSIGNED", 0.0),
    805: (249, 307, "UNASSIGNED", "UNASSIGNED", 0.0),
    807: (221, 279, "UNASSIGNED", "UNASSIGNED", 0.0),
    809: (250, 308, "UNASSIGNED", "UNASSIGNED", 0.0),
    811: (222, 280, "UNASSIGNED", "UNASSIGNED", 0.0),
    813: (251, 309, "UNASSIGNED", "UNASSIGNED", 0.0),
    815: (223, 281, "UNASSIGNED", "UNASSIGNED", 0.0),
    817: (252, 310, "UNASSIGNED", "UNASSIGNED", 0.0),
    819: (224, 282, "UNASSIGNED", "UNASSIGNED", 0.0),
    821: (253, 311, "UNASSIGNED", "UNASSIGNED", 0.0),
    823: (225, 283, "UNASSIGNED", "UNASSIGNED", 0.0),
    825: (254, 312, "UNASSIGNED", "UNASSIGNED", 0.0),
    827: (226, 284, "UNASSIGNED", "UNASSIGNED", 0.0),
    829: (255, 313, "UNASSIGNED", "UNASSIGNED", 0.0),
    831: (227, 285, "UNASSIGNED", "UNASSIGNED", 0.0),
    833: (256, 314, "UNASSIGNED", "UNASSIGNED", 0.0),
    835: (228, 286, "UNASSIGNED", "UNASSIGNED", 0.0),
    837: (257, 315, "UNASSIGNED", "UNASSIGNED", 0.0),
    839: (229, 287, "UNASSIGNED", "UNASSIGNED", 0.0),
    841: (258, 316, "UNASSIGNED", "UNASSIGNED", 0.0),
    843: (230, 288, "UNASSIGNED", "UNASSIGNED", 0.0),
    845: (259, 317, "UNASSIGNED", "UNASSIGNED", 0.0),
    847: (231, 289, "UNASSIGNED", "UNASSIGNED", 0.0),
    849: (260, 318, "UNASSIGNED", "UNASSIGNED", 0.0),
    851: (232, 290, "UNASSIGNED", "UNASSIGNED", 0.0),
    852: (261, 319, "UNASSIGNED", "UNASSIGNED", 0.0),
    # ARCH_WEB (58)
    511: (204, 233, "UNASSIGNED", "UNASSIGNED", 0.0),
    514: (205, 234, "UNASSIGNED", "UNASSIGNED", 0.0),
    517: (206, 235, "UNASSIGNED", "UNASSIGNED", 0.0),
    520: (207, 236, "UNASSIGNED", "UNASSIGNED", 0.0),
    523: (208, 237, "UNASSIGNED", "UNASSIGNED", 0.0),
    526: (209, 238, "UNASSIGNED", "UNASSIGNED", 0.0),
    529: (210, 239, "UNASSIGNED", "UNASSIGNED", 0.0),
    532: (211, 240, "UNASSIGNED", "UNASSIGNED", 0.0),
    535: (212, 241, "UNASSIGNED", "UNASSIGNED", 0.0),
    538: (213, 242, "UNASSIGNED", "UNASSIGNED", 0.0),
    541: (214, 243, "UNASSIGNED", "UNASSIGNED", 0.0),
    544: (215, 244, "UNASSIGNED", "UNASSIGNED", 0.0),
    547: (216, 245, "UNASSIGNED", "UNASSIGNED", 0.0),
    550: (217, 246, "UNASSIGNED", "UNASSIGNED", 0.0),
    553: (218, 247, "UNASSIGNED", "UNASSIGNED", 0.0),
    556: (219, 248, "UNASSIGNED", "UNASSIGNED", 0.0),
    559: (220, 249, "UNASSIGNED", "UNASSIGNED", 0.0),
    562: (221, 250, "UNASSIGNED", "UNASSIGNED", 0.0),
    565: (222, 251, "UNASSIGNED", "UNASSIGNED", 0.0),
    568: (223, 252, "UNASSIGNED", "UNASSIGNED", 0.0),
    571: (224, 253, "UNASSIGNED", "UNASSIGNED", 0.0),
    574: (225, 254, "UNASSIGNED", "UNASSIGNED", 0.0),
    577: (226, 255, "UNASSIGNED", "UNASSIGNED", 0.0),
    580: (227, 256, "UNASSIGNED", "UNASSIGNED", 0.0),
    583: (228, 257, "UNASSIGNED", "UNASSIGNED", 0.0),
    586: (229, 258, "UNASSIGNED", "UNASSIGNED", 0.0),
    589: (230, 259, "UNASSIGNED", "UNASSIGNED", 0.0),
    592: (231, 260, "UNASSIGNED", "UNASSIGNED", 0.0),
    595: (232, 261, "UNASSIGNED", "UNASSIGNED", 0.0),
    653: (262, 291, "UNASSIGNED", "UNASSIGNED", 0.0),
    656: (263, 292, "UNASSIGNED", "UNASSIGNED", 0.0),
    659: (264, 293, "UNASSIGNED", "UNASSIGNED", 0.0),
    662: (265, 294, "UNASSIGNED", "UNASSIGNED", 0.0),
    665: (266, 295, "UNASSIGNED", "UNASSIGNED", 0.0),
    668: (267, 296, "UNASSIGNED", "UNASSIGNED", 0.0),
    671: (268, 297, "UNASSIGNED", "UNASSIGNED", 0.0),
    674: (269, 298, "UNASSIGNED", "UNASSIGNED", 0.0),
    677: (270, 299, "UNASSIGNED", "UNASSIGNED", 0.0),
    680: (271, 300, "UNASSIGNED", "UNASSIGNED", 0.0),
    683: (272, 301, "UNASSIGNED", "UNASSIGNED", 0.0),
    686: (273, 302, "UNASSIGNED", "UNASSIGNED", 0.0),
    689: (274, 303, "UNASSIGNED", "UNASSIGNED", 0.0),
    692: (275, 304, "UNASSIGNED", "UNASSIGNED", 0.0),
    695: (276, 305, "UNASSIGNED", "UNASSIGNED", 0.0),
    698: (277, 306, "UNASSIGNED", "UNASSIGNED", 0.0),
    701: (278, 307, "UNASSIGNED", "UNASSIGNED", 0.0),
    704: (279, 308, "UNASSIGNED", "UNASSIGNED", 0.0),
    707: (280, 309, "UNASSIGNED", "UNASSIGNED", 0.0),
    710: (281, 310, "UNASSIGNED", "UNASSIGNED", 0.0),
    713: (282, 311, "UNASSIGNED", "UNASSIGNED", 0.0),
    716: (283, 312, "UNASSIGNED", "UNASSIGNED", 0.0),
    719: (284, 313, "UNASSIGNED", "UNASSIGNED", 0.0),
    722: (285, 314, "UNASSIGNED", "UNASSIGNED", 0.0),
    725: (286, 315, "UNASSIGNED", "UNASSIGNED", 0.0),
    728: (287, 316, "UNASSIGNED", "UNASSIGNED", 0.0),
    731: (288, 317, "UNASSIGNED", "UNASSIGNED", 0.0),
    734: (289, 318, "UNASSIGNED", "UNASSIGNED", 0.0),
    737: (290, 319, "UNASSIGNED", "UNASSIGNED", 0.0),
    # DECK_CHORD (196)
    1: (1, 2, "UNASSIGNED", "UNASSIGNED", 0.0),
    2: (2, 3, "UNASSIGNED", "UNASSIGNED", 0.0),
    3: (3, 4, "UNASSIGNED", "UNASSIGNED", 0.0),
    4: (4, 5, "UNASSIGNED", "UNASSIGNED", 0.0),
    5: (5, 6, "UNASSIGNED", "UNASSIGNED", 0.0),
    6: (6, 7, "UNASSIGNED", "UNASSIGNED", 0.0),
    7: (7, 8, "UNASSIGNED", "UNASSIGNED", 0.0),
    8: (8, 9, "UNASSIGNED", "UNASSIGNED", 0.0),
    9: (9, 10, "UNASSIGNED", "UNASSIGNED", 0.0),
    10: (10, 11, "UNASSIGNED", "UNASSIGNED", 0.0),
    11: (11, 12, "UNASSIGNED", "UNASSIGNED", 0.0),
    12: (12, 13, "UNASSIGNED", "UNASSIGNED", 0.0),
    13: (13, 14, "UNASSIGNED", "UNASSIGNED", 0.0),
    14: (14, 15, "UNASSIGNED", "UNASSIGNED", 0.0),
    15: (15, 16, "UNASSIGNED", "UNASSIGNED", 0.0),
    16: (16, 17, "UNASSIGNED", "UNASSIGNED", 0.0),
    17: (17, 18, "UNASSIGNED", "UNASSIGNED", 0.0),
    18: (18, 19, "UNASSIGNED", "UNASSIGNED", 0.0),
    19: (19, 20, "UNASSIGNED", "UNASSIGNED", 0.0),
    20: (20, 21, "UNASSIGNED", "UNASSIGNED", 0.0),
    21: (21, 22, "UNASSIGNED", "UNASSIGNED", 0.0),
    22: (22, 23, "UNASSIGNED", "UNASSIGNED", 0.0),
    23: (23, 24, "UNASSIGNED", "UNASSIGNED", 0.0),
    24: (24, 25, "UNASSIGNED", "UNASSIGNED", 0.0),
    25: (25, 26, "UNASSIGNED", "UNASSIGNED", 0.0),
    26: (26, 27, "UNASSIGNED", "UNASSIGNED", 0.0),
    27: (27, 28, "UNASSIGNED", "UNASSIGNED", 0.0),
    28: (28, 29, "UNASSIGNED", "UNASSIGNED", 0.0),
    29: (30, 31, "UNASSIGNED", "UNASSIGNED", 0.0),
    30: (31, 32, "UNASSIGNED", "UNASSIGNED", 0.0),
    31: (32, 33, "UNASSIGNED", "UNASSIGNED", 0.0),
    32: (33, 34, "UNASSIGNED", "UNASSIGNED", 0.0),
    33: (34, 35, "UNASSIGNED", "UNASSIGNED", 0.0),
    34: (35, 36, "UNASSIGNED", "UNASSIGNED", 0.0),
    35: (36, 37, "UNASSIGNED", "UNASSIGNED", 0.0),
    36: (37, 38, "UNASSIGNED", "UNASSIGNED", 0.0),
    37: (38, 39, "UNASSIGNED", "UNASSIGNED", 0.0),
    38: (39, 40, "UNASSIGNED", "UNASSIGNED", 0.0),
    39: (40, 41, "UNASSIGNED", "UNASSIGNED", 0.0),
    40: (41, 42, "UNASSIGNED", "UNASSIGNED", 0.0),
    41: (42, 43, "UNASSIGNED", "UNASSIGNED", 0.0),
    42: (43, 44, "UNASSIGNED", "UNASSIGNED", 0.0),
    43: (44, 45, "UNASSIGNED", "UNASSIGNED", 0.0),
    44: (45, 46, "UNASSIGNED", "UNASSIGNED", 0.0),
    45: (46, 47, "UNASSIGNED", "UNASSIGNED", 0.0),
    46: (47, 48, "UNASSIGNED", "UNASSIGNED", 0.0),
    47: (48, 49, "UNASSIGNED", "UNASSIGNED", 0.0),
    48: (49, 50, "UNASSIGNED", "UNASSIGNED", 0.0),
    49: (50, 51, "UNASSIGNED", "UNASSIGNED", 0.0),
    50: (51, 52, "UNASSIGNED", "UNASSIGNED", 0.0),
    51: (52, 53, "UNASSIGNED", "UNASSIGNED", 0.0),
    52: (53, 54, "UNASSIGNED", "UNASSIGNED", 0.0),
    53: (54, 55, "UNASSIGNED", "UNASSIGNED", 0.0),
    54: (55, 56, "UNASSIGNED", "UNASSIGNED", 0.0),
    55: (56, 57, "UNASSIGNED", "UNASSIGNED", 0.0),
    56: (57, 58, "UNASSIGNED", "UNASSIGNED", 0.0),
    57: (59, 60, "UNASSIGNED", "UNASSIGNED", 0.0),
    58: (60, 61, "UNASSIGNED", "UNASSIGNED", 0.0),
    59: (61, 62, "UNASSIGNED", "UNASSIGNED", 0.0),
    60: (62, 63, "UNASSIGNED", "UNASSIGNED", 0.0),
    61: (63, 64, "UNASSIGNED", "UNASSIGNED", 0.0),
    62: (64, 65, "UNASSIGNED", "UNASSIGNED", 0.0),
    63: (65, 66, "UNASSIGNED", "UNASSIGNED", 0.0),
    64: (66, 67, "UNASSIGNED", "UNASSIGNED", 0.0),
    65: (67, 68, "UNASSIGNED", "UNASSIGNED", 0.0),
    66: (68, 69, "UNASSIGNED", "UNASSIGNED", 0.0),
    67: (69, 70, "UNASSIGNED", "UNASSIGNED", 0.0),
    68: (70, 71, "UNASSIGNED", "UNASSIGNED", 0.0),
    69: (71, 72, "UNASSIGNED", "UNASSIGNED", 0.0),
    70: (72, 73, "UNASSIGNED", "UNASSIGNED", 0.0),
    71: (73, 74, "UNASSIGNED", "UNASSIGNED", 0.0),
    72: (74, 75, "UNASSIGNED", "UNASSIGNED", 0.0),
    73: (75, 76, "UNASSIGNED", "UNASSIGNED", 0.0),
    74: (76, 77, "UNASSIGNED", "UNASSIGNED", 0.0),
    75: (77, 78, "UNASSIGNED", "UNASSIGNED", 0.0),
    76: (78, 79, "UNASSIGNED", "UNASSIGNED", 0.0),
    77: (79, 80, "UNASSIGNED", "UNASSIGNED", 0.0),
    78: (80, 81, "UNASSIGNED", "UNASSIGNED", 0.0),
    79: (81, 82, "UNASSIGNED", "UNASSIGNED", 0.0),
    80: (82, 83, "UNASSIGNED", "UNASSIGNED", 0.0),
    81: (83, 84, "UNASSIGNED", "UNASSIGNED", 0.0),
    82: (84, 85, "UNASSIGNED", "UNASSIGNED", 0.0),
    83: (85, 86, "UNASSIGNED", "UNASSIGNED", 0.0),
    84: (86, 87, "UNASSIGNED", "UNASSIGNED", 0.0),
    85: (88, 89, "UNASSIGNED", "UNASSIGNED", 0.0),
    86: (89, 90, "UNASSIGNED", "UNASSIGNED", 0.0),
    87: (90, 91, "UNASSIGNED", "UNASSIGNED", 0.0),
    88: (91, 92, "UNASSIGNED", "UNASSIGNED", 0.0),
    89: (92, 93, "UNASSIGNED", "UNASSIGNED", 0.0),
    90: (93, 94, "UNASSIGNED", "UNASSIGNED", 0.0),
    91: (94, 95, "UNASSIGNED", "UNASSIGNED", 0.0),
    92: (95, 96, "UNASSIGNED", "UNASSIGNED", 0.0),
    93: (96, 97, "UNASSIGNED", "UNASSIGNED", 0.0),
    94: (97, 98, "UNASSIGNED", "UNASSIGNED", 0.0),
    95: (98, 99, "UNASSIGNED", "UNASSIGNED", 0.0),
    96: (99, 100, "UNASSIGNED", "UNASSIGNED", 0.0),
    97: (100, 101, "UNASSIGNED", "UNASSIGNED", 0.0),
    98: (101, 102, "UNASSIGNED", "UNASSIGNED", 0.0),
    99: (102, 103, "UNASSIGNED", "UNASSIGNED", 0.0),
    100: (103, 104, "UNASSIGNED", "UNASSIGNED", 0.0),
    101: (104, 105, "UNASSIGNED", "UNASSIGNED", 0.0),
    102: (105, 106, "UNASSIGNED", "UNASSIGNED", 0.0),
    103: (106, 107, "UNASSIGNED", "UNASSIGNED", 0.0),
    104: (107, 108, "UNASSIGNED", "UNASSIGNED", 0.0),
    105: (108, 109, "UNASSIGNED", "UNASSIGNED", 0.0),
    106: (109, 110, "UNASSIGNED", "UNASSIGNED", 0.0),
    107: (110, 111, "UNASSIGNED", "UNASSIGNED", 0.0),
    108: (111, 112, "UNASSIGNED", "UNASSIGNED", 0.0),
    109: (112, 113, "UNASSIGNED", "UNASSIGNED", 0.0),
    110: (113, 114, "UNASSIGNED", "UNASSIGNED", 0.0),
    111: (114, 115, "UNASSIGNED", "UNASSIGNED", 0.0),
    112: (115, 116, "UNASSIGNED", "UNASSIGNED", 0.0),
    113: (117, 118, "UNASSIGNED", "UNASSIGNED", 0.0),
    114: (118, 119, "UNASSIGNED", "UNASSIGNED", 0.0),
    115: (119, 120, "UNASSIGNED", "UNASSIGNED", 0.0),
    116: (120, 121, "UNASSIGNED", "UNASSIGNED", 0.0),
    117: (121, 122, "UNASSIGNED", "UNASSIGNED", 0.0),
    118: (122, 123, "UNASSIGNED", "UNASSIGNED", 0.0),
    119: (123, 124, "UNASSIGNED", "UNASSIGNED", 0.0),
    120: (124, 125, "UNASSIGNED", "UNASSIGNED", 0.0),
    121: (125, 126, "UNASSIGNED", "UNASSIGNED", 0.0),
    122: (126, 127, "UNASSIGNED", "UNASSIGNED", 0.0),
    123: (127, 128, "UNASSIGNED", "UNASSIGNED", 0.0),
    124: (128, 129, "UNASSIGNED", "UNASSIGNED", 0.0),
    125: (129, 130, "UNASSIGNED", "UNASSIGNED", 0.0),
    126: (130, 131, "UNASSIGNED", "UNASSIGNED", 0.0),
    127: (131, 132, "UNASSIGNED", "UNASSIGNED", 0.0),
    128: (132, 133, "UNASSIGNED", "UNASSIGNED", 0.0),
    129: (133, 134, "UNASSIGNED", "UNASSIGNED", 0.0),
    130: (134, 135, "UNASSIGNED", "UNASSIGNED", 0.0),
    131: (135, 136, "UNASSIGNED", "UNASSIGNED", 0.0),
    132: (136, 137, "UNASSIGNED", "UNASSIGNED", 0.0),
    133: (137, 138, "UNASSIGNED", "UNASSIGNED", 0.0),
    134: (138, 139, "UNASSIGNED", "UNASSIGNED", 0.0),
    135: (139, 140, "UNASSIGNED", "UNASSIGNED", 0.0),
    136: (140, 141, "UNASSIGNED", "UNASSIGNED", 0.0),
    137: (141, 142, "UNASSIGNED", "UNASSIGNED", 0.0),
    138: (142, 143, "UNASSIGNED", "UNASSIGNED", 0.0),
    139: (143, 144, "UNASSIGNED", "UNASSIGNED", 0.0),
    140: (144, 145, "UNASSIGNED", "UNASSIGNED", 0.0),
    257: (146, 147, "UNASSIGNED", "UNASSIGNED", 0.0),
    258: (147, 148, "UNASSIGNED", "UNASSIGNED", 0.0),
    259: (148, 149, "UNASSIGNED", "UNASSIGNED", 0.0),
    260: (149, 150, "UNASSIGNED", "UNASSIGNED", 0.0),
    261: (150, 151, "UNASSIGNED", "UNASSIGNED", 0.0),
    262: (151, 152, "UNASSIGNED", "UNASSIGNED", 0.0),
    263: (152, 153, "UNASSIGNED", "UNASSIGNED", 0.0),
    264: (153, 154, "UNASSIGNED", "UNASSIGNED", 0.0),
    265: (154, 155, "UNASSIGNED", "UNASSIGNED", 0.0),
    266: (155, 156, "UNASSIGNED", "UNASSIGNED", 0.0),
    267: (156, 157, "UNASSIGNED", "UNASSIGNED", 0.0),
    268: (157, 158, "UNASSIGNED", "UNASSIGNED", 0.0),
    269: (158, 159, "UNASSIGNED", "UNASSIGNED", 0.0),
    270: (159, 160, "UNASSIGNED", "UNASSIGNED", 0.0),
    271: (160, 161, "UNASSIGNED", "UNASSIGNED", 0.0),
    272: (161, 162, "UNASSIGNED", "UNASSIGNED", 0.0),
    273: (162, 163, "UNASSIGNED", "UNASSIGNED", 0.0),
    274: (163, 164, "UNASSIGNED", "UNASSIGNED", 0.0),
    275: (164, 165, "UNASSIGNED", "UNASSIGNED", 0.0),
    276: (165, 166, "UNASSIGNED", "UNASSIGNED", 0.0),
    277: (166, 167, "UNASSIGNED", "UNASSIGNED", 0.0),
    278: (167, 168, "UNASSIGNED", "UNASSIGNED", 0.0),
    279: (168, 169, "UNASSIGNED", "UNASSIGNED", 0.0),
    280: (169, 170, "UNASSIGNED", "UNASSIGNED", 0.0),
    281: (170, 171, "UNASSIGNED", "UNASSIGNED", 0.0),
    282: (171, 172, "UNASSIGNED", "UNASSIGNED", 0.0),
    283: (172, 173, "UNASSIGNED", "UNASSIGNED", 0.0),
    284: (173, 174, "UNASSIGNED", "UNASSIGNED", 0.0),
    342: (175, 176, "UNASSIGNED", "UNASSIGNED", 0.0),
    343: (176, 177, "UNASSIGNED", "UNASSIGNED", 0.0),
    344: (177, 178, "UNASSIGNED", "UNASSIGNED", 0.0),
    345: (178, 179, "UNASSIGNED", "UNASSIGNED", 0.0),
    346: (179, 180, "UNASSIGNED", "UNASSIGNED", 0.0),
    347: (180, 181, "UNASSIGNED", "UNASSIGNED", 0.0),
    348: (181, 182, "UNASSIGNED", "UNASSIGNED", 0.0),
    349: (182, 183, "UNASSIGNED", "UNASSIGNED", 0.0),
    350: (183, 184, "UNASSIGNED", "UNASSIGNED", 0.0),
    351: (184, 185, "UNASSIGNED", "UNASSIGNED", 0.0),
    352: (185, 186, "UNASSIGNED", "UNASSIGNED", 0.0),
    353: (186, 187, "UNASSIGNED", "UNASSIGNED", 0.0),
    354: (187, 188, "UNASSIGNED", "UNASSIGNED", 0.0),
    355: (188, 189, "UNASSIGNED", "UNASSIGNED", 0.0),
    356: (189, 190, "UNASSIGNED", "UNASSIGNED", 0.0),
    357: (190, 191, "UNASSIGNED", "UNASSIGNED", 0.0),
    358: (191, 192, "UNASSIGNED", "UNASSIGNED", 0.0),
    359: (192, 193, "UNASSIGNED", "UNASSIGNED", 0.0),
    360: (193, 194, "UNASSIGNED", "UNASSIGNED", 0.0),
    361: (194, 195, "UNASSIGNED", "UNASSIGNED", 0.0),
    362: (195, 196, "UNASSIGNED", "UNASSIGNED", 0.0),
    363: (196, 197, "UNASSIGNED", "UNASSIGNED", 0.0),
    364: (197, 198, "UNASSIGNED", "UNASSIGNED", 0.0),
    365: (198, 199, "UNASSIGNED", "UNASSIGNED", 0.0),
    366: (199, 200, "UNASSIGNED", "UNASSIGNED", 0.0),
    367: (200, 201, "UNASSIGNED", "UNASSIGNED", 0.0),
    368: (201, 202, "UNASSIGNED", "UNASSIGNED", 0.0),
    369: (202, 203, "UNASSIGNED", "UNASSIGNED", 0.0),
    # DECK_PLAN_BRACE (28)
    427: (1, 118, "UNASSIGNED", "UNASSIGNED", 0.0),
    428: (2, 119, "UNASSIGNED", "UNASSIGNED", 0.0),
    429: (3, 120, "UNASSIGNED", "UNASSIGNED", 0.0),
    430: (4, 121, "UNASSIGNED", "UNASSIGNED", 0.0),
    431: (5, 122, "UNASSIGNED", "UNASSIGNED", 0.0),
    432: (6, 123, "UNASSIGNED", "UNASSIGNED", 0.0),
    433: (7, 124, "UNASSIGNED", "UNASSIGNED", 0.0),
    434: (8, 125, "UNASSIGNED", "UNASSIGNED", 0.0),
    435: (9, 126, "UNASSIGNED", "UNASSIGNED", 0.0),
    436: (10, 127, "UNASSIGNED", "UNASSIGNED", 0.0),
    437: (11, 128, "UNASSIGNED", "UNASSIGNED", 0.0),
    438: (12, 129, "UNASSIGNED", "UNASSIGNED", 0.0),
    439: (13, 130, "UNASSIGNED", "UNASSIGNED", 0.0),
    440: (14, 131, "UNASSIGNED", "UNASSIGNED", 0.0),
    441: (15, 132, "UNASSIGNED", "UNASSIGNED", 0.0),
    442: (16, 133, "UNASSIGNED", "UNASSIGNED", 0.0),
    443: (17, 134, "UNASSIGNED", "UNASSIGNED", 0.0),
    444: (18, 135, "UNASSIGNED", "UNASSIGNED", 0.0),
    445: (19, 136, "UNASSIGNED", "UNASSIGNED", 0.0),
    446: (20, 137, "UNASSIGNED", "UNASSIGNED", 0.0),
    447: (21, 138, "UNASSIGNED", "UNASSIGNED", 0.0),
    448: (22, 139, "UNASSIGNED", "UNASSIGNED", 0.0),
    449: (23, 140, "UNASSIGNED", "UNASSIGNED", 0.0),
    450: (24, 141, "UNASSIGNED", "UNASSIGNED", 0.0),
    451: (25, 142, "UNASSIGNED", "UNASSIGNED", 0.0),
    452: (26, 143, "UNASSIGNED", "UNASSIGNED", 0.0),
    453: (27, 144, "UNASSIGNED", "UNASSIGNED", 0.0),
    454: (28, 145, "UNASSIGNED", "UNASSIGNED", 0.0),
    # DECK_WEB (114)
    285: (1, 146, "UNASSIGNED", "UNASSIGNED", 0.0),
    286: (146, 2, "UNASSIGNED", "UNASSIGNED", 0.0),
    287: (2, 147, "UNASSIGNED", "UNASSIGNED", 0.0),
    288: (147, 3, "UNASSIGNED", "UNASSIGNED", 0.0),
    289: (3, 148, "UNASSIGNED", "UNASSIGNED", 0.0),
    290: (148, 4, "UNASSIGNED", "UNASSIGNED", 0.0),
    291: (4, 149, "UNASSIGNED", "UNASSIGNED", 0.0),
    292: (149, 5, "UNASSIGNED", "UNASSIGNED", 0.0),
    293: (5, 150, "UNASSIGNED", "UNASSIGNED", 0.0),
    294: (150, 6, "UNASSIGNED", "UNASSIGNED", 0.0),
    295: (6, 151, "UNASSIGNED", "UNASSIGNED", 0.0),
    296: (151, 7, "UNASSIGNED", "UNASSIGNED", 0.0),
    297: (7, 152, "UNASSIGNED", "UNASSIGNED", 0.0),
    298: (152, 8, "UNASSIGNED", "UNASSIGNED", 0.0),
    299: (8, 153, "UNASSIGNED", "UNASSIGNED", 0.0),
    300: (153, 9, "UNASSIGNED", "UNASSIGNED", 0.0),
    301: (9, 154, "UNASSIGNED", "UNASSIGNED", 0.0),
    302: (154, 10, "UNASSIGNED", "UNASSIGNED", 0.0),
    303: (10, 155, "UNASSIGNED", "UNASSIGNED", 0.0),
    304: (155, 11, "UNASSIGNED", "UNASSIGNED", 0.0),
    305: (11, 156, "UNASSIGNED", "UNASSIGNED", 0.0),
    306: (156, 12, "UNASSIGNED", "UNASSIGNED", 0.0),
    307: (12, 157, "UNASSIGNED", "UNASSIGNED", 0.0),
    308: (157, 13, "UNASSIGNED", "UNASSIGNED", 0.0),
    309: (13, 158, "UNASSIGNED", "UNASSIGNED", 0.0),
    310: (158, 14, "UNASSIGNED", "UNASSIGNED", 0.0),
    311: (14, 159, "UNASSIGNED", "UNASSIGNED", 0.0),
    312: (159, 15, "UNASSIGNED", "UNASSIGNED", 0.0),
    313: (15, 160, "UNASSIGNED", "UNASSIGNED", 0.0),
    314: (160, 16, "UNASSIGNED", "UNASSIGNED", 0.0),
    315: (16, 161, "UNASSIGNED", "UNASSIGNED", 0.0),
    316: (161, 17, "UNASSIGNED", "UNASSIGNED", 0.0),
    317: (17, 162, "UNASSIGNED", "UNASSIGNED", 0.0),
    318: (162, 18, "UNASSIGNED", "UNASSIGNED", 0.0),
    319: (18, 163, "UNASSIGNED", "UNASSIGNED", 0.0),
    320: (163, 19, "UNASSIGNED", "UNASSIGNED", 0.0),
    321: (19, 164, "UNASSIGNED", "UNASSIGNED", 0.0),
    322: (164, 20, "UNASSIGNED", "UNASSIGNED", 0.0),
    323: (20, 165, "UNASSIGNED", "UNASSIGNED", 0.0),
    324: (165, 21, "UNASSIGNED", "UNASSIGNED", 0.0),
    325: (21, 166, "UNASSIGNED", "UNASSIGNED", 0.0),
    326: (166, 22, "UNASSIGNED", "UNASSIGNED", 0.0),
    327: (22, 167, "UNASSIGNED", "UNASSIGNED", 0.0),
    328: (167, 23, "UNASSIGNED", "UNASSIGNED", 0.0),
    329: (23, 168, "UNASSIGNED", "UNASSIGNED", 0.0),
    330: (168, 24, "UNASSIGNED", "UNASSIGNED", 0.0),
    331: (24, 169, "UNASSIGNED", "UNASSIGNED", 0.0),
    332: (169, 25, "UNASSIGNED", "UNASSIGNED", 0.0),
    333: (25, 170, "UNASSIGNED", "UNASSIGNED", 0.0),
    334: (170, 26, "UNASSIGNED", "UNASSIGNED", 0.0),
    335: (26, 171, "UNASSIGNED", "UNASSIGNED", 0.0),
    336: (171, 27, "UNASSIGNED", "UNASSIGNED", 0.0),
    337: (27, 172, "UNASSIGNED", "UNASSIGNED", 0.0),
    338: (172, 28, "UNASSIGNED", "UNASSIGNED", 0.0),
    339: (28, 173, "UNASSIGNED", "UNASSIGNED", 0.0),
    340: (173, 29, "UNASSIGNED", "UNASSIGNED", 0.0),
    341: (29, 174, "UNASSIGNED", "UNASSIGNED", 0.0),
    370: (117, 175, "UNASSIGNED", "UNASSIGNED", 0.0),
    371: (175, 118, "UNASSIGNED", "UNASSIGNED", 0.0),
    372: (118, 176, "UNASSIGNED", "UNASSIGNED", 0.0),
    373: (176, 119, "UNASSIGNED", "UNASSIGNED", 0.0),
    374: (119, 177, "UNASSIGNED", "UNASSIGNED", 0.0),
    375: (177, 120, "UNASSIGNED", "UNASSIGNED", 0.0),
    376: (120, 178, "UNASSIGNED", "UNASSIGNED", 0.0),
    377: (178, 121, "UNASSIGNED", "UNASSIGNED", 0.0),
    378: (121, 179, "UNASSIGNED", "UNASSIGNED", 0.0),
    379: (179, 122, "UNASSIGNED", "UNASSIGNED", 0.0),
    380: (122, 180, "UNASSIGNED", "UNASSIGNED", 0.0),
    381: (180, 123, "UNASSIGNED", "UNASSIGNED", 0.0),
    382: (123, 181, "UNASSIGNED", "UNASSIGNED", 0.0),
    383: (181, 124, "UNASSIGNED", "UNASSIGNED", 0.0),
    384: (124, 182, "UNASSIGNED", "UNASSIGNED", 0.0),
    385: (182, 125, "UNASSIGNED", "UNASSIGNED", 0.0),
    386: (125, 183, "UNASSIGNED", "UNASSIGNED", 0.0),
    387: (183, 126, "UNASSIGNED", "UNASSIGNED", 0.0),
    388: (126, 184, "UNASSIGNED", "UNASSIGNED", 0.0),
    389: (184, 127, "UNASSIGNED", "UNASSIGNED", 0.0),
    390: (127, 185, "UNASSIGNED", "UNASSIGNED", 0.0),
    391: (185, 128, "UNASSIGNED", "UNASSIGNED", 0.0),
    392: (128, 186, "UNASSIGNED", "UNASSIGNED", 0.0),
    393: (186, 129, "UNASSIGNED", "UNASSIGNED", 0.0),
    394: (129, 187, "UNASSIGNED", "UNASSIGNED", 0.0),
    395: (187, 130, "UNASSIGNED", "UNASSIGNED", 0.0),
    396: (130, 188, "UNASSIGNED", "UNASSIGNED", 0.0),
    397: (188, 131, "UNASSIGNED", "UNASSIGNED", 0.0),
    398: (131, 189, "UNASSIGNED", "UNASSIGNED", 0.0),
    399: (189, 132, "UNASSIGNED", "UNASSIGNED", 0.0),
    400: (132, 190, "UNASSIGNED", "UNASSIGNED", 0.0),
    401: (190, 133, "UNASSIGNED", "UNASSIGNED", 0.0),
    402: (133, 191, "UNASSIGNED", "UNASSIGNED", 0.0),
    403: (191, 134, "UNASSIGNED", "UNASSIGNED", 0.0),
    404: (134, 192, "UNASSIGNED", "UNASSIGNED", 0.0),
    405: (192, 135, "UNASSIGNED", "UNASSIGNED", 0.0),
    406: (135, 193, "UNASSIGNED", "UNASSIGNED", 0.0),
    407: (193, 136, "UNASSIGNED", "UNASSIGNED", 0.0),
    408: (136, 194, "UNASSIGNED", "UNASSIGNED", 0.0),
    409: (194, 137, "UNASSIGNED", "UNASSIGNED", 0.0),
    410: (137, 195, "UNASSIGNED", "UNASSIGNED", 0.0),
    411: (195, 138, "UNASSIGNED", "UNASSIGNED", 0.0),
    412: (138, 196, "UNASSIGNED", "UNASSIGNED", 0.0),
    413: (196, 139, "UNASSIGNED", "UNASSIGNED", 0.0),
    414: (139, 197, "UNASSIGNED", "UNASSIGNED", 0.0),
    415: (197, 140, "UNASSIGNED", "UNASSIGNED", 0.0),
    416: (140, 198, "UNASSIGNED", "UNASSIGNED", 0.0),
    417: (198, 141, "UNASSIGNED", "UNASSIGNED", 0.0),
    418: (141, 199, "UNASSIGNED", "UNASSIGNED", 0.0),
    419: (199, 142, "UNASSIGNED", "UNASSIGNED", 0.0),
    420: (142, 200, "UNASSIGNED", "UNASSIGNED", 0.0),
    421: (200, 143, "UNASSIGNED", "UNASSIGNED", 0.0),
    422: (143, 201, "UNASSIGNED", "UNASSIGNED", 0.0),
    423: (201, 144, "UNASSIGNED", "UNASSIGNED", 0.0),
    424: (144, 202, "UNASSIGNED", "UNASSIGNED", 0.0),
    425: (202, 145, "UNASSIGNED", "UNASSIGNED", 0.0),
    426: (145, 203, "UNASSIGNED", "UNASSIGNED", 0.0),
    # FLOOR_BEAM (116)
    141: (1, 30, "UNASSIGNED", "UNASSIGNED", 0.0),
    142: (30, 59, "UNASSIGNED", "UNASSIGNED", 0.0),
    143: (59, 88, "UNASSIGNED", "UNASSIGNED", 0.0),
    144: (88, 117, "UNASSIGNED", "UNASSIGNED", 0.0),
    145: (2, 31, "UNASSIGNED", "UNASSIGNED", 0.0),
    146: (31, 60, "UNASSIGNED", "UNASSIGNED", 0.0),
    147: (60, 89, "UNASSIGNED", "UNASSIGNED", 0.0),
    148: (89, 118, "UNASSIGNED", "UNASSIGNED", 0.0),
    149: (3, 32, "UNASSIGNED", "UNASSIGNED", 0.0),
    150: (32, 61, "UNASSIGNED", "UNASSIGNED", 0.0),
    151: (61, 90, "UNASSIGNED", "UNASSIGNED", 0.0),
    152: (90, 119, "UNASSIGNED", "UNASSIGNED", 0.0),
    153: (4, 33, "UNASSIGNED", "UNASSIGNED", 0.0),
    154: (33, 62, "UNASSIGNED", "UNASSIGNED", 0.0),
    155: (62, 91, "UNASSIGNED", "UNASSIGNED", 0.0),
    156: (91, 120, "UNASSIGNED", "UNASSIGNED", 0.0),
    157: (5, 34, "UNASSIGNED", "UNASSIGNED", 0.0),
    158: (34, 63, "UNASSIGNED", "UNASSIGNED", 0.0),
    159: (63, 92, "UNASSIGNED", "UNASSIGNED", 0.0),
    160: (92, 121, "UNASSIGNED", "UNASSIGNED", 0.0),
    161: (6, 35, "UNASSIGNED", "UNASSIGNED", 0.0),
    162: (35, 64, "UNASSIGNED", "UNASSIGNED", 0.0),
    163: (64, 93, "UNASSIGNED", "UNASSIGNED", 0.0),
    164: (93, 122, "UNASSIGNED", "UNASSIGNED", 0.0),
    165: (7, 36, "UNASSIGNED", "UNASSIGNED", 0.0),
    166: (36, 65, "UNASSIGNED", "UNASSIGNED", 0.0),
    167: (65, 94, "UNASSIGNED", "UNASSIGNED", 0.0),
    168: (94, 123, "UNASSIGNED", "UNASSIGNED", 0.0),
    169: (8, 37, "UNASSIGNED", "UNASSIGNED", 0.0),
    170: (37, 66, "UNASSIGNED", "UNASSIGNED", 0.0),
    171: (66, 95, "UNASSIGNED", "UNASSIGNED", 0.0),
    172: (95, 124, "UNASSIGNED", "UNASSIGNED", 0.0),
    173: (9, 38, "UNASSIGNED", "UNASSIGNED", 0.0),
    174: (38, 67, "UNASSIGNED", "UNASSIGNED", 0.0),
    175: (67, 96, "UNASSIGNED", "UNASSIGNED", 0.0),
    176: (96, 125, "UNASSIGNED", "UNASSIGNED", 0.0),
    177: (10, 39, "UNASSIGNED", "UNASSIGNED", 0.0),
    178: (39, 68, "UNASSIGNED", "UNASSIGNED", 0.0),
    179: (68, 97, "UNASSIGNED", "UNASSIGNED", 0.0),
    180: (97, 126, "UNASSIGNED", "UNASSIGNED", 0.0),
    181: (11, 40, "UNASSIGNED", "UNASSIGNED", 0.0),
    182: (40, 69, "UNASSIGNED", "UNASSIGNED", 0.0),
    183: (69, 98, "UNASSIGNED", "UNASSIGNED", 0.0),
    184: (98, 127, "UNASSIGNED", "UNASSIGNED", 0.0),
    185: (12, 41, "UNASSIGNED", "UNASSIGNED", 0.0),
    186: (41, 70, "UNASSIGNED", "UNASSIGNED", 0.0),
    187: (70, 99, "UNASSIGNED", "UNASSIGNED", 0.0),
    188: (99, 128, "UNASSIGNED", "UNASSIGNED", 0.0),
    189: (13, 42, "UNASSIGNED", "UNASSIGNED", 0.0),
    190: (42, 71, "UNASSIGNED", "UNASSIGNED", 0.0),
    191: (71, 100, "UNASSIGNED", "UNASSIGNED", 0.0),
    192: (100, 129, "UNASSIGNED", "UNASSIGNED", 0.0),
    193: (14, 43, "UNASSIGNED", "UNASSIGNED", 0.0),
    194: (43, 72, "UNASSIGNED", "UNASSIGNED", 0.0),
    195: (72, 101, "UNASSIGNED", "UNASSIGNED", 0.0),
    196: (101, 130, "UNASSIGNED", "UNASSIGNED", 0.0),
    197: (15, 44, "UNASSIGNED", "UNASSIGNED", 0.0),
    198: (44, 73, "UNASSIGNED", "UNASSIGNED", 0.0),
    199: (73, 102, "UNASSIGNED", "UNASSIGNED", 0.0),
    200: (102, 131, "UNASSIGNED", "UNASSIGNED", 0.0),
    201: (16, 45, "UNASSIGNED", "UNASSIGNED", 0.0),
    202: (45, 74, "UNASSIGNED", "UNASSIGNED", 0.0),
    203: (74, 103, "UNASSIGNED", "UNASSIGNED", 0.0),
    204: (103, 132, "UNASSIGNED", "UNASSIGNED", 0.0),
    205: (17, 46, "UNASSIGNED", "UNASSIGNED", 0.0),
    206: (46, 75, "UNASSIGNED", "UNASSIGNED", 0.0),
    207: (75, 104, "UNASSIGNED", "UNASSIGNED", 0.0),
    208: (104, 133, "UNASSIGNED", "UNASSIGNED", 0.0),
    209: (18, 47, "UNASSIGNED", "UNASSIGNED", 0.0),
    210: (47, 76, "UNASSIGNED", "UNASSIGNED", 0.0),
    211: (76, 105, "UNASSIGNED", "UNASSIGNED", 0.0),
    212: (105, 134, "UNASSIGNED", "UNASSIGNED", 0.0),
    213: (19, 48, "UNASSIGNED", "UNASSIGNED", 0.0),
    214: (48, 77, "UNASSIGNED", "UNASSIGNED", 0.0),
    215: (77, 106, "UNASSIGNED", "UNASSIGNED", 0.0),
    216: (106, 135, "UNASSIGNED", "UNASSIGNED", 0.0),
    217: (20, 49, "UNASSIGNED", "UNASSIGNED", 0.0),
    218: (49, 78, "UNASSIGNED", "UNASSIGNED", 0.0),
    219: (78, 107, "UNASSIGNED", "UNASSIGNED", 0.0),
    220: (107, 136, "UNASSIGNED", "UNASSIGNED", 0.0),
    221: (21, 50, "UNASSIGNED", "UNASSIGNED", 0.0),
    222: (50, 79, "UNASSIGNED", "UNASSIGNED", 0.0),
    223: (79, 108, "UNASSIGNED", "UNASSIGNED", 0.0),
    224: (108, 137, "UNASSIGNED", "UNASSIGNED", 0.0),
    225: (22, 51, "UNASSIGNED", "UNASSIGNED", 0.0),
    226: (51, 80, "UNASSIGNED", "UNASSIGNED", 0.0),
    227: (80, 109, "UNASSIGNED", "UNASSIGNED", 0.0),
    228: (109, 138, "UNASSIGNED", "UNASSIGNED", 0.0),
    229: (23, 52, "UNASSIGNED", "UNASSIGNED", 0.0),
    230: (52, 81, "UNASSIGNED", "UNASSIGNED", 0.0),
    231: (81, 110, "UNASSIGNED", "UNASSIGNED", 0.0),
    232: (110, 139, "UNASSIGNED", "UNASSIGNED", 0.0),
    233: (24, 53, "UNASSIGNED", "UNASSIGNED", 0.0),
    234: (53, 82, "UNASSIGNED", "UNASSIGNED", 0.0),
    235: (82, 111, "UNASSIGNED", "UNASSIGNED", 0.0),
    236: (111, 140, "UNASSIGNED", "UNASSIGNED", 0.0),
    237: (25, 54, "UNASSIGNED", "UNASSIGNED", 0.0),
    238: (54, 83, "UNASSIGNED", "UNASSIGNED", 0.0),
    239: (83, 112, "UNASSIGNED", "UNASSIGNED", 0.0),
    240: (112, 141, "UNASSIGNED", "UNASSIGNED", 0.0),
    241: (26, 55, "UNASSIGNED", "UNASSIGNED", 0.0),
    242: (55, 84, "UNASSIGNED", "UNASSIGNED", 0.0),
    243: (84, 113, "UNASSIGNED", "UNASSIGNED", 0.0),
    244: (113, 142, "UNASSIGNED", "UNASSIGNED", 0.0),
    245: (27, 56, "UNASSIGNED", "UNASSIGNED", 0.0),
    246: (56, 85, "UNASSIGNED", "UNASSIGNED", 0.0),
    247: (85, 114, "UNASSIGNED", "UNASSIGNED", 0.0),
    248: (114, 143, "UNASSIGNED", "UNASSIGNED", 0.0),
    249: (28, 57, "UNASSIGNED", "UNASSIGNED", 0.0),
    250: (57, 86, "UNASSIGNED", "UNASSIGNED", 0.0),
    251: (86, 115, "UNASSIGNED", "UNASSIGNED", 0.0),
    252: (115, 144, "UNASSIGNED", "UNASSIGNED", 0.0),
    253: (29, 58, "UNASSIGNED", "UNASSIGNED", 0.0),
    254: (58, 87, "UNASSIGNED", "UNASSIGNED", 0.0),
    255: (87, 116, "UNASSIGNED", "UNASSIGNED", 0.0),
    256: (116, 145, "UNASSIGNED", "UNASSIGNED", 0.0),
    # HANGER (46)
    521: (207, 33, "UNASSIGNED", "UNASSIGNED", 0.0),
    524: (208, 34, "UNASSIGNED", "UNASSIGNED", 0.0),
    527: (209, 35, "UNASSIGNED", "UNASSIGNED", 0.0),
    530: (210, 36, "UNASSIGNED", "UNASSIGNED", 0.0),
    533: (211, 37, "UNASSIGNED", "UNASSIGNED", 0.0),
    536: (212, 38, "UNASSIGNED", "UNASSIGNED", 0.0),
    539: (213, 39, "UNASSIGNED", "UNASSIGNED", 0.0),
    542: (214, 40, "UNASSIGNED", "UNASSIGNED", 0.0),
    545: (215, 41, "UNASSIGNED", "UNASSIGNED", 0.0),
    548: (216, 42, "UNASSIGNED", "UNASSIGNED", 0.0),
    551: (217, 43, "UNASSIGNED", "UNASSIGNED", 0.0),
    554: (218, 44, "UNASSIGNED", "UNASSIGNED", 0.0),
    557: (219, 45, "UNASSIGNED", "UNASSIGNED", 0.0),
    560: (220, 46, "UNASSIGNED", "UNASSIGNED", 0.0),
    563: (221, 47, "UNASSIGNED", "UNASSIGNED", 0.0),
    566: (222, 48, "UNASSIGNED", "UNASSIGNED", 0.0),
    569: (223, 49, "UNASSIGNED", "UNASSIGNED", 0.0),
    572: (224, 50, "UNASSIGNED", "UNASSIGNED", 0.0),
    575: (225, 51, "UNASSIGNED", "UNASSIGNED", 0.0),
    578: (226, 52, "UNASSIGNED", "UNASSIGNED", 0.0),
    581: (227, 53, "UNASSIGNED", "UNASSIGNED", 0.0),
    584: (228, 54, "UNASSIGNED", "UNASSIGNED", 0.0),
    587: (229, 55, "UNASSIGNED", "UNASSIGNED", 0.0),
    663: (265, 91, "UNASSIGNED", "UNASSIGNED", 0.0),
    666: (266, 92, "UNASSIGNED", "UNASSIGNED", 0.0),
    669: (267, 93, "UNASSIGNED", "UNASSIGNED", 0.0),
    672: (268, 94, "UNASSIGNED", "UNASSIGNED", 0.0),
    675: (269, 95, "UNASSIGNED", "UNASSIGNED", 0.0),
    678: (270, 96, "UNASSIGNED", "UNASSIGNED", 0.0),
    681: (271, 97, "UNASSIGNED", "UNASSIGNED", 0.0),
    684: (272, 98, "UNASSIGNED", "UNASSIGNED", 0.0),
    687: (273, 99, "UNASSIGNED", "UNASSIGNED", 0.0),
    690: (274, 100, "UNASSIGNED", "UNASSIGNED", 0.0),
    693: (275, 101, "UNASSIGNED", "UNASSIGNED", 0.0),
    696: (276, 102, "UNASSIGNED", "UNASSIGNED", 0.0),
    699: (277, 103, "UNASSIGNED", "UNASSIGNED", 0.0),
    702: (278, 104, "UNASSIGNED", "UNASSIGNED", 0.0),
    705: (279, 105, "UNASSIGNED", "UNASSIGNED", 0.0),
    708: (280, 106, "UNASSIGNED", "UNASSIGNED", 0.0),
    711: (281, 107, "UNASSIGNED", "UNASSIGNED", 0.0),
    714: (282, 108, "UNASSIGNED", "UNASSIGNED", 0.0),
    717: (283, 109, "UNASSIGNED", "UNASSIGNED", 0.0),
    720: (284, 110, "UNASSIGNED", "UNASSIGNED", 0.0),
    723: (285, 111, "UNASSIGNED", "UNASSIGNED", 0.0),
    726: (286, 112, "UNASSIGNED", "UNASSIGNED", 0.0),
    729: (287, 113, "UNASSIGNED", "UNASSIGNED", 0.0),
    # SPANDREL_POST (12)
    512: (204, 30, "UNASSIGNED", "UNASSIGNED", 0.0),
    515: (205, 31, "UNASSIGNED", "UNASSIGNED", 0.0),
    518: (206, 32, "UNASSIGNED", "UNASSIGNED", 0.0),
    590: (230, 56, "UNASSIGNED", "UNASSIGNED", 0.0),
    593: (231, 57, "UNASSIGNED", "UNASSIGNED", 0.0),
    596: (232, 58, "UNASSIGNED", "UNASSIGNED", 0.0),
    654: (262, 88, "UNASSIGNED", "UNASSIGNED", 0.0),
    657: (263, 89, "UNASSIGNED", "UNASSIGNED", 0.0),
    660: (264, 90, "UNASSIGNED", "UNASSIGNED", 0.0),
    732: (288, 114, "UNASSIGNED", "UNASSIGNED", 0.0),
    735: (289, 115, "UNASSIGNED", "UNASSIGNED", 0.0),
    738: (290, 116, "UNASSIGNED", "UNASSIGNED", 0.0),
}

# --- Member releases (optional):  id -> (release_i, release_j) -------
# None defined in the source: connection fixity / member end releases
# are not specified, so all joints are rigid in this input.
RELEASES = {
}

# --- Supports:  node -> 6 flags (UX, UY, UZ, RX, RY, RZ); 1 = fixed --
# Source: supports.csv lists nodes 204, 232, 262, 290, restraint "TBD".
# ASSUMPTION (documented, not source data): PINNED bearings at the four
# arch springing points (two-hinged arch), coordinates:
#   node 204 = (0.0, -18.62, 16.0)
#   node 232 = (503.0, -18.62, 16.0)
#   node 262 = (0.0, 18.62, 16.0)
#   node 290 = (503.0, 18.62, 16.0)
FIXED = (1, 1, 1, 1, 1, 1)
PINNED = (1, 1, 1, 0, 0, 0)
SUPPORTS = {
    204: PINNED,
    232: PINNED,
    262: PINNED,
    290: PINNED,
}

# --- Nodal loads:  node -> (FX, FY, FZ, MX, MY, MZ), global axes -----
# No loads are defined in the source (force units are not defined).
NODAL_LOADS = {
}

# --- Uniform member loads:  list of (member, wx, wy, wz, system) -----
# Intensity per unit length of member. system = "global" or "local".
# No member loads are defined in the source.
UNIFORM_LOADS = [
]

# --- Point loads on members:  list of (member, a, Px, Py, Pz, system) --
# a = distance from node i. Forces only (no applied moments).
# No member point loads are defined in the source.
POINT_LOADS = [
]

# --- Self weight:  include member self weight as a gravity load? -----
# Disabled: material densities are unverified placeholders.
SELF_WEIGHT = False
GRAVITY = 9.80665

# --- Modal analysis:  number of modes (0 to skip) --------------------
# Disabled: modal analysis needs verified stiffness and mass.
N_MODES = 0

# =====================================================================
# SOLVER -- you should not need to edit below this line
# =====================================================================

DOF_NAMES = ("UX", "UY", "UZ", "RX", "RY", "RZ")
END_FORCE_NAMES = ("N", "Vy", "Vz", "T", "My", "Mz")


# --- Geometry ---------------------------------------------------------

def member_axes(xi, xj, beta_deg=0.0):
    """Length and the 3x3 rotation matrix R whose rows are the local
    x, y, z axes in global coordinates, so that v_local = R @ v_global."""
    d = np.asarray(xj, float) - np.asarray(xi, float)
    L = np.linalg.norm(d)
    if L == 0.0:
        raise ValueError("member has zero length")
    x = d / L
    ref = np.array([0.0, 0.0, 1.0])
    if np.linalg.norm(np.cross(ref, x)) < 1e-3:   # (nearly) vertical member
        ref = np.array([1.0, 0.0, 0.0])
    y = np.cross(ref, x)
    y /= np.linalg.norm(y)
    z = np.cross(x, y)
    if beta_deg:
        b = np.radians(beta_deg)
        y, z = y * np.cos(b) + z * np.sin(b), -y * np.sin(b) + z * np.cos(b)
    return L, np.vstack([x, y, z])


def transformation_matrix(R):
    """12x12 T with u_local = T @ u_global (R repeated four times)."""
    T = np.zeros((12, 12))
    for k in range(4):
        T[3 * k:3 * k + 3, 3 * k:3 * k + 3] = R
    return T


# --- Element matrices (local axes) -----------------------------------

def local_stiffness(E, G, A, Iy, Iz, J, L):
    """12x12 Euler-Bernoulli 3D frame stiffness matrix in local axes."""
    k = np.zeros((12, 12))
    # axial
    ea = E * A / L
    k[np.ix_([0, 6], [0, 6])] = ea * np.array([[1, -1], [-1, 1]])
    # torsion
    gj = G * J / L
    k[np.ix_([3, 9], [3, 9])] = gj * np.array([[1, -1], [-1, 1]])
    # bending in x-y plane (about z): DOFs UY1, RZ1, UY2, RZ2
    c = E * Iz / L ** 3
    k[np.ix_([1, 5, 7, 11], [1, 5, 7, 11])] = c * np.array([
        [12, 6 * L, -12, 6 * L],
        [6 * L, 4 * L * L, -6 * L, 2 * L * L],
        [-12, -6 * L, 12, -6 * L],
        [6 * L, 2 * L * L, -6 * L, 4 * L * L],
    ])
    # bending in x-z plane (about y): DOFs UZ1, RY1, UZ2, RY2
    # Coupling terms change sign because RY = -dw/dx (right-hand rule).
    c = E * Iy / L ** 3
    k[np.ix_([2, 4, 8, 10], [2, 4, 8, 10])] = c * np.array([
        [12, -6 * L, -12, -6 * L],
        [-6 * L, 4 * L * L, 6 * L, 2 * L * L],
        [-12, 6 * L, 12, 6 * L],
        [-6 * L, 2 * L * L, 6 * L, 4 * L * L],
    ])
    return k


def local_mass(rho, A, Iy, Iz, L):
    """12x12 consistent mass matrix in local axes (rotary inertia about
    the member axis uses the polar moment Iy + Iz)."""
    m = np.zeros((12, 12))
    mL = rho * A * L
    m[np.ix_([0, 6], [0, 6])] = mL / 6 * np.array([[2, 1], [1, 2]])
    ip = rho * (Iy + Iz) * L
    m[np.ix_([3, 9], [3, 9])] = ip / 6 * np.array([[2, 1], [1, 2]])
    c = mL / 420
    m[np.ix_([1, 5, 7, 11], [1, 5, 7, 11])] = c * np.array([
        [156, 22 * L, 54, -13 * L],
        [22 * L, 4 * L * L, 13 * L, -3 * L * L],
        [54, 13 * L, 156, -22 * L],
        [-13 * L, -3 * L * L, -22 * L, 4 * L * L],
    ])
    m[np.ix_([2, 4, 8, 10], [2, 4, 8, 10])] = c * np.array([
        [156, -22 * L, 54, 13 * L],
        [-22 * L, 4 * L * L, -13 * L, -3 * L * L],
        [54, -13 * L, 156, 22 * L],
        [13 * L, -3 * L * L, 22 * L, 4 * L * L],
    ])
    return m


# --- Equivalent nodal loads for member loads (local axes) ------------
# These are the fixed-end reactions with their sign reversed: the loads
# that, applied at the nodes, do the same work as the member load.

def uniform_load_vector(w, L):
    """Equivalent nodal loads for a full-span uniform load w = (wx, wy, wz)."""
    wx, wy, wz = w
    f = np.zeros(12)
    f[[0, 6]] = wx * L / 2
    f[[1, 7]] = wy * L / 2
    f[5], f[11] = wy * L ** 2 / 12, -wy * L ** 2 / 12
    f[[2, 8]] = wz * L / 2
    f[4], f[10] = -wz * L ** 2 / 12, wz * L ** 2 / 12
    return f


def point_load_vector(P, a, L):
    """Equivalent nodal loads for a concentrated force P = (Px, Py, Pz)
    at distance a from node i (cubic Hermite shape functions)."""
    if not 0.0 <= a <= L:
        raise ValueError(f"point load position {a} is outside the member (L = {L})")
    px, py, pz = P
    b = L - a
    f = np.zeros(12)
    f[0], f[6] = px * b / L, px * a / L
    n1 = b * b * (3 * a + b) / L ** 3
    n3 = a * a * (a + 3 * b) / L ** 3
    n2 = a * b * b / L ** 2
    n4 = a * a * b / L ** 2
    f[1], f[5], f[7], f[11] = py * n1, py * n2, py * n3, -py * n4
    f[2], f[4], f[8], f[10] = pz * n1, -pz * n2, pz * n3, pz * n4
    return f


# --- Member end releases (static condensation) -----------------------

def condense_releases(k, f, released):
    """Condense released local DOFs out of the element stiffness k and
    load vector f. Returns (k_c, f_c) of full 12x12 / 12 size with zero
    rows and columns at the released DOFs."""
    r = np.flatnonzero(released)
    if r.size == 0:
        return k, f
    c = np.setdiff1d(np.arange(12), r)
    krr = k[np.ix_(r,r)]
    rhs = np.column_stack((k[np.ix_(r,c)],f[r]))
    try:
        condensed = np.linalg.solve(krr,rhs)
    except np.linalg.LinAlgError:
        # Both ends can release the same rigid rotation (for example twist).
        # Eliminate the supported part and reject loads on the local mechanism.
        condensed = np.linalg.lstsq(krr,rhs,rcond=1e-12)[0]
        residual = np.max(np.abs(krr @ condensed - rhs),axis=0)
        if np.any(residual > 1e-9*np.maximum(1.,np.max(np.abs(rhs),axis=0))):
            raise ValueError("Member load excites a released local mechanism.")
    correction = k[np.ix_(c,r)] @ condensed
    kc = np.zeros_like(k)
    remainder = k[np.ix_(c,c)] - correction[:,:-1]
    noise = 1e-13 * np.maximum(np.abs(k[np.ix_(c,c)]),np.abs(correction[:,:-1]))
    kc[np.ix_(c,c)] = np.where(np.abs(remainder)<=noise,0.,remainder)
    fc = np.zeros_like(f)
    fc[c] = f[c] - correction[:,-1]
    return kc, fc


def release_mask(member_id):
    if member_id not in RELEASES:
        return np.zeros(12, bool)
    ri, rj = RELEASES[member_id]
    if len(ri) != 6 or len(rj) != 6:
        raise ValueError(f"member {member_id}: releases must be 6 characters each")
    return np.array([ch == "1" for ch in ri + rj])


# --- Model preparation -----------------------------------------------

def build_model():
    node_ids = sorted(NODES)
    index = {n: i for i, n in enumerate(node_ids)}
    members = []
    for mid in sorted(MEMBERS):
        ni, nj, sec, mat, beta = MEMBERS[mid]
        for n in (ni, nj):
            if n not in index:
                raise ValueError(f"member {mid} uses undefined node {n}")
        E, G, rho = MATERIALS[mat]
        A, Iy, Iz, J = SECTIONS[sec]
        L, R = member_axes(NODES[ni], NODES[nj], beta)
        T = transformation_matrix(R)
        dofs = np.r_[6 * index[ni]:6 * index[ni] + 6, 6 * index[nj]:6 * index[nj] + 6]
        members.append(dict(
            id=mid, ni=ni, nj=nj, L=L, R=R, T=T, dofs=dofs,
            k_local=local_stiffness(E, G, A, Iy, Iz, J, L),
            m_local=local_mass(rho, A, Iy, Iz, L),
            f_local=np.zeros(12),          # equivalent nodal loads, local
            released=release_mask(mid),
            rho=rho, A=A,
        ))
    return node_ids, index, members


def apply_member_loads(members):
    by_id = {m["id"]: m for m in members}

    def to_local(m, vec, system):
        vec = np.asarray(vec, float)
        if system == "global":
            return m["R"] @ vec
        if system == "local":
            return vec
        raise ValueError(f"load system must be 'global' or 'local', got {system!r}")

    for mid, wx, wy, wz, system in UNIFORM_LOADS:
        m = by_id[mid]
        m["f_local"] += uniform_load_vector(to_local(m, (wx, wy, wz), system), m["L"])
    for mid, a, px, py, pz, system in POINT_LOADS:
        m = by_id[mid]
        m["f_local"] += point_load_vector(to_local(m, (px, py, pz), system), a, m["L"])
    if SELF_WEIGHT:
        for m in members:
            w = m["R"] @ np.array([0.0, 0.0, -m["rho"] * m["A"] * GRAVITY])
            m["f_local"] += uniform_load_vector(w, m["L"])


def assemble(members, ndof, use_mass=False):
    """Global stiffness K (sparse), global load vector F, and optionally
    the global mass matrix M (dense, for small models)."""
    rows, cols, vals = [], [], []
    F = np.zeros(ndof)
    M = np.zeros((ndof, ndof)) if use_mass else None
    for m in members:
        k_c, f_c = condense_releases(m["k_local"], m["f_local"], m["released"])
        m["k_cond"], m["f_cond"] = k_c, f_c
        T, d = m["T"], m["dofs"]
        kg = T.T @ k_c @ T
        rows.append(np.repeat(d, 12))
        cols.append(np.tile(d, 12))
        vals.append(kg.ravel())
        F[d] += T.T @ f_c
        if use_mass:
            M[np.ix_(d, d)] += T.T @ m["m_local"] @ T
    K = coo_matrix(
        (np.concatenate(vals), (np.concatenate(rows), np.concatenate(cols))),
        shape=(ndof, ndof),
    ).tocsr()
    return K, F, M


def restrained_dofs(index):
    fixed = np.zeros(6 * len(index), bool)
    for n, flags in SUPPORTS.items():
        if len(flags) != 6:
            raise ValueError(f"support at node {n}: need 6 flags")
        fixed[6 * index[n]:6 * index[n] + 6] = np.array(flags, bool)
    return fixed


# --- Analysis --------------------------------------------------------

def linear_static(node_ids, index, members):
    ndof = 6 * len(node_ids)
    apply_member_loads(members)
    K, F, _ = assemble(members, ndof)
    for n, load in NODAL_LOADS.items():
        F[6 * index[n]:6 * index[n] + 6] += load

    fixed = restrained_dofs(index)
    free = np.flatnonzero(~fixed)
    # DOFs with no stiffness at all (e.g. a node joined only by fully
    # released members) are restrained so the system is solvable.
    diag = np.abs(K.diagonal())
    unattached = free[diag[free] == 0.0]
    if unattached.size:
        print(f"note: {unattached.size} DOF(s) have no stiffness and were restrained")
        free = np.setdiff1d(free, unattached)

    U = np.zeros(ndof)
    Kff = K[free][:, free].tocsc()
    U[free] = spsolve(Kff, F[free])
    if not np.all(np.isfinite(U)):
        raise RuntimeError("solve failed: the structure is unstable or not "
                           "adequately supported (check supports and releases)")
    # Reactions: R = K U - F at restrained DOFs
    reactions = K @ U - F
    reactions[free] = 0.0

    # Member end forces (local): f = k_c u_local - f_eq
    for m in members:
        u_local = m["T"] @ U[m["dofs"]]
        m["end_forces"] = m["k_cond"] @ u_local - m["f_cond"]
    return U, reactions, F, fixed


def modal(node_ids, index, members, n_modes):
    ndof = 6 * len(node_ids)
    K, _, M = assemble(members, ndof, use_mass=True)
    fixed = restrained_dofs(index)
    free = np.flatnonzero(~fixed)
    Kff = K.toarray()[np.ix_(free, free)]
    Mff = M[np.ix_(free, free)]
    w2, phi = eigh(Kff, Mff, subset_by_index=[0, min(n_modes, free.size) - 1])
    freqs = np.sqrt(np.clip(w2, 0.0, None)) / (2 * np.pi)
    shapes = np.zeros((ndof, len(freqs)))
    shapes[free] = phi
    return freqs, shapes


# --- Output ----------------------------------------------------------

def report(node_ids, index, members, U, reactions, F, fixed):
    line = "-" * 86
    print("\nNODAL DISPLACEMENTS (global)")
    print(line)
    print(f"{'Node':>5}" + "".join(f"{n:>13}" for n in DOF_NAMES))
    for n in node_ids:
        u = U[6 * index[n]:6 * index[n] + 6]
        print(f"{n:>5}" + "".join(f"{v:>13.4e}" for v in u))

    print("\nSUPPORT REACTIONS (global)")
    print(line)
    print(f"{'Node':>5}" + "".join(f"{n:>13}" for n in ("FX", "FY", "FZ", "MX", "MY", "MZ")))
    for n in sorted(SUPPORTS):
        r = reactions[6 * index[n]:6 * index[n] + 6]
        print(f"{n:>5}" + "".join(f"{v:>13.4e}" for v in r))

    print("\nMEMBER END FORCES (local axes, force of node on member)")
    print(line)
    print(f"{'Mem':>4}{'End':>4}" + "".join(f"{n:>13}" for n in END_FORCE_NAMES))
    for m in members:
        f = m["end_forces"]
        print(f"{m['id']:>4}{'i':>4}" + "".join(f"{v:>13.4e}" for v in f[:6]))
        print(f"{'':>4}{'j':>4}" + "".join(f"{v:>13.4e}" for v in f[6:]))

    print("\nMEMBER AXIAL FORCE (tension +)")
    print(line)
    for m in members:
        print(f"  member {m['id']:>3}:  {m['end_forces'][6]:>13.4e}")

    # Equilibrium: applied loads + reactions must sum to zero, forces and
    # moments about the origin.
    coords = np.array([NODES[n] for n in node_ids])
    total = F + reactions
    force = total.reshape(-1, 6)[:, :3].sum(axis=0)
    moment = (total.reshape(-1, 6)[:, 3:].sum(axis=0)
              + np.cross(coords, total.reshape(-1, 6)[:, :3]).sum(axis=0))
    scale = max(np.abs(F).max(), 1.0)
    ok = max(np.abs(force).max(), np.abs(moment).max()) < 1e-6 * scale * max(1.0, np.abs(coords).max())
    print("\nEQUILIBRIUM CHECK (loads + reactions)")
    print(line)
    print(f"  sum F = {force}")
    print(f"  sum M = {moment}")
    print(f"  {'OK' if ok else 'NOT SATISFIED -- check the model'}")


def main():
    node_ids, index, members = build_model()
    print(f"Model: {len(node_ids)} nodes, {len(members)} members, "
          f"{6 * len(node_ids)} DOF")

    U, reactions, F, fixed = linear_static(node_ids, index, members)
    report(node_ids, index, members, U, reactions, F, fixed)

    if N_MODES > 0:
        freqs, shapes = modal(node_ids, index, members, N_MODES)
        print("\nMODAL ANALYSIS (consistent mass, member mass only)")
        print("-" * 86)
        print(f"{'Mode':>5}{'Freq (Hz)':>14}{'Period (s)':>14}")
        for i, f in enumerate(freqs, 1):
            period = 1.0 / f if f > 0 else float("inf")
            print(f"{i:>5}{f:>14.4f}{period:>14.4f}")


if __name__ == "__main__":
    main()
