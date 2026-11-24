"""ComfyUI media tools (against a mock ComfyUI) and built-in skills."""

from __future__ import annotations

import json
from pathlib import Path

import httpx
import pytest

from aistack.agent import AgentRun
from aistack.core import DEFAULT_TENANT as T
from aistack.models import Session
from aistack.skills import Skills

PNG = (b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x02\x00\x00\x00\x90wS\xde\x00\x00"
       b"\x00\x0cIDATx\x9cc\xf8\x0f\x00\x00\x01\x01\x00\x05\x18\xd8N\x00\x00\x00\x00IEND\xaeB`\x82")


class MockComfy:
    def __init__(self, fail: str | None = None):
        self.seen: list[tuple[str, str, object]] = []
        self.fail = fail

    def __call__(self, req: httpx.Request) -> httpx.Response:
        path = req.url.path
        body = json.loads(req.content) if req.headers.get("content-type", "").startswith("application/json") else None
        self.seen.append((req.method, path, body))
        if path.endswith("/build"):
            return httpx.Response(200, json={"prompt": {"1": {"class_type": "SaveImage", "inputs": {"echo": body}}}})
        if path == "/upload/image":
            return httpx.Response(200, json={"name": "uploaded.png", "subfolder": "", "type": "input"})
        if path == "/prompt":
            return httpx.Response(200, json={"prompt_id": "p1", "node_errors": {}})
        if path == "/history/p1":
            if self.fail:
                return httpx.Response(200, json={"p1": {"status": {"completed": False, "messages": [
                    ["execution_error", {"node_type": "UNETLoader", "exception_message": self.fail}]]}, "outputs": {}}})
            return httpx.Response(200, json={"p1": {"status": {"completed": True, "messages": []}, "outputs": {
                "7": {"images": [{"filename": "sheet_00001_.png", "subfolder": "studio/ava", "type": "output"}]},
                "8": {"images": [{"filename": "preview.png", "subfolder": "", "type": "temp"}]},
                "9": {"audio": [{"filename": "line.wav", "subfolder": "voice_studio", "type": "output"}]}}}})
        if path == "/view":
            return httpx.Response(200, content=PNG)
        if path == "/queue":
            return httpx.Response(200, json={"queue_running": [], "queue_pending": []})
        if path == "/voice/voices":
            return httpx.Response(200, json={"name": "Narrator", "language": "english", "ref_text": "hello there"})
        return httpx.Response(404, text="nope")


@pytest.fixture
def comfy(stack, monkeypatch):
    mock = MockComfy()
    client = httpx.AsyncClient(transport=httpx.MockTransport(mock))
    monkeypatch.setattr(type(stack.llm), "client", property(lambda self: client))
    return mock


async def run_lead(stack, project, *script):
    stack.llm.script("Lead", *script)
    s = Session(project=project.id, agent="lead")
    await stack.save_session(T, s)
    await AgentRun(stack, T, project, s, await stack.agent(T, "lead")).run("go")
    return [m for m in await stack.db.messages(T, s.id) if m["role"] == "tool"]


async def test_character_sheet_uploads_reference_and_downloads_outputs(stack, project, comfy):
    (Path(project.path) / "me.png").write_bytes(PNG)
    tools = await run_lead(stack, project, [("character_sheet", {"name": "Ava", "identity": "woman, 30", "outfit": "red coat",
                                                                 "reference": "me.png", "seed": 7})], "ok")
    out = tools[0]["content"]
    assert "2 file(s)" in out and "sheet_00001_.png" in out and "line.wav" in out and "preview.png" not in out
    build = next(b for m, p, b in comfy.seen if p == "/studio/build")
    assert build["kind"] == "character" and build["image"] == "uploaded.png" and build["seed"] == 7
    saved = list((Path(project.path) / "media" / "comfy").rglob("sheet_00001_.png"))
    assert saved and saved[0].read_bytes() == PNG


async def test_keyframe_video_maps_segments(stack, project, comfy):
    for n in ("start.png", "k1.png"):
        (Path(project.path) / n).write_bytes(PNG)
    await run_lead(stack, project, [("generate_video", {"image": "start.png", "mode": "keyframes", "description": "Ava in Paris",
                                                        "segments": [{"prompt": "she walks", "keyframe": "k1.png"},
                                                                     {"prompt": "she waves"}]})], "ok")
    build = next(b for m, p, b in comfy.seen if p == "/studio/build")
    assert build["kind"] == "movie" and build["image"] == "uploaded.png"
    assert build["segments"] == [{"prompt": "she walks", "keyframe": "uploaded.png"}, {"prompt": "she waves", "keyframe": None}]


async def test_voice_clone_and_speak(stack, project, comfy):
    (Path(project.path) / "sample.wav").write_bytes(b"RIFF....")
    tools = await run_lead(stack, project, [("voice", {"action": "clone", "voice": "Narrator", "audio": "sample.wav"})],
                           [("voice", {"action": "speak", "voice": "Narrator", "text": "Hello!"})], "ok")
    assert "Saved voice 'Narrator'" in tools[0]["content"]
    build = next(b for m, p, b in comfy.seen if p == "/voice/build")
    assert build["voice"] == "Narrator" and build["text"] == "Hello!"


async def test_comfy_errors_reach_the_agent(stack, project, monkeypatch):
    mock = MockComfy(fail="model file missing")
    client = httpx.AsyncClient(transport=httpx.MockTransport(mock))
    monkeypatch.setattr(type(stack.llm), "client", property(lambda self: client))
    tools = await run_lead(stack, project, [("generate_image", {"prompt": "a cat"})], "ok")
    assert tools[0]["content"].startswith("ERROR: UNETLoader failed: model file missing")


async def test_media_tools_hidden_when_comfy_disabled(stack, project):
    await stack.patch_settings(T, {"comfy": {"enabled": False}})
    tools = await run_lead(stack, project, [("generate_image", {"prompt": "x"})], "ok")
    assert tools[0]["content"].startswith("ERROR: unknown tool")


def test_builtin_skills_are_listed_and_protected(tmp_path: Path):
    sk = Skills(tmp_path / "skills")
    names = {s.name: s.scope for s in sk.list(None)}
    for n in ("remotion-video", "hyperframes-video", "blender-3d", "comfy-media"):
        assert names.get(n) == "builtin"
    with pytest.raises(ValueError):
        sk.delete("blender-3d", None)
    # a user skill with the same name overrides the built-in
    sk.save("---\nname: blender-3d\ndescription: mine\n---\nbody", "global", None)
    assert sk.get("blender-3d", None).scope == "global"
