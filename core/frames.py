"""Member frames matching PyNite 3.2.2, without importing NumPy or the solver.

Convention reference: Pynite/Member3D.py, Member3D.T(), MIT-licensed PyNite.
Only coordinate formulas are implemented here; PyNite remains the solver dependency.
"""
from math import atan2, cos, degrees, isclose, radians, sin
from .model import point, positive, finite


def dot(a, b):
    return sum(x * y for x, y in zip(a, b))


def cross(a, b):
    return (a[1]*b[2] - a[2]*b[1], a[2]*b[0] - a[0]*b[2], a[0]*b[1] - a[1]*b[0])


def unit(v):
    length = positive(dot(v, v) ** .5, 'Vector length')
    return tuple(x / length for x in v)


def member_axes(start, end, rotation=0.0):
    a, b = point(start), point(end)
    x = unit(tuple(b[k] - a[k] for k in range(3)))
    if isclose(a[0], b[0]) and isclose(a[2], b[2]):
        y = (-1., 0., 0.) if b[1] > a[1] else (1., 0., 0.)
        z = (0., 0., 1.)
    elif isclose(a[1], b[1]):
        y = (0., 1., 0.)
        z = unit(cross(x, y))
    else:
        projection = (b[0] - a[0], 0., b[2] - a[2])
        z = unit(cross(projection, x) if b[1] > a[1] else cross(x, projection))
        y = unit(cross(z, x))
    theta = radians(finite(rotation, 'Member rotation'))
    if theta:
        def rotate(v):
            perpendicular = cross(x, v)
            return unit(tuple(v[k] * cos(theta) + perpendicular[k] * sin(theta) +
                              x[k] * dot(x, v) * (1 - cos(theta)) for k in range(3)))
        y, z = rotate(y), rotate(z)
    return tuple(x), tuple(y), tuple(z)


def rotation_for_up(start, end, up=(0, 0, 1)):
    """Angle that places section depth along projected up. Vertical Z falls back to X."""
    x, y, _ = member_axes(start, end)
    up = unit(point(up))
    projected = tuple(up[k] - dot(up, x) * x[k] for k in range(3))
    if dot(projected, projected) < 1e-20:
        fallback = (1., 0., 0.) if abs(x[0]) < .9 else (0., 1., 0.)
        projected = tuple(fallback[k] - dot(fallback, x) * x[k] for k in range(3))
    target = unit(projected)
    return degrees(atan2(dot(x, cross(y, target)), dot(y, target)))
