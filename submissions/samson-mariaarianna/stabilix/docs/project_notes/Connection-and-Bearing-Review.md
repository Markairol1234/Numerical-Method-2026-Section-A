# Bridge connection and bearing review

## Audited analytical model

The dashboard model has 319 joints and 852 3D frame members. All 1,704 default member ends have continuous rotational connections to their analytical joints. No default member is assigned as an axial bar or a tension-only element. The audit identifies moment-transfer capability at every end. The actual moment depends on the applied load case.

The frame solver resolves member actions in the local axes. Local x runs from i to j, and the member roll angle rotates local y and z. Member-end releases are condensed before assembly. Independently, support flags restrain global nodal degrees of freedom. The pin-ended behavior preset releases local Rx, Ry and Rz at both member ends while retaining local translations. A pin-ended frame can still carry transverse member loads through shear and can develop bending inside the span.

The current bridge solved its self-weight case and passed solver equilibrium. An isolated copy with all members set to pin-ended had free vertical translations at joints 59–66, among others. Preflight also found a near-zero stiffness mode involving vertical motion around joints 27–29 and 172–174. The trial was discarded. This evidence supports reviewing the actual framing load paths and member-end assignments individually.

## Modeled support locations

The geometry source marks four conceptual support locations. The default dashboard restrains UX, UY and UZ at each and leaves RX, RY and RZ free. The global X axis follows the span, global Y is transverse, and global Z is vertical.

| Joint | Global X, Y, Z (m) | Incident analytical members |
| --- | --- | --- |
| 204 | 0.000, −18.620, 16.000 | 455, 511, 512, 513, 739, 740 |
| 232 | 503.000, −18.620, 16.000 | 482, 594, 595, 596, 851 |
| 262 | 0.000, +18.620, 16.000 | 597, 653, 654, 655, 739 |
| 290 | 503.000, +18.620, 16.000 | 624, 736, 737, 738, 848, 851 |

## Bearing concepts for review

These are candidate analytical roles for a three-position study. Their assignment to actual joints and the disposition of the fourth modeled support require confirmation and a stability check.

| Candidate role | Restrained global DOFs | Free global DOFs |
| --- | --- | --- |
| Translation-fixed bearing | UX, UY, UZ | RX, RY, RZ |
| Longitudinally guided bearing | UY, UZ | UX, RX, RY, RZ |
| Free expansion bearing | UZ | UX, UY, RX, RY, RZ |

The guided role assumes longitudinal travel is along global X. The expansion role assumes that other restraints provide the necessary lateral load path. Bearing travel, uplift behavior, rotation limits and load capacities need project data. The arrangement has been tested on a separate three-support benchmark, and application to the bridge requires a new analysis.

## Implementation limits

The tension-only formulation is a straight, small-displacement axial bar with a load-specific active set. It has zero stiffness and zero force while slack. Member distributed and point loads, including automatic member self-weight on these bars, require review and conversion to appropriate explicit nodal loads before solving. Cable sag, prestressed modal analysis, compression-only behavior and buckling capacity require separate formulations or verified design checks. Bearing blocks and pin spheres communicate the analytical idealization and carry no fabrication dimensions.
