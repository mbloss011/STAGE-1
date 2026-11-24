"""ComfyUI bridge: run the local studio custom nodes (Character, Voice, Motion, Brand, Music Studio) from agents.

Every studio exposes ``POST /<studio>/build`` that turns a small JSON request into a ComfyUI API graph. We
queue that graph on ``/prompt``, poll ``/history/<id>`` until it finishes, then download each output
(images, videos, audio) from ``/view`` into the project's ``media/comfy/<job>/`` folder so agents and the
user can use them like any other file. Project files used as inputs (reference images, voice samples)
are uploaded to ComfyUI's input folder first.
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
import time
import uuid
from collections.abc import Callable
from pathlib import Path
from typing import Any

import httpx

from .config import ComfySettings

log = logging.getLogger("stage1.comfy")

# studio -> build route
STUDIOS = {"character": "/studio/build", "voice": "/voice/build", "motion": "/motion/build", "brand": "/brand/build",
           "music": "/music/build"}
OPTIONS = {"character": "/studio/defaults", "voice": "/voice/options", "motion": "/motion/options",
           "brand": "/brand/options", "music": "/music/options"}


def gpu_name(raw: str) -> str:
    """'cuda:0 NVIDIA GeForce RTX 3060 : cudaMallocAsync' -> 'NVIDIA GeForce RTX 3060'."""
    return re.sub(r"^cuda:\d+\s*", "", raw.split(" : ")[0]).strip() or raw


class ComfyError(RuntimeError):
    pass


def slug(text: str, n: int = 40) -> str:
    return re.sub(r"[^A-Za-z0-9_-]+", "_", text or "").strip("_")[:n] or "job"


class Comfy:
    def __init__(self, cfg: ComfySettings, client: httpx.AsyncClient | None = None):
        self.cfg = cfg
        self.base = cfg.url.rstrip("/")
        self.client = client or httpx.AsyncClient()
        self._own = client is None

    async def close(self) -> None:
        if self._own:
            await self.client.aclose()

    async def _req(self, method: str, path: str, timeout: float = 60, **kw: Any) -> httpx.Response:
        try:
            r = await self.client.request(method, self.base + path, timeout=timeout, **kw)
        except httpx.TransportError as e:
            raise ComfyError(f"ComfyUI is not reachable at {self.base} ({e.__class__.__name__}). Start it, or fix the "
                             "URL in Settings → Media.") from e
        if r.status_code >= 400:
            raise ComfyError(f"ComfyUI {method} {path} → {r.status_code}: {r.text[:500]}")
        return r

    # ───────────────────────────────────────────── basics
    async def alive(self) -> dict:
        try:
            r = await self.client.get(self.base + "/system_stats", timeout=3)
            r.raise_for_status()
            stats = r.json()
            devs = [f"{gpu_name(d.get('name', '?'))} ({round(d.get('vram_free', 0) / 2**30, 1)} GB free)"
                    for d in stats.get("devices", [])]
            studios = {}
            for name, path in OPTIONS.items():
                try:
                    studios[name] = (await self.client.get(self.base + path, timeout=3)).status_code == 200
                except httpx.HTTPError:
                    studios[name] = False
            return {"ok": True, "version": stats.get("system", {}).get("comfyui_version", ""), "devices": devs,
                    "studios": studios}
        except Exception as e:  # noqa: BLE001
            return {"ok": False, "error": str(e)[:200]}

    async def options(self, studio: str) -> Any:
        if studio not in OPTIONS:
            raise ComfyError(f"unknown studio {studio!r}; one of {', '.join(OPTIONS)}")
        return (await self._req("GET", OPTIONS[studio])).json()

    async def upload(self, path: Path) -> str:
        """Upload a local file to ComfyUI's input folder; returns the name LoadImage/LoadAudio accept."""
        data = path.read_bytes()
        name = f"stage1_{uuid.uuid4().hex[:8]}_{slug(path.stem, 40)}{path.suffix.lower()}"
        r = await self._req("POST", "/upload/image", timeout=300, files={"image": (name, data)},
                            data={"type": "input", "overwrite": "true"})
        j = r.json()
        return (f"{j['subfolder']}/" if j.get("subfolder") else "") + j["name"]

    async def build(self, studio: str, body: dict) -> dict:
        if studio not in STUDIOS:
            raise ComfyError(f"unknown studio {studio!r}; one of {', '.join(STUDIOS)}")
        j = (await self._req("POST", STUDIOS[studio], json=body)).json()
        if "prompt" not in j:
            raise ComfyError(f"{studio} studio returned no graph: {json.dumps(j)[:300]}")
        return j["prompt"]

    async def queue(self, graph: dict) -> str:
        r = await self._req("POST", "/prompt", json={"prompt": graph, "client_id": "stage1"})
        j = r.json()
        if j.get("node_errors"):
            raise ComfyError(f"ComfyUI rejected the graph: {json.dumps(j['node_errors'])[:800]}")
        return j["prompt_id"]

    async def wait(self, prompt_id: str, on_progress: Callable[[str], Any] | None = None) -> dict:
        deadline = time.monotonic() + self.cfg.timeout
        last = ""
        while time.monotonic() < deadline:
            h = (await self._req("GET", f"/history/{prompt_id}")).json()
            if prompt_id in h:
                v = h[prompt_id]
                errs = [m[1] for m in v.get("status", {}).get("messages", []) if m[0] == "execution_error"]
                if errs:
                    e = errs[0]
                    raise ComfyError(f"{e.get('node_type', 'node')} failed: {e.get('exception_message', '').strip()[:800]}")
                if v.get("status", {}).get("completed", True) or v.get("outputs"):
                    return v
            if on_progress:
                q = (await self._req("GET", "/queue")).json()
                ahead = [x for x in q.get("queue_pending", [])]
                running = any(x[1] == prompt_id for x in q.get("queue_running", []))
                msg = "running" if running else f"queued ({len(ahead)} waiting)"
                if msg != last:
                    last = msg
                    await on_progress(msg)
            await asyncio.sleep(2)
        try:
            await self._req("POST", "/queue", json={"delete": [prompt_id]})
        except ComfyError:
            pass
        raise ComfyError(f"timed out after {self.cfg.timeout}s (job {prompt_id} was removed from the queue; a running "
                         "job keeps going in ComfyUI)")

    @staticmethod
    def outputs(entry: dict) -> tuple[list[dict], list[str]]:
        files, texts = [], []
        for out in entry.get("outputs", {}).values():
            for key, val in out.items():
                if not isinstance(val, list):
                    continue
                for item in val:
                    if isinstance(item, dict) and item.get("filename"):
                        files.append({"filename": item["filename"], "subfolder": item.get("subfolder", ""),
                                      "type": item.get("type", "output"), "kind": key})
                    elif key == "text" and isinstance(item, str):
                        texts.append(item)
        seen, uniq = set(), []
        for f in files:
            k = (f["subfolder"], f["filename"], f["type"])
            if k not in seen and f["type"] != "temp":
                seen.add(k)
                uniq.append(f)
        return uniq, texts

    async def download(self, f: dict, dest_dir: Path) -> Path:
        dest_dir.mkdir(parents=True, exist_ok=True)
        dest = dest_dir / f["filename"]
        async with self.client.stream("GET", self.base + "/view", params={"filename": f["filename"],
                                      "subfolder": f["subfolder"], "type": f["type"]}, timeout=600) as r:
            if r.status_code >= 400:
                raise ComfyError(f"could not download {f['filename']}: {r.status_code}")
            with dest.open("wb") as fh:
                async for chunk in r.aiter_bytes():
                    fh.write(chunk)
        return dest

    async def run(self, studio: str, body: dict, dest_dir: Path, on_progress: Callable[[str], Any] | None = None
                  ) -> tuple[list[Path], list[str]]:
        """build → queue → wait → download. Returns (local files, text outputs)."""
        graph = await self.build(studio, body)
        pid = await self.queue(graph)
        if on_progress:
            await on_progress(f"queued as {pid}")
        entry = await self.wait(pid, on_progress)
        files, texts = self.outputs(entry)
        paths = [await self.download(f, dest_dir) for f in files]
        return paths, texts

    # ───────────────────────────────────────────── voice library (not a graph)
    async def save_voice(self, name: str, audio: Path, language: str, ref_text: str = "", start: float = 0,
                         end: float = 0, notes: str = "") -> dict:
        data = {"name": name, "mode": "clone", "language": language, "ref_text": ref_text, "notes": notes,
                "auto_transcribe": "0" if ref_text else "1", "start": str(start), "end": str(end)}
        r = await self._req("POST", "/voice/voices", timeout=600, data=data,
                            files={"audio": (audio.name, audio.read_bytes())})
        return r.json()
