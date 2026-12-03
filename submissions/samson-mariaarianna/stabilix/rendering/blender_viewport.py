"""Incremental background Blender controller for the solid bridge viewport."""
from dataclasses import asdict
import json
from pathlib import Path
from shutil import which
from tempfile import TemporaryDirectory

import numpy as np
from PyQt6.QtCore import QObject, QProcess, QSettings, QSignalBlocker, QTimer
from PyQt6.QtWidgets import QFileDialog

from rendering.bridge_connection_geometry import bearing_kind, bearing_mesh
from rendering.solid_bridge_geometry import solver_axes
from rendering.structural_blender_export import material_library, mesh_data, section_data
from rendering.structural_blender_generator import digest

SCRIPT = Path(__file__).with_name("blender_viewport_backend.py")
ROOT = SCRIPT.parent.parent / ".bridge_assets"
CACHE = "viewport-2"


def arrays(row):
    return np.asarray(row["vertices"], dtype=float), np.asarray(row["faces"], dtype=int)


class BlenderViewport(QObject):
    def __init__(self, view):
        super().__init__(view)
        self.view = view
        self.settings = QSettings(str(ROOT / "settings.ini"), QSettings.Format.IniFormat)
        self.executable = self.settings.value("blender", "", str)
        portable = Path.home() / "Downloads/blender-5.3.0-windows-x64/blender-5.3.0-windows-x64/blender.exe"
        if not self.executable:
            self.executable = which("blender") or (str(portable) if portable.is_file() else "")
        self.enabled = self.settings.value("enabled", False, bool)
        self.finish = self.settings.value("finish", "", str)
        self.expected = {}
        self.cache = {}
        self.meshes = {}
        self.job = None
        self.retry = False
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.setInterval(260)
        self.timer.timeout.connect(self.generate)

    def message(self, text):
        self.view.window.statusBar().showMessage(text, 12000)

    def enable(self, *_):
        if not self.executable or not Path(self.executable).is_file():
            selected, _ = QFileDialog.getOpenFileName(self.view, "Locate blender.exe", "", "Blender executable (blender.exe)")
            if not selected:
                self.message("Blender is unavailable. The standard solid model is still active.")
                return
            self.executable = selected
        self.settings.setValue("blender", self.executable)
        self.enabled = True
        self.settings.setValue("enabled", True)
        self.generate()
        self.save_view_preferences()

    def disable(self):
        self.enabled = False
        self.settings.setValue("enabled", False)
        self.settings.sync()
        self.timer.stop()
        self.view.reapply_blender_assets()
        self.message("Original viewport geometry and materials restored.")

    def set_finish(self, finish):
        self.finish = finish
        self.settings.setValue("finish", finish)
        self.enable()

    def refresh_materials(self):
        for key in list(self.cache):
            if key[0]=="materials":
                del self.cache[key]
        self.enable()

    def queue(self):
        if self.enabled:
            self.timer.start()

    def key(self):
        model = self.view.model
        return str(model.project_metadata.get("id") or model.project_metadata.get("project_id") or "bridge")

    def save_view_preferences(self, *_):
        if not self.enabled:
            return
        layers = self.view.presentation
        prefix = "views/" + digest(self.key())[:24] + "/"
        self.settings.setValue(prefix+"mode",layers.mode_index)
        self.settings.setValue(prefix+"deckFinish",layers.finish.currentIndex())
        for key in ("nodes","connections","supports","grid","member IDs","node IDs"):
            self.settings.setValue(prefix+key,layers.checked(key))
        self.settings.sync()

    def restore_view_preferences(self):
        layers = self.view.presentation
        prefix = "views/" + digest(self.key())[:24] + "/"
        if not self.settings.contains(prefix+"mode"):
            return
        with QSignalBlocker(layers):
            layers.set_mode(self.settings.value(prefix+"mode", layers.mode_index, int))
        with QSignalBlocker(layers.finish):
            layers.finish.setCurrentIndex(self.settings.value(prefix+"deckFinish", layers.finish.currentIndex(), int))
        for key in ("nodes","connections","supports","grid","member IDs","node IDs"):
            with QSignalBlocker(layers.controls[key]):
                layers.controls[key].setChecked(self.settings.value(prefix+key,layers.checked(key),bool))
        layers.update_background()
        layers.finish.setEnabled(layers.architectural)

    def load_cache(self, project):
        if getattr(self,"project",None)==project:
            return
        self.project = project
        self.restore_view_preferences()
        self.path = ROOT / (digest([CACHE,project])[:24] + ".json")
        self.cache = {}
        self.meshes.clear()
        try:
            rows = json.loads(self.path.read_text(encoding="utf-8"))
            self.cache = {(kind,key):(signature,row) for kind,key,signature,row in rows}
        except (OSError, ValueError, TypeError):
            pass

    def request(self):
        model = self.view.model
        payload = {"members":{},"profiles":{},"materials":{},"supports":{},"joint":False,"finish":self.finish}
        expected = {}
        missing = set()

        def changed(kind, key, data):
            signature = digest([CACHE,data])
            expected[kind,key] = signature
            return self.cache.get((kind,key),(None,))[0]!=signature

        profiles = {}
        for mid, m in model.members.items():
            if m.section not in model.sections or m.material not in model.materials:
                missing.add(m.section)
                continue
            a,b = model.nodes.get(m.node_i),model.nodes.get(m.node_j)
            if a is None or b is None or a.coords()==b.coords():
                continue
            if m.section not in profiles:
                profile = section_data(model.sections[m.section])["profile_mesh"]
                profiles[m.section] = (profile, digest(profile))
            profile, profile_id = profiles[m.section]
            if profile is None:
                missing.add(m.section)
                continue
            _, axes = solver_axes()(a.coords(),b.coords(),m.beta)
            row = {"start":a.coords(),"end":b.coords(),"axes":axes.tolist(),
                   "section":m.section,"material":m.material,"beta":m.beta}
            if changed("members",str(mid),[row,profile_id]):
                payload["members"][str(mid)] = row
                payload["profiles"][m.section] = profile
        library = material_library()
        finishes = model.project_metadata.get("material_finishes",{})
        for name in {m.material for m in model.members.values()} & model.materials.keys():
            catalog = library.get(name)
            material = {**asdict(model.materials[name]),"category":catalog.category if catalog else None,
                        "finish":finishes.get(name) if isinstance(finishes,dict) else None}
            if changed("materials",name,[material,self.finish]):
                payload["materials"][name] = material
        bounds = [n.coords() for n in model.nodes.values()]
        extent = float(np.linalg.norm(np.ptp(bounds,axis=0))) if bounds else 0.
        for nid,flags in model.supports.items():
            if nid not in model.nodes or not any(flags):
                continue
            origin = model.nodes[nid].coords()
            if changed("supports",str(nid),[origin,flags,extent]):
                vertices,faces,_ = bearing_mesh(model,[nid])
                payload["supports"][str(nid)] = {"origin":origin,"restraints":flags,
                    "type":"Fixed" if all(flags) else bearing_kind(flags),
                    "symbol":mesh_data(vertices-origin,faces)}
        payload["joint"] = changed("joint","unit sphere","icosphere")
        return payload,expected,missing

    def generate(self):
        if not self.enabled:
            return
        self.load_cache(self.key())
        try:
            payload,self.expected,missing = self.request()
        except (ValueError,OSError) as error:
            self.message(f"Blender input could not be prepared. {error}")
            return
        self.view.reapply_blender_assets()
        if self.job is not None:
            self.retry = True
            return
        if not any(payload[key] for key in ("members","materials","supports","joint")):
            self.message("Blender assets loaded in the solid viewport." + self.missing_note(missing))
            return
        if not self.executable or not Path(self.executable).is_file():
            self.message("Blender executable unavailable. Choose Generate Realistic Model to locate it.")
            return
        directory = TemporaryDirectory(prefix="bridge-viewport-")
        source, output = (Path(directory.name) / name for name in ("request.json","assets.json"))
        try:
            source.write_text(json.dumps(payload,allow_nan=False),encoding="utf-8")
        except (OSError,ValueError) as error:
            directory.cleanup()
            self.message(f"Blender input could not be written. {error}")
            return
        job = self.job = QProcess(self)
        job.setProcessChannelMode(QProcess.ProcessChannelMode.MergedChannels)
        submitted, project = dict(self.expected), self.project
        job.finished.connect(lambda code,status:self.finish_job(job,code,output,directory,missing,submitted,project))
        job.errorOccurred.connect(lambda error:self.finish_job(job,1,output,directory,missing,{},self.project)
                                  if error==QProcess.ProcessError.FailedToStart else None)
        job.setProgram(self.executable)
        job.setArguments(["--background","--factory-startup","--python-exit-code","1","--python",str(SCRIPT),
                          "--",str(source),str(output)])
        self.message("Generating bridge assets in Blender. The viewport remains available.")
        job.start()

    @staticmethod
    def missing_note(missing):
        return " Detailed profiles unavailable: " + ", ".join(sorted(missing)) if missing else ""

    def finish_job(self, job, code, output, directory, missing, submitted, project):
        if self.job is not job:
            return
        try:
            if code:
                log = bytes(job.readAllStandardOutput()).decode(errors="replace").strip()
                raise ValueError(log[-650:] or job.errorString())
            payload = json.loads(output.read_text(encoding="utf-8"))
            if project==self.project:
                for kind in ("members","materials","supports","joint"):
                    for key,row in ({"unit sphere":payload[kind]} if kind=="joint" else payload[kind]).items():
                        if row is not None and (kind,key) in submitted:
                            self.cache[kind,key] = (submitted[kind,key],row)
                            self.meshes.pop((kind,key),None)
                ROOT.mkdir(exist_ok=True)
                temporary = self.path.with_suffix(".tmp")
                temporary.write_text(json.dumps([[*key,*value] for key,value in self.cache.items()
                                                 if key in self.expected],separators=(",",":")),encoding="utf-8")
                temporary.replace(self.path)
                if self.enabled:
                    self.view.reapply_blender_assets()
                    self.message("Blender assets displayed in the solid viewport." + self.missing_note(missing))
        except (OSError,ValueError,KeyError) as error:
            self.message(f"Blender generation failed. The solid viewport remains available. {error}")
        finally:
            self.job = None
            directory.cleanup()
            job.deleteLater()
        if self.retry:
            self.retry = False
            self.queue()

    def asset(self, kind, key):
        if not self.enabled:
            return None
        entry = self.cache.get((kind,str(key)))
        if not entry or self.expected.get((kind,str(key)))!=entry[0]:
            return None
        row = entry[1]
        model = self.view.model
        if kind == "members":
            member = model.members.get(int(key))
            if member is None or (member.section,member.material,member.beta)!=(row["section"],row["material"],row["beta"]):
                return None
            start,end = (model.nodes.get(nid) for nid in (member.node_i,member.node_j))
            if (start is None or end is None or tuple(row["origin"])!=start.coords()
                or tuple(row["end"])!=end.coords()):
                return None
        if kind == "supports":
            node = model.nodes.get(int(key))
            if (node is None or tuple(row["origin"])!=node.coords()
                or tuple(row["restraints"])!=model.supports.get(int(key))):
                return None
        return row

    def geometry(self, kind, key):
        row = self.asset(kind,key)
        if row is not None:
            token = (kind,str(key))
            if token not in self.meshes:
                self.meshes[token] = arrays(row)
            return self.meshes[token]
        return None

    def shutdown(self):
        self.timer.stop()
        if self.job is not None:
            self.retry = False
            self.job.kill()
            self.job.waitForFinished(1500)
