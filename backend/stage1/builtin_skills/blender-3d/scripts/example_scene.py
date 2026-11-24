"""Example: a small product scene. Copy this into the project, edit, then run:

    run_skill_script skill=blender-3d script=scripts/run.sh args="3d/my_scene.py out/3d"
"""

import math

import bpy
from bhelpers import (
                      args,
                      assign,
                      engine,
                      export,
                      floor,
                      frame_objects,
                      hex_color,
                      material,
                      render_still,
                      reset,
                      resolution,
                      smooth,
                      studio_lights,
)

out = (args() or ["out/3d"])[0]

reset()

# --- model -------------------------------------------------------------------------------
bpy.ops.mesh.primitive_cylinder_add(radius=0.6, depth=1.6, location=(0, 0, 0.8))
body = bpy.context.active_object
body.name = "Bottle"
smooth(body, bevel=0.04)
assign(body, material("Glass", hex_color("#7c5cff"), roughness=0.15, metallic=0.0))

bpy.ops.mesh.primitive_cylinder_add(radius=0.25, depth=0.5, location=(0, 0, 1.85))
cap = bpy.context.active_object
cap.name = "Cap"
smooth(cap, bevel=0.03)
assign(cap, material("Cap", hex_color("#e5e7eb"), metallic=1.0, roughness=0.25))

bpy.ops.mesh.primitive_torus_add(major_radius=0.62, minor_radius=0.05, location=(0, 0, 1.2))
ring = bpy.context.active_object
smooth(ring)
assign(ring, material("Gold", hex_color("#f5c542"), metallic=1.0, roughness=0.2))

floor(color=hex_color("#d9dbe3"))

# --- light, camera, render -----------------------------------------------------------------
studio_lights()
frame_objects(lens=60)
engine("cycles", samples=48)
resolution(1280, 720)
render_still(f"{out}/preview.png")
export(f"{out}/model.glb")
export(f"{out}/scene.blend")
print("done", math.pi)
