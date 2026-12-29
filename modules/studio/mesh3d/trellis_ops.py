"""Single-object TRELLIS operations without spconv or FlashAttention."""

import os
import sys

import torch
import torch.nn.functional as F
from portable import sparse_conv3d_forward


def check_tensor(x, shape, throw=False):
    ok = x.ndim == len(shape) and all(
        n is None or n == v for n, v in zip(shape, x.shape, strict=True)
    )
    if not ok and throw:
        raise ValueError(f"Expected shape {shape}, received {x.shape}")
    return ok


class Data:
    @property
    def coords(self):
        return self.C

    def __init__(self, feats, coords, stride=1, spatial_range=None):
        self.F = feats
        self.C = coords
        self.stride = stride
        self.spatial_range = spatial_range
        self._caches = {}


class SparseConv(torch.nn.Module):
    def __init__(
        self,
        in_channels,
        out_channels,
        kernel_size,
        stride=1,
        dilation=1,
        bias=True,
        indice_key=None,
    ):
        super().__init__()
        if kernel_size not in (1, 3) or stride != 1 or dilation != 1:
            raise ValueError("Unsupported TRELLIS convolution")
        self.conv = torch.nn.Module()
        self.conv.weight = torch.nn.Parameter(
            torch.empty(
                out_channels, kernel_size, kernel_size, kernel_size, in_channels
            )
        )
        self.conv.bias = torch.nn.Parameter(torch.empty(out_channels)) if bias else None

    def forward(self, x):
        if self.conv.weight.shape[1] == 1:
            return x.replace(
                F.linear(x.feats, self.conv.weight.flatten(1), self.conv.bias)
            )
        return sparse_conv3d_forward(self.conv, x)


def attend(q, k, v):
    return (
        F.scaled_dot_product_attention(
            q.transpose(0, 1)[None], k.transpose(0, 1)[None], v.transpose(0, 1)[None]
        )[0]
        .transpose(0, 1)
        .contiguous()
    )


def full(q, kv=None):
    if q.shape[0] != 1:
        raise ValueError("TRELLIS handles one object per job")
    if kv is None:
        return q.replace(attend(*q.feats.unbind(dim=1)))
    return q.replace(attend(q.feats, *kv[0].unbind(dim=1)))


def windows(qkv, window_size, shift_window=0):
    from trellis.modules.sparse.attention.windowed_attn import calc_window_partition

    key = f"win-{window_size}-{shift_window}"
    partition = qkv.get_spatial_cache(key)
    if partition is None:
        partition = calc_window_partition(qkv, window_size, shift_window)
        qkv.register_spatial_cache(key, partition)
    fwd, back, sizes, _ = partition
    groups = qkv.feats[fwd].split(sizes)
    return qkv.replace(torch.cat([attend(*g.unbind(1)) for g in groups])[back])


def surface(self, cubefeats, training=False):
    """Materialize FlexiCubes indices only where the distance changes sign."""
    from trellis.representations.mesh.cube2mesh import MeshExtractResult
    from trellis.representations.mesh.utils_cube import (
        cube_corners,
        cubes_to_verts,
        get_defomed_verts,
    )

    coords = cubefeats.coords[:, 1:].long()
    feats = cubefeats.feats
    sdf = self.get_layout(feats, "sdf") + self.sdf_bias
    deform = self.get_layout(feats, "deform")
    weights = self.get_layout(feats, "weights")
    n = self.res
    corners = cube_corners.to(coords)
    base = coords.new_tensor([(n + 1) ** 2, n + 1, 1])
    keys = (coords * base).sum(1)[:, None] + (corners * base).sum(1)
    indices, inv = torch.unique(keys, return_inverse=True)
    attrs = cubes_to_verts(len(indices), inv, torch.cat([sdf, deform], dim=-1))
    field = attrs.new_ones((n + 1) ** 3)
    field[indices] = attrs[:, 0]
    inside = (field < 0).reshape([n + 1] * 3)
    counts = torch.zeros([n] * 3, device=coords.device, dtype=torch.uint8)
    for i, j, k in cube_corners.tolist():
        counts += inside[i : i + n, j : j + n, k : k + n]
    cells = torch.nonzero((counts > 0) & (counts < 8))
    if not len(cells):
        raise ValueError("TRELLIS found no surface. Try another seed.")
    ids = (cells * base).sum(1)[:, None] + (corners * base).sum(1)
    vertices, cubes = torch.unique(ids, return_inverse=True)
    positions = torch.stack(
        [vertices // (n + 1) ** 2, (vertices // (n + 1)) % (n + 1), vertices % (n + 1)],
        dim=1,
    )
    ix = torch.searchsorted(indices, vertices).clamp_max_(len(indices) - 1)
    delta = torch.where((indices[ix] == vertices)[:, None], attrs[ix, 1:4], 0.0)
    lookup = torch.full([n] * 3, len(weights), device=coords.device, dtype=torch.int32)
    lookup[tuple(coords.T)] = torch.arange(
        len(weights), device=coords.device, dtype=torch.int32
    )
    w = F.pad(weights, (0, 0, 0, 1))[lookup[tuple(cells.T)]]
    self.mesh_extractor.grid_coords = cells
    verts, faces, _, _ = self.mesh_extractor(
        get_defomed_verts(positions, delta, n),
        field[vertices],
        cubes,
        n,
        beta=w[:, :12],
        alpha=w[:, 12:20],
        gamma_f=w[:, 20],
        training=False,
    )
    return MeshExtractResult(verts, faces, res=n)


def configure(engine):
    os.environ.update(ATTN_BACKEND="sdpa", SPARSE_BACKEND="torchsparse")
    sys.path.insert(0, str(engine / "inference"))
    from trellis.modules import sparse
    from trellis.modules.sparse import basic
    from trellis.modules.sparse.attention import modules
    from trellis.representations.mesh import SparseFeatures2Mesh

    basic.SparseTensorData = Data
    sparse.SparseConv3d = SparseConv
    modules.sparse_scaled_dot_product_attention = full
    modules.sparse_windowed_scaled_dot_product_self_attention = windows
    SparseFeatures2Mesh.__call__ = surface
