"""Sverchok UI. Custom immutable values travel through standard data sockets."""
import bpy
from bpy.app.handlers import persistent
from bpy.props import BoolProperty, EnumProperty, FloatProperty, IntProperty, StringProperty
from sverchok.node_tree import SverchCustomTreeNode
from sverchok.data_structure import updateNode

from ..core.model import (Material, Section, MemberSet, Support, Load, Combination, Model,
                          member_set, assemble)
from ..core.solver import Result, FORCES, solve
from ..core.geometry import viewer_geometry
from ..core.catalogue import profile_names, section_from_catalogue
from ..core.profiles import section_mesh, axes_geometry

_FAMILY_IDS = {'IPE': 10000, 'HEA': 20000, 'HEB': 30000}
_PROFILE_ITEMS = {family: tuple((name, name, 'ArcelorMittal Orange Book section', base + int(name.split()[1]))
                               for name in profile_names(family)) for family, base in _FAMILY_IDS.items()}


def profile_items(self, context):
    # Keep strings alive; numeric IDs must not change when more sizes are added.
    return _PROFILE_ITEMS[self.family]


def section_changed(self, context):
    if self.outputs:
        self.refresh_sockets()
    updateNode(self, context)


def family_changed(self, context):
    self.profile = self.family + ' 200'
    section_changed(self, context)


def collect(data, cls):
    if isinstance(data, cls):
        return [data]
    if isinstance(data, (tuple, list)):
        return [obj for group in data for obj in collect(group, cls)]
    label = '/'.join(c.__name__ for c in cls) if isinstance(cls, tuple) else cls.__name__
    raise ValueError(f"Expected {label}, received {type(data).__name__}")


def objects(node, name, cls):
    return collect(node.inputs[name].sv_get(default=[], deepcopy=False), cls)


def scalars(data):
    if isinstance(data, (tuple, list)):
        return [v for group in data for v in scalars(group)]
    return [data]


def values(node, name, default):
    return scalars(node.inputs[name].sv_get(default=[default], deepcopy=False))


def broadcast(sequence, count, label):
    if len(sequence) == 1:
        return sequence * count
    if len(sequence) != count:
        raise ValueError(f"{label}: expected one value or {count}, received {len(sequence)}")
    return sequence


def output(node, name, values):
    node.outputs[name].sv_set(values)


class StructuralNode:
    sv_category = "Structures"
    sv_default_color = (0.25, 0.38, 0.48)
    error: StringProperty(default="", options={'SKIP_SAVE'})

    def process(self):
        # Never leave previous successful results visible after a failed calculation.
        for socket in self.outputs:
            socket.sv_set([])
        self.error = ""
        try:
            self.calculate()
        except Exception as exc:
            self.error = str(exc)
            raise

    def draw_label(self):
        return self.bl_label

    def draw_buttons_ext(self, context, layout):
        if self.error:
            layout.label(text=self.error, icon='ERROR')


class SvStructuresMaterialNode(StructuralNode, SverchCustomTreeNode, bpy.types.Node):
    """Elastic material | Steel material for structural analysis, SI units."""
    bl_idname = 'SvStructuresMaterialNode'
    bl_label = 'Structural Material'
    material_name: StringProperty(name='Name', default='Steel', update=updateNode)
    young: FloatProperty(name='E [Pa]', default=210e9, min=1, update=updateNode)
    poisson: FloatProperty(name='Poisson ratio', default=0.3, min=-0.99, max=0.499, update=updateNode)
    density: FloatProperty(name='Density [kg/m³]', default=7850, min=0, update=updateNode)
    yield_strength: FloatProperty(name='fy [Pa]', default=355e6, min=1, update=updateNode)

    def sv_init(self, context):
        for name, prop in [('E', 'young'), ('Poisson', 'poisson'), ('Density', 'density'), ('fy', 'yield_strength')]:
            self.inputs.new('SvStringsSocket', name).prop_name = prop
        self.outputs.new('SvStringsSocket', 'Material')

    def draw_buttons(self, context, layout):
        layout.prop(self, 'material_name')

    def calculate(self):
        arrays = [values(self, name, [getattr(self, prop)]) for name, prop in
                  [('E', 'young'), ('Poisson', 'poisson'), ('Density', 'density'), ('fy', 'yield_strength')]]
        count = max(map(len, arrays))
        arrays = [broadcast(a, count, label) for a, label in zip(arrays, ('E', 'Poisson', 'Density', 'fy'))]
        output(self, 'Material', [[Material(self.material_name, *row) for row in zip(*arrays)]])


class SvStructuresSectionNode(StructuralNode, SverchCustomTreeNode, bpy.types.Node):
    """Cross section | IPE HEA HEB catalogue, manual properties and circular sections."""
    bl_idname = 'SvStructuresSectionNode'
    bl_label = 'Structural Section'
    mode: EnumProperty(name='Section', items=[('MANUAL', 'Manual', ''), ('CIRCLE', 'Circular', ''),
                                            ('TUBE', 'Circular tube', ''), ('CATALOGUE', 'Steel catalogue', '')], default='MANUAL', update=section_changed)
    family: EnumProperty(name='Family', items=[(s, s, '') for s in ('IPE', 'HEA', 'HEB')], update=family_changed)
    profile: EnumProperty(name='Profile', items=profile_items, default=10200, update=updateNode)
    section_name: StringProperty(name='Name', default='Manual', update=updateNode)
    area: FloatProperty(name='A [m²]', default=0.01, min=1e-12, precision=6, update=updateNode)
    iy: FloatProperty(name='Iy [m⁴]', default=8.333333333e-6, min=1e-15, precision=9, update=updateNode)
    iz: FloatProperty(name='Iz [m⁴]', default=8.333333333e-6, min=1e-15, precision=9, update=updateNode)
    torsion: FloatProperty(name='J [m⁴]', default=1.406e-5, min=1e-15, precision=9, update=updateNode)
    diameter: FloatProperty(name='Diameter [m]', default=0.1, min=1e-8, update=updateNode)
    thickness: FloatProperty(name='Thickness [m]', default=0.005, min=1e-8, update=updateNode)

    def sv_init(self, context):
        for name, prop in [('A', 'area'), ('Iy', 'iy'), ('Iz', 'iz'), ('J', 'torsion'),
                           ('Diameter', 'diameter'), ('Thickness', 'thickness')]:
            self.inputs.new('SvStringsSocket', name).prop_name = prop
        self.outputs.new('SvStringsSocket', 'Section')
        self.refresh_sockets()

    def refresh_sockets(self):
        changed = False
        if 'Profile Names' not in self.inputs:
            self.inputs.new('SvStringsSocket', 'Profile Names')
            changed = True
        for name in ['A', 'Iy', 'Iz', 'J', 'Dimensions', 'Source', 'Info']:
            if name not in self.outputs:
                self.outputs.new('SvStringsSocket', name)
                changed = True
        active = {'MANUAL': {'A', 'Iy', 'Iz', 'J'}, 'CIRCLE': {'Diameter'},
                  'TUBE': {'Diameter', 'Thickness'}, 'CATALOGUE': {'Profile Names'}}[self.mode]
        for socket in self.inputs:
            socket.hide = socket.name not in active
        return changed

    def draw_buttons(self, context, layout):
        layout.prop(self, 'mode', text='')
        if self.mode == 'CATALOGUE':
            layout.prop(self, 'family', text='')
            layout.prop(self, 'profile', text='')
        elif self.mode == 'MANUAL':
            layout.prop(self, 'section_name')

    def calculate(self):
        self.refresh_sockets()
        if self.mode == 'CATALOGUE':
            sections = [section_from_catalogue(name) for name in values(self, 'Profile Names', [self.profile])]
        else:
            fields = [('A', 'area'), ('Iy', 'iy'), ('Iz', 'iz'), ('J', 'torsion')] if self.mode == 'MANUAL' else [('Diameter', 'diameter')]
            if self.mode == 'TUBE':
                fields.append(('Thickness', 'thickness'))
            arrays = [values(self, name, [getattr(self, prop)]) for name, prop in fields]
            count = max(map(len, arrays))
            arrays = [broadcast(a, count, label) for a, (label, _) in zip(arrays, fields)]
            sections = [Section(self.section_name, *row) if self.mode == 'MANUAL' else Section.circular(*row)
                        for row in zip(*arrays)]
        output(self, 'Section', [sections])
        for name in ['A', 'Iy', 'Iz', 'J']:
            output(self, name, [[getattr(s, name) for s in sections]])
        output(self, 'Dimensions', [[list(s.dimensions) for s in sections]])
        output(self, 'Source', [[s.source for s in sections]])
        output(self, 'Info', [[f'{s.name}: local y = section depth; catalogue mass {s.reference_mass:g} kg/m'
                                if s.source else f'{s.name}: SI units' for s in sections]])


class SvStructuresMembersNode(StructuralNode, SverchCustomTreeNode, bpy.types.Node):
    """Frame members | Indexed geometry, material, section and local rotation."""
    bl_idname = 'SvStructuresMembersNode'
    bl_label = 'Structural Members'
    group: StringProperty(name='Group', default='Members', update=updateNode)
    rotation: FloatProperty(name='Rotation [deg]', default=0, update=updateNode)
    orientation: EnumProperty(name='Section depth reference', items=[('PYNITE', 'PyNite default', 'Existing local-axis convention'),
                            ('Z_UP', 'Z up', 'Depth toward global Z; vertical members fall back to global X')], default='PYNITE', update=updateNode)
    hinge_start: BoolProperty(name='Hinge start', default=False, update=updateNode)
    hinge_end: BoolProperty(name='Hinge end', default=False, update=updateNode)

    def sv_init(self, context):
        self.inputs.new('SvVerticesSocket', 'Vertices')
        for name in ['Edges', 'Material', 'Section']:
            self.inputs.new('SvStringsSocket', name)
        self.inputs.new('SvStringsSocket', 'Rotation').prop_name = 'rotation'
        self.outputs.new('SvStringsSocket', 'Members')

    def draw_buttons(self, context, layout):
        layout.prop(self, 'group')
        layout.prop(self, 'orientation', text='')
        layout.prop(self, 'hinge_start')
        layout.prop(self, 'hinge_end')

    def calculate(self):
        verts = self.inputs['Vertices'].sv_get(default=[], deepcopy=False)
        edges = self.inputs['Edges'].sv_get(default=[], deepcopy=False)
        count = max(len(verts), len(edges))
        if not count:
            return
        verts, edges = broadcast(verts, count, 'Vertex objects'), broadcast(edges, count, 'Edge objects')
        mats = objects(self, 'Material', Material) or [Material()]
        secs = objects(self, 'Section', Section) or [Section()]
        rots = values(self, 'Rotation', [self.rotation])
        output(self, 'Members', [[member_set(v, e, mats, secs, rots, self.hinge_start,
                                             self.hinge_end, self.group, up=(0, 0, 1) if self.orientation == 'Z_UP' else None)
                                   for v, e in zip(verts, edges)]])


class SvStructuresSupportsNode(StructuralNode, SverchCustomTreeNode, bpy.types.Node):
    """Supports | Restrained translations and rotations in global axes."""
    bl_idname = 'SvStructuresSupportsNode'
    bl_label = 'Structural Supports'
    mode: EnumProperty(name='Targets', items=[('INDEX', 'Node indices', ''), ('POSITION', 'Positions', '')], update=updateNode)
    tx: BoolProperty(name='Tx', default=True, update=updateNode)
    ty: BoolProperty(name='Ty', default=True, update=updateNode)
    tz: BoolProperty(name='Tz', default=True, update=updateNode)
    rx: BoolProperty(name='Rx', default=True, update=updateNode)
    ry: BoolProperty(name='Ry', default=True, update=updateNode)
    rz: BoolProperty(name='Rz', default=True, update=updateNode)

    def sv_init(self, context):
        self.inputs.new('SvStringsSocket', 'Indices')
        self.inputs.new('SvVerticesSocket', 'Positions')
        self.outputs.new('SvStringsSocket', 'Supports')

    def draw_buttons(self, context, layout):
        layout.prop(self, 'mode', text='')
        for names in [('tx', 'ty', 'tz'), ('rx', 'ry', 'rz')]:
            row = layout.row(align=True)
            for name in names:
                row.prop(self, name, toggle=True)

    def calculate(self):
        targets = values(self, 'Indices', [0]) if self.mode == 'INDEX' else [tuple(p) for g in self.inputs['Positions'].sv_get(default=[], deepcopy=False) for p in g]
        fixed = tuple(getattr(self, name) for name in ('tx', 'ty', 'tz', 'rx', 'ry', 'rz'))
        output(self, 'Supports', [[Support(t, fixed) for t in targets]])


class SvStructuresLoadNode(StructuralNode, SverchCustomTreeNode, bpy.types.Node):
    """Structural loads | Global nodal loads, uniform member loads and self weight."""
    bl_idname = 'SvStructuresLoadNode'
    bl_label = 'Structural Load'
    kind: EnumProperty(name='Type', items=[('NODE', 'Nodal', 'N or N·m'), ('MEMBER', 'Uniform member', 'N/m'),
                                         ('GRAVITY', 'Gravity', 'Signed multiple of standard gravity')], update=updateNode)
    mode: EnumProperty(name='Targets', items=[('INDEX', 'Indices', ''), ('POSITION', 'Node positions', '')], update=updateNode)
    direction: EnumProperty(name='Global direction', items=[(s, s, '') for s in ('FX', 'FY', 'FZ', 'MX', 'MY', 'MZ')], default='FZ', update=updateNode)
    magnitude: FloatProperty(name='Magnitude', default=-1000, update=updateNode)
    case_name: StringProperty(name='Case', default='Live', update=updateNode)

    def sv_init(self, context):
        self.inputs.new('SvStringsSocket', 'Indices')
        self.inputs.new('SvVerticesSocket', 'Positions')
        self.inputs.new('SvStringsSocket', 'Magnitude').prop_name = 'magnitude'
        self.outputs.new('SvStringsSocket', 'Loads')

    def draw_buttons(self, context, layout):
        layout.prop(self, 'kind', text='')
        if self.kind == 'NODE':
            layout.prop(self, 'mode', text='')
        layout.prop(self, 'direction')
        layout.prop(self, 'case_name')
        if self.kind == 'GRAVITY':
            layout.label(text='Magnitude: -1 = downward 1g')

    def calculate(self):
        if self.kind == 'GRAVITY':
            targets = [0]
        elif self.kind == 'NODE' and self.mode == 'POSITION':
            targets = [tuple(p) for g in self.inputs['Positions'].sv_get(default=[], deepcopy=False) for p in g]
        else:
            targets = values(self, 'Indices', [0])
        magnitudes = broadcast(values(self, 'Magnitude', [self.magnitude]), len(targets), 'Magnitudes')
        output(self, 'Loads', [[Load(self.kind, t, self.direction, v, self.case_name) for t, v in zip(targets, magnitudes)]])


class SvStructuresCombinationNode(StructuralNode, SverchCustomTreeNode, bpy.types.Node):
    """Load combination | Explicit case factors; no automatic code combinations."""
    bl_idname = 'SvStructuresCombinationNode'
    bl_label = 'Load Combination'
    combo_name: StringProperty(name='Name', default='Service', update=updateNode)

    def sv_init(self, context):
        self.inputs.new('SvStringsSocket', 'Cases')
        self.inputs.new('SvStringsSocket', 'Factors')
        self.outputs.new('SvStringsSocket', 'Combination')

    def draw_buttons(self, context, layout):
        layout.prop(self, 'combo_name')

    def calculate(self):
        cases = values(self, 'Cases', ['Live'])
        factors = broadcast(values(self, 'Factors', [1.0]), len(cases), 'Factors')
        output(self, 'Combination', [[Combination(self.combo_name, tuple(zip(cases, factors)))]])


class SvStructuresAssembleNode(StructuralNode, SverchCustomTreeNode, bpy.types.Node):
    """Assemble structure | Build and validate an immutable model, without solving."""
    bl_idname = 'SvStructuresAssembleNode'
    bl_label = 'Assemble Structure'
    merge: BoolProperty(name='Merge coincident nodes', default=True, update=updateNode)
    tolerance: FloatProperty(name='Tolerance [m]', default=0, min=0, precision=6, update=updateNode)

    def sv_init(self, context):
        for name in ['Members', 'Supports', 'Loads', 'Combinations']:
            self.inputs.new('SvStringsSocket', name)
        for name, socket in [('Model', 'SvStringsSocket'), ('Vertices', 'SvVerticesSocket'),
                             ('Edges', 'SvStringsSocket'), ('Node Maps', 'SvStringsSocket'),
                             ('Mass', 'SvStringsSocket'), ('Info', 'SvStringsSocket')]:
            self.outputs.new(socket, name)

    def draw_buttons(self, context, layout):
        layout.prop(self, 'merge')
        if self.merge:
            layout.prop(self, 'tolerance')

    def calculate(self):
        groups = objects(self, 'Members', MemberSet)
        if not groups:
            return
        model = assemble(groups, objects(self, 'Supports', Support), objects(self, 'Loads', Load),
                         objects(self, 'Combinations', Combination), self.merge, self.tolerance)
        output(self, 'Model', [[model]])
        output(self, 'Vertices', [list(model.vertices)])
        output(self, 'Edges', [[(m.start, m.end) for m in model.members]])
        output(self, 'Node Maps', [list(model.node_maps)])
        output(self, 'Mass', [[model.mass]])
        output(self, 'Info', [list(model.diagnostics)])


_solutions = {}


class STRUCTURES_OT_calculate(bpy.types.Operator):
    bl_idname = 'node.structures_calculate'
    bl_label = 'Calculate Structure'
    tree_name: StringProperty()
    node_name: StringProperty()

    def execute(self, context):
        tree = bpy.data.node_groups.get(self.tree_name)
        node = tree.nodes.get(self.node_name) if tree else None
        if node is None:
            return {'CANCELLED'}
        node.run_requested = True
        node.process_node(context)
        return {'FINISHED'}


class SvStructuresSolveNode(StructuralNode, SverchCustomTreeNode, bpy.types.Node):
    """Solve structure | Linear 3D frame analysis with PyNite."""
    bl_idname = 'SvStructuresSolveNode'
    bl_label = 'Solve Structure'
    enabled: BoolProperty(name='Calculate', default=True, update=updateNode)
    automatic: BoolProperty(name='Automatic', default=True, update=updateNode)
    run_requested: BoolProperty(default=False, options={'SKIP_SAVE'})
    sparse: BoolProperty(name='Sparse solver', default=True, update=updateNode)
    samples: IntProperty(name='Samples per member', default=11, min=2, max=1001, update=updateNode)

    def sv_init(self, context):
        self.inputs.new('SvStringsSocket', 'Model')
        for name in ['Result', 'Info']:
            self.outputs.new('SvStringsSocket', name)

    def draw_buttons(self, context, layout):
        layout.prop(self, 'enabled')
        layout.prop(self, 'automatic')
        if not self.automatic:
            op = layout.operator('node.structures_calculate', text='Calculate')
            op.tree_name, op.node_name = self.id_data.name, self.name
        layout.prop(self, 'samples')
        layout.prop(self, 'sparse')

    def calculate(self):
        if not self.enabled:
            _solutions.pop(self.as_pointer(), None)
            return
        models = objects(self, 'Model', Model)
        key = (tuple(models), self.samples, self.sparse)
        cached = _solutions.get(self.as_pointer())
        requested = self.run_requested
        self.run_requested = False
        if cached and cached[0] == key and not requested:
            results = cached[1]
        elif self.automatic or requested:
            _solutions.pop(self.as_pointer(), None)
            results = [solve(model, self.samples, self.sparse) for model in models]
            _solutions[self.as_pointer()] = (key, results)
        else:
            _solutions.pop(self.as_pointer(), None)
            output(self, 'Info', [['Inputs changed; press Calculate']])
            return
        output(self, 'Result', [results])
        output(self, 'Info', [[f'PyNite {r.engine_version}: {len(r.cases)} combinations' for r in results]])

    def sv_free(self):
        _solutions.pop(self.as_pointer(), None)

    def sv_copy(self, original):
        self.run_requested = False


class SvStructuresResultsNode(StructuralNode, SverchCustomTreeNode, bpy.types.Node):
    """Structural results | Nodal translations, rotations, reactions and member forces."""
    bl_idname = 'SvStructuresResultsNode'
    bl_label = 'Structural Results'
    case_name: StringProperty(name='Combination (empty = first)', default='', update=updateNode)

    def sv_init(self, context):
        self.inputs.new('SvStringsSocket', 'Result')
        for name in ['Translations', 'Rotations', 'Reactions', 'Positions', *FORCES, 'Combinations']:
            self.outputs.new('SvStringsSocket', name)

    def draw_buttons(self, context, layout):
        layout.prop(self, 'case_name', text='Case')

    def calculate(self):
        results = objects(self, 'Result', Result)
        cases = [r.case(self.case_name) for r in results]
        for name, attr in [('Translations', 'translations'), ('Rotations', 'rotations'), ('Reactions', 'reactions')]:
            output(self, name, [list(getattr(c, attr)) for c in cases])
        output(self, 'Positions', [[list(m.positions) for m in c.members] for c in cases])
        for i, name in enumerate(FORCES):
            output(self, name, [[[row[i] for row in m.forces] for m in c.members] for c in cases])
        output(self, 'Combinations', [[c.name for c in r.cases] for r in results])


_handlers = {}
_viewer_geometries = {}


@persistent
def reset_runtime(_):
    for handle in list(_handlers.values()):
        bpy.types.SpaceView3D.draw_handler_remove(handle, 'WINDOW')
    _handlers.clear()
    _viewer_geometries.clear()
    _solutions.clear()


def clear_handler(node):
    item = _handlers.pop(node.as_pointer(), None)
    if item:
        bpy.types.SpaceView3D.draw_handler_remove(item, 'WINDOW')


def draw_lines(data):
    import gpu
    from gpu_extras.batch import batch_for_shader
    depth, blend = gpu.state.depth_test_get(), gpu.state.blend_get()
    try:
        gpu.state.depth_test_set('LESS_EQUAL')
        gpu.state.blend_set('ALPHA')
        shader = gpu.shader.from_builtin('UNIFORM_COLOR')
        colors = {'Original': (0.55, 0.65, 0.75, 1), 'Deformed': (0.15, 0.9, 0.4, 1),
                  'Diagram': (1, 0.45, 0.12, 1), 'Symbols': (0.8, 0.25, 0.8, 1),
                  'Profiles': (0.65, 0.8, 0.95, 1), 'AxisX': (1, .2, .15, 1),
                  'AxisY': (.2, 1, .2, 1), 'AxisZ': (.2, .45, 1, 1)}
        for item in data:
            for name, (vertices, edges) in item.items():
                if not edges:
                    continue
                shader.bind()
                shader.uniform_float('color', colors[name])
                batch_for_shader(shader, 'LINES', {'pos': vertices}, indices=edges).draw(shader)
    finally:
        gpu.state.depth_test_set(depth)
        gpu.state.blend_set(blend)


class SvStructuresViewerNode(StructuralNode, SverchCustomTreeNode, bpy.types.Node):
    """Structural viewer | Preview a model or view deformed shapes and force diagrams."""
    bl_idname = 'SvStructuresViewerNode'
    bl_label = 'Structural Viewer'
    visible: BoolProperty(name='Show in viewport', default=True, update=updateNode)
    case_name: StringProperty(name='Combination', default='', update=updateNode)
    deformation: FloatProperty(name='Deformation scale', default=1, update=updateNode)
    diagram: EnumProperty(name='Diagram', items=[('NONE', 'None', '')] + [(s, s, '') for s in FORCES], update=updateNode)
    diagram_scale: FloatProperty(name='Diagram scale [m/unit]', default=0.001, update=updateNode)
    profiles: BoolProperty(name='Show section profiles', default=False, update=updateNode)
    profile_scale: FloatProperty(name='Section display scale', default=1, min=.001, update=updateNode)
    local_axes: BoolProperty(name='Show local axes', default=False, update=updateNode)
    axes_scale: FloatProperty(name='Axes length [m]', default=.25, min=.001, update=updateNode)

    def sv_init(self, context):
        self.inputs.new('SvStringsSocket', 'Model or Result')
        for name in ['Original', 'Deformed', 'Diagram', 'Symbols']:
            self.outputs.new('SvVerticesSocket', name + ' Vertices')
            self.outputs.new('SvStringsSocket', name + ' Edges')
        self.ensure_sockets()

    def ensure_sockets(self):
        changed = False
        for name, kind in [('Section Vertices', 'SvVerticesSocket'), ('Section Edges', 'SvStringsSocket'),
                           ('Section Faces', 'SvStringsSocket'), ('Local Axes Vertices', 'SvVerticesSocket'),
                           ('Local Axes Edges', 'SvStringsSocket'), ('Info', 'SvStringsSocket')]:
            if name not in self.outputs:
                self.outputs.new(kind, name)
                changed = True
        return changed

    def draw_buttons(self, context, layout):
        layout.prop(self, 'visible')
        layout.prop(self, 'case_name', text='Case')
        layout.prop(self, 'deformation')
        layout.prop(self, 'diagram')
        if self.diagram != 'NONE':
            layout.prop(self, 'diagram_scale')
        layout.prop(self, 'profiles')
        if self.profiles:
            layout.prop(self, 'profile_scale')
        layout.prop(self, 'local_axes')
        if self.local_axes:
            layout.prop(self, 'axes_scale')

    def sv_free(self):
        clear_handler(self)
        _viewer_geometries.pop(self.as_pointer(), None)

    def show_viewport(self, to_show):
        clear_handler(self)
        data = _viewer_geometries.get(self.as_pointer())
        if to_show and self.visible and data and not bpy.app.background:
            _handlers[self.as_pointer()] = bpy.types.SpaceView3D.draw_handler_add(draw_lines, (data,), 'WINDOW', 'POST_VIEW')

    def calculate(self):
        clear_handler(self)
        _viewer_geometries.pop(self.as_pointer(), None)
        self.ensure_sockets()
        data = collect(self.inputs['Model or Result'].sv_get(default=[], deepcopy=False), (Model, Result))
        geometries = [viewer_geometry(v, self.case_name, self.deformation, self.diagram, self.diagram_scale) for v in data]
        for name in ['Original', 'Deformed', 'Diagram', 'Symbols']:
            output(self, name + ' Vertices', [list(g[name][0]) for g in geometries])
            output(self, name + ' Edges', [list(g[name][1]) for g in geometries])
        meshes = [section_mesh(v, self.profile_scale) for v in data] if self.profiles else []
        for name, attr in [('Section Vertices', 'vertices'), ('Section Edges', 'edges'), ('Section Faces', 'faces')]:
            output(self, name, [list(getattr(m, attr)) for m in meshes])
        for geometry, mesh in zip(geometries, meshes):
            geometry['Profiles'] = (mesh.vertices, mesh.edges)
        axes = [axes_geometry(v, self.axes_scale) for v in data] if self.local_axes else []
        axis_vertices, axis_edges = [], []
        for geometry, axis_data in zip(geometries, axes):
            geometry.update(axis_data)
            vertices, edges = [], []
            for points, links in axis_data.values():
                offset = len(vertices)
                vertices.extend(points)
                edges.extend((a + offset, b + offset) for a, b in links)
            axis_vertices.append(vertices)
            axis_edges.append(edges)
        output(self, 'Local Axes Vertices', axis_vertices)
        output(self, 'Local Axes Edges', axis_edges)
        output(self, 'Info', [[f'No profile geometry for manual-section members: {m.missing}'
                               if m.missing else 'Original section geometry; deformed centre line is separate' for m in meshes]])
        _viewer_geometries[self.as_pointer()] = geometries
        self.show_viewport(self.id_data.sv_show)
        for screen in bpy.data.screens:
            for area in screen.areas:
                if area.type == 'VIEW_3D':
                    area.tag_redraw()


CLASSES = (SvStructuresMaterialNode, SvStructuresSectionNode, SvStructuresMembersNode,
           SvStructuresSupportsNode, SvStructuresLoadNode, SvStructuresCombinationNode,
           SvStructuresAssembleNode, SvStructuresSolveNode, SvStructuresResultsNode,
           SvStructuresViewerNode)
_menu = None


@persistent
def migrate_sockets(_):
    # Append only: existing socket indices and links from v0.1 are retained.
    for tree in bpy.data.node_groups:
        if tree.bl_idname != 'SverchCustomTreeType':
            continue
        changed = False
        for node in tree.nodes:
            if node.bl_idname == 'SvStructuresSectionNode':
                changed = node.refresh_sockets() or changed
            elif node.bl_idname == 'SvStructuresViewerNode':
                changed = node.ensure_sockets() or changed
        if changed:
            tree.force_update()


def migrate_after_enable():
    # Blender restricts bpy.data during addon registration; defer existing trees.
    migrate_sockets(None)
    return None


def register():
    global _menu
    bpy.utils.register_class(STRUCTURES_OT_calculate)
    for cls in CLASSES:
        bpy.utils.register_class(cls)
    from sverchok.ui.nodeview_space_menu import get_add_node_menu
    root = get_add_node_menu()
    root.append_from_config([{'Structures': [c.bl_idname for c in CLASSES]}])
    _menu = next(c for c in root if getattr(c, 'name', '') == 'Structures')
    _menu.register()
    if reset_runtime not in bpy.app.handlers.load_pre:
        bpy.app.handlers.load_pre.append(reset_runtime)
    if migrate_sockets not in bpy.app.handlers.load_post:
        bpy.app.handlers.load_post.append(migrate_sockets)
    bpy.app.timers.register(migrate_after_enable, first_interval=0.0)


def unregister():
    global _menu
    reset_runtime(None)
    if reset_runtime in bpy.app.handlers.load_pre:
        bpy.app.handlers.load_pre.remove(reset_runtime)
    if migrate_sockets in bpy.app.handlers.load_post:
        bpy.app.handlers.load_post.remove(migrate_sockets)
    if bpy.app.timers.is_registered(migrate_after_enable):
        bpy.app.timers.unregister(migrate_after_enable)
    if _menu:
        from sverchok.ui.nodeview_space_menu import get_add_node_menu
        if _menu.is_registered:
            _menu.unregister()
        root = get_add_node_menu()
        if _menu in root.menu_cls.draw_data:
            root.menu_cls.draw_data.remove(_menu)
        _menu = None
    for cls in reversed(CLASSES):
        if bpy.types.Node.bl_rna_get_subclass_py(cls.bl_idname) is cls:
            bpy.utils.unregister_class(cls)
    if bpy.types.Operator.bl_rna_get_subclass_py('NODE_OT_structures_calculate') is STRUCTURES_OT_calculate:
        bpy.utils.unregister_class(STRUCTURES_OT_calculate)
