"""Read and transform VRM meshes and bones."""

from __future__ import annotations

import io

import numpy as np
from PIL import Image

if __package__:
    from . import gltf_data
else:
    import gltf_data

KIND = {
    5126: np.float32,
    5125: np.uint32,
    5123: np.uint16,
    5121: np.uint8,
    5122: np.int16,
    5120: np.int8,
}
CODE = {np.dtype(v): k for k, v in KIND.items()}
WIDTH = {"SCALAR": 1, "VEC2": 2, "VEC3": 3, "VEC4": 4, "MAT4": 16}
TYPE = {1: "SCALAR", 2: "VEC2", 3: "VEC3", 4: "VEC4", 16: "MAT4"}


def read(js: dict, views: list[bytes], index: int) -> np.ndarray:
    acc = js["accessors"][index]
    view = js["bufferViews"][acc["bufferView"]]
    kind, width = np.dtype(KIND[acc["componentType"]]), WIDTH[acc["type"]]
    return gltf_data.rows(views[acc["bufferView"]], view, acc, kind, width, sliced=True)


def write(
    js: dict,
    views: list[bytes],
    data: np.ndarray,
    *,
    target: int | None = None,
    bounds: bool = False,
) -> int:
    data = np.ascontiguousarray(data)
    if data.ndim == 1:
        data = data[:, None]
    view = {"buffer": 0, "byteOffset": 0, "byteLength": data.nbytes}
    if target is not None:
        view["target"] = target
    js["bufferViews"].append(view)
    views.append(data.tobytes())
    acc = {
        "bufferView": len(js["bufferViews"]) - 1,
        "componentType": CODE[data.dtype],
        "count": int(data.shape[0]),
        "type": TYPE[data.shape[1]],
    }
    if bounds:
        acc["min"] = [float(v) for v in data.min(0)]
        acc["max"] = [float(v) for v in data.max(0)]
    js["accessors"].append(acc)
    return len(js["accessors"]) - 1


def _quat(q) -> np.ndarray:
    x, y, z, w = q
    return np.array(
        [
            [1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)],
            [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
            [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)],
        ]
    )


def local(node: dict) -> np.ndarray:
    if "matrix" in node:
        return np.array(node["matrix"], float).reshape(4, 4).T
    m = np.eye(4)
    m[:3, :3] = _quat(node.get("rotation", [0, 0, 0, 1])) * np.array(
        node.get("scale", [1, 1, 1])
    )
    m[:3, 3] = node.get("translation", [0, 0, 0])
    return m


def worlds(js: dict) -> list[np.ndarray]:
    nodes = js["nodes"]
    parent, order, _ = gltf_data.hierarchy(nodes)
    out = [local(node) for node in nodes]
    for i in order:
        if i in parent:
            out[i] = out[parent[i]] @ out[i]
    return out


def find(js: dict, name: str) -> int:
    for i, node in enumerate(js["nodes"]):
        if node.get("name") == name:
            return i
    raise KeyError(f"нет кости {name}")


def hair_node(js: dict) -> int:
    for i, node in enumerate(js["nodes"]):
        if "mesh" in node and "hair" in node.get("name", "").lower():
            return i
    raise KeyError("в модели нет сетки волос")


def subtree(js: dict, roots: list[int]) -> list[int]:
    order, stack = [], list(reversed(roots))
    seen: set[int] = set()
    while stack:
        i = stack.pop()
        if type(i) is not int or not 0 <= i < len(js["nodes"]) or i in seen:
            raise ValueError("Неверный или повторный узел в поддереве")
        seen.add(i)
        order.append(i)
        stack.extend(reversed(js["nodes"][i].get("children", [])))
    return order


def hair_roots(js: dict, head: int) -> list[int]:
    return [
        c
        for c in js["nodes"][head].get("children", [])
        if js["nodes"][c].get("name", "").startswith("HairJoint")
    ]


def face_height(js: dict, views: list[bytes]) -> float:
    for mesh in js["meshes"]:
        if "face" in mesh.get("name", "").lower():
            ys = np.concatenate(
                [
                    read(js, views, p["attributes"]["POSITION"])[:, 1]
                    for p in mesh["primitives"]
                ]
            )
            return float(ys.max() - ys.min())
    raise KeyError("в модели нет сетки лица")


TINY = None


def _tiny() -> bytes:
    global TINY
    if TINY is None:
        out = io.BytesIO()
        Image.new("RGBA", (4, 4), (0, 0, 0, 0)).save(out, "PNG")
        TINY = out.getvalue()
    return TINY


def graft_hair(
    dst: dict,
    dviews: list[bytes],
    src: dict,
    sviews: list[bytes],
    prefix: str = "Graft_",
) -> list[str]:
    """Fit source hair to the destination head and remove the previous hairstyle."""
    report = []
    shead, dhead = find(src, "J_Bip_C_Head"), find(dst, "J_Bip_C_Head")
    sw, dw = worlds(src), worlds(dst)
    s = face_height(dst, dviews) / face_height(src, sviews)
    so, do = sw[shead][:3, 3], dw[dhead][:3, 3]
    report.append(f"волосы: масштаб {s:.3f}, сдвиг {np.round(do - so, 3).tolist()}")

    old = hair_node(dst)
    old_mesh = dst["nodes"][old].pop("mesh")
    dst["nodes"][old].pop("skin", None)
    old_bones = set(subtree(dst, hair_roots(dst, dhead)))
    sec = dst["extensions"]["VRM"]["secondaryAnimation"]
    sec["boneGroups"] = [
        g for g in sec["boneGroups"] if not set(g["bones"]) & old_bones
    ]
    old_mats = {p.get("material") for p in dst["meshes"][old_mesh]["primitives"]}
    still = {
        p.get("material")
        for i, m in enumerate(dst["meshes"])
        if i != old_mesh
        for p in m["primitives"]
    }
    props = dst["extensions"]["VRM"]["materialProperties"]

    def textures_of(mi: int) -> set[int]:
        found: set[int] = set()

        def walk(obj):
            if isinstance(obj, dict):
                for k, v in obj.items():
                    if k == "index" and isinstance(v, int):
                        found.add(v)
                    else:
                        walk(v)
            elif isinstance(obj, list):
                for v in obj:
                    walk(v)

        walk(dst["materials"][mi])
        if mi < len(props):
            found.update((props[mi].get("textureProperties") or {}).values())
        return found

    dead = (
        set().union(*(textures_of(m) for m in old_mats - still))
        if old_mats - still
        else set()
    )
    alive = (
        set().union(*(textures_of(m) for m in still if m is not None))
        if still
        else set()
    )
    for t in dead - alive:
        view = dst["images"][dst["textures"][t]["source"]].get("bufferView")
        if view is not None:
            dviews[view] = _tiny()

    sroots = hair_roots(src, shead)
    smap: dict[int, int] = {shead: dhead}
    for i in subtree(src, sroots):
        node = {
            k: v
            for k, v in src["nodes"][i].items()
            if k not in ("children", "mesh", "skin")
        }
        if "translation" in node:
            node["translation"] = [float(v) * s for v in node["translation"]]
        dst["nodes"].append(node)
        smap[i] = len(dst["nodes"]) - 1
    sparent = {c: i for i, n in enumerate(src["nodes"]) for c in n.get("children", [])}
    for i in subtree(src, sroots):
        dst["nodes"][smap[sparent[i]]].setdefault("children", []).append(smap[i])
    dw = worlds(dst)

    tex_map: dict[int, int] = {}

    def texture(t: int) -> int:
        if t not in tex_map:
            stex = src["textures"][t]
            img = src["images"][stex["source"]]
            dviews.append(sviews[img["bufferView"]])
            dst["bufferViews"].append(
                {"buffer": 0, "byteOffset": 0, "byteLength": len(dviews[-1])}
            )
            dst["images"].append(
                {
                    "name": img.get("name", ""),
                    "mimeType": img.get("mimeType"),
                    "bufferView": len(dst["bufferViews"]) - 1,
                }
            )
            new = {"source": len(dst["images"]) - 1}
            if "sampler" in stex:
                dst.setdefault("samplers", []).append(src["samplers"][stex["sampler"]])
                new["sampler"] = len(dst["samplers"]) - 1
            dst["textures"].append(new)
            tex_map[t] = len(dst["textures"]) - 1
        return tex_map[t]

    def retex(obj):
        if isinstance(obj, dict):
            return {
                k: (texture(v) if k == "index" and isinstance(v, int) else retex(v))
                for k, v in obj.items()
            }
        if isinstance(obj, list):
            return [retex(v) for v in obj]
        return obj

    if len(props) != len(dst["materials"]):
        raise ValueError("у основы материалов и свойств MToon — разное число")
    sprops = src["extensions"]["VRM"]["materialProperties"]
    mat_map: dict[int, int] = {}

    def material(m: int) -> int:
        if m not in mat_map:
            mat = retex(src["materials"][m])
            mat["name"] = prefix + mat.get("name", "")
            dst["materials"].append(mat)
            prop = dict(sprops[m])
            prop["name"] = mat["name"]
            prop["textureProperties"] = {
                k: texture(v)
                for k, v in (sprops[m].get("textureProperties") or {}).items()
            }
            props.append(prop)
            mat_map[m] = len(dst["materials"]) - 1
        return mat_map[m]

    snode = src["nodes"][hair_node(src)]
    sjoints = src["skins"][snode["skin"]]["joints"]
    joint_of = []
    for j in sjoints:
        if j in smap:
            joint_of.append(smap[j])
        else:
            try:
                joint_of.append(find(dst, src["nodes"][j]["name"]))
            except KeyError:
                joint_of.append(dhead)
    used: list[int] = []
    prims = []

    done: dict[tuple[str, int], int] = {}

    def attribute(name: str, index: int, weights_of: int | None = None) -> int:
        if (name, index) in done:
            return done[(name, index)]
        data = read(src, sviews, index)
        if name == "POSITION":
            data = (do + s * (data.astype(np.float64) - so)).astype(np.float32)
        elif name == "JOINTS_0":
            weights = read(src, sviews, weights_of)
            joints = data.astype(np.int64)
            mapped = np.zeros_like(joints)
            for k, c in zip(*np.nonzero(weights > 0), strict=True):
                dj = joint_of[joints[k, c]]
                if dj not in used:
                    used.append(dj)
                mapped[k, c] = used.index(dj)
            data = mapped.astype(np.uint16)
        elif name == "WEIGHTS_0":
            data = data.astype(np.float32)
        done[(name, index)] = write(
            dst, dviews, data, target=34962, bounds=name == "POSITION"
        )
        return done[(name, index)]

    for prim in src["meshes"][snode["mesh"]]["primitives"]:
        at = prim["attributes"]
        new = {
            "attributes": {},
            "material": material(prim["material"]),
            "mode": prim.get("mode", 4),
        }
        for name in (
            "POSITION",
            "NORMAL",
            "TEXCOORD_0",
            "TANGENT",
            "JOINTS_0",
            "WEIGHTS_0",
        ):
            if name in at:
                new["attributes"][name] = attribute(name, at[name], at.get("WEIGHTS_0"))
        new["indices"] = write(
            dst,
            dviews,
            read(src, sviews, prim["indices"])[:, 0].astype(np.uint32),
            target=34963,
        )
        prims.append(new)
    dst["meshes"].append({"name": prefix + "Hair", "primitives": prims})
    ibm = np.stack([np.linalg.inv(dw[j]).T.reshape(16) for j in used]).astype(
        np.float32
    )
    dst["skins"].append(
        {
            "joints": used,
            "inverseBindMatrices": write(dst, dviews, ibm),
            "skeleton": dhead,
        }
    )
    dst["nodes"].append(
        {
            "name": prefix + "Hair",
            "mesh": len(dst["meshes"]) - 1,
            "skin": len(dst["skins"]) - 1,
        }
    )
    dst["scenes"][dst.get("scene", 0)]["nodes"].append(len(dst["nodes"]) - 1)

    scg = src["extensions"]["VRM"]["secondaryAnimation"].get("colliderGroups", [])
    dcg = sec.get("colliderGroups", [])
    by_node = {}
    for i, g in enumerate(dcg):
        by_node.setdefault(dst["nodes"][g["node"]]["name"], i)
    sbones = set(subtree(src, sroots))
    groups = 0
    for g in src["extensions"]["VRM"]["secondaryAnimation"]["boneGroups"]:
        if not set(g["bones"]) & sbones:
            continue
        new = dict(g)
        new["bones"] = [smap[b] for b in g["bones"] if b in smap]
        new["colliderGroups"] = [
            by_node[src["nodes"][scg[c]["node"]]["name"]]
            for c in g.get("colliderGroups", [])
            if src["nodes"][scg[c]["node"]]["name"] in by_node
        ]
        new["hitRadius"] = float(g.get("hitRadius", 0.02)) * s
        sec["boneGroups"].append(new)
        groups += 1
    fp = dst["extensions"]["VRM"].get("firstPerson")
    if isinstance(fp, dict):
        fp.setdefault("meshAnnotations", []).append(
            {"mesh": len(dst["meshes"]) - 1, "firstPersonFlag": "Auto"}
        )
    report.append(
        f"волосы: {len(prims)} кусков, {len(smap) - 1} костей прядей, "
        f"{groups} групп физики, {len(mat_map)} материалов"
    )
    return report


def surface(js: dict, views: list[bytes], material: int, size: int) -> dict:
    """Rasterize mesh regions using the selected material in UV space."""
    pos = np.full((size, size, 3), np.nan, np.float32)
    nrm = np.zeros((size, size, 3), np.float32)
    bone = np.full((size, size), -1, np.int32)
    names: list[str] = []
    for ni, node in enumerate(js["nodes"]):
        if "mesh" not in node:
            continue
        mesh = js["meshes"][node["mesh"]]
        joints = js["skins"][node["skin"]]["joints"] if "skin" in node else [ni]
        for prim in mesh["primitives"]:
            if prim.get("material") != material:
                continue
            at = prim["attributes"]
            p = read(js, views, at["POSITION"]).astype(np.float32)
            n = (
                read(js, views, at["NORMAL"]).astype(np.float32)
                if "NORMAL" in at
                else p * 0
            )
            uv = read(js, views, at["TEXCOORD_0"]).astype(np.float32) * size
            if "JOINTS_0" in at:
                jw = read(js, views, at["WEIGHTS_0"])
                jj = read(js, views, at["JOINTS_0"]).astype(np.int64)
                lead = jj[np.arange(len(jj)), jw.argmax(1)]
            else:
                lead = np.zeros(len(p), np.int64)
            base = len(names)
            names += [js["nodes"][j].get("name", "") for j in joints]
            tri = read(js, views, prim["indices"])[:, 0].reshape(-1, 3)
            for a, b, c in tri:
                ua, ub, uc = uv[a], uv[b], uv[c]
                x0 = int(max(0, np.floor(min(ua[0], ub[0], uc[0]))))
                x1 = int(min(size - 1, np.ceil(max(ua[0], ub[0], uc[0]))))
                y0 = int(max(0, np.floor(min(ua[1], ub[1], uc[1]))))
                y1 = int(min(size - 1, np.ceil(max(ua[1], ub[1], uc[1]))))
                if x1 < x0 or y1 < y0:
                    continue
                gx, gy = np.meshgrid(
                    np.arange(x0, x1 + 1) + 0.5, np.arange(y0, y1 + 1) + 0.5
                )
                d = (ub[1] - uc[1]) * (ua[0] - uc[0]) + (uc[0] - ub[0]) * (
                    ua[1] - uc[1]
                )
                if abs(d) < 1e-12:
                    continue
                wa = (
                    (ub[1] - uc[1]) * (gx - uc[0]) + (uc[0] - ub[0]) * (gy - uc[1])
                ) / d
                wb = (
                    (uc[1] - ua[1]) * (gx - uc[0]) + (ua[0] - uc[0]) * (gy - uc[1])
                ) / d
                wc = 1 - wa - wb
                inside = (wa >= -1e-4) & (wb >= -1e-4) & (wc >= -1e-4)
                if not inside.any():
                    continue
                ys, xs = np.nonzero(inside)
                w = np.stack([wa[ys, xs], wb[ys, xs], wc[ys, xs]], -1)
                yy, xx = ys + y0, xs + x0
                pos[yy, xx] = w @ np.stack([p[a], p[b], p[c]])
                nrm[yy, xx] = w @ np.stack([n[a], n[b], n[c]])
                pick = np.array([lead[a], lead[b], lead[c]])[w.argmax(1)]
                bone[yy, xx] = base + pick
    lookup = np.array(names + [""], dtype=object)
    return {"pos": pos, "normal": nrm, "bone": lookup[bone]}


def thicken_legs(
    js: dict, views: list[bytes], thigh: float = 0.22, calf: float = 0.16
) -> str:
    """Adjust the leg mesh to increase fullness."""
    W = worlds(js)
    body = next(
        (
            i
            for i, n in enumerate(js["nodes"])
            if "mesh" in n and "skin" in n and "body" in n.get("name", "").lower()
        ),
        None,
    )
    if body is None:
        return "ноги: нет сетки тела"
    node = js["nodes"][body]
    joints = js["skins"][node["skin"]]["joints"]
    jname = [js["nodes"][j].get("name", "") for j in joints]

    face = next((m for m in js["meshes"] if "face" in m.get("name", "").lower()), None)
    back = np.array([0, 0, 1.0])
    if face is not None:
        z = read(js, views, face["primitives"][0]["attributes"]["POSITION"])[:, 2]
        back = (
            np.array([0, 0, 1.0])
            if abs(z.min()) > abs(z.max())
            else np.array([0, 0, -1.0])
        )
    done = set()
    moved = 0
    for prim in js["meshes"][node["mesh"]]["primitives"]:
        at = prim["attributes"]
        if at["POSITION"] in done or "JOINTS_0" not in at:
            continue
        done.add(at["POSITION"])
        P = read(js, views, at["POSITION"]).astype(np.float64)
        J = read(js, views, at["JOINTS_0"]).astype(np.int64)
        Wt = read(js, views, at["WEIGHTS_0"]).astype(np.float64)
        before = P.copy()
        for side in ("L", "R"):
            names = {k: f"J_Bip_{side}_{k}" for k in ("UpperLeg", "LowerLeg", "Foot")}
            if not all(n in jname for n in names.values()):
                continue
            hip, knee, ankle = (
                W[find(js, names[k])][:3, 3] for k in ("UpperLeg", "LowerLeg", "Foot")
            )
            for kind, a, b, gain in (
                ("UpperLeg", hip, knee, thigh),
                ("LowerLeg", knee, ankle, calf),
            ):
                jid = jname.index(names[kind])
                w = (Wt * (jid == J)).sum(1)
                if not w.any():
                    continue
                axis = b - a
                length = float(np.linalg.norm(axis))
                u = axis / length
                rel = before - a
                t = rel @ u / length
                radial = rel - np.outer(t * length, u)
                if kind == "UpperLeg":
                    bump = np.sin(np.pi * np.clip(t, 0, 1)) ** 1.3 * np.clip(
                        t / 0.25, 0, 1
                    )
                else:
                    rdir = radial / np.maximum(
                        np.linalg.norm(radial, axis=1, keepdims=True), 1e-9
                    )
                    bump = np.exp(-(((t - 0.32) / 0.2) ** 2)) * (
                        0.55 + 0.45 * np.clip(rdir @ back, 0, 1)
                    )
                P += (w * gain * bump)[:, None] * radial
        moved += int((np.abs(P - before).max(1) > 1e-5).sum())
        acc = js["accessors"][at["POSITION"]]
        view = js["bufferViews"][acc["bufferView"]]
        if view.get("byteStride") not in (None, 12):
            continue
        data = bytearray(views[acc["bufferView"]])
        start = acc.get("byteOffset", 0)
        block = P.astype(np.float32).tobytes()
        data[start : start + len(block)] = block
        views[acc["bufferView"]] = bytes(data)
        acc["min"] = [float(v) for v in P.min(0)]
        acc["max"] = [float(v) for v in P.max(0)]
    return f"ноги: бедро +{int(thigh * 100)} %, икра +{int(calf * 100)} % — вершин сдвинуто {moved}"
