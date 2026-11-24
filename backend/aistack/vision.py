"""Image understanding and OCR.

Three ways an agent gets at what is in an image:

* **Native**: images attached to a chat message go to the agent's own model as image parts (when the
  model rejects them, the run falls back to text placeholders and the tools below).
* **view_image**: any agent, on any model, asks the configured vision model a question about an image.
* **OCR**: text extraction. ``tesseract`` (fast, local, exact characters) or a vision model such as
  granite-docling (better on layouts, tables and handwriting). Scanned PDF pages are rendered with
  ``pdftoppm`` and OCR'd the same way. ``read_file`` on an image or a scanned PDF uses this automatically.
"""

from __future__ import annotations

import base64
import io
import mimetypes
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from .config import Settings
    from .llm import LLMHub

IMAGE_EXT = {".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp", ".tif", ".tiff"}
OCR_PROMPT = ("Transcribe all text in this image exactly as written, top to bottom, keeping reading order. "
              "Render tables as Markdown tables. Do not describe or summarize; output only the text. "
              "If there is no text, reply exactly: (no text)")


def is_image(p: Path) -> bool:
    return p.suffix.lower() in IMAGE_EXT


def has_tesseract() -> bool:
    return shutil.which("tesseract") is not None


def has_pdftoppm() -> bool:
    return shutil.which("pdftoppm") is not None


_langs: list[str] | None = None


def capabilities() -> dict:
    global _langs
    if _langs is None and has_tesseract():
        try:
            r = subprocess.run(["tesseract", "--list-langs"], capture_output=True, timeout=10)
            _langs = [x for x in r.stdout.decode().splitlines()[1:] if x and x != "osd"]
        except Exception:  # noqa: BLE001
            _langs = []
    return {"tesseract": has_tesseract(), "pdftoppm": has_pdftoppm(), "langs": _langs or []}


# ───────────────────────────────────────────────────────────── encoding
def encode(p: Path, max_px: int = 1568) -> tuple[str, bytes, tuple[int, int]]:
    """(mime, bytes, (w, h)) ready to send: downscaled to ``max_px`` on the long side, first frame only."""
    try:
        from PIL import Image, ImageOps
    except ImportError:  # Pillow missing: send as-is
        return mimetypes.guess_type(p.name)[0] or "image/png", p.read_bytes(), (0, 0)
    with Image.open(p) as src:
        src.seek(0)  # first frame of an animation
        im = ImageOps.exif_transpose(src)  # phone photos
        size = im.size
        if max(im.size) > max_px:
            im.thumbnail((max_px, max_px))
        buf = io.BytesIO()
        if im.mode in ("RGBA", "LA", "P"):
            im.convert("RGBA").save(buf, "PNG", optimize=True)
            return "image/png", buf.getvalue(), size
        im.convert("RGB").save(buf, "JPEG", quality=88)
        return "image/jpeg", buf.getvalue(), size


def data_url(p: Path, max_px: int = 1568) -> str:
    mime, data, _ = encode(p, max_px)
    return f"data:{mime};base64,{base64.b64encode(data).decode()}"


def image_part(p: Path, max_px: int = 1568) -> dict:
    return {"type": "image_url", "image_url": {"url": data_url(p, max_px)}}


def dimensions(p: Path) -> tuple[int, int]:
    try:
        from PIL import Image
        with Image.open(p) as im:
            return im.size
    except Exception:  # noqa: BLE001
        return (0, 0)


# ───────────────────────────────────────────────────────────── local OCR
def tesseract(p: Path, lang: str = "eng", timeout: int = 120) -> str:
    r = subprocess.run(["tesseract", str(p), "stdout", "-l", lang or "eng"], capture_output=True, timeout=timeout)
    if r.returncode != 0:
        raise RuntimeError(r.stderr.decode(errors="replace").strip()[:300] or f"tesseract exit {r.returncode}")
    return r.stdout.decode(errors="replace").strip()


def render_pdf_pages(pdf: Path, pages: list[int], out_dir: Path, dpi: int = 200) -> list[Path]:
    """Render 1-based ``pages`` to PNG with pdftoppm."""
    out = []
    for n in pages:
        stem = out_dir / f"p{n}"
        subprocess.run(["pdftoppm", "-f", str(n), "-l", str(n), "-r", str(dpi), "-png", "-singlefile", str(pdf), str(stem)],
                       capture_output=True, timeout=120, check=True)
        out.append(stem.with_suffix(".png"))
    return out


def ocr_image_local(p: Path, lang: str = "eng") -> str:
    """Synchronous tesseract OCR with a header, for ``documents.extract``. Never raises."""
    w, h = dimensions(p)
    head = f"[image {p.name}, {w}×{h}]" if w else f"[image {p.name}]"
    if not has_tesseract():
        return f"{head}\nNo local OCR engine (tesseract) is installed. Use the `ocr` or `view_image` tool."
    try:
        text = tesseract(p, lang)
    except Exception as e:  # noqa: BLE001
        return f"{head}\nOCR failed: {e}. Use the `view_image` tool instead."
    return f"{head}\n--- OCR text (tesseract) ---\n{text or '(no text found)'}\n" \
           f"[For anything visual (layout, charts, photos, UI), use the `view_image` tool.]"


def ocr_pdf_pages_local(pdf: Path, pages: list[int], lang: str = "eng") -> dict[int, str]:
    if not (has_tesseract() and has_pdftoppm()):
        return {}
    out: dict[int, str] = {}
    with tempfile.TemporaryDirectory(prefix="aistack-ocr-") as d:
        for n in pages:
            try:
                (img,) = render_pdf_pages(pdf, [n], Path(d))
                out[n] = tesseract(img, lang)
            except Exception as e:  # noqa: BLE001
                out[n] = f"(OCR failed: {e})"
    return out


# ───────────────────────────────────────────────────────────── model calls
def vision_ref(settings: "Settings") -> str:
    return settings.models.vision or settings.models.big


def ocr_ref(settings: "Settings") -> str:
    return settings.models.ocr or vision_ref(settings)


async def ask(llm: "LLMHub", settings: "Settings", images: list[Path], prompt: str, ref: str | None = None,
              on_usage: Any = None, max_tokens: int = 4096) -> str:
    """Ask a vision model about one or more images."""
    parts: list[dict] = [image_part(p, settings.vision.max_image_px) for p in images]
    parts.append({"type": "text", "text": prompt})
    res = await llm.complete(settings, ref or vision_ref(settings), [{"role": "user", "content": parts}],
                             temperature=0.1, max_tokens=max_tokens, on_usage=on_usage)
    return res.text


async def ocr(llm: "LLMHub", settings: "Settings", p: Path, pages: list[int] | None = None, engine: str | None = None,
              on_usage: Any = None) -> str:
    """OCR an image or PDF pages. engine: auto | tesseract | model."""
    import asyncio

    engine = engine or settings.vision.ocr_engine
    if engine == "off":
        return "OCR is turned off (Settings → Vision)."
    if engine == "auto":
        engine = "tesseract" if has_tesseract() else "model"
    lang = settings.vision.ocr_lang
    is_pdf = p.suffix.lower() == ".pdf"
    if is_pdf and not has_pdftoppm():
        return "ERROR: pdftoppm (poppler-utils) is needed to OCR PDF pages"

    async def one(img: Path) -> str:
        if engine == "tesseract":
            return await asyncio.to_thread(tesseract, img, lang)
        return await ask(llm, settings, [img], OCR_PROMPT, ref=ocr_ref(settings), on_usage=on_usage, max_tokens=8192)

    if not is_pdf:
        return f"[OCR via {engine}]\n" + (await one(p) or "(no text found)")
    with tempfile.TemporaryDirectory(prefix="aistack-ocr-") as d:
        imgs = await asyncio.to_thread(render_pdf_pages, p, pages or [1], Path(d))
        out = [f"[OCR via {engine}]"]
        for n, img in zip(pages or [1], imgs):
            out.append(f"--- page {n} ---\n{await one(img) or '(no text found)'}")
        return "\n".join(out)
