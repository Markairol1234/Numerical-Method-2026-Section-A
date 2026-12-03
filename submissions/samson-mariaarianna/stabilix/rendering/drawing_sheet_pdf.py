"""Qt vector painter shared by the on-screen preview and drawing PDF."""
from dataclasses import dataclass
from math import ceil, floor, log10
from pathlib import Path
from tempfile import NamedTemporaryFile

import numpy as np

from rendering.result_palette import action,color
from rendering.bridge_displacement_geometry import moment_arrow
from PyQt6.QtCore import QLineF, QMarginsF, QPointF, QRectF, Qt
from PyQt6.QtGui import QColor, QFont, QPageLayout, QPageSize, QPainter, QPdfWriter, QPen, QPolygonF

from core.calculation_report import load_label
from core.drawing_sheets import NOTICE

NAVY = "#173951"
TEAL = "#087e86"
GRAY = "#627b8d"
FAINT = "#b7cbd6"
RED = "#a52d46"
WHITE = "#ffffff"
LEFT = Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
CENTER = Qt.AlignmentFlag.AlignCenter
RIGHT = Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter


@dataclass(frozen=True)
class Paper:
    size: str = "A3"
    landscape: bool = True
    scale: str = "Standard"
    denominator: float = 100
    precision: int = 3
    labels: bool = True
    grid: bool = True
    dimension: bool = True

    def layout(self):
        size = QPageSize(getattr(QPageSize.PageSizeId,self.size))
        orientation = QPageLayout.Orientation.Landscape if self.landscape else QPageLayout.Orientation.Portrait
        return QPageLayout(size,orientation,QMarginsF(),QPageLayout.Unit.Millimeter)

    def dimensions(self):
        rect = self.layout().fullRect(QPageLayout.Unit.Millimeter)
        return rect.width(),rect.height()


def plot_area(paper, sheet):
    w,h = paper.dimensions()
    return QRectF(29,43,w-58,h-103)


def sheet_scale(paper, sheet):
    rect = plot_area(paper,sheet)
    lo,hi = sheet.view.bounds()
    span = hi-lo
    needed = max(1.,*tuple(span*1000/[rect.width(),rect.height()]))
    if not sheet.view.axes:
        return needed, "NTS · isometric reference"
    if paper.scale == "Custom":
        if paper.denominator < needed - 1e-10:
            raise ValueError(f"{sheet.number} requires at least 1:{needed:.3f} to fit {paper.size}.")
        return paper.denominator, "1:"+f"{paper.denominator:.3f}".rstrip("0").rstrip(".")
    if paper.scale == "Fit":
        # Round the denominator upwards, and use exactly the number printed.
        denominator = ceil(needed*1000)/1000
        return denominator, f"1:{denominator:g}" if denominator == 1 else f"1:{denominator:.3f}"
    base = 10**floor(log10(needed))
    denominator = next(base*n for n in (1,2,2.5,5,10) if base*n>=needed-1e-10)
    return denominator,f"1:{denominator:g}"


class Draw:
    def __init__(self,painter):
        self.p = painter

    def pen(self,color= NAVY,width=.26,dash=False):
        self.p.setPen(QPen(QColor(color),width,Qt.PenStyle.DashLine if dash else Qt.PenStyle.SolidLine))
        self.p.setBrush(Qt.BrushStyle.NoBrush)

    def line(self,a,b,color=NAVY,width=.26,dash=False):
        self.pen(color,width,dash)
        self.p.drawLine(QLineF(*a,*b))

    def polygon(self,points,color=NAVY,width=.26):
        self.pen(color,width)
        self.p.drawPolyline(QPolygonF([QPointF(*point) for point in points]))

    def box(self,x,y,w,h,color=FAINT,fill=None):
        self.pen(color,.22)
        if fill:
            self.p.setBrush(QColor(fill))
        self.p.drawRect(QRectF(x,y,w,h))

    def text(self,x,y,w,h,text,size=2.5,color=NAVY,flags=LEFT,bold=False):
        self.pen(color,.2)
        font = QFont("Arial")
        font.setPixelSize(max(1,round(size*10)))
        font.setBold(bold)
        self.p.setFont(font)
        self.p.save()
        self.p.translate(x,y)
        self.p.scale(.1,.1)
        self.p.drawText(QRectF(0,0,w*10,h*10),int(flags),str(text))
        self.p.restore()

    def circle(self,x,y,r,color=TEAL,fill=None):
        self.pen(color,.25)
        if fill:
            self.p.setBrush(QColor(fill))
        self.p.drawEllipse(QPointF(x,y),r,r)

    def arrow(self,a,b,color=RED):
        v = b-a
        length = np.linalg.norm(v)
        if length < .2:
            return
        direction = v/length * min(2,length*.4)
        side = np.array((-direction[1],direction[0]))*.48
        self.line(a,b,color,.35)
        self.polygon((b-direction+side,b,b-direction-side),color,.35)


def title_block(d,paper,package,sheet,scale):
    w,h = paper.dimensions()
    project = package.project
    wrap = LEFT | Qt.TextFlag.TextWordWrap
    d.box(7,7,w-14,h-14,FAINT)
    d.text(12,11,w-24,9,sheet.title,5,NAVY,LEFT,True)
    d.text(12,22,w-24,6,NOTICE,2.8,RED,LEFT,True)
    grid = "Global axes · drawing grids " + ("shown where defined" if any(package.grids.values()) else "undefined")
    d.text(12,29,w-24,5,grid,2.5,GRAY)
    y = h-42
    d.box(7,y,w-14,35,FAINT,"#f1f6f9")
    info = 0.66*(w-14)
    d.line((7+info,y),(7+info,h-7),FAINT)
    d.text(12,y+2,info-9,6,project.get("name") or "Project name not specified",3.2,NAVY,LEFT,True)
    d.text(12,y+8,info-9,5,
           f"{project.get('model') or 'Analytical structural model'} · Project ID {project.get('id') or 'not specified'}",2.4)
    d.text(12,y+13,info-9,5,f"Model revision {package.model.revision} · Drawing revision {project.get('drawing_revision') or 'not specified'}",2.4)
    d.text(12,y+18,info-9,5,f"Model fingerprint {package.stamp}",2.1,GRAY)
    roles = " · ".join(f"{label} {project.get(key) or '—'}" for key,label in
                       (("prepared_by","Prepared"),("checked_by","Checked"),("approved_by","Approved")))
    d.text(12,y+23,info-9,5,roles,2.3)
    d.text(12,y+28,info-9,5,f"Issued {package.generated}",2.3,GRAY)
    start = 12+info
    d.text(start,y+2,w-start-11,7,
           f"{sheet.number}  |  {int(sheet.number.split("-")[-1])} of {len(package.sheets)}",3.8,TEAL,LEFT,True)
    d.text(start,y+11,w-start-11,5,f"Scale {scale} · Units m",2.8,NAVY)
    d.text(start,y+17,w-start-11,7,
           f"Drawing package {package.id}",2.2,GRAY,wrap)
    if sheet.overlay is not None and package.run:
        d.text(start,y+24,w-start-10,10,
               f"{load_label(package.run.selection)} · {package.analysis_status}\nRun {package.run.id}",2.1,GRAY,wrap)
    else:
        d.text(start,y+25,w-start-10,5,f"Analysis: {package.analysis_status}",2.3,GRAY)
    if sheet.number=="S-01":
        if package.run:
            d.text(12,35,w-24,5,f"Analysis {package.run.id} · solver SHA-256 {package.run.solver}",2.15,GRAY)
    return y


def format_value(value,precision):
    if value is None or value=="":
        return "—"
    if isinstance(value,(float,np.floating)):
        return f"{value:.{precision}f}"
    return str(value)


def paint_rows(d,paper,sheet,foot):
    w,_ = paper.dimensions()
    y = 47
    width = w-24
    bounds = np.r_[0,np.cumsum(sheet.widths)]
    bounds = 12 + bounds*width/bounds[-1]
    height = min(9,(foot-21-y)/(len(sheet.rows)+1))
    for j,row in enumerate((sheet.columns,*sheet.rows)):
        for i,value in enumerate(row):
            x = bounds[i]
            span = bounds[i+1]-x
            d.box(x,y,span,height,FAINT,"#e7f4f6" if j==0 else ("#f5f8fa" if j%2==0 else WHITE))
            d.text(x+1,y+.3,span-2,height-.6,format_value(value,paper.precision),2.35,NAVY,
                   LEFT | Qt.TextFlag.TextWordWrap,j==0)
        y += height


def paint_dimensions(d,paper,view,transform,grids,lo,hi):
    # Labels follow the model reference grid; dimension rows are independently
    # culled at paper scale so tiny adjacent bays never overwrite their neighbors.
    a,b = transform(lo),transform(hi)
    root = (a[1]+6,a[0]-7)
    for dim, axis in enumerate(view.axes):
        minimum,maximum = lo[dim],hi[dim]
        if maximum-minimum < 1e-9:
            continue
        span = [(minimum,""),(maximum,"")]
        values = grids.get(axis,())
        if paper.grid and values:
            span.extend((p,str(name)) for name,p in values if minimum+1e-6<p<maximum-1e-6)
        span.sort()
        positions = [(point,transform((point,0))[0] if dim==0 else transform((0,point))[1])
                     for point,_ in span]
        groups = [positions]
        if len(positions)>2:
            groups.append([positions[0],positions[-1]])
        for g,group in enumerate(groups):
            offset = root[dim] + (g*6 if dim==0 else -g*7)
            anchor = a[1] if dim==0 else a[0]
            for model_pos,page in group:
                if dim==0:
                    d.line((page,anchor+1),(page,offset+1.5),FAINT,.16)
                    d.line((page-.85,offset+.85),(page+.85,offset-.85),GRAY,.24)
                else:
                    d.line((anchor-1,page),(offset-1.5,page),FAINT,.16)
                    d.line((offset-.85,page+.85),(offset+.85,page-.85),GRAY,.24)
            for (m0,p0),(m1,p1) in zip(group,group[1:]):
                value = f"{m1-m0:.{paper.precision}f}"
                if dim==0:
                    d.line((p0,offset),(p1,offset),GRAY,.19)
                    if abs(p1-p0)>18 or len(group)==2:
                        d.text((p0+p1)/2-11,offset-4.2,22,4,value,2.35,GRAY,CENTER)
                else:
                    d.line((offset,p0),(offset,p1),GRAY,.19)
                    if abs(p1-p0)>6 or len(group)==2:
                        d.text(max(8,offset-21),(p0+p1)/2-2,min(19,offset-9),4,value,2.35,GRAY,RIGHT)


def paint_grid(d,paper,package,view,transform,lo,hi):
    if not view.axes:
        return
    for dim,axis in enumerate(view.axes):
        if axis==2:
            last = float("inf")
            for z,name in sorted(package.levels.items()):
                if lo[1]-1e-6<=z<=hi[1]+1e-6:
                    x,y = transform((hi[0],z))
                    if abs(last-y)<4.8:
                        continue
                    d.line(transform((lo[0],z)),(x+4,y),FAINT,.14,True)
                    d.line((x+1,y),(x+4,y),TEAL,.28)
                    d.text(x+4.5,y-2,22,4,f"{z:+.{paper.precision}f} m",2.25,TEAL)
                    last = y
            continue
        if not paper.grid:
            continue
        previous = float("inf")
        for label,c in package.grids[axis]:
            if not lo[dim]-1e-6 <= c <= hi[dim]+1e-6:
                continue
            top = np.array(hi,copy=True)
            bottom = np.array(lo,copy=True)
            top[dim] = bottom[dim] = c
            start,end = transform(top),transform(bottom)
            if dim==0:
                x,y = start + (0,-6)
                tick = x
            else:
                x,y = start + (7,0)
                tick = y
            d.line((x,y),end,FAINT,.20,True)
            if abs(tick-previous)>=8:
                d.circle(x,y,3,TEAL,WHITE)
                d.text(x-4,y-2.2,8,4.4,label,2.3,TEAL,CENTER,True)
                previous = tick


def paint_cuts(d,view,transform,lo,hi):
    for ident,number,axis,station in view.cuts:
        first = np.array(lo)
        second = np.array(hi)
        first[axis]=second[axis]=station
        a,b = transform(first),transform(second)
        if axis==0:
            b = b+(0,-12)
            start = b+(3,-2)
        else:
            b = b+(16,0)
            start = b+(-2,-5)
        d.line(a,b,TEAL,.38,True)
        d.circle(*b,1.3,TEAL,WHITE)
        d.text(*start,29,5,f"{ident} / {number}",2.7,TEAL,LEFT,True)


def paint_support(d,x,y,flags):
    if all(flags):
        d.line((x-2.7,y+2.5),(x+2.7,y+2.5),TEAL,.38)
        d.line((x,y),(x,y+2.5),TEAL,.38)
        for i in (-2,-.5,1):
            d.line((x+i,y+2.5),(x+i-1,y+4),TEAL,.25)
    else:
        d.polygon(((x,y),(x-2,y+3),(x+2,y+3),(x,y)),TEAL,.38)


def paint_model(d,paper,package,sheet,tags,transform):
    view = sheet.view
    xy = {nid:transform(view.project(p)) for nid,p in view.nodes.items()}
    model = package.model
    simplified = sheet.overlay is not None
    used = []
    plot = plot_area(paper,sheet)
    allowed = plot.adjusted(-5,-3,5,3)

    def annotate(mid,x,y):
        text = f"{mid} / {tags[mid]}"
        w = max(15,len(text)*1.32)
        for sy in (-4.4,1.2,-7,3.8):
            rect = QRectF(x-w/2,y+sy,w,3.3)
            if allowed.contains(rect) and not any(rect.intersects(other) for other in used):
                d.text(rect.x(),rect.y(),rect.width(),rect.height(),text,2.3,NAVY,CENTER)
                used.append(rect)
                break

    for mid in view.members:
        member = model.members[mid]
        a,b = (xy[n] for n in (member.node_i,member.node_j))
        brace = any(part in member.group for part in ("BRACE","DIAGONAL","LATERAL"))
        color = FAINT if simplified else GRAY if brace else NAVY
        if np.linalg.norm(a-b)<.15:
            d.circle(*a,.75,color)
        else:
            d.line(a,b,color,.27 if brace or simplified else .43,brace and not simplified)
        if paper.labels and not simplified:
            annotate(mid,*((a+b)/2))
    for nid,(x,y) in xy.items():
        if nid in view.supports:
            paint_support(d,x,y,view.supports[nid])
        elif not simplified:
            d.circle(x,y,.55,TEAL,WHITE if len(xy)<100 else TEAL)
        if paper.labels and len(xy)<25 and not simplified:
            d.text(x+1,y-2.6,12,3,str(nid),1.9,GRAY)
    for mid,world in view.crossings:
        x,y = transform(view.project(world))
        d.line((x-1.5,y-1.5),(x+1.5,y+1.5),TEAL,.3,True)
        d.line((x-1.5,y+1.5),(x+1.5,y-1.5),TEAL,.3,True)
        if paper.labels:
            annotate(mid,x,y)
    return xy


def paint_overlay(d,paper,package,sheet,transform,xy,denominator):
    view = sheet.view
    if sheet.kind in ("loads","reactions"):
        vectors = [(xyz,view.project(force),force,moment,label) for xyz,force,moment,label in sheet.overlay]
        peak = max((np.linalg.norm(proj) for _,proj,*_ in vectors),default=0)
        for xyz,projection,force,moment,label in vectors:
            pos = transform(view.project(xyz))
            ink = color("reaction" if sheet.kind=="reactions" else "distributed" if label.startswith("Member") and "point" not in label.lower() else "point")
            if peak:
                delta = 13*np.array((projection[0],-projection[1]))/peak
                d.arrow(pos,pos+delta,ink) if sheet.kind=="reactions" else d.arrow(pos-delta,pos,ink)
            if np.any(moment):
                ink = color("reaction_moment" if sheet.kind=="reactions" else "couple")
                points = moment_arrow(xyz,moment,denominator*.009)
                for a,b in zip(points[::2],points[1::2]):
                    d.line(transform(view.project(a)),transform(view.project(b)),ink,.35)
            if paper.labels and len(vectors)<=16:
                fx,fy,fz = np.asarray(force)/1000
                mx,my,mz = np.asarray(moment)/1000
                reading = f"{label}  F({fx:.3f}, {fy:.3f}, {fz:.3f}) kN"
                if np.any(moment):
                    reading += f" · M({mx:.3f}, {my:.3f}, {mz:.3f}) kN·m"
                d.text(pos[0]+2,pos[1]-4,120,4,reading,2.2,ink)
        legend = (f"Reaction force {color('reaction')} ? moments {color('reaction_moment')}" if sheet.kind=="reactions" else
                  f"Point {color('point')} ? distributed {color('distributed')} ? couples {color('couple')}")
        return f"{legend} ? max projected force {peak/1000:.3f} kN at 13 mm."
    if sheet.kind=="forces":
        column,profiles = sheet.overlay
        ink = color(action(column))
        peak = max((np.max(np.abs(values[:,column])) for _,pieces in profiles for _,values in pieces),default=0)
        for mid,pieces in profiles:
            member = package.model.members[mid]
            a,b = (xy[n] for n in (member.node_i,member.node_j))
            delta = b-a
            view_length = np.linalg.norm(delta)
            if view_length < .1 or not peak:
                continue
            perpendicular = np.array((delta[1],-delta[0]))/view_length
            length = np.linalg.norm(view.nodes[member.node_j]-view.nodes[member.node_i])
            previous = None
            for x,values in pieces:
                baseline = a+x[:,None]/length*delta
                points = baseline + values[:,column,None]/peak*10*perpendicular
                if previous is not None:
                    d.line(previous,points[0],ink,.24)
                d.polygon(points,ink,.32)
                if previous is None:
                    d.line(baseline[0],points[0],ink,.2)
                previous = points[-1]
            if previous is not None:
                d.line(previous,b,ink,.20)
        unit = "kN" if column < 3 else "kN·m"
        return f"Signed ordinates ({ink}) · ±{peak/1000:.3f} {unit} at 10 mm. Members parallel to sight line have no visible length."
    translations = sheet.overlay
    peak = max((np.linalg.norm(view.project(u)) for u in translations.values()),default=0)
    scale = min(1e6,10*denominator/(1000*peak)) if peak else 1.
    moved = {n:transform(view.project(p+scale*translations.get(n,np.zeros(3)))) for n,p in view.nodes.items()}
    for mid in view.members:
        member = package.model.members[mid]
        d.line(moved[member.node_i],moved[member.node_j],color("deformation"),.36)
    reading = ""
    if translations:
        nid,u = max(translations.items(),key=lambda item:np.linalg.norm(item[1]))
        if nid in moved:
            d.arrow(xy[nid],moved[nid],color("deformation"))
        reading = f" Peak joint {nid} global U = ({u[0]:.3e}, {u[1]:.3e}, {u[2]:.3e}) m."
    return f"Displaced chords ({color('deformation')}) · visual magnification ×{scale:.3f}.{reading}"


def paint_sheet(painter,paper,package,sheet,tags):
    d = Draw(painter)
    w,h = paper.dimensions()
    d.box(0,0,w,h,WHITE,WHITE)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    denom,scale = sheet_scale(paper,sheet) if sheet.view else (1,"NTS · schedule")
    foot = title_block(d,paper,package,sheet,scale)
    overlay_note = ""
    if sheet.view:
        rect = plot_area(paper,sheet)
        lo,hi = sheet.view.bounds()
        midpoint = (lo+hi)/2
        center = rect.center()

        def transform(point):
            return (np.asarray(point)-midpoint)*np.array((1000/denom,-1000/denom))+(center.x(),center.y())

        paint_grid(d,paper,package,sheet.view,transform,lo,hi)
        if paper.dimension and sheet.view.axes:
            paint_dimensions(d,paper,sheet.view,transform,package.grids,lo,hi)
        paint_cuts(d,sheet.view,transform,lo,hi)
        xy = paint_model(d,paper,package,sheet,tags,transform)
        if sheet.overlay is not None:
            painter.save()
            painter.setClipRect(QRectF(8,37,w-16,foot-55))
            overlay_note = paint_overlay(d,paper,package,sheet,transform,xy,denom)
            painter.restore()
        elif sheet.view.axes:
            overlay_note = "Continuous: primary linework · dashed: bracing or grid/cuts · dot: modeled joint · teal support symbol: see restraint schedule."
    else:
        paint_rows(d,paper,sheet,foot)
    if paper.labels and sheet.view and sheet.overlay is None and sheet.view.axes:
        overlay_note += " Member labels show ID / section tag. See the member schedule for all members."
    note = " ".join(filter(None,(sheet.note,overlay_note)))
    if note:
        d.text(12,foot-18,w-24,16,note,2.45,GRAY,LEFT | Qt.TextFlag.TextWordWrap)


def export_pdf(path,paper,package,sheets,tags):
    for sheet in sheets:
        if sheet.view:
            sheet_scale(paper,sheet)
    path = Path(path)
    with NamedTemporaryFile(dir=path.parent,suffix=".pdf",delete=False) as stream:
        temp = Path(stream.name)
    try:
        writer = QPdfWriter(str(temp))
        writer.setPageLayout(paper.layout())
        writer.setResolution(254)  # Exactly ten device units per printed millimetre.
        writer.setTitle(f"Coordinated Drawing Sheets | {package.id}")
        writer.setCreator("Bridge Dashboard 1.1")
        p = QPainter(writer)
        if not p.isActive():
            raise OSError("Could not open the vector PDF.")
        try:
            for i,sheet in enumerate(sheets):
                if i and not writer.newPage():
                    raise OSError("Could not add a drawing sheet.")
                p.save()
                try:
                    p.scale(10,10)
                    paint_sheet(p,paper,package,sheet,tags)
                finally:
                    p.restore()
        finally:
            p.end()
        del writer
        temp.replace(path)
    finally:
        temp.unlink(missing_ok=True)
