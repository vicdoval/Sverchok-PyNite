"""PyNite adapter. Each solve owns its FEModel3D; inputs are never mutated."""
from dataclasses import dataclass
from importlib.metadata import version
from math import dist, isfinite

from .model import Model

GRAVITY = 9.80665
FORCES = ("N", "Vy", "Vz", "T", "My", "Mz")


@dataclass(frozen=True)
class MemberResult:
    positions: tuple
    forces: tuple  # rows: N, Vy, Vz, T, My, Mz (PyNite local convention)
    displacements: tuple  # full global displacement at each sample
    axes: tuple  # local x, y, z expressed in global coordinates


@dataclass(frozen=True)
class CaseResult:
    name: str
    translations: tuple
    rotations: tuple
    reactions: tuple  # every node: FX FY FZ MX MY MZ, global
    members: tuple


@dataclass(frozen=True)
class Result:
    model: Model
    cases: tuple
    engine_version: str

    def case(self, name=""):
        if not name:
            return self.cases[0]
        for case in self.cases:
            if case.name == name:
                return case
        raise ValueError(f"Unknown result combination: {name}")


def solve(model, samples=11, sparse=True):
    try:
        from Pynite import FEModel3D
    except ImportError as exc:
        raise RuntimeError("Install PyNiteFEA==3.2.2 in Blender's Python (see README)") from exc
    if not isinstance(model, Model):
        raise ValueError("Solve needs a model from Assemble")
    if not model.combinations:
        raise ValueError("The model has no load cases to solve")
    if isinstance(samples, bool) or not isinstance(samples, int) or samples < 2:
        raise ValueError("At least two result samples per member are required")
    fe = FEModel3D()
    for i, xyz in enumerate(model.vertices):
        fe.add_node(f"N{i}", *xyz)
    materials, sections = {}, {}
    for i, member in enumerate(model.members):
        mat, section = member.material, member.section
        if mat not in materials:
            name = materials[mat] = f"Material{len(materials)}"
            # PyNite expects WEIGHT density in the chosen force/length units.
            fe.add_material(name, mat.E, mat.G, mat.nu, mat.density * GRAVITY, fy=mat.fy)
        if section not in sections:
            name = sections[section] = f"Section{len(sections)}"
            fe.add_section(name, section.A, section.Iy, section.Iz, section.J)
        fe.add_member(f"M{i}", f"N{member.start}", f"N{member.end}",
                      materials[mat], sections[section], rotation=member.rotation)
        if member.hinge_start or member.hinge_end:
            fe.def_releases(f"M{i}", Ryi=member.hinge_start, Rzi=member.hinge_start,
                            Ryj=member.hinge_end, Rzj=member.hinge_end)
    for support in model.supports:
        fe.def_support(f"N{support.target}", *support.fixed)
    for load in model.loads:
        if load.kind == "NODE":
            fe.add_node_load(f"N{load.target}", load.direction, load.value, case=load.case)
        elif load.kind == "MEMBER":
            fe.add_member_dist_load(f"M{load.target}", load.direction,
                                    load.value, load.value, case=load.case)
        else:
            # value is a signed multiple of standard gravity, e.g. -1 in FZ.
            fe.add_member_self_weight(load.direction, load.value, case=load.case)
    for combo in model.combinations:
        fe.add_load_combo(combo.name, dict(combo.factors))
    fe.analyze_linear(check_stability=True, sparse=sparse)
    cases = []
    for combo in model.combinations:
        translations, rotations, reactions = [], [], []
        for i in range(len(model.vertices)):
            node = fe.nodes[f"N{i}"]
            translations.append(tuple(getattr(node, k)[combo.name] for k in ("DX", "DY", "DZ")))
            rotations.append(tuple(getattr(node, k)[combo.name] for k in ("RX", "RY", "RZ")))
            reactions.append(tuple(getattr(node, k)[combo.name] for k in
                                   ("RxnFX", "RxnFY", "RxnFZ", "RxnMX", "RxnMY", "RxnMZ")))
        member_results = []
        for i, spec in enumerate(model.members):
            member = fe.members[f"M{i}"]
            length = dist(model.vertices[spec.start], model.vertices[spec.end])
            xs = tuple(length * j / (samples - 1) for j in range(samples))
            axes = tuple(tuple(float(v) for v in row) for row in member.T()[:3, :3])
            forces, displacements = [], []
            for x in xs:
                forces.append((member.axial(x, combo.name), member.shear("Fy", x, combo.name),
                               member.shear("Fz", x, combo.name), member.torque(x, combo.name),
                               member.moment("My", x, combo.name), member.moment("Mz", x, combo.name)))
                local = tuple(member.deflection(d, x, combo.name) for d in ("dx", "dy", "dz"))
                displacements.append(tuple(sum(local[k] * axes[k][j] for k in range(3))
                                           for j in range(3)))
            member_results.append(MemberResult(xs, tuple(forces), tuple(displacements), axes))
        case = CaseResult(combo.name, tuple(translations), tuple(rotations), tuple(reactions),
                          tuple(member_results))
        scalars = [v for rows in (case.translations, case.rotations, case.reactions) for row in rows for v in row]
        scalars.extend(v for m in case.members for rows in (m.forces, m.displacements) for row in rows for v in row)
        if not all(isfinite(v) for v in scalars):
            raise RuntimeError("The solver returned non-finite results; inspect stability and supports")
        cases.append(case)
    return Result(model, tuple(cases), version("PyNiteFEA"))
