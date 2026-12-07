"""Section outlines and original-model meshes. Calculation uses tabulated properties."""
from dataclasses import dataclass
from math import cos, sin, pi

from .frames import member_axes
from .model import positive
from .solver import Result


@dataclass(frozen=True)
class ProfileMesh:
    vertices: tuple
    edges: tuple
    faces: tuple
    missing: tuple = ()


def section_loops(section, circle_segments=32, fillet_segments=8):
    """Return YZ coordinates. Circular tube loops share angular indices."""
    if circle_segments < 8 or fillet_segments < 1:
        raise ValueError('Section resolution is too low')
    if section.shape in ('CIRCLE', 'TUBE'):
        radii = [section.dimensions[0] / 2]
        if section.shape == 'TUBE':
            radii.append(radii[0] - section.dimensions[1])
        return tuple(tuple((r * cos(2*pi*j/circle_segments), r * sin(2*pi*j/circle_segments))
                           for j in range(circle_segments)) for r in radii)
    if section.shape != 'I':
        return ()
    h, b, tw, tf, r = section.dimensions
    bottom, top, web = -h/2, h/2, tw/2
    # Build in (z,y), then reverse after exchanging coordinates for +local-X winding.
    outline = [(-b/2, bottom), (b/2, bottom), (b/2, bottom+tf)]
    def arc(center, start):
        if r == 0:
            outline.append(center)
            return
        for j in range(fillet_segments+1):
            theta = start - pi/2*j/fillet_segments
            outline.append((center[0]+r*cos(theta), center[1]+r*sin(theta)))
    arc((web+r, bottom+tf+r), -pi/2)
    arc((web+r, top-tf-r), pi)
    outline.extend([(b/2, top-tf), (b/2, top), (-b/2, top), (-b/2, top-tf)])
    arc((-web-r, top-tf-r), pi/2)
    arc((-web-r, bottom+tf+r), 0)
    outline.append((-b/2, bottom+tf))
    return (tuple((y, z) for z, y in reversed(outline)),)


def section_mesh(value, scale=1.0, circle_segments=32, fillet_segments=8):
    """Sweep the original cross sections. Display scale does not alter model properties."""
    scale = positive(scale, 'Section display scale')
    model = value.model if isinstance(value, Result) else value
    vertices, faces, missing = [], [], []
    for member_index, member in enumerate(model.members):
        loops = section_loops(member.section, circle_segments, fillet_segments)
        if not loops:
            missing.append(member_index)
            continue
        x, y, z = member_axes(model.vertices[member.start], model.vertices[member.end], member.rotation)
        offsets = []
        for loop_index, loop in enumerate(loops):
            offset, n = len(vertices), len(loop)
            offsets.append(offset)
            for center in (model.vertices[member.start], model.vertices[member.end]):
                vertices.extend(tuple(center[k] + scale * (a*y[k] + b*z[k]) for k in range(3))
                                for a, b in loop)
            for j in range(n):
                next_j = (j+1) % n
                face = (offset+j, offset+next_j, offset+n+next_j, offset+n+j)
                faces.append(tuple(reversed(face)) if loop_index else face)
        n = len(loops[0])
        outer = offsets[0]
        if len(loops) == 1:
            faces.append(tuple(outer+j for j in reversed(range(n))))
            faces.append(tuple(outer+n+j for j in range(n)))
        else:
            inner = offsets[1]
            for j in range(n):
                next_j = (j+1) % n
                faces.append((outer+j, inner+j, inner+next_j, outer+next_j))
                faces.append((outer+n+next_j, inner+n+next_j, inner+n+j, outer+n+j))
    edge_set = set()
    for face in faces:
        for a, b in zip(face, face[1:]+face[:1]):
            edge_set.add(tuple(sorted((a, b))))
    return ProfileMesh(tuple(vertices), tuple(sorted(edge_set)), tuple(faces), tuple(missing))


def axes_geometry(value, scale=.25):
    scale = positive(scale, 'Axis display length')
    model = value.model if isinstance(value, Result) else value
    result = {name: ([], []) for name in ('AxisX', 'AxisY', 'AxisZ')}
    for member in model.members:
        a, b = model.vertices[member.start], model.vertices[member.end]
        center = tuple((a[k]+b[k])/2 for k in range(3))
        for name, axis in zip(result, member_axes(a, b, member.rotation)):
            points, edges = result[name]
            i = len(points)
            points.extend((center, tuple(center[k] + scale*axis[k] for k in range(3))))
            edges.append((i, i+1))
    return {name: (tuple(v), tuple(e)) for name, (v, e) in result.items()}
