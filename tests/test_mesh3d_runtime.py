"""Exercise CPU mesh operations with the optional generator environment."""

from pathlib import Path

import pytest


def test_sparse_neighbours_match_dense_3d_convolution(monkeypatch):
    pytest.importorskip("einops")
    torch = pytest.importorskip("torch")
    monkeypatch.syspath_prepend(
        str(Path(__file__).resolve().parents[1] / "modules/studio/mesh3d")
    )
    from portable import neighbours

    points = torch.tensor(
        [[0, 2, 2, 3], [0, 1, 2, 3], [0, 2, 1, 1], [0, 0, 0, 0], [1, 1, 2, 3]]
    )
    x = torch.arange(10, dtype=torch.float32).reshape(5, 2)
    dense = torch.zeros(2, 5, 5, 5, 2)
    dense[tuple(points.T)] = x
    weight = torch.arange(3 * 27 * 2, dtype=torch.float32).reshape(3, 3, 3, 3, 2)
    ref = torch.nn.functional.conv3d(
        dense.permute(0, 4, 1, 2, 3), weight.permute(0, 4, 1, 2, 3), padding=1
    )
    pad = torch.nn.functional.pad(x, (0, 0, 0, 1))
    actual = pad[neighbours(points)].flatten(1) @ weight.flatten(1).T
    torch.testing.assert_close(actual, ref.permute(0, 2, 3, 4, 1)[tuple(points.T)])


def test_naf_matches_individual_windows(monkeypatch):
    from types import SimpleNamespace

    pytest.importorskip("einops")
    torch = pytest.importorskip("torch")
    monkeypatch.syspath_prepend(
        str(Path(__file__).resolve().parents[1] / "modules/studio/mesh3d")
    )
    from portable import local_attention

    generator = torch.Generator().manual_seed(19)
    q = torch.randn(1, 8, 24, 24, generator=generator)
    k = torch.randn(1, 8, 12, 12, generator=generator)
    v = torch.randn(1, 16, 12, 12, generator=generator)
    layer = SimpleNamespace(num_heads=2, kernel_size=(9, 9), scale=0.5)
    out = local_attention(layer, q, k, v)
    for y, x in [(0, 1), (10, 13), (23, 23)]:
        top, left = (min(max(i // 2 - 4, 0), 3) for i in (y, x))
        keys, values = [
            t[:, :, top : top + 9, left : left + 9].reshape(2, -1, 81) for t in (k, v)
        ]
        query = q[0, :, y, x].reshape(2, 1, 4)
        expected = ((query @ keys) * 0.5).softmax(-1) @ values.transpose(1, 2)
        torch.testing.assert_close(out[0, :, y, x], expected.flatten())


def test_dual_grid_surface(monkeypatch):
    pytest.importorskip("trimesh")
    pytest.importorskip("cv2")
    import numpy as np

    monkeypatch.syspath_prepend(
        str(Path(__file__).resolve().parents[1] / "modules/studio/mesh3d")
    )
    from surface import surface

    points = np.array([[0, 0, 0], [0, 0, 1], [0, 1, 1], [0, 1, 0]])
    x = np.zeros((4, 7))
    x[0, 3] = 1
    mesh = surface(points, x, 2)
    assert mesh.area == pytest.approx(0.25)
    assert len(mesh.faces) == 2
    with pytest.raises(ValueError):
        surface(points[:-1], x[:-1], 2)
    x[0, 0] = np.nan
    with pytest.raises(ValueError):
        surface(points, x, 2)


def test_disconnected_components_point_outwards(monkeypatch):
    trimesh = pytest.importorskip("trimesh")
    pytest.importorskip("cv2")
    monkeypatch.syspath_prepend(
        str(Path(__file__).resolve().parents[1] / "modules/studio/mesh3d")
    )
    from surface import orient

    a = trimesh.creation.box()
    b = trimesh.creation.icosphere(subdivisions=2)
    b.apply_translation([0, 3, 0])
    mesh = a + b
    faces = mesh.faces.copy()
    faces[1::3] = faces[1::3, ::-1]
    mesh.faces = orient(mesh.vertices, faces)
    assert mesh.is_winding_consistent and mesh.is_watertight
    assert mesh.volume == pytest.approx(a.volume + b.volume)


def test_recovery_closes_shell(monkeypatch):
    pytest.importorskip("skimage")
    pytest.importorskip("trimesh")
    pytest.importorskip("cv2")
    import numpy as np

    monkeypatch.syspath_prepend(
        str(Path(__file__).resolve().parents[1] / "modules/studio/mesh3d")
    )
    from surface import recover

    sample = np.indices((32, 32, 32)).reshape(3, -1).T
    d = np.linalg.norm(sample - 15.5, axis=1)
    points = sample[np.abs(d - 11) < 0.7]
    mesh = recover(points, np.zeros((len(points), 7)), 32)
    assert mesh.is_watertight and mesh.is_winding_consistent
    assert 0.1 < mesh.volume < 0.25


def test_trellis_sparse_matches_dense(monkeypatch):
    torch = pytest.importorskip("torch")
    pytest.importorskip("einops")
    import os

    root = Path(os.environ.get("ELYSIUM_TRELLIS_TEST", "/nonexistent"))
    if not (root / "inference/trellis").is_dir():
        pytest.skip("Requires TRELLIS inference sources")
    monkeypatch.syspath_prepend(
        str(Path(__file__).resolve().parents[1] / "modules/studio/mesh3d")
    )
    from trellis_ops import configure

    configure(root)
    from trellis.modules import sparse
    from trellis.representations.mesh import SparseFeatures2Mesh
    from trellis.representations.mesh.utils_cube import construct_dense_grid
    from trellis_worker import sparse_noise

    axis = torch.arange(4, dtype=torch.int32)
    coords = torch.nn.functional.pad(torch.cartesian_prod(axis, axis, axis), (1, 0))
    noise = sparse_noise(coords, 4, 2)
    conv = sparse.SparseConv3d(4, 4, 3)
    with torch.no_grad():
        conv.conv.weight.fill_(0.1)
        conv.conv.bias.zero_()
        expected = conv(noise)
        coarse = sparse.SparseDownsample(2)(noise)
        assert len(conv(coarse).feats) == 8
        fine = sparse.SparseUpsample(2)(coarse)
        torch.testing.assert_close(
            conv(fine.replace(noise.feats)).feats, expected.feats
        )

    res = 8
    scale = torch.arange(res, dtype=torch.int32)
    cells = torch.cartesian_prod(scale, scale, scale)
    corners = torch.cartesian_prod(
        torch.arange(2), torch.arange(2), torch.arange(2)
    ).flip(1)
    sdf = (cells[:, None] + corners - 4.0).norm(dim=-1) - 2.37
    data = torch.zeros((len(cells), 101))
    data[:, :8] = sdf + 1 / res
    x = sparse.SparseTensor(feats=data, coords=torch.nn.functional.pad(cells, (1, 0)))
    torch.testing.assert_close(x.replace(data.clone()).coords, x.coords)
    extractor = SparseFeatures2Mesh(device="cpu", res=res)
    actual = extractor(x)
    v, f = construct_dense_grid(res, device="cpu")
    extractor.mesh_extractor.grid_coords = cells.long()
    expected, faces, *_ = extractor.mesh_extractor(
        v / res - 0.5, (v - 4.0).norm(dim=-1) - 2.37, f, res
    )
    torch.testing.assert_close(actual.vertices, expected)
    torch.testing.assert_close(actual.faces, faces)


def test_trellis_dust_keeps_real_parts(monkeypatch):
    pytest.importorskip("torch")
    pytest.importorskip("cv2")
    pytest.importorskip("scipy")
    pytest.importorskip("einops")
    tm = pytest.importorskip("trimesh")
    monkeypatch.syspath_prepend(
        str(Path(__file__).resolve().parents[1] / "modules/studio/mesh3d")
    )
    from trellis_worker import remove_dust

    main = tm.creation.icosphere(subdivisions=3)
    part = tm.creation.icosphere(subdivisions=2).apply_translation([4, 0, 0])
    dust = tm.creation.box().apply_translation([8, 0, 0])
    mesh = tm.util.concatenate([main, part, dust])
    remove_dust(mesh)
    assert mesh.body_count == 2
    assert len(mesh.faces) == len(main.faces) + len(part.faces)
    remove_dust(dust)
    assert len(dust.faces) == 12
