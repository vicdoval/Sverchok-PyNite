"""Run in Blender's Text Editor with Sverchok and Sverchok Structures enabled.

Creates an editable portal with HEB columns, an IPE beam and fixed bases.
Geometry and target indices are stored in a standard Sverchok Text In+ JSON node.
"""
import json
import bpy


def create_example(name='Structures - Steel Portal', vertices=None, edges=None,
                   supports=None, load_targets=None, magnitude=-10000.0,
                   profiles=None, z_up=False):
    vertices = vertices if vertices is not None else [(0, 0, 0), (6, 0, 0), (0, 0, 3), (6, 0, 3)]
    edges = edges if edges is not None else [(0, 2), (2, 3), (3, 1)]
    supports = supports if supports is not None else [0, 1]
    load_targets = load_targets if load_targets is not None else [2, 3]
    tree = bpy.data.node_groups.new(name, 'SverchCustomTreeType')
    tree.sv_process = False
    text = bpy.data.texts.new(name + '.json')
    source_data = {'Vertices': ['v', [vertices]], 'Edges': ['s', [edges]],
                   'Supports': ['s', [supports]], 'Load Nodes': ['s', [load_targets]]}
    if profiles is not None:
        source_data['Profiles'] = ['s', [profiles]]
    text.from_string(json.dumps(source_data, indent=2))
    def node(type_name, name, x, y):
        value = tree.nodes.new(type_name)
        value.name = name
        value.location = (x, y)
        value.width = 220
        return value
    source = node('SvTextInNodeMK2', 'Geometry and targets', -950, 200)
    source.textmode = 'JSON'
    source.text = text.name
    source.load()
    material = node('SvStructuresMaterialNode', 'Steel', -950, -150)
    section = node('SvStructuresSectionNode', 'Section properties', -950, -430)
    # Exact circular hollow section; standard I/H profile catalogues follow separately.
    section.mode = 'TUBE'
    section.diameter = .2
    section.thickness = .008
    if profiles is not None:
        section.mode = 'CATALOGUE'
    members = node('SvStructuresMembersNode', 'Frame members', -600, 200)
    if z_up:
        members.orientation = 'Z_UP'
    support = node('SvStructuresSupportsNode', 'Fixed bases', -600, -100)
    load = node('SvStructuresLoadNode', 'Vertical loads', -600, -330)
    load.magnitude = magnitude
    combo = node('SvStructuresCombinationNode', 'Service', -600, -600)
    assembly = node('SvStructuresAssembleNode', 'Assemble', -250, 200)
    solver = node('SvStructuresSolveNode', 'Solve', 100, 200)
    preview = node('SvStructuresViewerNode', 'Model preview', 100, -130)
    preview.profiles = profiles is not None
    preview.local_axes = profiles is not None
    view = node('SvStructuresViewerNode', 'Deformed and moments', 450, 200)
    view.deformation = 50
    view.diagram = 'My'
    view.diagram_scale = .00003
    results = node('SvStructuresResultsNode', 'Numerical results', 450, -250)
    def link(a, out, b, inp):
        tree.links.new(a.outputs[out], b.inputs[inp])
    for out, target, inp in [('Vertices', members, 'Vertices'), ('Edges', members, 'Edges'),
                             ('Supports', support, 'Indices'), ('Load Nodes', load, 'Indices')]:
        link(source, out, target, inp)
    link(material, 'Material', members, 'Material')
    link(section, 'Section', members, 'Section')
    if profiles is not None:
        link(source, 'Profiles', section, 'Profile Names')
    for a, out, inp in [(members, 'Members', 'Members'), (support, 'Supports', 'Supports'),
                         (load, 'Loads', 'Loads'), (combo, 'Combination', 'Combinations')]:
        link(a, out, assembly, inp)
    link(assembly, 'Model', solver, 'Model')
    link(assembly, 'Model', preview, 'Model or Result')
    link(solver, 'Result', view, 'Model or Result')
    link(solver, 'Result', results, 'Result')
    tree.sv_process = True
    tree.force_update()
    for screen in bpy.data.screens:
        for area in screen.areas:
            if area.type == 'NODE_EDITOR':
                area.spaces.active.tree_type = 'SverchCustomTreeType'
                area.spaces.active.node_tree = tree
    return tree


def create_catalogue_example():
    return create_example('Structures - IPE and HEB Portal',
                          profiles=['HEB 200', 'IPE 300', 'HEB 200'], z_up=True)


if __name__ == '__main__':
    create_catalogue_example()
