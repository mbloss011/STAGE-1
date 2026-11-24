"""Helpers for headless Blender scripts (Blender 4.2+ / 5.x). Import with `from bhelpers import *`.

Everything here sticks to stable bpy APIs and picks enum values that exist in the running version,
so scripts keep working across Blender releases.
"""

from __future__ import annotations

import math
import os
import sys

import bpy
from mathutils import Vector


def args() -> list[str]:
    """Arguments after `--` on the blender command line."""
    return sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []


def reset() -> None:
    """Empty scene: no default cube, camera or light."""
    bpy.ops.wm.read_factory_settings(use_empty=True)


def material(name: str, color=(0.8, 0.8, 0.8), metallic: float = 0.0, roughness: float = 0.5,
             emission: tuple | None = None, emission_strength: float = 1.0, alpha: float = 1.0):
    """Principled BSDF material. color is RGB 0-1 (linear)."""
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    bsdf = m.node_tree.nodes.get("Principled BSDF")
    bsdf.inputs["Base Color"].default_value = (*color[:3], 1.0)
    bsdf.inputs["Metallic"].default_value = metallic
    bsdf.inputs["Roughness"].default_value = roughness
    if alpha < 1.0:
        bsdf.inputs["Alpha"].default_value = alpha
    if emission:
        key = "Emission Color" if "Emission Color" in bsdf.inputs else "Emission"
        bsdf.inputs[key].default_value = (*emission[:3], 1.0)
        bsdf.inputs["Emission Strength"].default_value = emission_strength
    return m


def hex_color(h: str) -> tuple:
    """'#ff8800' -> linear RGB tuple for materials."""
    h = h.lstrip("#")
    srgb = [int(h[i:i + 2], 16) / 255 for i in (0, 2, 4)]
    return tuple(c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in srgb)


def assign(obj, mat) -> None:
    obj.data.materials.clear()
    obj.data.materials.append(mat)


def smooth(obj, bevel: float = 0.0, subdiv: int = 0) -> None:
    """Shade smooth, optional bevel and subdivision modifiers."""
    for p in obj.data.polygons:
        p.use_smooth = True
    if bevel:
        b = obj.modifiers.new("Bevel", "BEVEL")
        b.width, b.segments = bevel, 3
    if subdiv:
        s = obj.modifiers.new("Subdivision", "SUBSURF")
        s.levels = s.render_levels = subdiv


def look_at(obj, target=(0, 0, 0)) -> None:
    d = Vector(target) - obj.location
    obj.rotation_euler = d.to_track_quat("-Z", "Y").to_euler()


def camera(location=(6, -6, 4), target=(0, 0, 0.5), lens: float = 50):
    cam = bpy.data.objects.new("Camera", bpy.data.cameras.new("Camera"))
    bpy.context.scene.collection.objects.link(cam)
    cam.location = location
    cam.data.lens = lens
    look_at(cam, target)
    bpy.context.scene.camera = cam
    return cam


def light(kind: str = "AREA", location=(4, -4, 6), energy: float = 1000, size: float = 4, color=(1, 1, 1), target=(0, 0, 0)):
    data = bpy.data.lights.new(f"{kind.title()}Light", kind)
    data.energy, data.color = energy, color
    if kind == "AREA":
        data.size = size
    obj = bpy.data.objects.new(data.name, data)
    bpy.context.scene.collection.objects.link(obj)
    obj.location = location
    look_at(obj, target)
    return obj


def studio_lights(scale: float = 1.0) -> None:
    """Key, fill and rim lights plus a soft grey world."""
    light("AREA", (4 * scale, -4 * scale, 5 * scale), 1200 * scale ** 2, 5 * scale)
    light("AREA", (-5 * scale, -2 * scale, 3 * scale), 400 * scale ** 2, 6 * scale)
    light("AREA", (0, 5 * scale, 4 * scale), 800 * scale ** 2, 3 * scale)
    world(0.05)


def world(strength: float = 0.1, color=(1, 1, 1)) -> None:
    w = bpy.context.scene.world or bpy.data.worlds.new("World")
    bpy.context.scene.world = w
    w.use_nodes = True
    bg = w.node_tree.nodes.get("Background")
    bg.inputs["Color"].default_value = (*color, 1)
    bg.inputs["Strength"].default_value = strength


def floor(size: float = 40, color=(0.6, 0.6, 0.62), roughness: float = 0.6):
    bpy.ops.mesh.primitive_plane_add(size=size)
    f = bpy.context.active_object
    f.name = "Floor"
    assign(f, material("Floor", color, roughness=roughness))
    return f


def engine(name: str = "cycles", samples: int = 64) -> str:
    """'cycles' (CPU, always works headless) or 'eevee' (fast, needs a GPU/EGL)."""
    scene = bpy.context.scene
    items = {i.identifier for i in bpy.types.RenderSettings.bl_rna.properties["engine"].enum_items}
    if name == "eevee":
        scene.render.engine = next(e for e in ("BLENDER_EEVEE_NEXT", "BLENDER_EEVEE") if e in items)
        if hasattr(scene, "eevee") and hasattr(scene.eevee, "taa_render_samples"):
            scene.eevee.taa_render_samples = samples
    else:
        scene.render.engine = "CYCLES"
        scene.cycles.samples = samples
        scene.cycles.use_denoising = True
        scene.cycles.device = "CPU"
        if os.environ.get("BLENDER_GPU") == "1":
            try:
                prefs = bpy.context.preferences.addons["cycles"].preferences
                for backend in ("OPTIX", "CUDA", "HIP", "ONEAPI"):
                    try:
                        prefs.compute_device_type = backend
                        prefs.get_devices()
                        if any(d.type != "CPU" for d in prefs.devices):
                            for d in prefs.devices:
                                d.use = True
                            scene.cycles.device = "GPU"
                            break
                    except TypeError:
                        continue
            except Exception:  # noqa: BLE001 - fall back to CPU
                pass
    return scene.render.engine


def resolution(w: int = 1280, h: int = 720, percent: int = 100, transparent: bool = False) -> None:
    r = bpy.context.scene.render
    r.resolution_x, r.resolution_y, r.resolution_percentage = w, h, percent
    r.film_transparent = transparent


def render_still(path: str) -> str:
    path = os.path.abspath(path)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    s = bpy.context.scene
    s.render.image_settings.file_format = "PNG"
    s.render.filepath = path
    bpy.ops.render.render(write_still=True)
    print(f"[bhelpers] rendered {path}")
    return path


def turntable(target=(0, 0, 0.5), radius: float = 8, height: float = 3, frames: int = 96, lens: float = 50):
    """Camera orbiting `target` once over `frames` frames (parented to a rotating empty)."""
    s = bpy.context.scene
    pivot = bpy.data.objects.new("Pivot", None)
    s.collection.objects.link(pivot)
    pivot.location = target
    cam = camera((target[0], target[1] - radius, target[2] + height), target, lens)
    cam.parent = pivot
    cam.location = (0, -radius, height)  # now relative to the pivot
    cam.rotation_euler = Vector((0, radius, -height)).to_track_quat("-Z", "Y").to_euler()
    s.frame_start, s.frame_end = 1, frames
    pivot.rotation_euler = (0, 0, 0)
    pivot.keyframe_insert("rotation_euler", frame=1)
    pivot.rotation_euler = (0, 0, 2 * math.pi)
    pivot.keyframe_insert("rotation_euler", frame=frames + 1)
    action = pivot.animation_data.action
    for fc in _fcurves(action):
        for k in fc.keyframe_points:
            k.interpolation = "LINEAR"
    return cam


def _fcurves(action):
    if hasattr(action, "fcurves"):  # Blender < 5
        return list(action.fcurves)
    out = []  # Blender 5 layered actions
    for layer in getattr(action, "layers", []):
        for strip in layer.strips:
            for bag in getattr(strip, "channelbags", []):
                out.extend(bag.fcurves)
    return out


def render_animation(path: str, fps: int = 24) -> str:
    """Render the frame range to an MP4 (via PNG frames + ffmpeg, which works on every Blender version)."""
    import shutil
    import subprocess
    import tempfile
    path = os.path.abspath(path)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    s = bpy.context.scene
    s.render.fps = fps
    tmp = tempfile.mkdtemp(prefix="bframes-")
    s.render.image_settings.file_format = "PNG"
    s.render.filepath = os.path.join(tmp, "f_")
    bpy.ops.render.render(animation=True)
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-framerate", str(fps), "-i", os.path.join(tmp, "f_%04d.png"),
                    "-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "18", path], check=True)
    shutil.rmtree(tmp, ignore_errors=True)
    print(f"[bhelpers] rendered {path}")
    return path


def export(path: str) -> str:
    """Export the scene by extension: .glb/.gltf, .fbx, .obj, .stl, .usd/.usdz, or save .blend."""
    path = os.path.abspath(path)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    ext = os.path.splitext(path)[1].lower()
    if ext in (".glb", ".gltf"):
        bpy.ops.export_scene.gltf(filepath=path, export_format="GLB" if ext == ".glb" else "GLTF_SEPARATE")
    elif ext == ".fbx":
        bpy.ops.export_scene.fbx(filepath=path)
    elif ext == ".obj":
        bpy.ops.wm.obj_export(filepath=path)
    elif ext == ".stl":
        (bpy.ops.wm.stl_export if hasattr(bpy.ops.wm, "stl_export") else bpy.ops.export_mesh.stl)(filepath=path)
    elif ext in (".usd", ".usdc", ".usda", ".usdz"):
        bpy.ops.wm.usd_export(filepath=path)
    elif ext == ".blend":
        bpy.ops.wm.save_as_mainfile(filepath=path)
    else:
        raise ValueError(f"unsupported export format {ext}")
    print(f"[bhelpers] exported {path}")
    return path


def import_model(path: str):
    """Import .glb/.gltf/.fbx/.obj/.stl; returns the imported objects."""
    before = set(bpy.data.objects)
    ext = os.path.splitext(path)[1].lower()
    if ext in (".glb", ".gltf"):
        bpy.ops.import_scene.gltf(filepath=path)
    elif ext == ".fbx":
        bpy.ops.import_scene.fbx(filepath=path)
    elif ext == ".obj":
        bpy.ops.wm.obj_import(filepath=path)
    elif ext == ".stl":
        (bpy.ops.wm.stl_import if hasattr(bpy.ops.wm, "stl_import") else bpy.ops.import_mesh.stl)(filepath=path)
    else:
        raise ValueError(f"unsupported import format {ext}")
    return [o for o in bpy.data.objects if o not in before]


def frame_objects(objs=None, margin: float = 1.3, lens: float = 50, direction=(1, -1, 0.6)):
    """Place a camera so `objs` (default: all meshes) fill the frame. Returns (camera, center, radius)."""
    objs = objs or [o for o in bpy.context.scene.objects if o.type == "MESH" and o.name != "Floor"]
    pts = [o.matrix_world @ Vector(c) for o in objs for c in o.bound_box]
    lo = Vector((min(p.x for p in pts), min(p.y for p in pts), min(p.z for p in pts)))
    hi = Vector((max(p.x for p in pts), max(p.y for p in pts), max(p.z for p in pts)))
    center, radius = (lo + hi) / 2, (hi - lo).length / 2
    fov = 2 * math.atan(36 / (2 * lens))
    dist = radius * margin / math.sin(fov / 2)
    d = Vector(direction).normalized()
    cam = camera(tuple(center + d * dist), tuple(center), lens)
    return cam, center, radius
