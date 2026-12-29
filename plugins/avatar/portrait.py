"""Frame a supplied glTF character using its evaluated bounds."""

import math
import sys

import bpy
from mathutils import Vector

model, out, yaw = sys.argv[-3:]
bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.ops.import_scene.gltf(filepath=model)
scene = bpy.context.scene
points = [
    obj.matrix_world @ Vector(corner)
    for obj in scene.objects
    if obj.type == "MESH"
    for corner in obj.bound_box
]
low, high = (
    Vector(tuple(fn(p[i] for p in points) for i in range(3))) for fn in (min, max)
)
center = (low + high) * 0.5
span = (high - low).length
angle = math.radians(float(yaw))
bpy.ops.object.camera_add(
    location=center + Vector((math.sin(angle), -math.cos(angle), 0)) * span * 2
)
camera = scene.camera = bpy.context.object
camera.rotation_euler = (center - camera.location).to_track_quat("-Z", "Y").to_euler()
camera.data.type = "ORTHO"
camera.data.ortho_scale = span * 1.1
camera.data.clip_end = span * 10
for direction, power in [((1, -2, 2), 3), ((-2, 1, 1), 1.4)]:
    bpy.ops.object.light_add(type="SUN", location=center + Vector(direction) * span)
    light = bpy.context.object
    light.data.energy = power
    light.rotation_euler = (center - light.location).to_track_quat("-Z", "Y").to_euler()
scene.render.engine = "CYCLES"
scene.cycles.samples = 12
scene.render.resolution_x = scene.render.resolution_y = 768
scene.render.film_transparent = True
scene.render.filepath = out
bpy.ops.render.render(write_still=True)
