---
name: remotion-video
description: Make videos from React code with Remotion — motion graphics, explainers, data/chart videos, social clips, product promos, lyric/caption videos — and render them to MP4/WebM/GIF or stills. Use when a video should be built from code, needs exact timing, templated variants or data-driven scenes.
---

# Remotion: video from React code

A Remotion video is a React component rendered frame by frame. `useCurrentFrame()` is the clock:
every visual is a pure function of the frame number, so renders are deterministic.

## 1. Start a project

Run the bundled scaffold (it pins working versions and creates an example you can edit):

    run_skill_script skill=remotion-video script=scripts/new_project.sh args="videos/my-video"

Then `cd videos/my-video && npm install` (first time only, ~1 min). Layout:

    src/index.ts      registerRoot(Root)            — leave as is
    src/Root.tsx      <Composition id="Main" …/>    — size, fps, duration, default props
    src/Main.tsx      the video                      — edit this
    public/           assets: images, audio, video, fonts (load with staticFile("name.png"))

Put generated media (e.g. from generate_image / voice / generate_music under media/comfy/) into
`public/` with `cp` and reference them with `staticFile()`.

## 2. Write the video

Core API (all from "remotion"):

- `useCurrentFrame()`, `useVideoConfig()` → `{fps, width, height, durationInFrames}`
- `interpolate(frame, [0, 30], [0, 1], {extrapolateLeft: "clamp", extrapolateRight: "clamp"})`
- `spring({frame, fps, config: {damping: 200}})` → 0→1 with natural motion; `Easing.bezier(...)`
- `<AbsoluteFill>` full-frame layer; `<Sequence from={60} durationInFrames={90}>` time-shifts children
  (inside, `useCurrentFrame()` starts at 0); `<Series>` plays children back to back
- `<Img src={staticFile("a.png")} />`, `<Audio src={staticFile("music.mp3")} volume={0.6} />`,
  `<OffthreadVideo src={staticFile("clip.mp4")} />` (use these, not raw <img>/<video>)
- Durations in seconds × fps. Default: 1920×1080, 30 fps.

Rules that prevent broken renders:
- No `Math.random()` (use `random("seed")` from remotion), no `Date.now()`, no CSS animations or
  transitions — animate only with the frame.
- Fonts: `@remotion/google-fonts` (`npm i @remotion/google-fonts`, then `loadFont()` from
  `@remotion/google-fonts/Inter`) or a local font in public/ via `@font-face` with `staticFile`.
- Keep text inside a 90% safe area; size text for 1080p (body ≥ 40px, titles 90–160px).
- Data-driven videos: pass data as props (`defaultProps` in Root.tsx or `--props=props.json`).
- Vertical video: set width 1080, height 1920 on the Composition.

See `references/patterns.md` for scene, title, caption, chart and transition patterns.

## 3. Check, then render

    npx tsc --noEmit                                   # type errors first
    npx remotion still src/index.ts Main out/check.png --frame=45
    view_image path=out/check.png question="Is the layout right? Text cut off? Contrast?"
    npx remotion render src/index.ts Main out/video.mp4

Check several frames (start, middle, a transition) before the full render. Other outputs:
`--codec=vp8` (WebM), `--codec=gif --every-nth-frame=2`, `--frames=0-89` for a quick partial,
`--props='{"title":"Hi"}'` to override props, `--concurrency=50%` to use more CPU.
The first render downloads a headless Chrome (~100 MB); it needs network access in the sandbox.

After rendering, extract a frame to verify the actual file:
`ffmpeg -y -ss 2 -i out/video.mp4 -frames:v 1 out/frame.png` then `view_image`.

Licensing: Remotion is free for individuals and companies of up to 3 people; larger companies need
a company license (remotion.pro). Mention this when delivering for a business.
