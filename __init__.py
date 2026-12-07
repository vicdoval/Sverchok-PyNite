"""Sverchok Structures. Core imports remain usable outside Blender."""
bl_info = {
    "name": "Sverchok Structures",
    "author": "Victor Doval and contributors",
    "version": (0, 2, 0),
    "blender": (4, 5, 0),
    "location": "Sverchok > Add > Structures",
    "description": "Structural models and linear 3D frame analysis with PyNite",
    "category": "Node",
}


def register():
    from . import nodes
    nodes.register()


def unregister():
    from . import nodes
    nodes.unregister()
