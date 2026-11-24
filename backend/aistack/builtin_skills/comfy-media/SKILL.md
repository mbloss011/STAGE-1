---
name: comfy-media
description: Plan and produce AI media on the local ComfyUI studios — consistent characters (turnaround sheets, expressions, outfits, backgrounds), scene keyframes, image-to-video with keyframes, voice cloning and narration, music — and assemble them into a finished video. Use for any request for AI images, characters, AI video, voiceover or music.
---

# AI media with the ComfyUI studios

Tools (each runs on the GPU and saves files under `media/comfy/<job>/`):

| Need | Tool |
| --- | --- |
| A picture, background plate, texture, product shot | `generate_image` (optionally `reference`) |
| A consistent character | `character_sheet` (turnaround + looks) |
| Same character, new face / outfit / place | `character_variations` mode expression / outfit / background |
| Characters together in a scene; keyframes for video | `scene_still` (cast with images) |
| Video from stills | `generate_video` mode `keyframes` (start image + segments ending on keyframes) or `animate` |
| A voice | `voice` action `clone` (from a sample) then `speak`; `list` shows saved voices |
| Music | `generate_music` |
| Anything else the studios do (brand kits, templates, shows) | `comfy_studio` action `options`, then `run` |

## Workflow for a short film

1. Write a shot list first (canvas or a .md file): for each shot the place, action, camera move,
   duration and line of dialogue. Keep shots 4-8 s.
2. Characters: `character_sheet` once per character (with a reference photo if the user gave one).
   view_image the sheet; regenerate with a new seed only if identity is wrong.
3. Keyframes: `scene_still` per shot using the character images as cast references. Check each with
   view_image (faces consistent? composition right?).
4. Motion: `generate_video` mode keyframes — `image` = first keyframe, each segment's `keyframe` =
   the next shot's still, `description` = what stays constant. Use quality `draft` until the cut works.
5. Voice: `voice` clone (5-30 s clean sample) or pick a saved voice; `speak` each line.
   Get durations with `ffprobe -v error -show_entries format=duration -of csv=p=0 file.wav`.
6. Music: `generate_music` with mood tags and the total length.
7. Assemble: titles, captions, voice and music on top of the clips with the `hyperframes-video` or
   `remotion-video` skill, or a plain ffmpeg concat for a simple cut:
   `ffmpeg -f concat -safe 0 -i list.txt -c copy out/cut.mp4`, then mix audio with
   `-filter_complex amix`.
8. Check a few decoded frames with view_image before delivering, and list the final paths.

## Etiquette

- GPU jobs take minutes (video: several minutes per segment). Tell the user what is running; don't
  fire many speculative variations — decide, then generate.
- Use seeds: reuse the same seed to change one thing at a time.
- Only clone a voice the user has the right to use (their own, or with the speaker's consent); ask
  if unclear. Never imitate a real public figure's voice or likeness without permission.
- If a tool says ComfyUI is unreachable, tell the user to start ComfyUI (default port 8188); don't
  try to start it yourself.
