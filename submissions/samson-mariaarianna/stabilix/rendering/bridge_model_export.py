"""Portable glTF export for a snapshot of the live bridge meshes."""
import json
import struct

import numpy as np


def export_bridge(path, model, solids, profiles, deck, steel_colors):
    """Write a GLB with one named node per analytical member and separate roadway."""
    if not solids and deck is None:
        raise ValueError("The current model has no meshes to export.")
    document = {"asset": {"version": "2.0", "generator": "Bridge Dashboard"},
                "scenes": [{"nodes": []}], "scene": 0, "nodes": [], "meshes": [],
                "materials": [], "accessors": [], "bufferViews": [], "buffers": []}
    binary = bytearray()
    materials = {}

    def append(array, kind, target, component):
        view = len(document["bufferViews"])
        document["bufferViews"].append({"buffer": 0, "byteOffset": len(binary),
                                        "byteLength": array.nbytes, "target": target})
        binary.extend(array.tobytes())
        item = {"bufferView": view, "componentType": component, "count": len(array), "type": kind}
        if kind == "VEC3":
            item.update(min=array.min(axis=0).tolist(), max=array.max(axis=0).tolist())
        document["accessors"].append(item)
        return len(document["accessors"])-1

    def add(name, vertices, faces, color, metallic, extras):
        if not len(faces):
            return
        # Z-up SI model to glTF Y-up, with a proper rotation (no mirrored winding).
        positions = np.asarray(vertices[:, [0,2,1]] * (1,1,-1), dtype="<f4")
        # Export hard face normals while retaining indexed topology in the live engine.
        triangles = positions[faces]
        normal = np.cross(triangles[:,1]-triangles[:,0], triangles[:,2]-triangles[:,0])
        norms = np.linalg.norm(normal, axis=1, keepdims=True)
        normal = np.divide(normal, norms, out=np.zeros_like(normal), where=norms>0)
        material_key = (tuple(color), metallic)
        if material_key not in materials:
            materials[material_key] = len(document["materials"])
            document["materials"].append({"name": "Painted steel" if metallic else "Roadway",
                "pbrMetallicRoughness": {"baseColorFactor": [*color,1.], "metallicFactor": metallic,
                                         "roughnessFactor": .59 if metallic else .93}})
        attrs = {"POSITION": append(triangles.reshape(-1,3), "VEC3", 34962, 5126),
                 "NORMAL": append(np.repeat(normal,3,axis=0), "VEC3", 34962, 5126)}
        mesh = len(document["meshes"])
        document["meshes"].append({"name": name, "primitives": [{"attributes": attrs,
                                    "material": materials[material_key]}]})
        document["scenes"][0]["nodes"].append(len(document["nodes"]))
        document["nodes"].append({"name": name, "mesh": mesh, "extras": extras})

    for key, (vertices, faces) in sorted(solids.items()):
        member = model.members[key]
        add(f"Member {key}", vertices, faces, steel_colors.get(member.group.upper(), (.285,.31,.33)), .58,
            {"member_id": key, "node_i": member.node_i, "node_j": member.node_j, "group": member.group,
             "section": member.section, "assigned_material": member.material, "beta_deg": member.beta,
             "profile": profiles.get(member.section, (None, "Profile unavailable"))[1]})
    if deck is not None:
        add("Roadway surface", *deck[:2], (.22,.225,.23), 0., {"visual_only": True})
    document["buffers"].append({"byteLength": len(binary)})
    payload = json.dumps(document, separators=(",", ":")).encode("utf8")
    payload += b" " * (-len(payload) % 4)
    with open(path, "wb") as stream:
        stream.write(struct.pack("<4sII", b"glTF", 2, 28+len(payload)+len(binary)))
        stream.write(struct.pack("<I4s", len(payload), b"JSON"))
        stream.write(payload)
        stream.write(struct.pack("<I4s", len(binary), b"BIN\0"))
        stream.write(binary)
