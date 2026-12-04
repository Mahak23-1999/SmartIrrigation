"""
Soil report value extraction (OCR + text parsing). HONEST by design:

* PDFs with a text layer are read directly (pypdf). Scanned PDFs and images need Tesseract OCR.
* If Tesseract (or a PDF renderer) is not installed, the result says so: nothing is guessed.
* Extracted numbers are only SUGGESTIONS: the API never runs an analysis on them. The farmer must
  review and correct them in the form first (see report.js).
"""
import io
import re
import shutil

from flask import current_app

from recommender import FEATURE_LABELS, LIMITS

NUM = r"(\d{1,4}(?:[.,]\d{1,3})?)"
# label regexes -> value key. The first number after the label (parenthesised text removed) is used.
LABELS = {
    "N": r"(?:available\s+)?nitrogen|\bN\b(?=\s*[:=\-]|\s+\d)",
    "P": r"(?:available\s+)?phosph(?:orus|orous)|\bP\b(?=\s*[:=\-]|\s+\d)",
    "K": r"(?:available\s+|exchangeable\s+)?potassium|\bK\b(?=\s*[:=\-]|\s+\d)",
    "ph": r"\bsoil\s+ph\b|\bph\b(?:\s+value)?",
}


def tesseract_status():
    try:
        import pytesseract
    except ImportError:
        return False, "The pytesseract package is not installed (pip install pytesseract)."
    cmd = current_app.config.get("TESSERACT_CMD")
    if cmd:
        pytesseract.pytesseract.tesseract_cmd = cmd
    if not (cmd or shutil.which("tesseract")):
        return False, "Tesseract OCR is not installed or not on PATH (see README, section OCR)."
    try:
        pytesseract.get_tesseract_version()
    except Exception as exc:  # noqa: BLE001
        return False, f"Tesseract could not be started: {exc}"
    return True, "ok"


def _clean_line(line):
    line = re.sub(r"\([^)]*\)", " ", line)                    # drop "(N)", "(P2O5)" ...
    line = re.sub(r"\b(?:as\s+)?(?:P2O5|K2O|NH4|NO3|P_2O_5)\b", " ", line, flags=re.I)
    return line


def parse_values(text):
    """Return {key: {"value": float, "line": str}} for N, P, K, ph found in free text."""
    found = {}
    for raw_line in text.splitlines():
        line = _clean_line(raw_line.strip())
        if not line:
            continue
        for key, label in LABELS.items():
            if key in found:
                continue
            m = re.search(label, line, flags=re.I)
            if not m:
                continue
            tail = line[m.end():]
            n = re.search(NUM, tail)
            if not n:
                continue
            val = float(n.group(1).replace(",", "."))
            found[key] = {"value": val, "line": raw_line.strip()[:120]}
    return found


def _ocr_image(img):
    import pytesseract
    from PIL import ImageOps
    g = ImageOps.autocontrast(img.convert("L"))
    if g.width < 1400:
        g = g.resize((g.width * 2, g.height * 2))
    return pytesseract.image_to_string(g, config="--psm 6")


def extract(data, ext):
    """Returns dict: engine, status, text, values, warnings."""
    out = {"engine": None, "status": "failed", "text": "", "values": {}, "warnings": []}
    text = ""
    try:
        if ext == ".pdf":
            from pypdf import PdfReader
            reader = PdfReader(io.BytesIO(data))
            text = "\n".join((p.extract_text() or "") for p in reader.pages[:6])
            out["engine"] = "pdf-text"
            if len(text.strip()) < 20:                         # scanned PDF: needs rendering + OCR
                ok, why = tesseract_status()
                if not ok:
                    out.update(status="ocr_unavailable", engine=None)
                    out["warnings"].append("This PDF has no text layer (scanned). " + why)
                    return out
                try:
                    import pypdfium2 as pdfium
                except ImportError:
                    out.update(status="ocr_unavailable", engine=None)
                    out["warnings"].append("Scanned PDFs need the pypdfium2 package (pip install pypdfium2).")
                    return out
                pdf = pdfium.PdfDocument(data)
                parts = []
                for i in range(min(len(pdf), 3)):
                    parts.append(_ocr_image(pdf[i].render(scale=2.5).to_pil()))
                text = "\n".join(parts)
                out["engine"] = "tesseract-pdf"
        else:
            ok, why = tesseract_status()
            if not ok:
                out.update(status="ocr_unavailable")
                out["warnings"].append(why)
                return out
            from PIL import Image
            text = _ocr_image(Image.open(io.BytesIO(data)))
            out["engine"] = "tesseract"
    except Exception as exc:  # noqa: BLE001 - report, never crash on a bad file
        out["warnings"].append(f"The file could not be read: {exc}")
        return out

    out["text"] = text
    out["values"] = parse_values(text)
    out["status"] = "ok" if out["values"] else "no_values"
    for key, item in out["values"].items():
        lo, hi = LIMITS[key]
        if not lo <= item["value"] <= hi:
            item["needs_check"] = True
            out["warnings"].append(f"{FEATURE_LABELS[key]} = {item['value']} is outside {lo}-{hi}; check the value and its units.")
    return out
