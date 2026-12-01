"""Face selection on triangle meshes: surface growing, one-ring grow/shrink and a brush.

Kept free of Qt and VTK so it can be tested on its own. Face ids are the mesh's own cell ids, which the
GUI uses to index face materials.

Growing a surface by the angle between neighbouring faces alone fails on curved parts in two opposite ways.
On a smooth, finely meshed surface every neighbour is within a few degrees, so the selection leaks across the
whole part, fillets and all. On a coarse one (a 16-segment tube bends 22.5 degrees per facet) it stops after a
single strip. The bend limit fixes the first: a face is only taken if its normal stays within that angle of
the clicked face's normal, however gently the surface got there. The brush and grow/shrink cover the rest.
"""

from __future__ import annotations

import numpy as np
import trimesh
from scipy.sparse import coo_matrix
from scipy.sparse.csgraph import connected_components


class FaceGraph:
    """Edge adjacency and per-face geometry of a triangle mesh, built once per mesh."""

    def __init__(self, points: np.ndarray, faces: np.ndarray):
        tm = trimesh.Trimesh(np.asarray(points, float), np.asarray(faces), process=False)
        n = len(tm.faces)
        # Weld coincident vertices so CAD exports with split vertices still connect. Faces keep their order.
        tm.merge_vertices()
        assert len(tm.faces) == n
        self.n = n
        self.normals = np.asarray(tm.face_normals, float)
        self.centroids = np.asarray(tm.triangles_center, float)
        self.pairs = np.asarray(tm.face_adjacency, int).reshape(-1, 2)
        ang = np.asarray(tm.face_adjacency_angles, float)
        # With mixed winding, a flipped neighbour reads as a ~180 degree fold. Treat normals as unsigned then.
        self.oriented = bool(tm.is_winding_consistent) if len(self.pairs) else True
        self.angles = ang if self.oriented else np.minimum(ang, np.pi - ang)
        self._labels: dict[float, np.ndarray] = {}

    def _components(self, ok_edges: np.ndarray) -> np.ndarray:
        e = self.pairs[ok_edges]
        g = coo_matrix((np.ones(len(e)), (e[:, 0], e[:, 1])), shape=(self.n, self.n))
        return connected_components(g, directed=False)[1]

    def bend_from(self, seed: int) -> np.ndarray:
        """Angle in degrees between every face normal and the seed face's normal."""
        c = self.normals @ self.normals[seed]
        if not self.oriented:
            c = np.abs(c)
        return np.degrees(np.arccos(np.clip(c, -1.0, 1.0)))

    def region(self, seed: int, edge_angle_deg: float, max_bend_deg: float | None = None) -> np.ndarray:
        """Faces reachable from `seed` without crossing an edge sharper than `edge_angle_deg`, and (if given)
        without any face turning more than `max_bend_deg` away from the seed's normal."""
        sharp_ok = self.angles < np.radians(edge_angle_deg)
        if max_bend_deg is None or max_bend_deg >= 180.0:
            key = round(edge_angle_deg, 3)
            if key not in self._labels:
                self._labels[key] = self._components(sharp_ok)
            labels = self._labels[key]
        else:
            allowed = self.bend_from(seed) <= max_bend_deg
            labels = self._components(sharp_ok & allowed[self.pairs[:, 0]] & allowed[self.pairs[:, 1]])
        return np.nonzero(labels == labels[seed])[0]

    def grow(self, sel: np.ndarray) -> np.ndarray:
        """Add every face that shares an edge with the selection (boolean mask in, boolean mask out)."""
        a, b = self.pairs[:, 0], self.pairs[:, 1]
        out = sel.copy()
        out[b[sel[a]]] = True
        out[a[sel[b]]] = True
        return out

    def shrink(self, sel: np.ndarray) -> np.ndarray:
        """Drop every selected face that shares an edge with an unselected one. Open mesh borders don't count."""
        a, b = self.pairs[:, 0], self.pairs[:, 1]
        edge = np.zeros(self.n, bool)
        edge[a[sel[a] & ~sel[b]]] = True
        edge[b[sel[b] & ~sel[a]]] = True
        return sel & ~edge


def brush(centroids: np.ndarray, normals: np.ndarray, center, radius: float, view_dir=None,
          oriented: bool = True) -> np.ndarray:
    """Faces whose centroid is within `radius` of `center` (world coordinates). With a view direction
    (camera toward the point), faces turned away from the camera are left out, so painting the front of a
    thin shell doesn't also paint its back."""
    d = np.linalg.norm(centroids - np.asarray(center, float), axis=1)
    hit = d <= radius
    if view_dir is not None and oriented:
        hit &= normals @ np.asarray(view_dir, float) < 0
    return np.nonzero(hit)[0]


def to_mask(ids, n: int) -> np.ndarray:
    m = np.zeros(n, bool)
    if len(ids):
        m[np.fromiter(ids, int) if isinstance(ids, set) else np.asarray(ids, int)] = True
    return m
