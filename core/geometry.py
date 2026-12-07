"""Preview and deformed geometry without Blender or PyNite imports."""
from math import dist
from .solver import FORCES, Result


def viewer_geometry(value, case_name="", deformation=1.0, diagram="NONE", diagram_scale=0.001):
    result = value if isinstance(value, Result) else None
    model = result.model if result else value
    base = (model.vertices, tuple((m.start, m.end) for m in model.members))
    deformed_vertices, deformed_edges, diagram_vertices, diagram_edges = [], [], [], []
    symbols, symbol_edges = [], []
    span = max((dist(model.vertices[m.start], model.vertices[m.end]) for m in model.members), default=1)
    size = max(span * 0.06, 0.001)
    def line(a, b):
        n = len(symbols)
        symbols.extend((a, b))
        symbol_edges.append((n, n + 1))
    for support in model.supports:
        p = model.vertices[support.target]
        for axis, active in enumerate(support.fixed):
            if active:
                # Translation constraints use negative axes; rotations positive axes.
                q = list(p)
                q[axis % 3] += size * (-1 if axis < 3 else 1)
                line(p, tuple(q))
    for load in model.loads:
        if load.kind == "GRAVITY":
            continue
        if load.kind == "NODE":
            p = model.vertices[load.target]
        else:
            member = model.members[load.target]
            p = tuple((a + b) / 2 for a, b in zip(model.vertices[member.start], model.vertices[member.end]))
        if load.value == 0:
            continue
        axis = "XYZ".index(load.direction[-1])
        # Symbol length is display-only, not a magnitude legend.
        q = list(p)
        q[axis] += size * 2 * (1 if load.value > 0 else -1)
        line(p, tuple(q))
        for side in (-1, 1):
            tip = list(q)
            tip[axis] -= size * 0.4 * (1 if load.value > 0 else -1)
            tip[(axis + 1) % 3] += side * size * 0.2
            line(tuple(q), tuple(tip))
    if result:
        case = result.case(case_name)
        component = FORCES.index(diagram) if diagram != "NONE" else None
        for member, samples in zip(model.members, case.members):
            a, b = model.vertices[member.start], model.vertices[member.end]
            length = dist(a, b)
            offset = len(deformed_vertices)
            previous = None
            for j, (x, displacement) in enumerate(zip(samples.positions, samples.displacements)):
                p = tuple(a[k] + (b[k] - a[k]) * x / length for k in range(3))
                deformed_vertices.append(tuple(p[k] + deformation * displacement[k] for k in range(3)))
                if j:
                    deformed_edges.append((offset + j - 1, offset + j))
                if component is not None:
                    # Fy/Mz in local y; Fz/My in local z. N/T use local y for display.
                    direction = samples.axes[2 if diagram in ("Vz", "My") else 1]
                    q = tuple(p[k] + diagram_scale * samples.forces[j][component] * direction[k] for k in range(3))
                    n = len(diagram_vertices)
                    diagram_vertices.extend((p, q))
                    diagram_edges.append((n, n + 1))
                    if previous is not None:
                        diagram_edges.append((previous, n + 1))
                    previous = n + 1
    return {"Original": base,
            "Deformed": (tuple(deformed_vertices), tuple(deformed_edges)),
            "Diagram": (tuple(diagram_vertices), tuple(diagram_edges)),
            "Symbols": (tuple(symbols), tuple(symbol_edges))}
