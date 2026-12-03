"""Build or synchronize an editable Blender scene from the solver's SI snapshot."""
import argparse
import hashlib
import json
import math
from pathlib import Path
import sys

try:
    import bpy
    from mathutils import Matrix, Vector
except ImportError:
    bpy = None

COMPONENTS = (("Axial Force", "N", "axial", 1), ("Shear Force", "Vy", "shear", 1),
              ("Shear Force", "Vz", "shear", 2), ("Torsion", "T", "torsion", 1),
              ("Bending Moment", "My", "moment", 2), ("Bending Moment", "Mz", "moment", 1))
STEEL_FINISHES = {
    "unpainted": ((.23,.27,.31), .89, .35),
    "painted": ((.19,.26,.32), .18, .43),
    "galvanized": ((.48,.51,.52), .82, .39),
    "weathering": ((.32,.12,.059), .40, .44),
    "stainless": ((.51,.54,.57), .94, .27),
}


def validate_model_data(data):
    """Reject invalid connectivity and dimensions before changing the target scene."""
    if (data.get("schema") != "bridge-structural-blender/1" or data.get("units", {}).get("length") != "m"
        or data.get("axes") != "right-handed global XYZ, Z up"):
        raise ValueError("Expected bridge-structural-blender/1 with metre coordinates.")
    nodes, members, sections, materials = (data[key] for key in ("nodes","members","sections","materials"))
    if not nodes or not members:
        raise ValueError("The project must contain nodes and members.")

    def finite(row, count):
        return len(row) == count and all(math.isfinite(value) for value in row)

    def flags(row):
        return len(row) == 6 and all(value in (0,1) for value in row)

    def mesh_valid(mesh):
        points, faces = mesh["vertices"], mesh["faces"]
        return (bool(points and faces) and all(finite(p,3) for p in points)
                and all(len(f)==3 and all(isinstance(i,int) and 0<=i<len(points) for i in f) for f in faces))

    for nid, node in nodes.items():
        if not finite(node["xyz"],3):
            raise ValueError(f"Node {nid} has invalid coordinates.")
    for name, material in materials.items():
        if not all(math.isfinite(material[key]) and material[key]>0 for key in ("E","G","density")):
            raise ValueError(f"Material {name} has invalid E, G or density.")
    for name, section in sections.items():
        if not all(math.isfinite(section[key]) and section[key]>0 for key in ("A","Iy","Iz","J")):
            raise ValueError(f"Section {name} has invalid modeled area, inertia or torsional constant.")
        if section["profile_mesh"] is not None and not mesh_valid(section["profile_mesh"]):
            raise ValueError(f"Section {name} has an invalid profile mesh.")
        for dimension, value in section["dimensions_m"].items():
            if not math.isfinite(value) or value<=0:
                raise ValueError(f"Section {name} has invalid {dimension}.")
    warnings = {}
    for mid, m in members.items():
        a,b = (nodes.get(str(m[key])) for key in ("node_i","node_j"))
        if a is None or b is None:
            raise ValueError(f"Member {mid} references a missing endpoint.")
        delta = [y-x for x,y in zip(a["xyz"],b["xyz"])]
        length = math.hypot(*delta)
        if length<=0 or not math.isclose(length,m["length_m"],rel_tol=1e-8):
            raise ValueError(f"Member {mid} has invalid or inconsistent length.")
        axes = m["local_axes"]
        if (len(axes)!=3 or not all(finite(row,3) for row in axes)
            or any(abs(x/length-y)>1e-7 for x,y in zip(delta,axes[0]))
            or any(abs(sum(x*y for x,y in zip(u,v)) - int(i==j))>1e-7
                   for i,u in enumerate(axes) for j,v in enumerate(axes))):
            raise ValueError(f"Member {mid} has inconsistent local axes.")
        x,y,z = axes
        cross = [x[(i+1)%3]*y[(i+2)%3]-x[(i+2)%3]*y[(i+1)%3] for i in range(3)]
        if any(abs(a-b)>1e-7 for a,b in zip(cross,z)):
            raise ValueError(f"Member {mid} has a reflected local basis.")
        if not all(flags(m[key]) for key in ("releases_i","releases_j","effective_releases_i","effective_releases_j")):
            raise ValueError(f"Member {mid} has invalid end releases.")
        if m["material"] not in materials:
            raise ValueError(f"Member {mid} uses missing material {m['material']}.")
        if m["section"] not in sections:
            raise ValueError(f"Member {mid} uses missing section {m['section']}.")
        if sections[m["section"]]["profile_mesh"] is None:
            warnings.setdefault(m["section"], []).append(mid)
    for nid, support in data["supports"].items():
        if nid not in nodes or not flags(support["restraints"]) or not any(support["restraints"]):
            raise ValueError(f"Support {nid} has invalid node or restraint data.")
        if not mesh_valid(support["symbol"]):
            raise ValueError(f"Support {nid} has an invalid symbol mesh.")
    for name, source in data["architecture"].items():
        if "segments" in source:
            valid = (len(source["segments"])%2==0 and all(finite(row,3) for row in source["segments"]))
        else:
            valid = mesh_valid(source)
        if not valid:
            raise ValueError(f"Architectural layer {name} has invalid geometry.")
    result = data.get("results")
    if result:
        for key in ("displacements","reactions"):
            for nid,row in result[key].items():
                if nid not in nodes or not finite(row,6) or (key=="reactions" and nid not in data["supports"]):
                    raise ValueError(f"Invalid {key} at node {nid}.")
        for mid,parts in result["member_profiles"].items():
            if mid not in members:
                raise ValueError(f"Force profile references missing member {mid}.")
            length = members[mid]["length_m"]
            for part in parts:
                stations, values = part["stations_m"],part["actions_si"]
                if (len(stations)!=len(values) or len(stations)<2
                    or any(not math.isfinite(x) or x < -1e-8 or x > length+1e-8 for x in stations)
                    or any(a>b for a,b in zip(stations,stations[1:]))
                    or not all(finite(row,6) for row in values)):
                    raise ValueError(f"Member {mid} has an invalid force profile.")
    return warnings


def digest(value):
    return hashlib.sha256(json.dumps(value,sort_keys=True,separators=(",",":")).encode()).hexdigest()


def pbr(name, rgb, metallic, roughness, *, detail=False):
    """Create a shared Principled material and preserve subsequent artist edits."""
    key = "Bridge | " + name if len(name.encode())<=48 else "Bridge material | " + digest(name)[:28]
    material = bpy.data.materials.get(key)
    if material is not None:
        return material
    material = bpy.data.materials.new(key)
    material.diffuse_color = (*rgb,1)
    material.use_nodes = True
    shader = next(node for node in material.node_tree.nodes if node.type == "BSDF_PRINCIPLED")
    shader.inputs["Base Color"].default_value = (*rgb,1)
    shader.inputs["Metallic"].default_value = metallic
    shader.inputs["Roughness"].default_value = roughness
    if detail:
        if __package__:
            from .blender_bridge_scene import surface_detail
        else:
            sys.path.insert(0, str(Path(__file__).resolve().parent))
            from blender_bridge_scene import surface_detail
        surface_detail(material, grain="timber" in name)
    return material


def create_material_library(data, finish=None):
    library = {}
    for name, material in data["materials"].items():
        category = (material.get("category") or "").lower()
        if "steel" in category or "steel" in name.lower() or name.lower().startswith(("a36","a572","a992","a500")):
            style = finish or str(material.get("finish") or "unpainted").lower()
            rgb, metal, roughness = STEEL_FINISHES.get(style, STEEL_FINISHES["unpainted"])
        elif "concrete" in category:
            style, rgb, metal, roughness = "concrete", (.42,.40,.36), 0, .83
        elif "wood" in category or "timber" in category:
            style, rgb, metal, roughness = "timber", (.35,.19,.087), 0, .64
        else:
            style, rgb, metal, roughness = "neutral", (.31,.34,.36), 0, .65
        library[name] = pbr(f"{name} | {style}", rgb, metal, roughness, detail=True)
    return library


class BridgeScene:
    """Stable project-scoped objects with change detection and shared profile meshes."""
    def __init__(self, data):
        self.scene = bpy.context.scene
        self.project = data["project"]["id"]
        self.root = self.collection("STRUCTURAL BRIDGE", self.scene.collection)
        self.old = {obj["bridge_key"]:obj for obj in self.root.all_objects
                    if obj.get("bridge_project")==self.project and "bridge_key" in obj}
        self.used = set()

    def collection(self, name, parent):
        for child in parent.children:
            if child.get("bridge_project")==self.project and child.get("bridge_collection")==name:
                return child
        child = bpy.data.collections.new(name)
        child["bridge_project"] = self.project
        child["bridge_collection"] = name
        parent.children.link(child)
        return child

    def upsert(self, key, name, target, signature, factory, meta=()):
        self.used.add(key)
        obj = self.old.get(key)
        stamp = digest(signature)
        if obj is None or obj.get("bridge_signature") != stamp:
            previous = obj.data if obj else None
            block = factory()
            if obj is not None and (type(previous) is type(block)):
                obj.data = block
            else:
                if obj is not None:
                    bpy.data.objects.remove(obj,do_unlink=True)
                obj = bpy.data.objects.new(name,block)
            obj["bridge_key"], obj["bridge_project"], obj["bridge_signature"] = key,self.project,stamp
            obj["solver_metadata"] = json.dumps(dict(meta), ensure_ascii=False)
            if "solver_id" in meta:
                obj["solver_id"] = meta["solver_id"]
            if previous is not block:
                self.remove_unused(previous)
        if target not in obj.users_collection:
            target.objects.link(obj)
        for collection in list(obj.users_collection):
            if collection != target and collection.get("bridge_project")==self.project:
                collection.objects.unlink(obj)
        return obj

    @staticmethod
    def remove_unused(block):
        if block is not None and block.users==0 and block.get("bridge_generated"):
            registry = bpy.data.meshes if isinstance(block,bpy.types.Mesh) else bpy.data.curves
            registry.remove(block)

    def finish(self):
        for key,obj in self.old.items():
            if key not in self.used:
                previous = obj.data
                bpy.data.objects.remove(obj,do_unlink=True)
                self.remove_unused(previous)


def mesh(name, data):
    block = bpy.data.meshes.new(name)
    block.from_pydata(data["vertices"], [], data["faces"])
    block.update()
    block["bridge_generated"] = True
    return block


def curves(name, paths, radius):
    block = bpy.data.curves.new(name,"CURVE")
    block.dimensions = "3D"
    block.resolution_u = 1
    block.bevel_depth = radius
    block.bevel_resolution = 0
    block["bridge_generated"] = True
    for points in paths:
        if len(points)<2:
            continue
        line = block.splines.new("POLY")
        line.points.add(len(points)-1)
        for point, xyz in zip(line.points,points):
            point.co = (*xyz,1)
    return block


def material_for(obj, material):
    if not obj.data.materials:
        obj.data.materials.append(material)
    slot = obj.material_slots[0]
    if obj.get("bridge_material_assignment") != material.name or slot.material is None or slot.link != "OBJECT":
        slot.link = "OBJECT"
        slot.material = material
        obj["bridge_material_assignment"] = material.name


def profile_mesh(data):
    key = "Bridge profile | " + digest(data)[:32]
    return bpy.data.meshes.get(key) or mesh(key,data)


def member_geometry(c, data, parent, materials, missing, *, deformed=False, scale=1):
    result = data.get("results")
    displacements = result["displacements"] if deformed else {}
    nodes, sections = data["nodes"], data["sections"]
    for mid, member in data["members"].items():
        group = member["group"] or "Other members"
        target = c.collection(group,parent)
        a,b = (Vector(nodes[str(member[key])]["xyz"]) for key in ("node_i","node_j"))
        axes = Matrix(member["local_axes"]).transposed()
        section = sections[member["section"]]
        profile = section["profile_mesh"]
        name = ("DEFORMED_" if deformed else "MEMBER_") + str(mid).zfill(3)
        key = ("deformed:" if deformed else "member:") + mid
        meta = {**member,"solver_id":int(mid),"section_source":section["source"]}
        signature = [meta, list(a), list(b), profile, deformed, scale if deformed else None]
        if deformed:
            if str(member["node_i"]) not in displacements or str(member["node_j"]) not in displacements:
                continue
            da,db = (scale*Vector(displacements[str(member[k])][:3]) for k in ("node_i","node_j"))
            signature.extend((list(da),list(db),result["run_id"]))
            meta.update(run_id=result["run_id"], amplification=scale)
        if profile is None:
            if missing=="error":
                continue
            meta["representation"] = "dimensionless analytical centerline; section geometry unavailable"
            obj = c.upsert(key,name + " | profile unavailable",target,signature + ["centerline"],
                           lambda: curves(name,[[(0,0,0),(1,0,0)]],0),meta)
        elif deformed:
            def displaced_mesh():
                points = [tuple(axes @ Vector((x*member["length_m"],y,z))+(db-da)*x)
                          for x,y,z in profile["vertices"]]
                return mesh(name,{"vertices":points,"faces":profile["faces"]})
            obj = c.upsert(key,name,target,signature,displaced_mesh,meta)
        else:
            obj = c.upsert(key,name,target,signature,lambda:profile_mesh(profile),meta)
        if deformed and profile is not None:
            obj.matrix_world = Matrix.Translation(a+da)
        else:
            matrix = axes.to_4x4()
            direction = ((b+db)-(a+da)) if deformed else b-a
            for index in range(3):
                matrix[index][0] = direction[index]
            matrix.translation = a+da if deformed else a
            obj.matrix_world = matrix
        material_for(obj,materials["deformation"] if deformed else materials[member["material"]])


def sphere_geometry():
    import bmesh
    bm = bmesh.new()
    block = bpy.data.meshes.new("Bridge joint sphere")
    try:
        bmesh.ops.create_icosphere(bm,subdivisions=2,radius=1)
        bm.to_mesh(block)
    finally:
        bm.free()
    block["bridge_generated"] = True
    return block


def indicators(c, data, span, show_labels):
    parent = c.collection("NODES AND CONNECTIONS",c.root)
    nodes = c.collection("Node Indicators",parent)
    supports = c.collection("SUPPORTS",c.root)
    ink = pbr("Joint",(.19,.43,.46),.35,.43)
    pin_ink = pbr("Pin",(.57,.29,.10),.55,.32)
    support_ink = pbr("Bearing",(.32,.34,.37),.45,.43)
    for nid, row in data["nodes"].items():
        point, ends = row["xyz"], row["ends"]
        size = span*.00065
        name = "NODE_" + nid.zfill(3)
        symbol = c.upsert("node:"+nid,name,nodes,row,
                          lambda:bpy.data.meshes.get("Bridge joint sphere") or sphere_geometry(),
                          {**row,"solver_id":int(nid)})
        symbol.location = point
        symbol.scale = (size,)*3
        material_for(symbol,ink)
        if len(ends)>1:
            pinned = [e for e in ends if all(e["releases"][3:]) or e["behavior"]=="tension_only"]
            kind = ("Pin Connections" if len(pinned)==len(ends) else "Mixed or Released Connections"
                    if pinned or any(any(e["releases"]) for e in ends) else "Continuous Connections")
            name = "CONNECTION_" + nid.zfill(3)
            target = c.collection(kind,parent)
            def joint_shape():
                if pinned:
                    return bpy.data.meshes.get("Bridge joint sphere") or sphere_geometry()
                v = [(-1,0,0),(1,0,0),(0,-1,0),(0,1,0),(0,0,-1),(0,0,1)]
                return curves(name,[v[i:i+2] for i in (0,2,4)],.12)
            joint = c.upsert("connection:"+nid,name,target,[row,kind],joint_shape,
                             {**row,"solver_id":int(nid),"representation":kind,"visual_only":True})
            joint.location = point
            joint.scale = (2.2*size,)*3
            material_for(joint,pin_ink if pinned else ink)
    for nid,support in data["supports"].items():
        name = "SUPPORT_" + nid.zfill(3)
        target = c.collection(support["type"],supports)
        obj = c.upsert("support:"+nid,name,target,support,lambda:mesh(name,support["symbol"]),
                       {**support,"solver_id":int(nid),"visual_only":True})
        obj.location = data["nodes"][nid]["xyz"]
        material_for(obj,support_ink)
    if show_labels:
        labels = c.collection("Member and Section Labels",parent)
        for mid,member in data["members"].items():
            a,b = (Vector(data["nodes"][str(member[key])]["xyz"]) for key in ("node_i","node_j"))
            name = "LABEL_" + mid.zfill(3)
            def font():
                block = bpy.data.curves.new(name,"FONT")
                block.body = f"M{mid}  {member['section']}"
                block.size = span*.002
                block["bridge_generated"] = True
                return block
            obj = c.upsert("label:"+mid,name,labels,[member["section"],span],font,{"solver_id":int(mid)})
            obj.location = (a+b)/2
    return parent, supports


def architecture(c, data, span):
    parent = c.collection("ARCHITECTURAL ELEMENTS",c.root)
    for name, source in data["architecture"].items():
        target = c.collection(name,parent)
        def geometry():
            if "segments" in source:
                points = source["segments"]
                return curves(name,[points[i:i+2] for i in range(0,len(points),2)],span*.000045)
            return mesh(name,source)
        obj = c.upsert("architecture:"+name,name,target,source,geometry,
                       {"visual_only":True,"source":"dashboard deck presentation"})
        material_for(obj,pbr(name,(.21,.23,.24),.12 if "Rail" in name else 0,.83,detail=True))
    return parent


def reaction_paths(origin, vector, length, moment):
    axis = vector.normalized()
    tangent = axis.orthogonal().normalized()
    if moment:
        normal = axis.cross(tangent)
        path = [origin + length*(math.cos(i*.23)*tangent+math.sin(i*.23)*normal) for i in range(25)]
    else:
        path = [origin,origin+length*axis]
    tip = path[-1]
    direction = (tip-path[-2]).normalized()
    wing = direction.cross(axis).normalized() if moment else tangent
    tail = tip-direction*(length*.22)
    return [path,[tail+wing*(length*.10),tip,tail-wing*(length*.10)]]


def analysis_overlays(c, data, span, scale):
    parent = c.collection("ANALYSIS VISUALIZATION",c.root)
    result = data.get("results")
    if not result:
        return parent
    palette = data["palette"]
    materials = {key:pbr(key,tuple(int(tone[i:i+2],16)/255 for i in (1,3,5)),.1,.43)
                 for key,tone in palette.items() if key in {"axial","shear","moment","torsion","reaction","deformation"}}
    deformed = c.collection("Deformed Geometry",parent)
    member_geometry(c,data,deformed,materials,"centerline",deformed=True,scale=scale)
    profiles = result["member_profiles"]
    radius = span*.00006
    for index,(family,label,color_key,normal_index) in enumerate(COMPONENTS):
        target = c.collection(label,c.collection(family,parent))
        peak = max((abs(row[index]) for parts in profiles.values() for part in parts
                    for row in part["actions_si"]),default=0)
        if not peak:
            continue
        for mid,parts in profiles.items():
            member = data["members"][mid]
            a = Vector(data["nodes"][str(member["node_i"])]["xyz"])
            axis = Vector(member["local_axes"][0])
            normal = Vector(member["local_axes"][normal_index])
            paths = []
            for part in parts:
                base = [a+axis*station for station in part["stations_m"]]
                values = [row[index] for row in part["actions_si"]]
                if any(values):
                    paths.append([base[0],*[p+normal*(span*.035*value/peak) for p,value in zip(base,values)],base[-1]])
            if paths:
                name = label+"_"+mid
                obj = c.upsert("result:"+name,name,target,[result["run_id"],parts,peak,list(a),member["local_axes"]],
                    lambda:curves(name,paths,radius),{"solver_id":int(mid),"run_id":result["run_id"],
                    "component":label,"unit":"N" if index<3 else "N m",
                    "values":[{"stations_m":p["stations_m"], "values":[r[index] for r in p["actions_si"]]}
                              for p in parts]})
                material_for(obj,materials[color_key])
    target = c.collection("Reactions",parent)
    for moment in (False,True):
        vectors = {nid:Vector(row[3:] if moment else row[:3]) for nid,row in result["reactions"].items()}
        peak = max((v.length for v in vectors.values()),default=0)
        for nid, vector in vectors.items():
            if not vector.length:
                continue
            origin = Vector(data["nodes"][nid]["xyz"])
            name = ("REACTION_M_" if moment else "REACTION_F_")+nid
            paths = reaction_paths(origin, vector, span*.045*vector.length/peak, moment)
            obj = c.upsert("result:"+name,name,target,[result["run_id"],list(origin),list(vector),peak],
                lambda:curves(name,paths,radius*1.5),{"solver_id":int(nid),"run_id":result["run_id"],
                "global_vector":list(vector),"unit":"N m" if moment else "N"})
            material_for(obj,materials["reaction"])
    return parent


def setup_rendering(c, center, span, options):
    scene = c.scene
    scene.unit_settings.system = "METRIC"
    if scene.camera is None:
        camera = bpy.data.objects.new("Bridge camera",bpy.data.cameras.new("Bridge camera"))
        c.root.objects.link(camera)
        scene.camera = camera
        camera.location = center+Vector((-.52,-1.15,.62)).normalized()*span*1.65
        camera.rotation_euler = (center-camera.location).to_track_quat("-Z","Y").to_euler()
        camera.data.type = "ORTHO" if options.projection=="orthographic" else "PERSP"
        camera.data.ortho_scale = span*1.2
        camera.data.lens = 42
        camera.data.clip_end = span*10
        for screen in bpy.data.screens:
            for area in screen.areas:
                if area.type == "VIEW_3D":
                    area.spaces.active.clip_end = span*10
                    area.spaces.active.region_3d.view_perspective = "CAMERA"
    if not any(obj.type=="LIGHT" for obj in scene.objects):
        light = bpy.data.lights.new("Soft daylight","SUN")
        light.energy,light.angle = 2.5,.10
        obj = bpy.data.objects.new("Soft daylight",light)
        c.root.objects.link(obj)
        obj.rotation_euler = Vector((.45,.32,-.83)).to_track_quat("-Z","Y").to_euler()
    if not scene.world or not scene.world.use_nodes:
        scene.world = bpy.data.worlds.new("Bridge environment")
        scene.world.use_nodes = True
        shader = scene.world.node_tree.nodes.get("Background")
        shader.inputs["Color"].default_value = (.57,.66,.75,1)
        shader.inputs["Strength"].default_value = .65
    if options.engine=="cycles":
        scene.render.engine = "CYCLES"
        scene.cycles.samples = options.samples
        scene.cycles.use_denoising = True
    elif options.engine=="eevee":
        try:
            scene.render.engine = "BLENDER_EEVEE_NEXT"
        except TypeError:
            scene.render.engine = "BLENDER_EEVEE"
    if options.engine:
        scene.render.resolution_x,scene.render.resolution_y = 2560,1440


def update_existing_model(data, options):
    missing = validate_model_data(data)
    for section, ids in sorted(missing.items()):
        print(f"Section {section}: profile dimensions unavailable for {len(ids)} members ({', '.join(ids[:10])}).",
              file=sys.stderr,flush=True)
    if missing and options.missing=="error":
        raise ValueError("Missing section profiles. Use --missing centerline to permit dimensionless guides.")
    c = BridgeScene(data)
    c.root["solver_revision"] = data["project"]["revision"]
    c.root["solver_source"] = json.dumps(data["project"],ensure_ascii=False)
    text_name = "Bridge source | " + digest(c.project)[:24]
    source = bpy.data.texts.get(text_name) or bpy.data.texts.new(text_name)
    source.use_fake_user = True
    source.clear()
    source.write(json.dumps({key:data[key] for key in ("schema","project","units","axes","materials",
                                                       "sections","load_definitions")},ensure_ascii=False,indent=2))
    labels = c.root.get("show_member_labels",False) if options.labels is None else options.labels
    finish = options.steel_finish or c.root.get("steel_finish")
    scale = options.amplification if options.amplification is not None else c.root.get("amplification",1.)
    c.root["show_member_labels"], c.root["amplification"] = labels,scale
    if finish:
        c.root["steel_finish"] = finish
    coords = [node["xyz"] for node in data["nodes"].values()]
    low = Vector(tuple(min(p[i] for p in coords) for i in range(3)))
    high = Vector(tuple(max(p[i] for p in coords) for i in range(3)))
    span = max((high-low).length,1.)
    material_library = create_material_library(data,finish)
    structural = c.collection("STRUCTURAL MODEL",c.root)
    member_geometry(c,data,structural,material_library,options.missing)
    nodes,supports = indicators(c,data,span,labels)
    arch = architecture(c,data,span)
    analysis = analysis_overlays(c,data,span,scale)
    if options.presentation:
        architectural = options.presentation=="architectural"
        for collection,hidden in ((nodes,architectural),(supports,architectural),(arch,not architectural)):
            collection.hide_viewport = collection.hide_render = hidden
    if options.show_analysis is not None:
        analysis.hide_viewport = analysis.hide_render = not options.show_analysis
    if data.get("results"):
        analysis["source"] = json.dumps(data["results"]["selection"])
        analysis["run_id"] = data["results"]["run_id"]
        analysis["deformation_amplification"] = scale
    else:
        for prop in ("source","run_id","deformation_amplification"):
            if prop in analysis:
                del analysis[prop]
    c.finish()
    setup_rendering(c,(low+high)/2,span,options)
    return c


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source",type=Path)
    parser.add_argument("output",type=Path)
    parser.add_argument("--projection",choices=("perspective","orthographic"),default="perspective")
    parser.add_argument("--update",type=Path,help="Existing .blend to synchronize")
    parser.add_argument("--presentation",choices=("structural","architectural"))
    parser.add_argument("--steel-finish",choices=STEEL_FINISHES)
    parser.add_argument("--missing",choices=("error","centerline"),default="error")
    parser.add_argument("--labels",action=argparse.BooleanOptionalAction)
    parser.add_argument("--show-analysis",action=argparse.BooleanOptionalAction)
    parser.add_argument("--amplification",type=float)
    parser.add_argument("--engine",choices=("cycles","eevee"))
    parser.add_argument("--samples",type=int,default=48)
    options = parser.parse_args(argv)
    if options.output.suffix.lower() not in {".blend",".png"}:
        parser.error("Output must be a .blend or .png file.")
    if options.samples<=0 or (options.amplification is not None and
        (not math.isfinite(options.amplification) or options.amplification<=0)):
        parser.error("Amplification and samples must be positive.")
    if bpy is None:
        parser.error("Run this generator using Blender with --python.")
    data = json.loads(options.source.read_text(encoding="utf-8-sig"))
    if options.update:
        bpy.ops.wm.open_mainfile(filepath=str(options.update.resolve()))
    else:
        bpy.ops.wm.read_factory_settings(use_empty=True)
        options.presentation = options.presentation or "structural"
        options.engine = options.engine or "cycles"
        if options.show_analysis is None:
            options.show_analysis = False
    c = update_existing_model(data,options)
    target = str(options.output.resolve())
    if options.output.suffix.lower()==".png":
        c.scene.render.image_settings.file_format = "PNG"
        c.scene.render.filepath = target
        bpy.ops.render.render(write_still=True)
    else:
        bpy.ops.wm.save_as_mainfile(filepath=target)


if __name__ == "__main__":
    main(sys.argv[sys.argv.index("--")+1:])
