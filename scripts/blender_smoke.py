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

# Saving/reopening must regenerate data from the node tree, not serialized solver objects.
out = Path(os.environ.get('STRUCTURES_ARTIFACTS', str(ROOT / 'artifacts')))
out.mkdir(parents=True, exist_ok=True)
portal = example.create_example()
evaluate(portal)
for n in portal.nodes:
    if n.bl_idname.startswith('SvStructures'):
        assert not n.error, f'{n.name}: {n.error}'
portal_result = portal.nodes['Solve'].outputs['Result'].sv_get(deepcopy=False)[0][0]
assert math.isclose(sum(row[2] for row in portal_result.case().reactions), 20000, rel_tol=1e-9)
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
assert portal.nodes['Solve'].outputs['Result'].sv_get(deepcopy=False)[0][0].cases
report = {'blender': bpy.app.version_string, 'engine': portal_result.engine_version,
          'nodes_registered': len(CLASSES), 'cantilever_tip_m': float(result.case().translations[1][2]),
          'cantilever_expected_m': expected, 'portal_vertical_reaction_N': 20000,
          'save_reload': 'passed'}
(out / 'blender_report.json').write_text(json.dumps(report, indent=2))
for t in list(bpy.data.node_groups):
    bpy.data.node_groups.remove(t)
addon_utils.disable('sverchok_structures', default_set=True)
addon_utils.enable('sverchok_structures', default_set=True)
addon_utils.disable('sverchok_structures', default_set=True)
assert not any(c.name == 'Structures' for c in get_add_node_menu() if hasattr(c, 'name'))
print('STRUCTURES_BLENDER_PASS', json.dumps(report))
