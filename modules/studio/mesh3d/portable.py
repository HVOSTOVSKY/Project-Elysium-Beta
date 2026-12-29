"""Portable sparse convolutions and window attention for Pixal3D."""

import sys
import types

import torch
import torch.nn.functional as F
from einops import rearrange


def sparse_conv3d_init(layer, cin, cout, kernel, stride, dilation, padding, bias, key):
    if (kernel, stride, dilation, padding) != (3, 1, 1, None):
        raise ValueError("Unsupported Pixal3D decoder layer")
    layer.weight = torch.nn.Parameter(torch.empty(cout, 3, 3, 3, cin))
    layer.bias = torch.nn.Parameter(torch.empty(cout)) if bias else None


def neighbours(coords):
    xyz = coords.long()
    base = xyz.new_tensor([4096**3, 4096**2, 4096, 1])
    keys, order = (xyz * base).sum(1).sort()
    axis = xyz.new_tensor([-1, 0, 1])
    offsets = (torch.cartesian_prod(axis, axis, axis) * base[1:]).sum(1)
    table = torch.empty((len(coords), 27), device=coords.device, dtype=torch.int32)
    for start in range(0, len(coords), 65536):
        part = slice(start, start + 65536)
        queries = (xyz[part] * base).sum(1, keepdim=True) + offsets
        hits = torch.searchsorted(keys, queries).clamp_max_(len(coords) - 1)
        table[part] = torch.where(keys[hits] == queries, order[hits], len(coords))
    return table


def sparse_conv3d_forward(layer, x):
    ids = x.get_spatial_cache("adjacent27")
    if ids is None:
        ids = neighbours(x.coords)
        x.register_spatial_cache("adjacent27", ids)
    inputs = F.pad(x.feats, (0, 0, 0, 1))
    result = inputs.new_empty((len(ids), layer.weight.shape[0]))
    for start in range(0, len(ids), 2048):
        part = slice(start, start + 2048)
        result[part] = F.linear(
            inputs[ids[part]].flatten(1), layer.weight.flatten(1), layer.bias
        )
    return x.replace(result)


def local_attention(layer, q, k, v, image=None, return_weights=False):
    h, w = k.shape[-2:]
    dh, dw = q.shape[-2] // h, q.shape[-1] // w
    n = layer.num_heads
    if q.shape[0] != 1 or return_weights or layer.kernel_size != (9, 9):
        raise ValueError("Expected one NAF view with a 9×9 window")
    groups = rearrange(q, "1 (n c) (h a) (w b) -> (h w) n (a b) c", n=n, h=h, w=w)
    keys, values = [rearrange(t, "1 (n c) h w -> (h w) n c", n=n) for t in (k, v)]
    cells = torch.arange(h * w, device=q.device)
    delta = torch.arange(9, device=q.device)
    iy = (cells // w - 4).clamp(0, h - 9)[:, None] + delta
    ix = (cells % w - 4).clamp(0, w - 9)[:, None] + delta
    hood = (iy[:, :, None] * w + ix[:, None, :]).flatten(1)
    out = q.new_empty((h * w, n, dh * dw, values.shape[-1]))
    for i in range(0, h * w, 64):
        batch = slice(i, i + 64)
        indices = hood[batch]
        logits = groups[batch] @ keys[indices].permute(0, 2, 3, 1)
        attn = (logits * layer.scale).softmax(-1)
        out[batch] = attn @ values[indices].transpose(1, 2)
    return rearrange(
        out, "(h w) n (a b) c -> 1 (n c) (h a) (w b)", h=h, w=w, a=dh, b=dw
    )


def load_naf(engine):
    sys.path.insert(0, str(engine / "naf-src"))
    stub = types.ModuleType("natten")
    stub.na2d = None
    sys.modules["natten"] = stub
    from src.model.naf import NAF

    model = NAF()
    model.upsampler.forward = types.MethodType(local_attention, model.upsampler)
    model.load_state_dict(
        torch.load(engine / "weights/naf.pth", map_location="cpu", weights_only=True)
    )
    return model.eval()
