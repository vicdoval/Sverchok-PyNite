"""Run in Blender's Text Editor with Sverchok and Sverchok Structures enabled.

Creates an editable portal frame with two fixed columns and a rigid beam.
Geometry and target indices are stored in a standard Sverchok Text In+ JSON node.
"""
import json
import bpy


def create_example(name='Structures - Steel Portal', vertices=None, edges=None,
                   supports=None, load_targets=None, magnitude=-10000.0):
    vertices = vertices if vertices is not None else [(0, 0, 0), (6, 0, 0), (0, 0, 3), (6, 0, 3)]
    edges = edges if edges is not None else [(0, 2), (2, 3), (3, 1)]
    supports = supports if supports is not None else [0, 1]
    load_targets = load_targets if load_targets is not None else [2, 3]
    tree = bpy.data.node_groups.new(name, 'SverchCustomTreeType')
    tree.sv_process = False
    text = bpy.data.texts.new(name + '.json')
    text.from_string(json.dumps({'Vertices': ['v', [vertices]], 'Edges': ['s', [edges]],
                                 'Supports': ['s', [supports]], 'Load Nodes': ['s', [load_targets]]}, indent=2))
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
    members = node('SvStructuresMembersNode', 'Frame members', -600, 200)
    support = node('SvStructuresSupportsNode', 'Fixed bases', -600, -100)
    load = node('SvStructuresLoadNode', 'Vertical loads', -600, -330)
    load.magnitude = magnitude
    combo = node('SvStructuresCombinationNode', 'Service', -600, -600)
    assembly = node('SvStructuresAssembleNode', 'Assemble', -250, 200)
    solver = node('SvStructuresSolveNode', 'Solve', 100, 200)
    preview = node('SvStructuresViewerNode', 'Model preview', 100, -130)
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


if __name__ == '__main__':
    create_example()
