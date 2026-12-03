"""Link poster assets to the bridge dashboard's existing source workspaces."""
from base64 import b64encode
from copy import deepcopy
from hashlib import sha256

import numpy as np

from PyQt6.QtCore import QByteArray,QBuffer,QIODevice,QRect,QSize
from PyQt6.QtGui import QImage,QPainter
from PyQt6.QtSvg import QSvgGenerator
from PyQt6.QtWidgets import QApplication

from core.calculation_report import Report,UNITS,current_record,static_sections,timestamp
from core.drawing_sheets import build_package
from core.model_checks import fingerprint
from core.structural_model import StructuralModel
from rendering.calculation_report_figures import member_figures,structure_figures
from rendering.drawing_sheet_pdf import Paper,paint_sheet,plot_area,sheet_scale


def svg_sheet(package,sheet,tags):
    paper = Paper()
    width,height = map(int,paper.dimensions())
    raw = QByteArray()
    device = QBuffer(raw)
    device.open(QIODevice.OpenModeFlag.WriteOnly)
    svg = QSvgGenerator()
    svg.setOutputDevice(device)
    # Keep the coordinated plotting region and its annotations. The poster
    # supplies its own provenance caption, leaving the sheet title block out.
    bounds = plot_area(paper,sheet)
    lo,hi = sheet.view.bounds()
    denominator,_ = sheet_scale(paper,sheet)
    center = bounds.center()
    span = (hi-lo)*1000/denominator
    left = max(7.,center.x()-span[0]/2-29)
    top = max(35.,center.y()-span[1]/2-16)
    right = min(width-7.,center.x()+span[0]/2+33)
    bottom = min(height-43.,center.y()+span[1]/2+18)
    svg.setSize(QSize(round((right-left)*3),round((bottom-top)*3)))
    svg.setViewBox(QRect(round(left*3),round(top*3),round((right-left)*3),round((bottom-top)*3)))
    painter = QPainter(svg)
    painter.scale(3,3)
    paint_sheet(painter,paper,package,sheet,tags)
    painter.end()
    return bytes(raw)


class PosterSources:
    def __init__(self,window):
        self.window = window
        self.drawing_key = None
        self.drawings = None
        self.figure_key = None
        self.figures = None

    def source(self,key=None):
        w = self.window
        model = w.model
        metadata = model.project_metadata
        return dict(project_id=metadata.get("id"),project_path=getattr(w,"project_path",None),
                    model_revision=model.revision,fingerprint=fingerprint(model,"poster"),
                    generated=timestamp(),selection=list(key) if key else None)

    def accepted(self,key):
        panel = self.window.load_assignment
        run = panel.report_runs.get(key)
        rec = current_record(self.window.model,key,run,panel.result_sets.get(key),panel.result_stamps.get(key))
        return (run,rec) if rec and hasattr(rec[0],"end_forces") else (None,None)

    def stale(self,element,selected,source=None):
        old = element.source
        if not old.get("live"):
            return False
        source = source or self.source()
        if any(old.get(k)!=source[k] for k in ("project_id","project_path","fingerprint","model_revision")):
            return True
        if old.get("option")=="Loads + Method" and old.get("selection")!=(list(selected) if selected else None):
            return True
        if old.get("validation_digest") and old["validation_digest"]!=self.validation_digest():
            return True
        if old.get("run_id"):
            run,_ = self.accepted(selected)
            return not run or run.id!=old["run_id"]
        return False

    def sheets(self,stamp):
        w = self.window
        grids = w.drawing_sheets.parse_axes(w.drawing_sheets.grid_text)
        key = (stamp,w.model.revision,repr(grids),getattr(w,"project_path",None))
        if self.drawing_key != key:
            snapshot = StructuralModel.from_dict(deepcopy(w.model.to_dict()))
            snapshot.revision = w.model.revision
            self.drawings = build_package(snapshot,w.model.project_metadata,grids,None,None,"Model only")
            self.drawing_key = key
        return self.drawings

    def capture_renders(self,requested):
        w = self.window
        workspace = getattr(w,"workspace",None)
        solid = getattr(workspace,"solid_bridge",None)
        if solid is None:
            raise ValueError("The solid bridge viewport is unavailable in this workspace.")
        tabs = workspace.model_views
        index = tabs.currentIndex()
        mode = solid.presentation.mode_index
        cam = solid.view.camera
        state = cam.get_state()
        old_pivot = cam.pivot
        captured = {}
        try:
            tabs.setCurrentWidget(solid)
            QApplication.processEvents()
            solid.refresh()
            for key,variant in sorted(requested):
                solid.presentation.set_mode(int(key=="Structural Render"))
                if variant=="Saved solid camera":
                    cam.set_state(state)
                else:
                    cam.azimuth,cam.elevation,cam.roll = (-37,24,0)
                    solid.camera()
                overrides = [solid.force_fill,solid.force_lines,solid.force_labels,solid.highlight,solid.selected_node,
                             solid.presentation.lines["loads"],solid.presentation.lines["reactions"],
                             solid.presentation.meshes["displacement"]]
                visibility = [item.visible for item in overrides]
                try:
                    for item in overrides:
                        item.visible = False
                    width,height = solid.canvas.size
                    if min(width,height)<2:
                        raise ValueError("Open the solid 3D view before capturing a render.")
                    pixels = solid.canvas.render(size=(3600,max(1,round(3600*height/width))),alpha=False)
                finally:
                    for item,value in zip(overrides,visibility):
                        item.visible = value
                h,width,_ = pixels.shape
                background = pixels[0,0].astype(np.int16)
                visible = np.any(np.abs(pixels.astype(np.int16)-background)>8,axis=2)
                rows = np.flatnonzero(visible.any(axis=1))
                cols = np.flatnonzero(visible.any(axis=0))
                if not len(rows) or not len(cols):
                    raise ValueError(f"{key} produced no visible bridge geometry.")
                margin = max(10,round(.045*max(rows[-1]-rows[0],cols[-1]-cols[0])))
                pixels = pixels[max(0,rows[0]-margin):min(h,rows[-1]+margin+1),
                                max(0,cols[0]-margin):min(width,cols[-1]+margin+1)]
                h,width,_ = pixels.shape
                raw = QImage(pixels.tobytes(),width,h,width*3,QImage.Format.Format_RGB888).copy()
                buffer = QBuffer()
                buffer.open(QIODevice.OpenModeFlag.WriteOnly)
                if not raw.save(buffer,"PNG"):
                    raise OSError("Could not capture the bridge viewport.")
                captured[key,variant] = bytes(buffer.data())
        finally:
            solid.presentation.set_mode(mode)
            cam.set_state(state)
            cam.pivot = old_pivot
            tabs.setCurrentIndex(index)
        return captured

    def results(self,run,record,variant,option):
        result,snapshot,_ = record
        if self.figure_key != run.id:
            temporary = Report("CURRENT")
            governing,_,audit = static_sections(temporary,run.selection,result,snapshot,{},(0,0,0),(),None)
            self.figures = governing,audit,list(structure_figures(audit))
            self.figure_key = run.id
        governing,audit,figures = self.figures
        if option=="Deformed Shape":
            return next((caption,svg,"m") for caption,svg in figures if caption.startswith("Undeformed"))
        if option=="Chart":
            from rendering.calculation_report_figures import svg
            components = [name for name in ("UX","UY","UZ") if name in governing]
            if not components:
                raise ValueError("No displacement components are available.")
            values = [governing[name][2] for name in components]
            peak = max(map(abs,values)) or 1.
            bars = []
            for i,(name,value) in enumerate(zip(components,values)):
                y = 28+70*i
                width = abs(value)/peak*195
                bars.append(f'<rect x="{350 if value>=0 else 350-width:.2f}" y="{y}" width="{width:.2f}" height="25" fill="#18848b"/>')
                bars.append(f'<text x="16" y="{y+18}" font-size="17">{name} {value:+.3e} m</text>')
            return "Governing signed joint translations",svg(bars),"m"
        allowed,default = {"Axial Diagram":(("N",),"N"),"Shear Diagram":(("Vy","Vz"),"Vy"),
                           "Moment Diagram":(("My","Mz"),"Mz")}[option]
        component = variant if variant in allowed else default
        chosen = {component:governing[component]} if component in governing else {}
        figures = list(member_figures(audit,chosen))
        if not figures:
            raise ValueError(f"No nonzero {component} diagram is available.")
        caption,graphic = figures[0]
        return caption,graphic,"kN·m" if option=="Moment Diagram" else "kN"

    def load_method(self,key):
        sys = self.window.load_assignment.system
        lines = ["3D displacement-based stiffness analysis. Six global DOFs per joint. "
                 "Member stiffness and equivalent loads transform from local axes and assemble into the restrained global system.",
                 "Tension-only bars use a load-specific active set when assigned."]
        if key and key[0]=="case" and key[1] in sys.cases:
            case = sys.cases[key[1]]
            lines.append(f"Case {case.name} · {case.category}")
            if case.self_weight:
                lines.append(f"Automatic member self-weight · multiplier {case.self_weight_factor:.3f}")
            lines.extend(f"{a.label} · {a.magnitude:.3f} {a.unit} · {a.source}" for a in sys.assignments_for(key[1])
                         if a.status in ("applied","converted"))
        if key and key[0]=="combo":
            combo = next((c for c in sys.combinations if c["name"]==key[1]),None)
            if combo:
                lines.append(combo["name"]+" = "+" + ".join(f"{v:.3f} × {k}" for k,v in combo["factors"].items()))
                if combo.get("source"):
                    lines.append(combo["source"])
        return "\n".join(lines)

    def validation_digest(self):
        return sha256(repr(self.window.solver_validation.runs).encode("utf-8")).hexdigest()

    def validation(self):
        runs = list(self.window.solver_validation.runs.values())
        if not runs:
            raise ValueError("Run Independent Solver Validation to link benchmark evidence.")
        families = {}
        for run in runs:
            for bench in run.get("benchmarks",[]):
                config = bench["configuration"]
                family = config.get("case")
                rows = bench.get("rows",[])
                if rows:
                    critical = max(rows,key=lambda row:row["absolute_error"]/max(row["limit"],1e-300))
                    families[family] = (config,bench,critical,run)
        if not families:
            raise ValueError("No numerical benchmark comparisons are available for the poster.")
        lines = []
        for family,(config,bench,row,run) in families.items():
            rel = row.get("relative_percent")
            unit = UNITS[row["category"]]
            lines.append(f"{family} · {config.get('scenario','')} · {bench.get('status','')}")
            lines.append(f"{row['name']} ({unit}): ref {row['reference']:.3e} / solver {row['solver']:.3e}")
            lines.append(f"|error| {row['absolute_error']:.3e} · limit {row['limit']:.3e} · relative " +
                         (f"{rel:.3f}%" if rel is not None else "not applicable near zero")+
                         f" · tolerance {run.get('tolerance_status','unavailable')}")
        return "\n".join(lines)

    def refresh(self,e,key,base,renders):
        option = e.option
        source = dict(base,live=True,label="",option=option)
        e.data = ""
        if option.endswith("Render"):
            raw = renders[option,e.variant]
            source.update(format="png",view=e.variant or "Poster isometric",label=f"Model revision {base['model_revision']} · {option}")
        elif option in ("Plan Drawing","Elevation Drawing","Section Drawing"):
            package,tags = self.sheets(base["fingerprint"])
            options = self.drawing_choices(package,option)
            sheet = next((s for s in options if s.number==e.variant),options[0] if options else None)
            if sheet is None:
                raise ValueError(f"No applicable {option.lower()} was generated.")
            raw = svg_sheet(package,sheet,tags)
            source.update(format="svg",label=f"{sheet.number} · {sheet.title} · model rev {base['model_revision']}")
        elif option=="Validation Evidence":
            source["generated_text"] = self.validation()
            source["validation_digest"] = self.validation_digest()
            raw = b""
        elif option=="Loads + Method":
            source["generated_text"] = self.load_method(key)
            raw = b""
        else:
            run,record = self.accepted(key)
            if not record:
                raise ValueError(f"{option} requires a current static load case or combination.")
            title,graphic,unit = self.results(run,record,e.variant,option)
            raw = graphic.encode("utf-8")
            source.update(format="svg",run_id=run.id,units=unit,
                          label=f"{key[1] or 'Direct loads'} · {run.id[:8]} · {title}")
        e.source = source
        e.data = b64encode(raw).decode("ascii")

    @staticmethod
    def drawing_choices(package,option):
        return [s for s in package.sheets if s.view and
                (s.view.plane is not None if option=="Section Drawing" else
                 "elevation" in s.title.lower() if option=="Elevation Drawing" else "plan" in s.title.lower())]
