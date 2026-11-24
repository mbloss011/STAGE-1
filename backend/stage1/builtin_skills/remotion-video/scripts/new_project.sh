#!/usr/bin/env bash
# Scaffold a Remotion project: new_project.sh <dir> [width] [height] [fps] [seconds]
set -euo pipefail
DIR="${1:?usage: new_project.sh <dir> [width height fps seconds]}"
W="${2:-1920}"; H="${3:-1080}"; FPS="${4:-30}"; SECS="${5:-8}"
if [ -e "$DIR/package.json" ]; then echo "$DIR already has a package.json; not overwriting"; exit 1; fi
mkdir -p "$DIR/src" "$DIR/public" "$DIR/out"
cat > "$DIR/package.json" <<JSON
{
  "name": "$(basename "$DIR" | tr -c 'a-z0-9-\n' '-')",
  "private": true,
  "type": "module",
  "scripts": {
    "still": "remotion still src/index.ts Main out/check.png --frame=30",
    "render": "remotion render src/index.ts Main out/video.mp4",
    "studio": "remotion studio src/index.ts"
  },
  "dependencies": {
    "@remotion/cli": "4.0.545",
    "remotion": "4.0.545",
    "react": "19.1.0",
    "react-dom": "19.1.0"
  },
  "devDependencies": {
    "@types/react": "19.1.8",
    "typescript": "5.8.3"
  }
}
JSON
cat > "$DIR/tsconfig.json" <<'JSON'
{
  "compilerOptions": {
    "target": "ES2022", "module": "ESNext", "moduleResolution": "Bundler", "jsx": "react-jsx",
    "strict": true, "skipLibCheck": true, "noEmit": true, "lib": ["DOM", "ES2022"]
  },
  "include": ["src"]
}
JSON
cat > "$DIR/src/index.ts" <<'TS'
import { registerRoot } from "remotion";
import { Root } from "./Root";

registerRoot(Root);
TS
cat > "$DIR/src/Root.tsx" <<TSX
import { Composition } from "remotion";
import { Main, type MainProps } from "./Main";

const defaultProps: MainProps = {
  title: "Your title here",
  subtitle: "Made with code",
  accent: "#7c5cff",
};

export const Root = () => (
  <Composition
    id="Main"
    component={Main}
    width={$W}
    height={$H}
    fps={$FPS}
    durationInFrames={$((FPS * SECS))}
    defaultProps={defaultProps}
  />
);
TSX
cat > "$DIR/src/Main.tsx" <<'TSX'
import { AbsoluteFill, interpolate, Sequence, spring, useCurrentFrame, useVideoConfig } from "remotion";

export type MainProps = { title: string; subtitle: string; accent: string };

const Title = ({ text, accent }: { text: string; accent: string }) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  const enter = spring({ frame, fps, config: { damping: 200 } });
  return (
    <h1 style={{
      fontFamily: "Inter, system-ui, sans-serif", fontSize: 140, fontWeight: 800, letterSpacing: "-0.04em",
      color: "white", margin: 0, transform: `translateY(${(1 - enter) * 60}px)`, opacity: enter,
      textShadow: `0 10px 60px ${accent}`,
    }}>{text}</h1>
  );
};

const Subtitle = ({ text }: { text: string }) => {
  const frame = useCurrentFrame();
  const opacity = interpolate(frame, [0, 20], [0, 1], { extrapolateRight: "clamp" });
  return <p style={{ fontFamily: "Inter, system-ui, sans-serif", fontSize: 48, color: "#cbd5e1", opacity, marginTop: 24 }}>{text}</p>;
};

export const Main = ({ title, subtitle, accent }: MainProps) => {
  const frame = useCurrentFrame();
  const { durationInFrames } = useVideoConfig();
  const hue = interpolate(frame, [0, durationInFrames], [0, 40]);
  const fadeOut = interpolate(frame, [durationInFrames - 15, durationInFrames], [1, 0], { extrapolateLeft: "clamp" });
  return (
    <AbsoluteFill style={{
      background: `radial-gradient(circle at 30% 30%, ${accent}, #0b0b14 60%)`, filter: `hue-rotate(${hue}deg)`,
      alignItems: "center", justifyContent: "center", flexDirection: "column", opacity: fadeOut,
    }}>
      <Sequence from={0} layout="none"><Title text={title} accent={accent} /></Sequence>
      <Sequence from={20} layout="none"><Subtitle text={subtitle} /></Sequence>
    </AbsoluteFill>
  );
};
TSX
echo "Created Remotion project in $DIR (${W}x${H}, ${FPS} fps, ${SECS}s)."
echo "Next: cd $DIR && npm install && npx remotion still src/index.ts Main out/check.png --frame=30"
