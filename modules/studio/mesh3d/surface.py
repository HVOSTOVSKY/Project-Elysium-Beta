"""Assemble triangles from FlexiDualGrid on the CPU."""

import cv2
import numpy as np
import trimesh


def orient(points, faces):
    """Orient the faces of each connected shell outwards."""
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import connected_components

    count = len(faces)
    start = faces.ravel()
    end = np.roll(faces, -1, axis=1).ravel()
    keys = np.minimum(start, end) * len(points) + np.maximum(start, end)
    order = keys.argsort()
    ordered = keys[order]
    pair = ordered[1:] == ordered[:-1]
    valid = pair & ~np.r_[False, pair[:-1]] & ~np.r_[pair[1:], False]
    a, b = order[:-1][valid], order[1:][valid]
    i, j = a // 3, b // 3
    same = start[a] == start[b]
    rows = np.r_[i, i + count]
    cols = np.r_[j + same * count, j + (~same) * count]
    graph = coo_matrix(
        (np.ones(len(rows), np.int8), (rows, cols)), shape=(2 * count, 2 * count)
    )
    _, labels = connected_components(graph, directed=False)
    del start, end, keys, order, ordered, a, b, rows, cols, graph
    forward, reverse = labels[:count], labels[count:]
    flip = forward > reverse
    groups = np.minimum(forward, reverse)
    a, b, c = (points[faces[:, i]] for i in range(3))
    signed = np.einsum("ij,ij->i", a, np.cross(b, c))
    volumes = np.bincount(groups, weights=np.where(flip, -signed, signed))
    flip ^= volumes[groups] < 0
    faces[flip] = faces[flip, ::-1]
    return faces


def surface(xyz, features, size):
    if not len(xyz) or not np.isfinite(features).all():
        raise ValueError("The decoder returned no surface")
    offset = 2 / (1 + np.exp(-features[:, :3].clip(-50, 50))) - 0.5
    points = (xyz + offset) / size - 0.5
    weights = np.logaddexp(0, features[:, 6])
    base = size + 2
    keys = xyz @ np.array([base**2, base, 1])
    order = np.argsort(keys)
    lookup = keys[order]
    faces = []
    for axis, (a, b) in enumerate(((1, base), (base**2, 1), (base, base**2))):
        corners = keys[features[:, axis + 3] > 0, None] + [0, a, a + b, b]
        idx = np.searchsorted(lookup, corners).clip(max=len(order) - 1)
        quads = order[idx[(lookup[idx] == corners).all(axis=1)]]
        p, q, r, s = weights[quads].T
        split = p * r > q * s
        faces.append(quads[split][:, [0, 1, 2, 0, 2, 3]].reshape(-1, 3))
        faces.append(quads[~split][:, [0, 1, 3, 3, 1, 2]].reshape(-1, 3))
    triangles = np.concatenate(faces)
    if not len(triangles):
        raise ValueError("Empty mesh")
    mesh = trimesh.Trimesh(points, orient(points, triangles), process=False)
    mesh.remove_unreferenced_vertices()
    return mesh


def preview(mesh):
    canvas = np.full((800, 800, 3), (44, 33, 34), np.uint8)
    camera = trimesh.transformations.rotation_matrix(-0.32, [0, 1, 0])[:3, :3]
    points = mesh.vertices @ camera.T
    points -= (points.max(0) + points.min(0)) * 0.5
    xy = np.round(
        points[:, :2] * [720, -720] / np.ptp(points, axis=0).max() + 400
    ).astype("int32")
    shade = np.clip((mesh.face_normals @ camera.T) @ [-0.42, 0.62, 0.66], 0, 1)
    colors = (np.array([100, 78, 89]) + shade[:, None] * [155, 155, 153]).astype(
        "uint8"
    )
    for idx in np.argsort(points[mesh.faces, 2].mean(1)):
        cv2.fillConvexPoly(canvas, xy[mesh.faces[idx]], colors[idx].tolist())
    cv2.imwrite("preview.png", canvas)


def recover(xyz, features, size, *, sharp=False):
    """Close gaps and project points back onto the decoded surface."""
    from scipy import ndimage as ndi
    from scipy.sparse import coo_matrix
    from scipy.spatial import cKDTree
    from skimage.measure import marching_cubes

    if len(xyz) < 14:
        raise ValueError("Too few points to recover a surface")
    span = np.ptp(xyz, axis=0).astype(np.int64) + 11
    scale = max(1.0, float(np.prod(span) / 180000000) ** (1 / 3))
    pos = xyz + 2 / (1 + np.exp(-features[:, :3].clip(-50, 50))) - 0.5
    xyz = np.floor(xyz / scale).astype(np.int32)
    mi = xyz.min(0) - 5
    shape = tuple(xyz.max(0) - mi + 6)
    mask = np.zeros(shape, bool)
    mask[tuple((xyz - mi).T)] = True
    mask = ndi.binary_dilation(mask, structure=np.ones((3, 3, 3), bool), iterations=1)
    mask = ndi.binary_fill_holes(mask)
    mask = ndi.binary_erosion(mask, structure=np.ones((3, 3, 3), bool), iterations=1)
    smooth = ndi.gaussian_filter(mask.astype("f"), 0.58 if sharp else 0.78)
    verts, faces, _, _ = marching_cubes(smooth, 0.485, allow_degenerate=False)
    del mask, smooth
    points = (verts + mi + 0.5) * scale
    tree = cKDTree(pos)
    target = np.empty_like(points)
    for i in range(0, len(points), 32768):
        group = slice(i, i + 32768)
        ds, ids = tree.query(points[group], k=14, workers=4)
        w = np.exp(-0.45 * (ds / scale) ** 2)
        target[group] = np.einsum("ij,ijk->ik", w, pos[ids]) / np.maximum(
            w.sum(1, keepdims=True), 1.0e-16
        )
        far = ds[:, 0] > 4 * scale
        target[group][far] = points[group][far]
    rows = faces.ravel()
    cols = np.roll(faces, -1, axis=1).ravel()
    matrix = coo_matrix(
        (np.ones(len(rows), np.float32), (rows, cols)), shape=(len(points), len(points))
    ).tocsr()
    denom = matrix.sum(axis=1).A1[:, None].clip(min=1)
    v = points * 0.27 + target * 0.73
    if sharp:
        for weight in (0.35, -0.36):
            v += weight * ((matrix @ v) / denom - v)
    else:
        for _ in range(3):
            v = v * 0.24 + (matrix @ v) / denom * 0.76
    return trimesh.Trimesh(v / size - 0.5, faces[:, ::-1], process=False)
