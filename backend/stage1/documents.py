"""Turn files into text an agent can read: code, PDF (with OCR for scanned pages), Word, PowerPoint, Excel/CSV,
notebooks, archives, and images (OCR)."""

from __future__ import annotations

import csv
import io
import json
import zipfile
from pathlib import Path

from . import vision

TEXT_LIMIT = 60_000
OCR_PDF_PAGES = 10  # scanned pages OCR'd automatically per read


def _docx(p: Path) -> str:
    import re
    with zipfile.ZipFile(p) as z:
        xml = z.read("word/document.xml").decode("utf8", "replace")
    xml = re.sub(r"</w:p>", "\n", xml)
    return re.sub(r"<[^>]+>", "", xml)


def _pptx(p: Path) -> str:
    import re
    out = []
    with zipfile.ZipFile(p) as z:
        slides = sorted((n for n in z.namelist() if re.match(r"ppt/slides/slide\d+\.xml", n)),
                        key=lambda n: int(re.findall(r"\d+", n)[-1]))
        for i, n in enumerate(slides, 1):
            xml = z.read(n).decode("utf8", "replace").replace("</a:p>", "\n")
            out.append(f"## Slide {i}\n" + re.sub(r"<[^>]+>", "", xml).strip())
    return "\n\n".join(out)


def _xlsx(p: Path, sheet: str | None) -> str:
    from openpyxl import load_workbook
    wb = load_workbook(p, read_only=True, data_only=True)
    out = []
    for ws in wb.worksheets:
        if sheet and ws.title != sheet:
            continue
        out.append(f"## Sheet: {ws.title}")
        for i, row in enumerate(ws.iter_rows(values_only=True)):
            if i >= 500:
                out.append("… (more rows)")
                break
            out.append(" | ".join("" if v is None else str(v) for v in row))
    return "\n".join(out)


def _pdf(p: Path, pages: str | None) -> str:
    from pypdf import PdfReader
    r = PdfReader(str(p))
    n = len(r.pages)
    sel = range(n)
    if pages:
        a, _, b = pages.partition("-")
        lo = max(1, int(a))
        hi = min(n, int(b) if b else lo)
        sel = range(lo - 1, hi)
    out = [f"[PDF: {n} pages]"]
    texts = {i + 1: (r.pages[i].extract_text() or "").strip() for i in sel}
    # scanned pages (no text layer): OCR the first few locally
    scanned = [k for k, t in texts.items() if len(t) < 20][:OCR_PDF_PAGES]
    ocr = vision.ocr_pdf_pages_local(p, scanned) if scanned else {}
    for k, t in texts.items():
        if k in ocr:
            out.append(f"--- page {k} (scanned; OCR text) ---\n{ocr[k] or '(no text found)'}")
        else:
            out.append(f"--- page {k} ---\n{t or '(no text layer: scanned page; use the `ocr` tool)'}")
    return "\n".join(out)


def _ipynb(p: Path) -> str:
    nb = json.loads(p.read_text())
    out = []
    for i, c in enumerate(nb.get("cells", [])):
        src = "".join(c.get("source", []))
        out.append(f"# [{c.get('cell_type')} {i}]\n{src}")
    return "\n\n".join(out)


def _csv(p: Path) -> str:
    text = p.read_text(errors="replace")
    rows = list(csv.reader(io.StringIO(text), delimiter="\t" if p.suffix == ".tsv" else ","))
    head = f"[{len(rows)} rows × {len(rows[0]) if rows else 0} columns]\n"
    return head + "\n".join(" | ".join(r) for r in rows[:500])


def extract(p: Path, pages: str | None = None, sheet: str | None = None) -> str:
    ext = p.suffix.lower()
    try:
        if ext == ".pdf":
            text = _pdf(p, pages)
        elif ext == ".docx":
            text = _docx(p)
        elif ext == ".pptx":
            text = _pptx(p)
        elif ext in (".xlsx", ".xlsm"):
            text = _xlsx(p, sheet)
        elif ext == ".ipynb":
            text = _ipynb(p)
        elif ext in (".csv", ".tsv"):
            text = _csv(p)
        elif ext in vision.IMAGE_EXT:
            text = vision.ocr_image_local(p)
        elif ext == ".zip":
            with zipfile.ZipFile(p) as z:
                text = "\n".join(f"{i.file_size:>10}  {i.filename}" for i in z.infolist()[:1000])
        else:
            raw = p.read_bytes()
            if b"\x00" in raw[:4096]:
                return f"[binary file, {len(raw)} bytes; not shown]"
            text = raw.decode("utf8", errors="replace")
    except Exception as e:  # noqa: BLE001
        return f"ERROR: could not read {p.name}: {e}"
    if len(text) > TEXT_LIMIT:
        text = text[:TEXT_LIMIT] + f"\n… [truncated: {len(text) - TEXT_LIMIT} more characters; read with offset]"
    return text


def is_text(p: Path) -> bool:
    try:
        with p.open("rb") as f:
            return b"\x00" not in f.read(4096)
    except OSError:
        return False
