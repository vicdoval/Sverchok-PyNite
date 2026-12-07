"""CPU-render the actual section meshes for visual QA; no viewport emulation."""
import importlib.util
import os
from pathlib import Path
import sys

import bpy
from mathutils import Vector

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('sverchok_structures', ROOT / '__init__.py',
                                            submodule_search_locations=[str(ROOT)])
module = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = module
spec.loader.exec_module(module)
from sverchok_structures.core.catalogue import section_from_catalogue
from sverchok_structures.core.model import assemble, member_set
from sverchok_structures.core.profiles import section_mesh

out = Path(os.environ.get('STRUCTURES_ARTIFACTS', str(ROOT / 'artifacts')))
out.mkdir(parents=True, exist_ok=True)
for obj in list(bpy.data.objects):
    bpy.data.objects.remove(obj, do_unlink=True)

scene = bpy.context.scene
scene.render.engine = 'CYCLES'
scene.cycles.device = 'CPU'
scene.cycles.samples = 16
scene.render.resolution_x = 1100
scene.render.resolution_y = 760
scene.render.resolution_percentage = 100
scene.world.color = (.35, .35, .35)
scene.view_settings.view_transform = 'Standard'


def material(name, color):
    mat = bpy.data.materials.new(name)
    mat.diffuse_color = (*color, 1)
    mat.use_nodes = True
    shader = mat.node_tree.nodes.get('Principled BSDF')
    shader.inputs['Base Color'].default_value = (*color, 1)
    shader.inputs['Roughness'].default_value = .45
    return mat


steel = material('Steel', (.36, .51, .65))
floor = material('Ground', (.87, .89, .91))
ink = material('Labels', (.035, .055, .08))
bpy.ops.object.camera_add(location=(5, -6, 4))
camera = bpy.context.object
camera.rotation_euler = (Vector((1, 0, 0)) - camera.location).to_track_quat('-Z', 'Y').to_euler()
camera.data.type = 'ORTHO'
camera.data.ortho_scale = 4.5
scene.camera = camera

for y, name in zip((-1.0, 0.0, 1.0), ('IPE 200', 'HEA 200', 'HEB 200')):
    section = section_from_catalogue(name)
    model = assemble([member_set([(0, y, 0), (2, y, 0)], [(0, 1)],
                                  sections=[section], up=(0, 0, 1))])
    geometry = section_mesh(model)
    mesh = bpy.data.meshes.new(name)
    mesh.from_pydata(geometry.vertices, [], geometry.faces)
    mesh.update()
    obj = bpy.data.objects.new(name, mesh)
    scene.collection.objects.link(obj)
    obj.data.materials.append(steel)
    text = bpy.data.curves.new(name + ' label', type='FONT')
    text.body = name
    text.align_x = 'CENTER'
    text.size = .115
    label = bpy.data.objects.new(name + ' label', text)
    label.location = (2.3, y, -.12)
    label.rotation_euler = (camera.location - label.location).to_track_quat('Z', 'Y').to_euler()
    scene.collection.objects.link(label)
    label.data.materials.append(ink)

bpy.ops.mesh.primitive_plane_add(size=200, location=(0, 0, -.2))
bpy.context.object.data.materials.append(floor)
bpy.ops.object.light_add(type='AREA', location=(1, -3, 5))
light = bpy.context.object
light.data.energy = 700
light.data.shape = 'DISK'
light.data.size = 4
light.rotation_euler = (Vector((1, 0, 0)) - light.location).to_track_quat('-Z', 'Y').to_euler()
scene.render.image_settings.file_format = 'PNG'
scene.render.filepath = str(out / 'steel_profiles.png')
bpy.ops.wm.save_as_mainfile(filepath=str(out / 'steel_profiles.blend'))
bpy.ops.render.render(write_still=True)
assert (out / 'steel_profiles.png').stat().st_size > 10000
print('STRUCTURES_PROFILE_RENDER_PASS')
