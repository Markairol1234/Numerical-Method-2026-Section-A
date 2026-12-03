"""Report figures drawn from the analysis snapshot, independent of viewport state."""
import numpy as np

from core.dashboard_load_analysis import member_force_profile
from rendering.result_palette import action,color
from rendering.bridge_displacement_geometry import moment_arrow


def pair(points):
    return " ".join(f"{x:.2f},{y:.2f}" for x,y in points)


def svg(items):
    return ('<svg xmlns="http://www.w3.org/2000/svg" width="700" height="260" viewBox="0 0 700 260">'
            '<rect width="700" height="260" fill="#f1f6fa"/>'+"".join(items)+"</svg>")


def line(points,color,width=1.5):
    return f'<polyline points="{pair(points)}" fill="none" stroke="{color}" stroke-width="{width}"/>'


def structure_figures(audit):
    coords = audit.coords
    if not coords or not audit.model.members:
        return
    result = audit.result
    axes = np.array([[.9,-.55,0],[-.2,-.28,-.95]])
    points = np.array([axes @ value for value in coords.values()])
    center = (points.max(axis=0)+points.min(axis=0))/2
    scale = min((640,200)/np.maximum(np.ptp(points,axis=0),1e-6))

    def projected(position):
        return (axes@position-center)*scale+(350,130)

    members = [(m.node_i,m.node_j) for m in audit.model.members.values()]
    frame = [line((projected(coords[i]),projected(coords[j])),"#163755",1.2) for i,j in members]
    support = [f'<rect x="{x-3:.2f}" y="{y-3:.2f}" width="6" height="6" fill="#007a78"/>'
               for x,y in (projected(coords[nid]) for nid in audit.reactions)]
    yield "Isometric analytical frame. Teal markers identify restrained joints.", svg(frame+support)
    distributed = audit.distributed()
    actions = audit.applied + distributed
    peak = max((np.linalg.norm(action.force) for action in actions),default=0)
    if peak or any(np.any(a.moment) for a in actions):
        arrows = []
        for action in actions:
            x,y = end = projected(action.where)
            vector = (axes @ action.force)*29/peak if peak else np.zeros(2)
            if np.any(action.moment):
                parts = moment_arrow(action.where,action.moment,18/scale)
                arrows.extend(line((projected(a),projected(b)),color("couple")) for a,b in zip(parts[::2],parts[1::2]))
            if np.linalg.norm(vector)<.3:
                continue
            wing = vector / np.linalg.norm(vector) * min(4,np.linalg.norm(vector)*.5)
            normal = np.array((-wing[1],wing[0]))*.6
            ink = color("distributed" if any(action is item for item in distributed) else "point")
            arrows.append(line((end-vector,end),ink))
            arrows.append(line((end-wing+normal,end,end-wing-normal),ink))
        yield ("Applied force resultants at joints, point-load positions and line-load centroids. "
               f"Concentrated ({color('point')}), distributed ({color('distributed')}) and couple ({color('couple')}) symbols. Force arrows share a scale."), svg(frame+support+arrows)
    reactions = []
    force_peak = max((np.linalg.norm(axes @ a.force) for a in audit.supports),default=0.)
    moment_peak = max((np.linalg.norm(a.moment) for a in audit.supports),default=0.)
    for entry in audit.supports:
        origin = projected(entry.where)
        if force_peak:
            delta = 29*(axes @ entry.force)/force_peak
            length = np.linalg.norm(delta)
            if length>1e-9:
                tangent = delta/length*min(4,length*.4)
                wing = np.array((-tangent[1],tangent[0]))*.6
                end = origin+delta
                reactions.extend((line((origin,end),color("reaction")),
                                  line((end-tangent+wing,end,end-tangent-wing),color("reaction"))))
        if moment_peak and np.any(entry.moment):
            length = 22*np.linalg.norm(entry.moment)/(scale*moment_peak)
            points = moment_arrow(entry.where,entry.moment,length)
            reactions.extend(line((projected(a),projected(b)),color("reaction_moment"))
                             for a,b in zip(points[::2],points[1::2]))
    if reactions:
        yield (f"Support forces ({color('reaction')}, kN) and moments ({color('reaction_moment')}, kN?m). "
               "Arrow directions follow signed global reactions. Force and moment scales are separate."), svg(frame+support+reactions)
    offsets = {nid:result.U[6*index:6*index+3] for nid,index in result.index.items()}
    max_offset = max((np.linalg.norm(axes @ u) for u in offsets.values()),default=0)
    amplification = min(1e6,20/(max_offset*scale)) if max_offset else 1.
    displaced = {nid:coords[nid]+amplification*offsets.get(nid,np.zeros(3)) for nid in coords}
    shape = [line((projected(displaced[i]),projected(displaced[j])),color("deformation"),1.2) for i,j in members]
    yield (f"Undeformed frame (navy) and displaced joint chords ({color('deformation')}), display scale ×{amplification:.3f}. "
           "Joint translations and reference-level movements in the tables are physical values."), svg(frame+shape)


def member_figures(audit, governing):
    # Use the same internal cut recovery as the member-diagram workspace.
    members = {member["id"]:member for member in audit.result.members}
    for name,index in (("N",0),("Vy",1),("Vz",2),("T",3),("My",4),("Mz",5)):
        if name not in governing:
            continue
        mid = int(governing[name][4].split()[-1])
        member = members[mid]
        segments = member_force_profile(audit.model,audit.result,mid,member=member,
                                        subdivisions=16,include_zeros=True)
        peak = max(float(np.max(np.abs(v[:,index]))) for _,v in segments)
        if not peak:
            continue
        plot = [line(((40,130),(660,130)),"#4c667c")]
        previous = None
        for stations,values in segments:
            points = np.c_[40+620*stations/member["L"],130-88*values[:,index]/peak]
            if previous is not None:
                plot.append(line((previous,points[0]),color(action(index))))
            plot.append(line(points,color(action(index)),2.2))
            previous = points[-1]
        unit = "kN" if index<3 else "kN·m"
        yield (f"{name}, governing member {mid}. Local x ranges from 0.000 to {member['L']:.3f} m. "
               f"Vertical plot scale ±{peak/1000:.3f} {unit}."), svg(plot)
