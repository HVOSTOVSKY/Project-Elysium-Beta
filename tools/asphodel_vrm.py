"""Rebind a compatible VRM 1.0 rig to a standalone GLB after Blender export."""

import argparse
import sys
from copy import deepcopy
from pathlib import Path

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from tools.eliza_vrm import split, write_glb

MIX = {
    "focus": {"怒り": 0.31, "なごみ": 0.085},
    "thoughtful": {"困る": 0.42, "う": 0.12},
    "inspired": {"びっくり": 0.55, "い": 0.22},
    "excited": {"びっくり": 0.67, "あ": 0.45},
    "tired": {"まばたき": 0.58, "困る": 0.33},
    "delight": {"笑い": 0.78, "あ": 0.47},
    "shy": {"なごみ": 0.5, "困る": 0.34},
    "smirk": {"ウィンク": 0.29, "い": 0.15},
    "v_fv": {"い": 0.18, "う": 0.08},
    "v_l": {"え": 0.39, "い": 0.12},
    "v_sz": {"い": 0.4},
    "v_small": {"う": 0.34},
    "v_close": {"う": 0.043},
}


def expressions(keys, node):
    if len(keys) != len(set(keys)):
        raise ValueError("Повтор ключа")
    return {
        name: {
            "morphTargetBinds": [
                {"index": keys.index(k), "node": node, "weight": w}
                for k, w in shape.items()
            ]
        }
        for name, shape in MIX.items()
    }


def skirts(ids, groups):
    return [
        {
            "name": f"Skirt {i:02d}",
            "colliderGroups": groups,
            "joints": [
                {
                    "node": ids[f"Petal{i:02d}_{j}"],
                    "hitRadius": 0.009,
                    "stiffness": 1.25 - 0.09 * j,
                    "dragForce": 0.53,
                    "gravityPower": 0.14,
                    "gravityDir": [0, -1, 0],
                }
                for j in range(6)
            ],
        }
        for i in range(16)
    ]


def matrices(doc):
    import numpy as np
    from scipy.spatial.transform import Rotation

    result = {}

    def visit(i, parent):
        if i in result:
            raise ValueError("Node has multiple parents or forms a cycle")
        node = at(doc["nodes"], i)
        result[i] = None
        m = np.eye(4)
        m[:3, :3] = Rotation.from_quat(
            node.get("rotation", [0, 0, 0, 1])
        ).as_matrix() @ np.diag(node.get("scale", [1] * 3))
        m[:3, 3] = node.get("translation", [0] * 3)
        if "matrix" in node:
            m = np.array(node["matrix"]).reshape(4, 4).T
        result[i] = parent @ m
        for child in node.get("children", []):
            visit(child, result[i])

    for i in doc["scenes"][doc.get("scene", 0)]["nodes"]:
        visit(i, np.eye(4))
    return result


def toon(mat):
    name = mat.get("name", "")
    pbr = mat.get("pbrMetallicRoughness", {})
    hair = name.endswith(("髮", "髪", "Hair", "Shine"))
    skin = name.endswith(("颜", "Skin", "目", "白目", "睫眉"))
    rgb = pbr.get("baseColorFactor", [1, 1, 1])[:3]
    shade = [0.982, 0.818, 0.839] if skin else [0.60, 0.54, 0.79]
    mt = {
        "specVersion": "1.0",
        "shadingToonyFactor": 0.78,
        "shadingShiftFactor": 0.08,
        "shadeColorFactor": [a * b for a, b in zip(rgb, shade, strict=True)],
        "parametricRimColorFactor": [0.094, 0.053, 0.143]
        if hair
        else [0.018, 0.01, 0.027],
        "parametricRimFresnelPowerFactor": 3.8,
        "rimLightingMixFactor": 0.28,
        "outlineWidthMode": "worldCoordinates",
        "outlineWidthFactor": 0.00041 if skin else 0.00063,
        "outlineColorFactor": [0.049, 0.022, 0.067],
        "outlineLightingMixFactor": 0.15,
    }
    if "baseColorTexture" in pbr:
        mt["shadeMultiplyTexture"] = pbr["baseColorTexture"]
    mat.setdefault("extensions", {}).update(
        {"VRMC_materials_mtoon": mt, "KHR_materials_unlit": {}}
    )
    if name == "ElysiumPulse":
        mat["emissiveFactor"] = [0.29, 0.131, 0.04]


def at(seq, index):
    if type(index) is not int or not 0 <= index < len(seq):
        raise ValueError("Invalid rig index")
    return seq[index]


def names(items):
    result = {}
    for i, item in enumerate(items):
        name = item.get("name")
        if name:
            if name in result:
                raise ValueError(f"Ambiguous name {name}")
            result[name] = i
    return result


def shapes(doc, index):
    node = at(doc["nodes"], index)
    mesh = at(doc["meshes"], node["mesh"])
    keys = mesh.get("extras", {}).get("targetNames", [])
    if len(keys) != len(set(keys)):
        raise ValueError("Duplicate morph target")
    return keys


def remap_expressions(src, dst, vrm, new):
    required = {k for mix in MIX.values() for k in mix}
    faces = [
        (i, shapes(dst, i)) for i, node in enumerate(dst["nodes"]) if "mesh" in node
    ]
    matching = [(i, keys) for i, keys in faces if required.issubset(keys)]
    if len(matching) != 1:
        raise ValueError("Expected exactly one mesh with all Asphodel face shapes")
    index, keys = matching[0]
    expr = vrm.setdefault("expressions", {})
    materials = None
    for group in ("custom", "preset"):
        for entry in expr.get(group, {}).values():
            for bind in entry.get("morphTargetBinds", []):
                target = at(shapes(src, bind["node"]), bind["index"])
                node = new(bind["node"])
                bind["index"] = shapes(dst, node).index(target)
                bind["node"] = node
            for field in ("materialColorBinds", "textureTransformBinds"):
                for bind in entry.get(field, []):
                    if materials is None:
                        materials = names(dst["materials"])
                    old = at(src["materials"], bind["material"])
                    bind["material"] = materials[old["name"]]
    expr.setdefault("custom", {}).update(expressions(keys, index))


def remap_physics(src, dst, ids, new, bones):
    import numpy as np

    sec = deepcopy(src["extensions"].get("VRMC_springBone", {"specVersion": "1.0"}))
    old, world = matrices(src), matrices(dst)
    for collider in sec.get("colliders", []):
        i = collider["node"]
        collider["node"] = new(i)
        change = np.linalg.solve(world[collider["node"]], old[i])
        for shape in collider["shape"].values():
            for field in ["offset", "tail"]:
                if field in shape:
                    shape[field] = (change @ [*shape[field], 1])[:3].tolist()

    def contacts(nodes):
        return [
            i
            for i, g in enumerate(sec.get("colliderGroups", []))
            if any(at(sec["colliders"], k)["node"] in nodes for k in g["colliders"])
        ]

    def region(roles, labels):
        return {bones[r]["node"] for r in roles if r in bones} | {
            ids[k] for k in labels if k in ids
        }

    for group in sec.get("colliderGroups", []):
        for k in group["colliders"]:
            at(sec.get("colliders", []), k)
    springs = []
    petals = {f"Petal{i:02d}_{j}" for i in range(16) for j in range(6)}
    if petals.intersection(ids):
        legs = contacts(
            region(
                [
                    "hips",
                    "leftUpperLeg",
                    "leftLowerLeg",
                    "rightUpperLeg",
                    "rightLowerLeg",
                ],
                ["足D.L", "足D.R", "ひざD.L", "ひざD.R", "下半身"],
            )
        )
        if len(legs) < 4 or not petals.issubset(ids):
            raise ValueError("Incomplete skirt chains or leg contacts")
        springs.extend(skirts(ids, legs))
    for spring in sec.get("springs", []):
        for group_id in spring.get("colliderGroups", []):
            at(sec.get("colliderGroups", []), group_id)
        joints = spring["joints"]
        name = at(src["nodes"], joints[0]["node"])["name"]
        if name in petals and petals.intersection(ids):
            continue
        if "center" in spring:
            spring["center"] = new(spring["center"])
        for joint in joints:
            joint["node"] = new(joint["node"])
            if name.startswith("Bone_Hair"):
                joint.update(
                    stiffness=1.05, hitRadius=0.0027, dragForce=0.48, gravityPower=0.055
                )
        if name.startswith("Bone_Hair"):
            groups = contacts(
                region(["head", "neck", "upperChest"], ["頭", "首", "上半身2"])
            )
            if groups:
                spring["colliderGroups"] = groups
        springs.append(spring)
    sec["springs"] = springs
    return sec


def assemble(src, dst):
    ids = names(dst["nodes"])
    names(src["nodes"])

    def new(index):
        return ids[at(src["nodes"], index)["name"]]

    vrm = deepcopy(src["extensions"]["VRMC_vrm"])
    meta = vrm["meta"]
    if "thumbnailImage" in meta:
        thumb = at(src["images"], meta["thumbnailImage"])
        meta["thumbnailImage"] = names(dst.get("images", []))[thumb["name"]]
    bones = vrm["humanoid"]["humanBones"]
    for role, ref in bones.items():
        for suffix, label in (
            ("UpperLeg", "足D"),
            ("LowerLeg", "ひざD"),
            ("Foot", "足首D"),
            ("Toes", "足先EX"),
        ):
            candidate = label + (".L" if role.startswith("left") else ".R")
            if role.endswith(suffix) and candidate in ids:
                ref["node"] = ids[candidate]
                break
        else:
            ref["node"] = new(ref["node"])
    for annotation in vrm.get("firstPerson", {}).get("meshAnnotations", []):
        annotation["node"] = new(annotation["node"])
    remap_expressions(src, dst, vrm, new)
    ext = dst.setdefault("extensions", {})
    ext["VRMC_vrm"] = vrm
    used = ["VRMC_vrm"]
    if "VRMC_springBone" in src["extensions"] or any(
        k.startswith("Petal") for k in ids
    ):
        ext["VRMC_springBone"] = remap_physics(src, dst, ids, new, bones)
        used.append("VRMC_springBone")
    for material in dst.get("materials", []):
        toon(material)
    if dst.get("materials"):
        used += ["VRMC_materials_mtoon", "KHR_materials_unlit"]
    dst["extensionsUsed"] = list(dict.fromkeys([*dst.get("extensionsUsed", []), *used]))
    return dst


def pack(source, glb, target):
    if target.resolve() in (source.resolve(), glb.resolve()):
        raise ValueError("Choose a new output path")
    src, _ = split(source.read_bytes())
    doc, views = split(glb.read_bytes())
    try:
        result = assemble(src, doc)
    except (KeyError, IndexError, TypeError) as error:
        raise ValueError(f"Missing or incompatible rig component {error}") from error
    data = write_glb(result, views)
    with target.open("xb") as out:
        out.write(data)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("source", "glb", "target"):
        parser.add_argument(key, type=Path)
    try:
        pack(**vars(parser.parse_args()))
    except (OSError, ValueError, ImportError) as exc:
        parser.error(str(exc))
