from dataclasses import FrozenInstanceError
from math import isclose, pi, sqrt
import sys
import subprocess
from pathlib import Path

import pytest

from sverchok_structures.core.model import (Material, Section, Support, Load, Combination,
                                          member_set, assemble)
from sverchok_structures.core.solver import solve, GRAVITY
from sverchok_structures.core.geometry import viewer_geometry


def cantilever(length=3, loads=None, combinations=(), rotation=0, section=None, direction=(1, 0, 0)):
    vertices = [(0, 0, 0), tuple(length * x for x in direction)]
    groups = [member_set(vertices, [(0, 1)], sections=[section or Section()], rotations=[rotation])]
    return assemble(groups, [Support(0)], loads or [Load(target=1)], combinations)


@pytest.mark.parametrize('sparse', [False, True])
def test_tip_loaded_cantilever(sparse):
    model = cantilever()
    case = solve(model, sparse=sparse).case()
    expected = -1000 * 3 ** 3 / (3 * 210e9 * Section().Iy)
    assert case.translations[1][2] == pytest.approx(expected, rel=1e-10)
    assert case.reactions[0][2] == pytest.approx(1000)
    assert abs(case.reactions[0][4]) == pytest.approx(3000)
    assert case.members[0].displacements[-1] == pytest.approx(case.translations[1])


def test_uniform_load_and_self_weight_conversion():
    model = cantilever(loads=[Load('MEMBER', 0, 'FZ', -1000, 'Dead'),
                             Load('GRAVITY', 0, 'FZ', -1, 'Dead')])
    case = solve(model).case()
    q = 1000 + model.members[0].material.density * model.members[0].section.A * GRAVITY
    assert case.reactions[0][2] == pytest.approx(q * 3, rel=1e-10)
    assert case.translations[1][2] == pytest.approx(-q * 3 ** 4 / (8 * 210e9 * Section().Iy))
    assert model.mass == pytest.approx(7850 * .01 * 3)


def test_combinations_and_repeat_solve_do_not_mutate_input():
    combos = [Combination('Service', (('Dead', 1), ('Live', 1))),
              Combination('Factored', (('Dead', 1.35), ('Live', 1.5)))]
    model = cantilever(loads=[Load(target=1, value=-200, case='Dead'),
                             Load(target=1, value=-400, case='Live')], combinations=combos)
    before = repr(model)
    first, second = solve(model), solve(model)
    assert first is not second
    assert first.case('Service').reactions[0][2] == pytest.approx(600)
    assert first.case('Factored').reactions[0][2] == pytest.approx(870)
    assert second.case().translations == first.case().translations
    assert repr(model) == before
    with pytest.raises(FrozenInstanceError):
        model.vertices = ()


def test_rotated_unequal_section_changes_bending_stiffness():
    section = Section('Asymmetric', .01, 2e-6, 8e-6, 1e-6)
    a = solve(cantilever(section=section)).case().translations[1][2]
    b = solve(cantilever(section=section, rotation=90)).case().translations[1][2]
    assert a / b == pytest.approx(4)


def test_oblique_member_global_displacements_and_endpoint_geometry():
    model = cantilever(direction=(1 / sqrt(2), 1 / sqrt(2), 0))
    result = solve(model)
    case = result.case()
    assert case.members[0].displacements[-1] == pytest.approx(case.translations[1], abs=1e-12)
    geometry = viewer_geometry(result, deformation=10, diagram='My')
    expected = tuple(p + 10 * d for p, d in zip(model.vertices[1], case.translations[1]))
    assert geometry['Deformed'][0][-1] == pytest.approx(expected)
    assert len(geometry['Diagram'][0]) == 22
    assert not viewer_geometry(model)['Deformed'][0]


def test_pin_ended_beam_uniform_load():
    group = member_set([(0, 0, 0), (4, 0, 0)], [(0, 1)], hinge_start=True, hinge_end=True)
    # Restrain free nodal rotations at the released ends; the member has its own end rotations.
    supports = [Support(0), Support(1, (False, True, True, True, True, True))]
    model = assemble([group], supports, [Load('MEMBER', 0, 'FZ', -1000)])
    case = solve(model, samples=5).case()
    assert case.reactions[0][2] == pytest.approx(2000)
    assert case.reactions[1][2] == pytest.approx(2000)
    assert abs(case.members[0].forces[2][4]) == pytest.approx(2000)
    assert case.members[0].displacements[2][2] == pytest.approx(-5 * 1000 * 4 ** 4 / (384 * 210e9 * Section().Iy))


def test_assembly_maps_positions_and_does_not_invent_crossing_connections():
    a = member_set([(0, 0, 0), (1, 0, 0)], [(0, 1)], group='A')
    b = member_set([(1, 0, 0), (2, 0, 0)], [(0, 1)], group='B')
    model = assemble([a, b], [Support((0, 0, 0))], [Load(target=(2, 0, 0))])
    assert model.node_maps == ((0, 1), (1, 2))
    assert model.loads[0].target == 2
    c = member_set([(.5, -1, 0), (.5, 1, 0)], [(0, 1)])
    assert len(assemble([a, c]).vertices) == 4
    separate = assemble([a, b], merge=False)
    assert len(separate.vertices) == 4
    with pytest.raises(ValueError, match='exactly one node'):
        assemble([a, b], [Support((1, 0, 0))], merge=False)


def test_circular_section_exact_properties():
    solid = Section.circular(.1)
    tube = Section.circular(.1, .01)
    assert solid.A == pytest.approx(pi * .1 ** 2 / 4)
    assert tube.Iy == pytest.approx(pi * (.1 ** 4 - .08 ** 4) / 64)
    assert tube.J == pytest.approx(tube.Iy + tube.Iz)


def test_interior_node_requires_explicit_subdivision():
    # Prevent PyNite from silently introducing a connection absent from Assemble.
    group = member_set([(0, 0, 0), (2, 0, 0), (1, 0, 0), (1, 1, 0)], [(0, 1), (2, 3)])
    with pytest.raises(ValueError, match='split its edge explicitly'):
        assemble([group])
    explicit = member_set(group.vertices, [(0, 2), (2, 1), (2, 3)])
    assert len(assemble([explicit]).members) == 3


@pytest.mark.parametrize('call, message', [
    (lambda: Section(A=-1), 'positive'),
    (lambda: Material(E=float('nan')), 'finite'),
    (lambda: Material(nu=.5), 'Poisson'),
    (lambda: Section.circular(.1, .06), 'thickness'),
    (lambda: member_set([(0, 0, 0)], [(0, 0)]), 'Zero-length'),
    (lambda: member_set([(0, 0, 0), (1, 0, 0)], [(0, 2)]), 'outside'),
    (lambda: member_set([(0, 0, 0), (1, 0, 0)], [(0, 1)], sections=[Section()] * 3), 'Sections'),
    (lambda: cantilever(combinations=[Combination('X', (('Unknown', 1),))]), 'unknown cases'),
    (lambda: assemble([member_set([(0, 0, 0), (1, 0, 0)], [(0, 1)])], tolerance=2), 'collapsed'),
    (lambda: assemble([member_set([(0, 0, 0), (1, 0, 0), (2, 0, 0)], [(0, 1)])]), 'Unconnected'),
    (lambda: cantilever(loads=[Load(target=-1)]), 'outside'),
])
def test_invalid_models_are_rejected(call, message):
    with pytest.raises(ValueError, match=message):
        call()


def test_unstable_model_fails():
    model = assemble([member_set([(0, 0, 0), (1, 0, 0)], [(0, 1)])], loads=[Load(target=1)])
    with pytest.raises(Exception):
        solve(model)


def test_core_preview_imports_without_pynite_or_blender():
    root = Path(__file__).resolve().parents[1]
    # A fresh interpreter blocks optional imports; preview remains available.
    script = f'''
import sys, importlib.util, importlib.abc
class Block(importlib.abc.MetaPathFinder):
 def find_spec(self, fullname, *args):
  if fullname.split('.')[0] in ('Pynite', 'numpy', 'scipy', 'bpy'):
   raise ImportError('Blocked optional dependency')
sys.meta_path.insert(0, Block())
spec=importlib.util.spec_from_file_location('sverchok_structures', {str(root / '__init__.py')!r}, submodule_search_locations=[{str(root)!r}])
module=importlib.util.module_from_spec(spec)
sys.modules[spec.name]=module
spec.loader.exec_module(module)
from sverchok_structures.core.model import member_set, assemble
from sverchok_structures.core.geometry import viewer_geometry
m=assemble([member_set([(0,0,0),(1,0,0)],[(0,1)])])
assert viewer_geometry(m)['Original'][1] == ((0,1),)
'''
    subprocess.run([sys.executable, '-c', script], check=True)
