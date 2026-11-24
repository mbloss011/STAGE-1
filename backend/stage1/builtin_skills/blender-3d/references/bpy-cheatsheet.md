# bpy cheatsheet (Blender 4.2+ / 5.x, headless)

## Objects

```python
bpy.ops.mesh.primitive_cube_add(size=1, location=(0, 0, 0.5))
obj = bpy.context.active_object          # the thing you just added
obj.name = "Box"
obj.scale = (2, 1, 0.5)                  # then apply if you boolean/export: see below
obj.rotation_euler = (0, 0, math.radians(30))
bpy.ops.object.transform_apply(location=False, rotation=True, scale=True)

dup = obj.copy(); dup.data = obj.data.copy(); bpy.context.scene.collection.objects.link(dup)
bpy.data.objects.remove(obj, do_unlink=True)
```

Primitives: `primitive_cube_add`, `primitive_uv_sphere_add(radius, segments, ring_count)`,
`primitive_ico_sphere_add(subdivisions)`, `primitive_cylinder_add(radius, depth, vertices)`,
`primitive_cone_add(radius1, radius2, depth)`, `primitive_torus_add(major_radius, minor_radius)`,
`primitive_plane_add(size)`, `primitive_monkey_add()`.

## Mesh from vertices / faces

```python
verts = [(0, 0, 0), (1, 0, 0), (1, 1, 0), (0, 1, 0), (0.5, 0.5, 1)]
faces = [(0, 1, 2, 3), (0, 1, 4), (1, 2, 4), (2, 3, 4), (3, 0, 4)]
mesh = bpy.data.meshes.new("Pyramid"); mesh.from_pydata(verts, [], faces); mesh.update()
obj = bpy.data.objects.new("Pyramid", mesh); bpy.context.scene.collection.objects.link(obj)
```

## bmesh (extrude, inset, edit)

```python
import bmesh
bm = bmesh.new(); bmesh.ops.create_cube(bm, size=1)
top = [f for f in bm.faces if f.normal.z > 0.9]
r = bmesh.ops.extrude_face_region(bm, geom=top)
bmesh.ops.translate(bm, vec=(0, 0, 0.5), verts=[v for v in r["geom"] if isinstance(v, bmesh.types.BMVert)])
mesh = bpy.data.meshes.new("Shape"); bm.to_mesh(mesh); bm.free()
obj = bpy.data.objects.new("Shape", mesh); bpy.context.scene.collection.objects.link(obj)
```

## Modifiers

```python
m = obj.modifiers.new("Bevel", "BEVEL"); m.width = 0.03; m.segments = 3
m = obj.modifiers.new("Sub", "SUBSURF"); m.levels = m.render_levels = 2
m = obj.modifiers.new("Solid", "SOLIDIFY"); m.thickness = 0.02
m = obj.modifiers.new("Arr", "ARRAY"); m.count = 8; m.relative_offset_displace = (1.2, 0, 0)
m = obj.modifiers.new("Mirror", "MIRROR"); m.use_axis = (True, False, False)
b = obj.modifiers.new("Hole", "BOOLEAN"); b.operation = "DIFFERENCE"; b.object = cutter; cutter.hide_render = True
# apply (needed before exporting to formats without modifiers, or to use the result in bmesh):
bpy.context.view_layer.objects.active = obj; bpy.ops.object.modifier_apply(modifier="Hole")
```

Circular array: add an Empty, rotate it 360/n degrees, `m.use_relative_offset = False;
m.use_object_offset = True; m.offset_object = empty`.

## Curves and text

```python
bpy.ops.curve.primitive_bezier_circle_add(radius=1)
c = bpy.context.active_object; c.data.bevel_depth = 0.05; c.data.bevel_resolution = 4   # a tube

bpy.ops.object.text_add(location=(0, 0, 0))
t = bpy.context.active_object; t.data.body = "HELLO"; t.data.extrude = 0.08; t.data.align_x = "CENTER"
t.rotation_euler = (math.radians(90), 0, 0)
```

## Materials

```python
from bhelpers import material, hex_color, assign
assign(obj, material("Red plastic", hex_color("#e11d48"), roughness=0.35))
assign(obj, material("Steel", (0.8, 0.8, 0.82), metallic=1, roughness=0.25))
assign(obj, material("Glow", (0, 0, 0), emission=hex_color("#22d3ee"), emission_strength=8))
```

Image texture:

```python
m = material("Label"); nt = m.node_tree
tex = nt.nodes.new("ShaderNodeTexImage"); tex.image = bpy.data.images.load("/abs/path/label.png")
nt.links.new(tex.outputs["Color"], nt.nodes["Principled BSDF"].inputs["Base Color"])
# the mesh needs UVs: primitives have them; for custom meshes: bpy.ops.object.mode_set(mode="EDIT");
# bpy.ops.uv.smart_project(); bpy.ops.object.mode_set(mode="OBJECT")
```

Multiple materials on one mesh: append several to `obj.data.materials`, then set
`polygon.material_index` per face.

## Animation

```python
s = bpy.context.scene; s.frame_start, s.frame_end = 1, 120
obj.location = (0, 0, 0); obj.keyframe_insert("location", frame=1)
obj.location = (0, 0, 2); obj.keyframe_insert("location", frame=60)
obj.rotation_euler = (0, 0, math.radians(360)); obj.keyframe_insert("rotation_euler", frame=120)
render_animation("out/3d/anim.mp4", fps=24)
```

## Camera and light

```python
camera(location=(5, -5, 3), target=(0, 0, 0.5), lens=50)   # 35 wide, 50 normal, 85 portrait/product
frame_objects(lens=60)                                       # auto-frame all meshes
light("SUN", (0, 0, 10), energy=3)                           # sun energy is W/m² (1-5)
light("AREA", (3, -3, 4), energy=800, size=3)                # area/point energy is watts
world(0.2, (0.8, 0.9, 1.0))                                  # ambient sky colour
cam.data.dof.use_dof = True; cam.data.dof.focus_object = obj; cam.data.dof.aperture_fstop = 2.8
```

## Common mistakes

- Forgetting `bpy.ops.object.transform_apply(scale=True)` before booleans/bevels → uneven bevels.
- Lights far too weak/strong: area lights 200-2000 W at a few metres; sun 1-5.
- Camera inside an object or pointing away: use `frame_objects()` or `look_at(cam, target)`.
- `bpy.ops` acting on the wrong object: set `bpy.context.view_layer.objects.active = obj` and
  `obj.select_set(True)` first, or use the data API (`bpy.data…`) which needs no selection.
- Paths: Blender's cwd is the project folder when run via run.sh; use relative paths like `out/3d/x.png`.
- Black render: no lights and world strength 0, or the floor hides the model (model below Z=0).
