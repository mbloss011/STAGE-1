# Remotion patterns

All snippets assume `import { AbsoluteFill, Sequence, Series, interpolate, spring, useCurrentFrame, useVideoConfig, Img, Audio, OffthreadVideo, staticFile, Easing } from "remotion";`

## Scenes back to back

```tsx
export const Main = () => {
  const { fps } = useVideoConfig();
  return (
    <AbsoluteFill style={{ background: "#0b0b14" }}>
      <Series>
        <Series.Sequence durationInFrames={3 * fps}><Intro /></Series.Sequence>
        <Series.Sequence durationInFrames={5 * fps}><Feature /></Series.Sequence>
        <Series.Sequence durationInFrames={2 * fps}><Outro /></Series.Sequence>
      </Series>
      <Audio src={staticFile("music.mp3")} volume={(f) => interpolate(f, [0, 30], [0, 0.5], { extrapolateRight: "clamp" })} />
    </AbsoluteFill>
  );
};
```

Set the Composition's `durationInFrames` to the sum (here 10 s × fps).

## Crossfades and slides (@remotion/transitions)

`npm i @remotion/transitions@<same version as remotion>`

```tsx
import { TransitionSeries, linearTiming } from "@remotion/transitions";
import { fade } from "@remotion/transitions/fade";
import { slide } from "@remotion/transitions/slide";

<TransitionSeries>
  <TransitionSeries.Sequence durationInFrames={90}><A /></TransitionSeries.Sequence>
  <TransitionSeries.Transition presentation={fade()} timing={linearTiming({ durationInFrames: 15 })} />
  <TransitionSeries.Sequence durationInFrames={90}><B /></TransitionSeries.Sequence>
  <TransitionSeries.Transition presentation={slide({ direction: "from-right" })} timing={linearTiming({ durationInFrames: 20 })} />
  <TransitionSeries.Sequence durationInFrames={90}><C /></TransitionSeries.Sequence>
</TransitionSeries>
```

Transitions overlap neighbours: total = sum of sequences − sum of transitions.

## Staggered words / list items

```tsx
const Words = ({ text }: { text: string }) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  return (
    <div style={{ display: "flex", gap: 24, flexWrap: "wrap" }}>
      {text.split(" ").map((w, i) => {
        const s = spring({ frame: frame - i * 4, fps, config: { damping: 18, mass: 0.6 } });
        return <span key={i} style={{ display: "inline-block", opacity: s, transform: `translateY(${(1 - s) * 40}px)` }}>{w}</span>;
      })}
    </div>
  );
};
```

## Ken Burns on a still

```tsx
const KenBurns = ({ src }: { src: string }) => {
  const frame = useCurrentFrame();
  const { durationInFrames } = useVideoConfig();
  const scale = interpolate(frame, [0, durationInFrames], [1, 1.12]);
  const x = interpolate(frame, [0, durationInFrames], [0, -40]);
  return <AbsoluteFill><Img src={staticFile(src)} style={{ width: "100%", height: "100%", objectFit: "cover", transform: `scale(${scale}) translateX(${x}px)` }} /></AbsoluteFill>;
};
```

## Bar chart that grows

```tsx
const Bars = ({ data }: { data: { label: string; value: number }[] }) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  const max = Math.max(...data.map((d) => d.value));
  return (
    <div style={{ display: "flex", alignItems: "flex-end", gap: 40, height: 600 }}>
      {data.map((d, i) => {
        const p = spring({ frame: frame - i * 6, fps, config: { damping: 200 } });
        return (
          <div key={d.label} style={{ textAlign: "center", color: "white", fontSize: 36 }}>
            <div style={{ fontWeight: 700 }}>{Math.round(d.value * p)}</div>
            <div style={{ width: 140, height: (d.value / max) * 500 * p, background: "#7c5cff", borderRadius: 12 }} />
            <div style={{ marginTop: 12 }}>{d.label}</div>
          </div>
        );
      })}
    </div>
  );
};
```

## Captions timed to a voiceover

Keep captions as data `{ text, start, end }` in seconds (e.g. from a transcript), then:

```tsx
const Captions = ({ items }: { items: { text: string; start: number; end: number }[] }) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  const t = frame / fps;
  const cur = items.find((c) => t >= c.start && t < c.end);
  if (!cur) return null;
  return (
    <AbsoluteFill style={{ justifyContent: "flex-end", alignItems: "center", paddingBottom: 120 }}>
      <div style={{ background: "rgba(0,0,0,.65)", color: "white", fontSize: 54, padding: "12px 28px", borderRadius: 16, maxWidth: "80%", textAlign: "center" }}>{cur.text}</div>
    </AbsoluteFill>
  );
};
```

Audio length: `ffprobe -v error -show_entries format=duration -of csv=p=0 public/voice.wav` → set the
composition length to `Math.ceil(seconds * fps)`.

## Rendering variants from data

```bash
for name in Alice Bob; do
  npx remotion render src/index.ts Main "out/$name.mp4" --props="{\"title\":\"Hi $name\"}"
done
```
