"""Run inside Blender to build a lit PBR scene from the dashboard's procedural mesh."""
from pathlib import Path
import sys

import bpy
from mathutils import Vector


def surface_detail(material, *, grain=False):
    if not material.use_nodes:
        return
    tree = material.node_tree
    shader = next(node for node in tree.nodes if node.type == "BSDF_PRINCIPLED")
    noise = tree.nodes.new("ShaderNodeTexNoise")
    coords = tree.nodes.new("ShaderNodeTexCoord")
    if grain:
        mapping = tree.nodes.new("ShaderNodeVectorMath")
        mapping.operation = "MULTIPLY"
        mapping.inputs[1].default_value = (.17, 4., 4.)
        tree.links.new(coords.outputs["Object"], mapping.inputs[0])
        tree.links.new(mapping.outputs["Vector"], noise.inputs["Vector"])
    else:
        tree.links.new(coords.outputs["Object"], noise.inputs["Vector"])
    noise.inputs["Scale"].default_value = 24 if material.name.startswith("Painted") else 8
    noise.inputs["Detail"].default_value = 3
    ramp = tree.nodes.new("ShaderNodeMapRange")
    roughness = shader.inputs["Roughness"].default_value
    ramp.inputs["To Min"].default_value = max(0, roughness-.07)
    ramp.inputs["To Max"].default_value = min(1, roughness+.07)
    tree.links.new(noise.outputs["Fac"], ramp.inputs["Value"])
    tree.links.new(ramp.outputs[0], shader.inputs["Roughness"])
    bump = tree.nodes.new("ShaderNodeBump")
    bump.inputs["Strength"].default_value = .15
    bump.inputs["Distance"].default_value = .01
    tree.links.new(noise.outputs["Fac"], bump.inputs["Height"])
    tree.links.new(bump.outputs["Normal"], shader.inputs["Normal"])


def build_scene(source, output, projection):
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.import_scene.gltf(filepath=str(source))
    scene = bpy.context.scene
    geometry = [obj for obj in scene.objects if obj.type == "MESH"]
    if not geometry:
        raise ValueError("The bridge export contains no mesh geometry.")
    collections = {}
    for obj in geometry:
        group = str(obj.get("group") or ("Presentation" if obj.get("visual_only") else "Steel"))
        if group not in collections:
            collections[group] = bpy.data.collections.new(group)
            scene.collection.children.link(collections[group])
        for collection in list(obj.users_collection):
            collection.objects.unlink(obj)
        collections[group].objects.link(obj)
    for material in bpy.data.materials:
        surface_detail(material)

    world = bpy.data.worlds.new("Neutral architectural environment")
    world.use_nodes = True
    scene.world = world
    background = world.node_tree.nodes.get("Background")
    background.inputs["Color"].default_value = (.57,.66,.75,1)
    background.inputs["Strength"].default_value = .65

    bounds = [obj.matrix_world @ Vector(corner) for obj in geometry for corner in obj.bound_box]
    low = Vector(tuple(min(p[i] for p in bounds) for i in range(3)))
    high = Vector(tuple(max(p[i] for p in bounds) for i in range(3)))
    center = (low+high)/2
    span = max((high-low).length, 1.)
    camera = bpy.data.objects.new("Bridge camera", bpy.data.cameras.new("Bridge camera"))
    scene.collection.objects.link(camera)
    scene.camera = camera
    camera.location = center + Vector((-.52,-1.15,.62)).normalized()*span*1.65
    camera.rotation_euler = (center-camera.location).to_track_quat("-Z","Y").to_euler()
    camera.data.type = "ORTHO" if projection == "orthographic" else "PERSP"
    camera.data.ortho_scale = span*1.2
    camera.data.lens = 42
    camera.data.clip_end = span*10

    sun_data = bpy.data.lights.new("Soft daylight", "SUN")
    sun_data.energy = 2.5
    sun_data.angle = .10
    sun = bpy.data.objects.new("Soft daylight", sun_data)
    scene.collection.objects.link(sun)
    sun.rotation_euler = Vector((.45,.32,-.83)).to_track_quat("-Z","Y").to_euler()

    scene.render.engine = "CYCLES"
    scene.cycles.samples = 48
    scene.cycles.use_denoising = True
    scene.render.resolution_x, scene.render.resolution_y = 2560,1440
    scene.render.resolution_percentage = 100
    scene.unit_settings.system = "METRIC"
    if output.suffix.lower() == ".png":
        scene.render.image_settings.file_format = "PNG"
        scene.render.filepath = str(output)
        bpy.ops.render.render(write_still=True)
    else:
        bpy.ops.wm.save_as_mainfile(filepath=str(output))


if __name__ == "__main__":
    source, output, projection = sys.argv[sys.argv.index("--")+1:]
    build_scene(Path(source), Path(output), projection)
