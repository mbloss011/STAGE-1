---
name: hyperframes-video
description: Make videos from HTML + GSAP with HyperFrames (open source, Apache-2.0) — launch films, explainers, title cards, kinetic type, charts, captions, vertical social clips — rendered deterministically to MP4. Use when a video should be authored as web pages, or for quick motion graphics without a React toolchain.
---

# HyperFrames: video from HTML

HyperFrames renders an HTML page to video by seeking a paused GSAP timeline frame by frame, so every
render is identical. A project is plain files: `index.html` (root composition), optional
`compositions/*.html` (one scene each) and `assets/` (media, fonts).

Always run the CLI with telemetry off and the pinned local install:

    export HYPERFRAMES_NO_TELEMETRY=1 DO_NOT_TRACK=1 HYPERFRAMES_NO_UPDATE_CHECK=1
    npx hyperframes <command>          # inside the project folder

Never run `hyperframes events`, `feedback`, `publish`, `share` or `cloud` (they send data out) unless
the user asks. Needs Node ≥ 22 and FFmpeg (both installed here).

## 1. Start

    run_skill_script skill=hyperframes-video script=scripts/new_project.sh args="videos/my-film"

This runs `hyperframes init`, installs the pinned CLI into the project and prints where the official
reference docs are. Read the ones you need with read_file:

    node_modules/hyperframes/dist/skills/hyperframes/references/format.md   attributes, scenes, media, fonts
    …/references/motion.md        eases, titles, cuts, holds
    …/references/captions.md      captions;  …/references/types/*.md  launch, explainer, data, vertical…

## 2. The contract (renders break without these)

1. Every timed element: `class="clip"`, `data-start` and `data-duration` (seconds); it is visible over
   [start, start+duration). The root's `data-duration` is the video length.
2. Each composition builds ONE paused timeline and registers it after its tweens:
   `const tl = gsap.timeline({paused: true}); …; window.__timelines["<data-composition-id>"] = tl;`
3. No `Date.now()`, unseeded `Math.random()`, network fetches, timers, CSS animations or `repeat: -1`.
   Everything visible is a function of timeline time.
4. Never tween `display`/`visibility`/`autoAlpha` on a `.clip` — animate a child. Animate transforms
   and opacity, not `left/top/width/height`; no CSS `transform` on an element GSAP also transforms.
5. Media: `<video>` is `muted` unless `data-has-audio="true"`; music/voice is a separate `<audio id=…>`
   (an `<audio>` without `id` is left out of the mix). Never call play()/pause() or seek media.
6. Asset paths are relative: `assets/music.mp3` (no leading `/`). Fonts other than the bundled ones
   need `@font-face` pointing at `assets/fonts/…`.
7. A scene file in `compositions/` wraps its styles, markup and script in `<template>` and styles its
   root as `#root`.

Default canvas 1920×1080 at 30 fps; vertical is 1080×1920 (set it on the root and in the viewport meta).
Copy generated media (media/comfy/…) into `assets/` with `cp`.

## 3. Check, look, render

    npx hyperframes lint
    npx hyperframes check --json          # fix every error; it prints a Fix: line for each
    npx hyperframes snapshot --at 1,4,8   # PNGs in .hyperframes/artifacts/snapshots/ → view_image them
    npx hyperframes render --quality draft -o out/draft.mp4
    npx hyperframes render --quality delivery -o out/video.mp4

Snapshot the middle of every scene and look at it before rendering. After the final render confirm
the duration (`ffprobe -v error -show_entries format=duration -of csv=p=0 out/video.mp4`) and view a
decoded frame (`ffmpeg -y -ss 3 -i out/video.mp4 -frames:v 1 out/frame.png`). If Chrome is missing:
`npx hyperframes browser ensure`. `npx hyperframes timeline --json` shows what plays when.

## Minimal root composition

```html
<!doctype html>
<html><head>
<meta charset="UTF-8"><meta name="viewport" content="width=1920, height=1080">
<script src="https://cdn.jsdelivr.net/npm/gsap@3.15.0/dist/gsap.min.js"></script>
<style>
  html, body { margin: 0; width: 1920px; height: 1080px; overflow: hidden; background: #0b0b14; }
  #root { width: 100%; height: 100%; position: relative; font-family: sans-serif; color: white; }
  .center { position: absolute; inset: 0; display: flex; align-items: center; justify-content: center; }
  #title h1 { font-size: 150px; margin: 0; letter-spacing: -0.04em; }
</style></head>
<body>
<div id="root" data-composition-id="main" data-start="0" data-duration="6" data-width="1920" data-height="1080">
  <div id="title" class="clip center" data-start="0" data-duration="6" data-track-index="0"><h1>Hello</h1></div>
  <audio id="music" class="clip" src="assets/music.mp3" data-start="0" data-duration="6" data-track-index="1" data-volume="0.5"></audio>
</div>
<script>
  const tl = gsap.timeline({ paused: true });
  tl.fromTo("#title h1", { opacity: 0, y: 60 }, { opacity: 1, y: 0, duration: 0.8, ease: "power3.out" }, 0.2);
  tl.to("#title h1", { opacity: 0, duration: 0.5 }, 5.3);
  window.__timelines["main"] = tl;
</script>
</body></html>
```

Remove the `<audio>` line if there is no music. HyperFrames vs Remotion: HyperFrames for HTML/CSS
people and quick motion graphics; Remotion (`remotion-video` skill) for React projects, heavy data
logic or reuse of React components.
