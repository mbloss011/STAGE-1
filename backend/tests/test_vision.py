"""Image understanding and OCR."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from aistack import documents, vision
from aistack.agent import AgentRun, to_llm
from aistack.core import DEFAULT_TENANT as T
from aistack.llm import LLMError
from aistack.models import Session

FONT = "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"
needs_tesseract = pytest.mark.skipif(not shutil.which("tesseract") or not Path(FONT).exists(), reason="tesseract/font missing")


def make_text_image(path: Path, text: str, size=(900, 220)) -> Path:
    from PIL import Image, ImageDraw, ImageFont
    im = Image.new("RGB", size, "white")
    ImageDraw.Draw(im).text((30, 70), text, fill="black", font=ImageFont.truetype(FONT, 56))
    im.save(path)
    return path


def test_encode_downscales_and_keeps_aspect(tmp_path: Path):
    from PIL import Image
    p = tmp_path / "big.png"
    Image.new("RGB", (4000, 1000), "red").save(p)
    mime, data, orig = vision.encode(p, max_px=1000)
    assert orig == (4000, 1000) and mime == "image/jpeg"
    from io import BytesIO
    assert Image.open(BytesIO(data)).size == (1000, 250)
    assert vision.data_url(p, 500).startswith("data:image/jpeg;base64,")


@needs_tesseract
def test_read_image_runs_ocr(tmp_path: Path):
    p = make_text_image(tmp_path / "sign.png", "INVOICE 4821")
    out = documents.extract(p)
    assert "OCR text" in out and "INVOICE 4821" in out


@needs_tesseract
def test_scanned_pdf_pages_are_ocrd(tmp_path: Path):
    if not shutil.which("pdftoppm"):
        pytest.skip("pdftoppm missing")
    img = make_text_image(tmp_path / "scan.png", "TOTAL DUE 77")
    pdf = tmp_path / "scan.pdf"
    from PIL import Image
    Image.open(img).save(pdf)  # image-only PDF: no text layer
    out = documents.extract(pdf)
    assert "scanned; OCR text" in out and "TOTAL DUE 77" in out


def test_to_llm_shows_recent_images_and_placeholders_older_ones():
    rows = [{"role": "user", "content": "first", "images": ["a.png"]},
            {"role": "assistant", "content": "ok"},
            {"role": "user", "content": "second", "images": ["b.png", "c.png"]}]
    loaded = []

    def part(p):
        loaded.append(p)
        return {"type": "image_url", "image_url": {"url": f"data:image/png;base64,{p}"}}

    out = to_llm(rows, part, recent_images=2)
    assert sorted(loaded) == ["b.png", "c.png"]
    assert isinstance(out[0]["content"], str) and "a.png (not shown" in out[0]["content"]
    last = out[2]["content"]
    assert last[0]["type"] == "text" and "second" in last[0]["text"]
    assert [x["type"] for x in last[1:]] == ["image_url", "image_url"]
    # without a loader everything is text
    assert all(isinstance(m["content"], str) for m in to_llm(rows))


async def test_chat_image_reaches_the_model(stack, project):
    from PIL import Image
    d = Path(project.path) / ".aistack" / "attachments"
    d.mkdir(parents=True)
    Image.new("RGB", (40, 30), "blue").save(d / "pic.png")
    stack.llm.script("Lead", "A blue rectangle.")
    s = Session(project=project.id, agent="lead")
    await stack.save_session(T, s)
    out = await AgentRun(stack, T, project, s, await stack.agent(T, "lead")).run(
        "what is this?", images=[".aistack/attachments/pic.png"])
    assert out == "A blue rectangle."
    user = stack.llm.calls[-1][1][-1]
    assert user["role"] == "user" and user["content"][1]["image_url"]["url"].startswith("data:image/")
    assert (await stack.db.messages(T, s.id))[0]["images"] == [".aistack/attachments/pic.png"]


async def test_model_rejecting_images_falls_back_to_text(stack, project):
    from PIL import Image
    Image.new("RGB", (10, 10)).save(Path(project.path) / "x.png")
    real = stack.llm.stream

    async def picky(settings, ref, messages, *a, **k):
        if any(isinstance(m.get("content"), list) for m in messages):
            raise LLMError("fake 400: model does not support image input")
        async for d in real(settings, ref, messages, *a, **k):
            yield d

    stack.llm.stream = picky
    stack.llm.script("Lead", "I'll use view_image.")
    s = Session(project=project.id, agent="lead")
    await stack.save_session(T, s)
    out = await AgentRun(stack, T, project, s, await stack.agent(T, "lead")).run("see", images=["x.png"])
    assert out == "I'll use view_image."
    assert "use view_image or ocr" in stack.llm.calls[-1][1][-1]["content"]


async def test_view_image_tool_asks_the_vision_model(stack, project):
    from PIL import Image
    Image.new("RGB", (10, 10), "green").save(Path(project.path) / "g.png")
    await stack.patch_settings(T, {"models": {"vision": "fake:vlm"}})
    seen = {}
    real = stack.llm.complete

    async def complete(settings, ref, messages, *a, **k):
        if ref == "fake:vlm":
            seen["parts"] = [p["type"] for p in messages[0]["content"]]
            from aistack.llm import Completion
            return Completion("It is green.", "", [], (1, 1))
        return await real(settings, ref, messages, *a, **k)

    stack.llm.complete = complete
    stack.llm.script("Lead", [("view_image", {"path": "g.png", "question": "colour?"})], "Green.")
    s = Session(project=project.id, agent="lead")
    await stack.save_session(T, s)
    await AgentRun(stack, T, project, s, await stack.agent(T, "lead")).run("look at g.png")
    tool_row = [m for m in await stack.db.messages(T, s.id) if m["role"] == "tool"][0]
    assert "It is green." in tool_row["content"] and seen["parts"] == ["image_url", "text"]
