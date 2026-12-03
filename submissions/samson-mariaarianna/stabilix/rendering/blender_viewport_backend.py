"""Headless Blender asset generation for the interactive VisPy view."""
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from structural_blender_generator import bpy, Matrix, Vector, create_material_library, mesh, sphere_geometry


def build(request):
    materials = create_material_library(request, request.get("finish"))
    output = {"members": {}, "supports": {}, "materials": {}, "joint": None}
    profiles = {name: mesh(name, profile) for name, profile in request["profiles"].items()}
    for key, member in request["members"].items():
        if member["section"] not in profiles:
            continue
        block = profiles[member["section"]]
        obj = bpy.data.objects.new("MEMBER_" + key, block)
        bpy.context.scene.collection.objects.link(obj)
        matrix = Matrix(member["axes"]).transposed().to_4x4()
        for index in range(3):
            matrix[index][0] = member["end"][index] - member["start"][index]
        matrix.translation = Vector(member["start"])
        obj.matrix_world = matrix
        output["members"][key] = {
            "origin": member["start"], "end": member["end"], "beta": member["beta"],
            "section": member["section"], "material": member["material"],
            "vertices": [list(matrix @ vertex.co) for vertex in block.vertices],
            "faces": [list(face.vertices) for face in block.polygons],
        }
    for key, support in request["supports"].items():
        block = mesh("SUPPORT_" + key, support["symbol"])
        output["supports"][key] = {
            "restraints": support["restraints"], "type": support["type"], "origin": support["origin"],
            "vertices": [list(Vector(support["origin"]) + vertex.co) for vertex in block.vertices],
            "faces": [list(face.vertices) for face in block.polygons],
        }
    for key, material in materials.items():
        shader = next(node for node in material.node_tree.nodes if node.type == "BSDF_PRINCIPLED")
        output["materials"][key] = {"color": list(shader.inputs["Base Color"].default_value[:3]),
                                    "metallic": shader.inputs["Metallic"].default_value,
                                    "roughness": shader.inputs["Roughness"].default_value}
    if request["joint"]:
        joint = sphere_geometry()
        output["joint"] = {"vertices": [list(v.co) for v in joint.vertices],
                           "faces": [list(f.vertices) for f in joint.polygons]}
    return output


if __name__ == "__main__":
    source, output = (Path(arg) for arg in sys.argv[sys.argv.index("--")+1:])
    request = json.loads(source.read_text(encoding="utf-8"))
    output.write_text(json.dumps(build(request), separators=(",", ":"), allow_nan=False), encoding="utf-8")
