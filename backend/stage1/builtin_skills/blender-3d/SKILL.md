---
name: blender-3d
description: 3D modelling, scenes and rendering with Blender driven by Python (bpy), headless — product shots, simple models and props, turntable videos, scene layouts, format conversion (GLB, FBX, OBJ, STL, USD, .blend). Use for any 3D model, render or 3D asset task.
---

# Blender 3D (headless, scripted)

You build scenes by writing a Python script that Blender runs in the background, then you LOOK at
the render with view_image and iterate. Never try to open the Blender UI.

## 0. Make sure Blender is installed (once per project sandbox)

    run_skill_script skill=blender-3d script=scripts/install_blender.sh

It installs the newest official build into ~/.local (persists between commands; ~400 MB download,
a few minutes). Pass a version like `5.3` to pin one. If the user installed Blender system-wide it is
used as-is.

## 1. Write a scene script

Start from the example: `read_skill_file skill=blender-3d path=scripts/example_scene.py`, write your
own to e.g. `3d/scene.py`, and import the helpers (they handle API differences between versions):

    from bhelpers import *        # reset, material, hex_color, assign, smooth, camera, light,
                                  # studio_lights, world, floor, frame_objects, engine, resolution,
                                  # render_still, turntable, render_animation, export, import_model, args

Modelling with primitives + modifiers covers most props: `bpy.ops.mesh.primitive_*_add(...)` (cube,
uv_sphere, cylinder, cone, torus, plane, monkey), then scale/rotate/location, `smooth(obj, bevel=…,
subdiv=…)`, booleans (`obj.modifiers.new("Bool", "BOOLEAN")`), arrays, and `bmesh` for custom geometry.
Text: `bpy.ops.object.text_add()` then `obj.data.body = "Hi"; obj.data.extrude = 0.05`.
Units are metres; Z is up; keep models near the origin, sitting on Z=0.

See `references/bpy-cheatsheet.md` for meshes from vertices, bmesh, modifiers, booleans, arrays,
curves, text, image textures, keyframe animation and common mistakes.

## 2. Run it

    run_skill_script skill=blender-3d script=scripts/run.sh args="3d/scene.py out/3d"

Arguments after the script path reach your script via `args()`. Errors print a Python traceback and
exit non-zero; fix and rerun. Rendering engines: `engine("cycles", samples=32-128)` works everywhere
(CPU; set env BLENDER_GPU=1 to try the GPU); `engine("eevee")` is faster but needs GPU/EGL.
Draft at `resolution(960, 540)` and 32 samples; final at 1920×1080 and 128.

## 3. Look and iterate

    view_image path=out/3d/preview.png question="Is the model framed well? Shapes, materials and lighting right?"

Fix what looks off (framing via `frame_objects`, materials, light energy) and rerun. Then deliver:

- Still: `render_still("out/3d/final.png")`
- Turntable video: `turntable(target, radius, height, frames=120)` then `render_animation("out/3d/turntable.mp4")`
- Model files: `export("out/3d/model.glb")` (web/AR/three.js), `.fbx` (game engines), `.stl` (3D
  printing), `.usdz` (Apple AR), `.blend` (to keep editing).

Converting a model: `import_model("in.fbx")` then `export("out.glb")`.

Combine with other skills: renders and turntables can be assets in a Remotion or HyperFrames video;
`generate_image` can make a texture or a reference image to model from (look at it with view_image).
