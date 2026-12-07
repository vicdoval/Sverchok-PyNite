"""Immutable input data. Units: m, N, Pa, kg and degrees (member rotation)."""
from dataclasses import dataclass
from math import dist, isfinite, pi
from numbers import Integral


def finite(value, label):
    value = float(value)
    if not isfinite(value):
        raise ValueError(f"{label} must be finite")
    return value


def positive(value, label):
    value = finite(value, label)
    if value <= 0:
        raise ValueError(f"{label} must be positive")
    return value


def point(value):
    if len(value) != 3:
        raise ValueError("A position must have three coordinates")
    return tuple(finite(x, "Coordinate") for x in value)


def index(value, count, label):
    if isinstance(value, bool) or not isinstance(value, Integral) or not 0 <= value < count:
        raise ValueError(f"{label} index {value!r} is outside 0..{count - 1}")
    return int(value)


@dataclass(frozen=True)
class Material:
    name: str = "Steel"
    E: float = 210e9
    nu: float = 0.3
    density: float = 7850.0  # mass per volume, never weight density
    fy: float = 355e6  # metadata for future design checks

    def __post_init__(self):
        positive(self.E, "E")
        if not -1 < finite(self.nu, "Poisson ratio") < 0.5:
            raise ValueError("Poisson ratio must be between -1 and 0.5")
        if finite(self.density, "Mass density") < 0:
            raise ValueError("Mass density cannot be negative")
        positive(self.fy, "Yield strength")

    @property
    def G(self):
        return self.E / (2 * (1 + self.nu))


@dataclass(frozen=True)
class Section:
    name: str = "Manual"
    A: float = 0.01
    Iy: float = 8.333333333333334e-6
    Iz: float = 8.333333333333334e-6
    J: float = 1.406e-5
    shape: str = ''
    dimensions: tuple = ()  # I: h,b,tw,tf,r; CIRCLE: d; TUBE: d,t, all metres
    source: str = ''
    reference_mass: float = 0.0  # catalogue value, kg/m; calculation uses density*A

    def __post_init__(self):
        for label in ("A", "Iy", "Iz", "J"):
            positive(getattr(self, label), label)
        dimensions = tuple(finite(v, 'Section dimension') for v in self.dimensions)
        object.__setattr__(self, 'dimensions', dimensions)
        expected = {'': 0, 'I': 5, 'CIRCLE': 1, 'TUBE': 2}
        if self.shape not in expected or len(dimensions) != expected[self.shape]:
            raise ValueError('Invalid section shape or dimensions')
        if any(v <= 0 for v in dimensions[:4]) or (self.shape == 'I' and dimensions[4] < 0):
            raise ValueError('Section dimensions must be positive (root radius may be zero)')
        if self.shape == 'I':
            h, b, tw, tf, r = dimensions
            if h <= 2 * tf or b <= tw or 2 * r >= h - 2 * tf or r >= (b - tw) / 2:
                raise ValueError('Inconsistent I-section dimensions')
        if self.shape == 'TUBE' and 2 * dimensions[1] >= dimensions[0]:
            raise ValueError('Tube thickness must be smaller than half the diameter')
        if finite(self.reference_mass, 'Catalogue mass') < 0:
            raise ValueError('Catalogue mass cannot be negative')

    @classmethod
    def circular(cls, diameter, thickness=None):
        d = positive(diameter, "Diameter")
        inner = 0.0
        if thickness is not None:
            t = positive(thickness, "Thickness")
            if 2 * t >= d:
                raise ValueError("Tube thickness must be smaller than half the diameter")
            inner = d - 2 * t
        inertia = pi * (d ** 4 - inner ** 4) / 64
        return cls("Circular" if thickness is None else "Circular tube",
                   pi * (d * d - inner * inner) / 4, inertia, inertia, 2 * inertia,
                   shape='CIRCLE' if thickness is None else 'TUBE',
                   dimensions=(d,) if thickness is None else (d, t))


@dataclass(frozen=True)
class Member:
    start: int
    end: int
    material: Material = Material()
    section: Section = Section()
    rotation: float = 0.0
    # Release bending moments about both transverse axes at either end.
    hinge_start: bool = False
    hinge_end: bool = False
    group: str = "Members"


@dataclass(frozen=True)
class MemberSet:
    vertices: tuple
    members: tuple

    def __post_init__(self):
        object.__setattr__(self, "vertices", tuple(point(v) for v in self.vertices))
        object.__setattr__(self, "members", tuple(self.members))
        for member in self.members:
            if not isinstance(member, Member):
                raise ValueError("Members must be Member objects")
            a = index(member.start, len(self.vertices), "Start node")
            b = index(member.end, len(self.vertices), "End node")
            if dist(self.vertices[a], self.vertices[b]) <= 1e-12:
                raise ValueError("Zero-length member")
            finite(member.rotation, "Rotation")


def member_set(vertices, edges, materials=(Material(),), sections=(Section(),),
               rotations=(0.0,), hinge_start=False, hinge_end=False, group="Members", up=None):
    """One property broadcasts; otherwise require exactly one per edge."""
    vertices = tuple(vertices)
    edges = tuple(edges)
    def expand(values, label):
        values = tuple(values)
        if len(values) not in (1, len(edges)):
            raise ValueError(f"{label}: supply one value or exactly {len(edges)} values")
        return values * len(edges) if len(values) == 1 else values
    mats = expand(materials, "Materials")
    secs = expand(sections, "Sections")
    rots = expand(rotations, "Rotations")
    members = []
    for edge, mat, sec, rot in zip(edges, mats, secs, rots):
        if len(edge) != 2:
            raise ValueError("Each edge must have two node indices")
        if not isinstance(mat, Material) or not isinstance(sec, Section):
            raise ValueError("Invalid material or section object")
        angle = finite(rot, "Rotation")
        if up is not None:
            from .frames import rotation_for_up
            a, b = index(edge[0], len(vertices), 'Start node'), index(edge[1], len(vertices), 'End node')
            angle += rotation_for_up(point(vertices[a]), point(vertices[b]), up)
        members.append(Member(edge[0], edge[1], mat, sec, angle,
                              hinge_start, hinge_end, group))
    return MemberSet(vertices, tuple(members))


@dataclass(frozen=True)
class Support:
    target: object  # assembled node index or a coordinate tuple
    fixed: tuple = (True, True, True, True, True, True)

    def __post_init__(self):
        if len(self.fixed) != 6 or not all(isinstance(v, bool) for v in self.fixed):
            raise ValueError("Support needs six booleans: Tx Ty Tz Rx Ry Rz")
        object.__setattr__(self, "fixed", tuple(self.fixed))
        if not isinstance(self.target, Integral):
            object.__setattr__(self, "target", point(self.target))


@dataclass(frozen=True)
class Load:
    kind: str = "NODE"  # NODE, MEMBER (uniform), GRAVITY
    target: object = 0
    direction: str = "FZ"
    value: float = -1000.0
    case: str = "Live"

    def __post_init__(self):
        choices = {"NODE": ("FX", "FY", "FZ", "MX", "MY", "MZ"),
                   "MEMBER": ("FX", "FY", "FZ"),
                   "GRAVITY": ("FX", "FY", "FZ")}
        if self.kind not in choices or self.direction not in choices[self.kind]:
            raise ValueError("Invalid load type or global direction")
        if not self.case.strip():
            raise ValueError("A load case needs a name")
        finite(self.value, "Load magnitude")
        if self.kind == "NODE" and not isinstance(self.target, Integral):
            object.__setattr__(self, "target", point(self.target))


@dataclass(frozen=True)
class Combination:
    name: str
    factors: tuple

    def __post_init__(self):
        if not self.name.strip() or not self.factors:
            raise ValueError("A combination needs a name and case factors")
        normalized = tuple((str(case), finite(factor, "Load factor"))
                           for case, factor in self.factors)
        if any(not c.strip() for c, f in normalized) or len({c for c, f in normalized}) != len(normalized):
            raise ValueError("Load case names must be nonempty and unique in a combination")
        object.__setattr__(self, "factors", normalized)


@dataclass(frozen=True)
class Model:
    vertices: tuple
    members: tuple
    supports: tuple
    loads: tuple
    combinations: tuple
    # Per source MemberSet: local node indices -> assembled node indices.
    node_maps: tuple
    diagnostics: tuple = ()

    @property
    def mass(self):
        return sum(m.material.density * m.section.A * dist(self.vertices[m.start], self.vertices[m.end])
                   for m in self.members)


def assemble(member_sets, supports=(), loads=(), combinations=(), merge=True, tolerance=0.0):
    """Merge only when requested. A crossing does not create an intersection node."""
    from dataclasses import replace
    tolerance = finite(tolerance, "Merge tolerance")
    if tolerance < 0:
        raise ValueError("Merge tolerance cannot be negative")
    vertices, members, maps, diagnostics = [], [], [], []
    exact = {}
    for group in member_sets:
        mapping = []
        for vertex in group.vertices:
            match = None
            if merge:
                if tolerance == 0:
                    match = exact.get(vertex)
                else:
                    # Deterministic first match. Spatial indexing can follow profiling.
                    match = next((i for i, v in enumerate(vertices) if dist(v, vertex) <= tolerance), None)
            if match is None:
                match = len(vertices)
                vertices.append(vertex)
                exact[vertex] = match
            mapping.append(match)
        maps.append(tuple(mapping))
        for m in group.members:
            a, b = mapping[m.start], mapping[m.end]
            if a == b or dist(vertices[a], vertices[b]) <= 1e-12:
                raise ValueError("Merging nodes collapsed a member; reduce merge tolerance")
            members.append(replace(m, start=a, end=b))
    if not members:
        raise ValueError("The structure has no members")
    def resolve(target):
        if isinstance(target, Integral):
            return index(target, len(vertices), "Node")
        p = point(target)
        matches = [i for i, v in enumerate(vertices) if dist(v, p) <= max(tolerance, 1e-12)]
        if len(matches) != 1:
            raise ValueError(f"Position {p} must identify exactly one node; found {len(matches)}")
        return matches[0]
    support_map = {}
    for s in supports:
        i = resolve(s.target)
        prior = support_map.get(i, (False,) * 6)
        support_map[i] = tuple(a or b for a, b in zip(prior, s.fixed))
    resolved_loads = []
    for load in loads:
        target = load.target
        if load.kind == "NODE":
            target = resolve(target)
        elif load.kind == "MEMBER":
            target = index(target, len(members), "Member")
        resolved_loads.append(replace(load, target=target))
    cases = {load.case for load in resolved_loads}
    combinations = tuple(combinations)
    if not combinations:
        combinations = tuple(Combination(case, ((case, 1.0),)) for case in sorted(cases))
    if len({c.name for c in combinations}) != len(combinations):
        raise ValueError("Combination names must be unique")
    for combo in combinations:
        missing = {c for c, f in combo.factors} - cases
        if missing:
            raise ValueError(f"Combination {combo.name!r} references unknown cases: {sorted(missing)}")
    used = {i for m in members for i in (m.start, m.end)}
    unused = set(range(len(vertices))) - used
    if unused:
        raise ValueError(f"Unconnected vertices: {sorted(unused)}; remove them before solving")
    # PyNite's physical members automatically connect to every interior node.
    # Require explicit edge subdivision so Assemble and Solve share the same graph.
    for member_index, member in enumerate(members):
        a, b = vertices[member.start], vertices[member.end]
        length = dist(a, b)
        unit = tuple((b[k] - a[k]) / length for k in range(3))
        collinear_tolerance = 1e-12 * (1 + length)
        for i, vertex in enumerate(vertices):
            if i in (member.start, member.end):
                continue
            offset = tuple(vertex[k] - a[k] for k in range(3))
            x = sum(offset[k] * unit[k] for k in range(3))
            if 0 < x < length:
                perpendicular = sum((offset[k] - x * unit[k]) ** 2 for k in range(3)) ** .5
                if perpendicular <= collinear_tolerance:
                    raise ValueError(f"Node {i} lies inside member {member_index}; split its edge explicitly")
    if not support_map:
        diagnostics.append("No supports: the solver will normally report a mechanism")
    if not resolved_loads:
        diagnostics.append("No loads defined: model preview only")
    diagnostics.append("Crossing members are not split automatically")
    return Model(tuple(vertices), tuple(members),
                 tuple(Support(i, fix) for i, fix in sorted(support_map.items())),
                 tuple(resolved_loads), combinations, tuple(maps), tuple(diagnostics))
