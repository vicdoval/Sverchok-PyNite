from collections import Counter
from math import dist, pi
import random

import pytest

from sverchok_structures.core.catalogue import catalogue, profile_names, section_from_catalogue
from sverchok_structures.core.frames import member_axes, rotation_for_up, cross, dot
from sverchok_structures.core.model import Section, Support, Load, member_set, assemble
from sverchok_structures.core.profiles import section_loops, section_mesh, axes_geometry
from sverchok_structures.core.solver import solve


def polygon_properties(points):
    area = iy = iz = 0
    for (y, z), (v, w) in zip(points, points[1:] + points[:1]):
        c = y*w - v*z
        area += c/2
        iy += (z*z + z*w + w*w)*c/12
        iz += (y*y + y*v + v*v)*c/12
    return area, iy, iz


def signed_volume(mesh):
    volume = 0
    for face in mesh.faces:
        a = mesh.vertices[face[0]]
        for i in range(1, len(face)-1):
            volume += dot(a, cross(mesh.vertices[face[i]], mesh.vertices[face[i+1]]))/6
    return volume


def model_for(section, direction=(3, 0, 0), up=None, rotation=0):
    group = member_set([(0, 0, 0), direction], [(0, 1)], sections=[section], rotations=[rotation], up=up)
    return assemble([group], [Support(0)], [Load(target=1)])


def test_published_anchors_and_axis_conversion():
    section = section_from_catalogue('IPE 200')
    # Published Orange Book values, retained at the source's precision.
    assert section.A == pytest.approx(.00285)
    assert section.Iy == pytest.approx(142e-8)  # weak axis
    assert section.Iz == pytest.approx(1940e-8)  # strong axis
    assert section.J == pytest.approx(6.92e-8)
    assert section.dimensions == pytest.approx((.2, .1, .0056, .0085, .012))
    heb = section_from_catalogue('HE 200 B')
    assert heb.name == 'HEB 200'
    assert heb.A == pytest.approx(78.1e-4)
    assert heb.J == pytest.approx(59.7e-8)
    assert section_from_catalogue('hea200').dimensions[0] == pytest.approx(.19)
    assert section.J < (section.Iy + section.Iz)/100
    assert {family: len(profile_names(family)) for family in ['IPE', 'HEA', 'HEB']} == {'IPE': 18, 'HEA': 24, 'HEB': 24}
    assert len(set(profile_names())) == 66
    for source in catalogue()['sources'].values():
        assert source['url'].startswith('https://orangebook.arcelormittal.com/')
        assert len(source['sha256']) == 64


@pytest.mark.parametrize('name', profile_names())
def test_profile_geometry_matches_independent_area_and_inertias(name):
    section = section_from_catalogue(name)
    area, iy, iz = polygon_properties(section_loops(section)[0])
    # Independent polygon integration catches swapped axes, wrong dimensions,
    # unit conversion mistakes and outlines whose fillets remove material.
    # Source dimensions/properties/mass are independently rounded (the official
    # Excel export contains the same rounded strings); the mesh approximates arcs.
    assert area == pytest.approx(section.A, rel=.01)
    assert iy == pytest.approx(section.Iy, rel=.01)
    assert iz == pytest.approx(section.Iz, rel=.01)
    assert section.reference_mass == pytest.approx(section.A * 7850, rel=.01)


def test_fillet_geometry_converges_to_independent_analytic_area():
    section = section_from_catalogue('IPE 200')
    h, b, tw, tf, r = section.dimensions
    analytic = 2*b*tf + (h-2*tf)*tw + (4-pi)*r*r
    coarse = polygon_properties(section_loops(section)[0])[0]
    fine = polygon_properties(section_loops(section, fillet_segments=128)[0])[0]
    assert abs(fine-analytic) < abs(coarse-analytic)
    assert fine == pytest.approx(analytic, rel=5e-6)


@pytest.mark.parametrize('section', [section_from_catalogue('IPE 200'), section_from_catalogue('HEB 300'),
                                    Section.circular(.1), Section.circular(.1, .008)])
def test_profile_mesh_is_closed_outward_and_scaled_only_for_display(section):
    model = model_for(section, direction=(3, 1, 2), rotation=37)
    before = repr(model)
    mesh = section_mesh(model)
    counts = Counter(tuple(sorted(pair)) for face in mesh.faces
                     for pair in zip(face, face[1:] + face[:1]))
    assert set(counts.values()) == {2}
    properties = [polygon_properties(loop) for loop in section_loops(section)]
    area = properties[0][0] - (properties[1][0] if len(properties) == 2 else 0)
    assert signed_volume(mesh) == pytest.approx(area * dist(*model.vertices), rel=1e-10)
    doubled = section_mesh(model, scale=2)
    assert signed_volume(doubled) == pytest.approx(4 * signed_volume(mesh), rel=1e-10)
    assert repr(model) == before
    assert not mesh.missing


def test_frames_match_pynite_on_axes_oblique_and_rotated_members():
    from Pynite import FEModel3D
    rng = random.Random(12)
    directions = [(1, 0, 0), (-1, 0, 0), (0, 1, 0), (0, -1, 0), (0, 0, 1), (0, 0, -1)]
    directions.extend(tuple(rng.uniform(-5, 5) for _ in range(3)) for _ in range(30))
    for direction in directions:
        for angle in [0, 37, 90, 180]:
            model = FEModel3D()
            model.add_node('a', 2, 3, 4)
            model.add_node('b', *(direction[k] + (2, 3, 4)[k] for k in range(3)))
            model.add_material('m', 210e9, 80e9, .3, 0)
            model.add_section('s', .01, 1e-6, 2e-6, 1e-6)
            model.add_member('m', 'a', 'b', 'm', 's', rotation=angle)
            expected = model.members['m'].T()[:3, :3]
            actual = member_axes((2, 3, 4), tuple(direction[k] + (2, 3, 4)[k] for k in range(3)), angle)
            for a, b in zip(actual, expected):
                assert a == pytest.approx(b, abs=1e-12)
            assert dot(actual[0], cross(actual[1], actual[2])) == pytest.approx(1, abs=1e-12)


def test_z_up_strong_axis_bending_and_rotation_agree_with_mesh():
    section = section_from_catalogue('IPE 200')
    strong = model_for(section, up=(0, 0, 1))
    weak = model_for(section, up=(0, 0, 1), rotation=90)
    result = solve(strong)
    expected = -1000 * 3**3 / (3 * 210e9 * section.Iz)
    assert result.case().translations[1][2] == pytest.approx(expected, rel=1e-10)
    assert solve(weak).case().translations[1][2] == pytest.approx(-1000 * 3**3 / (3 * 210e9 * section.Iy))
    vertices = section_mesh(result).vertices
    assert max(p[2] for p in vertices) - min(p[2] for p in vertices) == pytest.approx(.2)
    assert max(p[1] for p in vertices) - min(p[1] for p in vertices) == pytest.approx(.1)
    assert axes_geometry(result)['AxisY'][0][1][2] == pytest.approx(.25)


def test_vertical_z_up_fallback_is_deterministic():
    angle = rotation_for_up((0, 0, 0), (0, 0, 3))
    x, y, z = member_axes((0, 0, 0), (0, 0, 3), angle)
    assert y == pytest.approx((1, 0, 0), abs=1e-12)
    assert dot(x, y) == pytest.approx(0, abs=1e-12)


def test_catalogue_torsion_uses_tabulated_j():
    section = section_from_catalogue('IPE 200')
    group = member_set([(0, 0, 0), (3, 0, 0)], [(0, 1)], sections=[section])
    model = assemble([group], [Support(0)], [Load(target=1, direction='MX', value=100)])
    result = solve(model).case()
    assert result.rotations[1][0] == pytest.approx(100 * 3 / (group.members[0].material.G * section.J))


def test_installable_archive_contains_working_offline_catalogue(tmp_path):
    from pathlib import Path
    import subprocess
    import sys
    import zipfile
    root = Path(__file__).resolve().parents[1]
    run = subprocess.run([sys.executable, str(root / 'scripts/package.py')], check=True, capture_output=True, text=True)
    archive = Path(run.stdout.strip())
    with zipfile.ZipFile(archive) as z:
        z.extractall(tmp_path)
    child = '''
import sys
sys.path.insert(0, sys.argv[1])
from sverchok_structures.core.catalogue import section_from_catalogue, profile_names
assert len(profile_names()) == 66
assert section_from_catalogue('IPE200').shape == 'I'
'''
    subprocess.run([sys.executable, '-I', '-c', child, str(tmp_path)], check=True)


def test_manual_section_has_no_invented_geometry_and_unknown_names_fail():
    assert section_mesh(model_for(Section())).missing == (0,)
    with pytest.raises(ValueError, match='Unknown catalogue profile'):
        section_from_catalogue('IPE 999')
