"""Headless integration checks. Run with --python-exit-code 1.

Environment: STRUCTURES_DEPS, SVERCHOK_PATH, STRUCTURES_ARTIFACTS.
"""
import os
from pathlib import Path
import sys
import importlib.util
import json
import math
import tempfile

ROOT = Path(__file__).resolve().parents[1]
if os.environ.get('STRUCTURES_DEPS'):
    sys.path.insert(0, os.environ['STRUCTURES_DEPS'])

import bpy
import addon_utils


def load_package(name, path):
    spec = importlib.util.spec_from_file_location(name, path / '__init__.py',
                                                submodule_search_locations=[str(path)])
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


addons = tempfile.TemporaryDirectory(prefix='structures-addons-')
addon_path = Path(addons.name)
(addon_path / 'sverchok').symlink_to(Path(os.environ['SVERCHOK_PATH']).resolve(), target_is_directory=True)
(addon_path / 'sverchok_structures').symlink_to(ROOT, target_is_directory=True)
sys.path.insert(0, str(addon_path))
addon_utils.enable('sverchok', default_set=True, persistent=True)
assert addon_utils.check('sverchok')[1], 'Sverchok registration failed'
addon_utils.enable('sverchok_structures', default_set=True, persistent=True)
assert addon_utils.check('sverchok_structures')[1], 'Structures registration failed'
import sverchok_structures as addon
from sverchok_structures.nodes import CLASSES
from sverchok.ui.nodeview_space_menu import get_add_node_menu
from sverchok.core.update_system import UpdateTree
from sverchok.core.tasks import tasks


def evaluate(tree):
    # force_update schedules a GUI timer; explicitly drain the graph in background.
    UpdateTree.reset_tree(tree)
    for _ in UpdateTree.main_update(tree):
        pass
    tasks.cancel()

for cls in CLASSES:
    assert get_add_node_menu().get_category(cls.bl_idname).name == 'Structures'

example_spec = importlib.util.spec_from_file_location('structures_example', ROOT / 'examples' / 'create_portal.py')
example = importlib.util.module_from_spec(example_spec)
example_spec.loader.exec_module(example)
tree = example.create_example('Structures - Cantilever', [(0, 0, 0), (3, 0, 0)], [(0, 1)], [0], [1], -1000)
nodes = tree.nodes
section = nodes['Section properties']
section.mode = 'MANUAL'
section.area = .01
section.iy = 8.333333333e-6
section.iz = 8.333333333e-6
evaluate(tree)
for n in nodes:
    if n.bl_idname.startswith('SvStructures'):
        assert not n.error, f'{n.name}: {n.error}'
result = nodes['Solve'].outputs['Result'].sv_get(deepcopy=False)[0][0]
expected = -1000 * 3 ** 3 / (3 * nodes['Steel'].young * section.iy)
assert math.isclose(result.case().translations[1][2], expected, rel_tol=2e-6)
assert math.isclose(result.case().reactions[0][2], 1000, rel_tol=1e-10)
assert nodes['Model preview'].outputs['Original Edges'].sv_get() == [[(0, 1)]]
assert len(nodes['Deformed and moments'].outputs['Deformed Vertices'].sv_get()[0]) == 11

# Disable Solve and ensure old results disappear while Assemble preview remains.
nodes['Solve'].enabled = False
evaluate(tree)
assert nodes['Solve'].outputs['Result'].sv_get(default=[]) == []
assert nodes['Assemble'].outputs['Model'].sv_get(deepcopy=False)[0][0].members
nodes['Solve'].enabled = True
evaluate(tree)

# Manual calculation keeps a matching result, clears stale results and propagates.
nodes['Solve'].automatic = False
nodes['Vertical loads'].magnitude = -2000
evaluate(tree)
assert nodes['Solve'].outputs['Result'].sv_get(default=[]) == []
bpy.ops.node.structures_calculate(tree_name=tree.name, node_name=nodes['Solve'].name)
evaluate(tree)
assert math.isclose(nodes['Solve'].outputs['Result'].sv_get(deepcopy=False)[0][0].case().reactions[0][2], 2000)

out = Path(os.environ.get('STRUCTURES_ARTIFACTS', str(ROOT / 'artifacts')))
out.mkdir(parents=True, exist_ok=True)

# Catalogue dropdowns and Z-up must control the real solver, not only preview.
nodes['Solve'].automatic = True
section.mode = 'CATALOGUE'
section.family = 'HEB'
section.profile = 'HEB 240'
nodes['Frame members'].orientation = 'Z_UP'
evaluate(tree)
catalogue_section = section.outputs['Section'].sv_get(deepcopy=False)[0][0]
assert catalogue_section.name == 'HEB 240'
catalogue_result = nodes['Solve'].outputs['Result'].sv_get(deepcopy=False)[0][0]
catalogue_expected = -2000 * 3**3 / (3 * nodes['Steel'].young * catalogue_section.Iz)
assert math.isclose(catalogue_result.case().translations[1][2], catalogue_expected, rel_tol=2e-6)
assert section.outputs['Source'].sv_get()[0][0].endswith('/node/16')

# Simulate a v0.1 interface and verify append-only migration preserves its links.
tree.sv_process = False
section.mode = 'MANUAL'
nodes['Frame members'].orientation = 'PYNITE'
for socket in list(section.outputs)[1:]:
    section.outputs.remove(socket)
section.inputs.remove(section.inputs['Profile Names'])
for name in ['Model preview', 'Deformed and moments']:
    for socket in list(nodes[name].outputs)[8:]:
        nodes[name].outputs.remove(socket)
link_count = len(tree.links)
tree.use_fake_user = True
tree.sv_process = True
compatibility_name = tree.name
tasks.cancel()
bpy.ops.wm.save_as_mainfile(filepath=str(out / 'compatibility_v0_1.blend'))
tasks.cancel()
bpy.ops.wm.open_mainfile(filepath=str(out / 'compatibility_v0_1.blend'))
tree = bpy.data.node_groups[compatibility_name]
evaluate(tree)
assert len(tree.links) == link_count
assert tree.nodes['Section properties'].outputs[0].name == 'Section'
assert 'Source' in tree.nodes['Section properties'].outputs
assert 'Section Faces' in tree.nodes['Model preview'].outputs
assert not tree.nodes['Solve'].error

# Saving/reopening must regenerate data and retain catalogue enum identifiers.
portal = example.create_catalogue_example()
portal.nodes['Section properties'].family = 'HEB'
portal.nodes['Section properties'].profile = 'HEB 240'
evaluate(portal)
for n in portal.nodes:
    if n.bl_idname.startswith('SvStructures'):
        assert not n.error, f'{n.name}: {n.error}'
portal_result = portal.nodes['Solve'].outputs['Result'].sv_get(deepcopy=False)[0][0]
assert math.isclose(sum(row[2] for row in portal_result.case().reactions), 20000, rel_tol=1e-9)
assert [m.section.name for m in portal_result.model.members] == ['HEB 200', 'IPE 300', 'HEB 200']
assert portal.nodes['Model preview'].outputs['Section Faces'].sv_get()[0]
assert len(portal.nodes['Model preview'].outputs['Local Axes Edges'].sv_get()[0]) == 9
for old in list(bpy.data.node_groups):
    if old != portal:
        bpy.data.node_groups.remove(old)
portal.use_fake_user = True
blend = out / 'steel_portal.blend'
bpy.ops.wm.save_as_mainfile(filepath=str(blend))
portal_name = portal.name
tasks.cancel()
bpy.ops.wm.open_mainfile(filepath=str(blend))
portal = bpy.data.node_groups[portal_name]
evaluate(portal)
assert not portal.nodes['Solve'].error
assert portal.nodes['Section properties'].profile == 'HEB 240'
assert portal.nodes['Section properties'].family == 'HEB'
assert portal.nodes['Solve'].outputs['Result'].sv_get(deepcopy=False)[0][0].cases
report = {'blender': bpy.app.version_string, 'engine': portal_result.engine_version,
          'nodes_registered': len(CLASSES), 'cantilever_tip_m': float(result.case().translations[1][2]),
          'cantilever_expected_m': expected, 'portal_vertical_reaction_N': 20000,
          'save_reload': 'passed', 'socket_migration_v0_1': 'passed',
          'catalogue_profiles': 66, 'z_up_catalogue_tip_m': float(catalogue_result.case().translations[1][2])}
(out / 'blender_report.json').write_text(json.dumps(report, indent=2))
for t in list(bpy.data.node_groups):
    bpy.data.node_groups.remove(t)
addon_utils.disable('sverchok_structures', default_set=True)
addon_utils.enable('sverchok_structures', default_set=True)
addon_utils.disable('sverchok_structures', default_set=True)
assert not any(c.name == 'Structures' for c in get_add_node_menu() if hasattr(c, 'name'))
print('STRUCTURES_BLENDER_PASS', json.dumps(report))
