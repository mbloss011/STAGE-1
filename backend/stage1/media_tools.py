"""Media generation tools backed by the local ComfyUI studios (see ``comfy.py``).

Inputs are project files (uploaded to ComfyUI for you); outputs are downloaded into
``<project>/media/comfy/<job>/`` and returned as project paths, ready for ``view_image``, Remotion,
HyperFrames, Blender or the user.
"""

from __future__ import annotations

import json
import random
import time
from pathlib import Path
from typing import Any

from .comfy import Comfy, ComfyError, slug
from .tools import I, S, ToolCtx, tool

MEDIA_TOOLS = {"generate_image", "character_sheet", "character_variations", "scene_still", "generate_video", "voice",
               "generate_music", "comfy_studio"}

STR_LIST = {"type": "array", "items": {"type": "string"}}


async def _comfy(ctx: ToolCtx) -> tuple[Comfy, Any]:
    settings = await ctx.stack.settings(ctx.tenant)
    return Comfy(settings.comfy, ctx.stack.llm.client), settings


async def _upload(ctx: ToolCtx, c: Comfy, rel: str | None) -> str | None:
    if not rel:
        return None
    p = ctx.path(rel)
    if not p.is_file():
        raise FileNotFoundError(f"{rel} is not a file in the project")
    return await c.upload(p)


async def _run(ctx: ToolCtx, studio: str, body: dict, label: str) -> str:
    c, settings = await _comfy(ctx)
    job = f"{time.strftime('%Y%m%d-%H%M%S')}-{slug(label, 30)}"
    dest = ctx.path(settings.comfy.output_dir) / job

    async def progress(msg: str) -> None:
        await ctx.run.emit("tool.progress", {"id": ctx.call_id, "text": f"ComfyUI {studio}: {msg}"})

    t0 = time.monotonic()
    paths, texts = await c.run(studio, body, dest, progress)
    took = f"{time.monotonic() - t0:.0f}s"
    if not paths and not texts:
        return f"ComfyUI finished in {took} but produced no files."
    for p in paths:
        await ctx.stack.emit(ctx.tenant, ctx.project.id, "file.changed", {"path": ctx.rel(p), "agent": ctx.agent.id},
                             agent=ctx.agent.id)
    lines = [f"ComfyUI {studio} finished in {took}. {len(paths)} file(s) in {ctx.rel(dest)}/:"]
    lines += [f"- {ctx.rel(p)}" for p in paths]
    if texts:
        lines.append("Text output:\n" + "\n".join(texts)[:4000])
    if any(p.suffix.lower() in (".png", ".jpg", ".jpeg", ".webp") for p in paths):
        lines.append("Check results with view_image before using them.")
    return "\n".join(lines)


def _seed(a: dict) -> int:
    return int(a.get("seed") or random.randint(1, 2**31 - 1))


async def _guard(fn: Any) -> str:
    try:
        return await fn
    except (ComfyError, FileNotFoundError) as e:
        return f"ERROR: {e}"


# ───────────────────────────────────────────────────────────── images
@tool("generate_image", "Generate images with Flux 2 on the local ComfyUI (Motion Studio). Optional `reference` image "
      "guides the look/subject. Styles: Photo, 3D render, Illustration, Product shot, Album cover, Background plate, "
      "Neon / synthwave. No text is drawn into images.",
      {"prompt": S("what to show, concrete and visual"), "style": S("one of the styles above (optional)"),
       "width": I("default 1920"), "height": I("default 1080"), "count": I("1-4 (default 1)"),
       "reference": S("project image to guide the result (optional)"), "seed": I("optional")}, ["prompt"])
async def generate_image(ctx: ToolCtx, a: dict) -> str:
    async def go() -> str:
        c, _ = await _comfy(ctx)
        ref = await _upload(ctx, c, a.get("reference"))
        body = {"kind": "image", "prompt": a["prompt"], "style": a.get("style", ""), "width": int(a.get("width") or 1920),
                "height": int(a.get("height") or 1080), "count": int(a.get("count") or 1), "seed": _seed(a),
                "ref": f"input/{ref}" if ref else None}
        return await _run(ctx, "motion", body, a["prompt"])
    return await _guard(go())


# ───────────────────────────────────────────────────────────── characters
@tool("character_sheet", "Create a consistent character with Character Studio (Flux 2): a 360° turnaround sheet plus one "
      "full-body photo per look, same person throughout. Give a `reference` photo to lock the face, or describe them.",
      {"name": S("character name (used for the output folder)"),
       "identity": S("who they are: age, build, face, hair, skin, distinguishing features"),
       "outfit": S("main outfit for the turnaround"),
       "looks": {**STR_LIST, "description": "extra shots as 'pose | outfit' lines, e.g. 'walking in side profile | black "
                                            "evening dress' (optional; 0-8)"},
       "reference": S("project image of the person (optional)"), "seed": I("optional")}, ["name", "identity", "outfit"])
async def character_sheet(ctx: ToolCtx, a: dict) -> str:
    async def go() -> str:
        c, _ = await _comfy(ctx)
        ref = await _upload(ctx, c, a.get("reference"))
        body = {"kind": "character", "name": a["name"], "identity": a["identity"], "outfit": a["outfit"],
                "looks": a.get("looks") or [], "image": ref, "seed": _seed(a)}
        return await _run(ctx, "character", body, f"{a['name']}-sheet")
    return await _guard(go())


@tool("character_variations", "Edit a character image while keeping the same person (Character Studio, Flux 2): "
      "mode 'expression' changes only the face, 'outfit' only the clothes, 'background' only the setting. One output "
      "per item.",
      {"image": S("project image of the character"),
       "mode": S("expression | outfit | background", enum=["expression", "outfit", "background"]),
       "items": {**STR_LIST, "description": "one per output, e.g. ['laughing', 'surprised'] or ['red raincoat'] or "
                                            "['a rainy Tokyo street at night']"},
       "framing": S("outfit/background only: 'keep' edits in place (default); 'wide' 16:9 or 'tall' portrait reshoot "
                    "(background), or 'studio' full-body photo (outfit)"),
       "name": S("character name for the output folder"), "seed": I("optional")}, ["image", "mode", "items"])
async def character_variations(ctx: ToolCtx, a: dict) -> str:
    async def go() -> str:
        c, _ = await _comfy(ctx)
        img = await _upload(ctx, c, a["image"])
        items = [x for x in a.get("items") or [] if str(x).strip()][:8]
        if not items:
            return "ERROR: give at least one item"
        name = a.get("name") or Path(a["image"]).stem
        framing = a.get("framing") or "keep"
        body: dict[str, Any] = {"name": name, "image": img, "seed": _seed(a)}
        if a["mode"] == "expression":
            body.update(kind="expression", lines=items)
        elif a["mode"] == "outfit":
            body.update(kind="outfit", items=[{"description": x} for x in items], keep=framing != "studio")
        else:
            body.update(kind="background", items=[{"description": x} for x in items],
                        mode=framing if framing in ("wide", "tall") else "keep")
        return await _run(ctx, "character", body, f"{name}-{a['mode']}")
    return await _guard(go())


@tool("scene_still", "Compose one or more characters into a new scene as cinematic stills (Character Studio, Flux 2). "
      "Use these as start frames and keyframes for generate_video.",
      {"text": S("the scene: place, action, camera, lighting"),
       "cast": {"type": "array", "description": "characters in the scene",
                "items": {"type": "object", "properties": {"image": {"type": "string", "description": "project image (optional)"},
                                                           "description": {"type": "string"}}, "required": ["description"]}},
       "count": I("variations, 1-4 (default 1)"), "name": S("output folder name"), "seed": I("optional")},
      ["text", "cast"])
async def scene_still(ctx: ToolCtx, a: dict) -> str:
    async def go() -> str:
        c, _ = await _comfy(ctx)
        cast = [{"image": await _upload(ctx, c, m.get("image")), "description": m.get("description", "")}
                for m in (a.get("cast") or [])[:4]]
        body = {"kind": "scene", "name": a.get("name") or "scene", "cast": cast, "text": a["text"],
                "count": max(1, min(4, int(a.get("count") or 1))), "seed": _seed(a)}
        return await _run(ctx, "character", body, a.get("name") or "scene")
    return await _guard(go())


# ───────────────────────────────────────────────────────────── video
@tool("generate_video", "Image-to-video with LTX-2.3 on the local ComfyUI (with generated sound). mode 'keyframes': start "
      "from `image` and play `segments` in order, each ending on its optional keyframe image (stills from scene_still "
      "keep the character consistent); the segments are joined into one movie. mode 'animate': bring one image to life "
      "for up to 10 s. Video is slow: minutes per segment.",
      {"image": S("start image (project path)"), "mode": S("keyframes | animate", enum=["keyframes", "animate"]),
       "prompt": S("animate mode: what happens / camera move"),
       "segments": {"type": "array", "description": "keyframes mode: shots in order",
                    "items": {"type": "object", "properties": {
                        "prompt": {"type": "string", "description": "action, camera move, dialogue/sound"},
                        "keyframe": {"type": "string", "description": "project image this segment should end on (optional)"}},
                        "required": ["prompt"]}},
       "description": S("keyframes mode: what stays constant (who, where, style)"),
       "seconds": I("per segment (keyframes, default 8) or total (animate, max 10)"),
       "quality": S("keyframes: 'draft' 768×448 (default) or 'standard' 1024×576", enum=["draft", "standard"]),
       "width": I("animate mode, default 1920"), "height": I("animate mode, default 1080"),
       "name": S("output folder name"), "seed": I("optional")}, ["image"])
async def generate_video(ctx: ToolCtx, a: dict) -> str:
    async def go() -> str:
        c, _ = await _comfy(ctx)
        img = await _upload(ctx, c, a["image"])
        name = a.get("name") or Path(a["image"]).stem
        if (a.get("mode") or ("keyframes" if a.get("segments") else "animate")) == "animate":
            if not a.get("prompt"):
                return "ERROR: animate mode needs a prompt"
            body = {"kind": "animate", "ref": f"input/{img}", "prompt": a["prompt"], "seconds": min(10, float(a.get("seconds") or 5)),
                    "width": int(a.get("width") or 1920), "height": int(a.get("height") or 1080), "seed": _seed(a)}
            return await _run(ctx, "motion", body, name)
        segs = []
        for s in (a.get("segments") or [])[:12]:
            segs.append({"prompt": s.get("prompt", ""), "keyframe": await _upload(ctx, c, s.get("keyframe"))})
        if not segs:
            return "ERROR: keyframes mode needs at least one segment"
        body = {"kind": "movie", "name": name, "image": img, "description": a.get("description", ""), "segments": segs,
                "seconds": max(2, min(20, int(a.get("seconds") or 8))), "quality": a.get("quality") or "draft",
                "seed": _seed(a)}
        return await _run(ctx, "character", body, name)
    return await _guard(go())


# ───────────────────────────────────────────────────────────── audio
@tool("voice", "Voice Studio (Qwen3-TTS) on the local ComfyUI. action 'list': saved voices, built-in speakers, "
      "languages. action 'clone': save a new voice from a project audio/video sample (5-30 s of clean speech; give "
      "the transcript if known, otherwise it is transcribed). action 'speak': text-to-speech with a saved voice; "
      "`instruct` steers delivery (e.g. 'warm, slow, smiling').",
      {"action": S("list | clone | speak", enum=["list", "clone", "speak"]),
       "voice": S("speak: saved voice name; clone: name for the new voice"),
       "text": S("speak: what to say"), "audio": S("clone: project audio/video file with the voice"),
       "transcript": S("clone: exact words in the sample (optional)"),
       "start": {"type": "number", "description": "clone: sample start second (optional)"},
       "end": {"type": "number", "description": "clone: sample end second (optional)"},
       "language": S("english (default), chinese, french, german, italian, japanese, korean, portuguese, russian, "
                     "spanish, auto"),
       "instruct": S("speak: delivery direction (optional)"), "title": S("speak: output file name (optional)"),
       "seed": I("optional")}, ["action"])
async def voice(ctx: ToolCtx, a: dict) -> str:
    async def go() -> str:
        c, _ = await _comfy(ctx)
        act = a["action"]
        if act == "list":
            o = await c.options("voice")
            vs = o.get("voices", [])
            lines = ["Saved voices:"] + [f"- {v['name']} ({v.get('mode')}, {v.get('language')})"
                                          + (f": {v['notes']}" if v.get("notes") else "") for v in vs]
            if not vs:
                lines.append("(none yet: clone one, or use a built-in speaker in the Voice Studio page)")
            sp = o.get("speakers")
            if sp:
                lines.append("Built-in speakers: " + ", ".join(sp if isinstance(sp, list) else sp.keys()))
            lines.append("Languages: " + ", ".join(o.get("languages", [])))
            return "\n".join(lines)
        if act == "clone":
            if not a.get("voice") or not a.get("audio"):
                return "ERROR: clone needs voice (a name) and audio (a project file)"
            p = ctx.path(a["audio"])
            if not p.is_file():
                return f"ERROR: {a['audio']} is not a file"
            v = await c.save_voice(a["voice"], p, a.get("language") or "english", a.get("transcript", ""),
                                   float(a.get("start") or 0), float(a.get("end") or 0))
            return (f"Saved voice {v.get('name')!r} ({v.get('language')}). Transcript used: "
                    f"{v.get('ref_text') or '(none: timbre only)'}\nUse it with voice action='speak' voice={v.get('name')!r}.")
        if not a.get("voice") or not a.get("text"):
            return "ERROR: speak needs voice and text"
        body = {"voice": a["voice"], "text": a["text"], "language": a.get("language") or "voice default",
                "instruct": a.get("instruct", ""), "title": a.get("title") or a["voice"], "seed": _seed(a)}
        return await _run(ctx, "voice", body, a.get("title") or a["voice"])
    return await _guard(go())


@tool("generate_music", "Generate music with ACE-Step 1.5 on the local ComfyUI. Instrumental unless lyrics are given.",
      {"tags": S("genre, mood, instruments, e.g. 'uplifting corporate pop, piano, light drums'"),
       "seconds": I("10-600 (default 30)"), "bpm": I("default 120"), "lyrics": S("optional, with [verse]/[chorus] tags"),
       "seed": I("optional")}, ["tags"])
async def generate_music(ctx: ToolCtx, a: dict) -> str:
    body = {"kind": "music", "tags": a["tags"], "seconds": float(a.get("seconds") or 30), "bpm": int(a.get("bpm") or 120),
            "lyrics": a.get("lyrics", ""), "seed": _seed(a)}
    return await _guard(_run(ctx, "motion", body, a["tags"]))


# ───────────────────────────────────────────────────────────── anything else
@tool("comfy_studio", "Advanced: call any ComfyUI studio's build endpoint directly (character, voice, motion, brand, "
      "music). action 'options' shows what a studio offers; action 'run' sends `params` (the studio's JSON body, e.g. "
      "{\"kind\": \"render\", ...}). Project files listed in `upload` are uploaded first and their ComfyUI names "
      "replace '@file:<path>' strings in params.",
      {"studio": S("character | voice | motion | brand | music", enum=["character", "voice", "motion", "brand", "music"]),
       "action": S("options | run", enum=["options", "run"]), "params": {"type": "object", "description": "build body"},
       "upload": {**STR_LIST, "description": "project files referenced as @file:<path> in params"}},
      ["studio", "action"])
async def comfy_studio(ctx: ToolCtx, a: dict) -> str:
    async def go() -> str:
        c, _ = await _comfy(ctx)
        if a["action"] == "options":
            return json.dumps(await c.options(a["studio"]), indent=1)[:12000]
        names = {rel: await _upload(ctx, c, rel) for rel in a.get("upload") or []}

        def sub(v: Any) -> Any:
            if isinstance(v, str) and v.startswith("@file:"):
                return names.get(v[6:], v)
            if isinstance(v, list):
                return [sub(x) for x in v]
            if isinstance(v, dict):
                return {k: sub(x) for k, x in v.items()}
            return v

        params = sub(a.get("params") or {})
        return await _run(ctx, a["studio"], params, str(params.get("kind") or a["studio"]))
    return await _guard(go())
