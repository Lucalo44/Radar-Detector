"""Face selection: surface growing on curved and connected meshes, grow/shrink and the brush."""

import numpy as np
import pyvista as pv

from radar_detector.selection import FaceGraph, brush, to_mask


def _graph(mesh: pv.PolyData) -> FaceGraph:
    mesh = mesh.triangulate()
    return FaceGraph(np.asarray(mesh.points), mesh.faces.reshape(-1, 4)[:, 1:])


def _plate(res=8):
    return pv.Plane(i_size=1, j_size=1, i_resolution=res, j_resolution=res).triangulate()


def test_smooth_sphere_leaks_without_a_bend_limit():
    """Every neighbour on a fine sphere is within a few degrees, so edge angle alone takes the whole thing."""
    g = _graph(pv.Sphere(theta_resolution=60, phi_resolution=60))
    assert len(g.region(0, 20.0)) == g.n
    cap = g.region(0, 20.0, max_bend_deg=30.0)
    assert 0 < len(cap) < g.n / 4
    assert g.bend_from(0)[cap].max() <= 30.0


def test_fillet_does_not_join_two_faces_with_a_bend_limit():
    """A box with rounded edges: no edge is sharper than 20 degrees, but the bend limit keeps one side."""
    box = pv.Box(level=0).triangulate().subdivide(3, subfilter="loop")  # loop subdivision rounds the corners
    g = _graph(box)
    assert len(g.region(0, 20.0)) == g.n
    side = g.region(0, 20.0, max_bend_deg=25.0)
    assert len(side) < g.n / 3


def test_coarse_tube_needs_a_wider_edge_angle():
    """A 16-segment tube bends 22.5 degrees per facet: 20 degrees takes one strip, 30 the whole side, no caps."""
    g = _graph(pv.Cylinder(resolution=16, capping=True))
    strip = g.region(0, 20.0)
    side = g.region(0, 30.0)
    assert len(strip) < len(side)
    assert np.all(np.abs(g.normals[side][:, 0]) < 1e-6)  # cylinder axis is x: side normals have no x part


def test_split_vertices_still_connect():
    p = _plate(4)
    tri = np.asarray(p.points)[p.faces.reshape(-1, 4)[:, 1:]].reshape(-1, 3)  # every triangle owns its vertices
    g = FaceGraph(tri, np.arange(len(tri)).reshape(-1, 3))
    assert len(g.region(0, 20.0)) == g.n


def test_mixed_winding_still_grows():
    p = _plate(4)
    f = p.faces.reshape(-1, 4)[:, 1:].copy()
    f[::2] = f[::2, ::-1]  # flip every other triangle
    g = FaceGraph(np.asarray(p.points), f)
    assert not g.oriented
    assert len(g.region(0, 20.0)) == g.n
    assert len(g.region(0, 20.0, max_bend_deg=10.0)) == g.n


def test_grow_and_shrink():
    g = _graph(_plate())
    one = to_mask([40], g.n)
    ring = g.grow(one)
    assert ring[40] and 2 <= ring.sum() <= 4  # a triangle has at most 3 edge neighbours
    assert not g.shrink(one).any()
    assert g.shrink(np.ones(g.n, bool)).all()  # the plate's own border isn't a selection edge
    assert g.shrink(g.grow(ring))[40]


def test_brush_radius_and_facing():
    g = _graph(_plate(10))
    hit = brush(g.centroids, g.normals, (0, 0, 0), 0.2)
    assert np.all(np.linalg.norm(g.centroids[hit], axis=1) <= 0.2) and len(hit) > 0
    # A closed thin box: from above, only the top gets painted
    box = pv.Box(bounds=(-0.5, 0.5, -0.5, 0.5, -0.01, 0.01), level=4).triangulate()
    gb = _graph(box)
    hit = brush(gb.centroids, gb.normals, (0, 0, 0.01), 0.3, view_dir=(0, 0, -1))
    assert len(hit) > 0 and np.all(gb.centroids[hit][:, 2] > 0)
