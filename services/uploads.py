"""
Secure image uploads. Files go to disk under UPLOAD_DIR (never into the database).

Every image is: extension-checked, size-limited, opened and verified with Pillow, size-capped in
pixels, EXIF-rotated, and RE-ENCODED as JPEG. Re-encoding strips EXIF (including GPS location) and
neutralises payloads hidden in the original file. Stored names are random, never user-supplied.
"""
import io
import secrets
from pathlib import Path

from flask import current_app
from PIL import Image, ImageOps, UnidentifiedImageError

Image.MAX_IMAGE_PIXELS = 40_000_000
ALLOWED_EXT = {".jpg", ".jpeg", ".png", ".webp"}
ALLOWED_FORMATS = {"JPEG", "PNG", "WEBP"}


class UploadError(ValueError):
    pass


def _read_limited(storage, limit):
    data = storage.stream.read(limit + 1)
    if len(data) == 0:
        raise UploadError("That file is empty.")
    if len(data) > limit:
        raise UploadError(f"Each image must be {limit // (1024 * 1024)} MB or smaller.")
    return data


def save_image(storage, kind="posts"):
    """Validate and store one image. kind: 'posts' or 'avatars'. Returns relative path 'posts/ab12.jpg'."""
    cfg = current_app.config
    name = (storage.filename or "").lower()
    ext = Path(name).suffix
    if ext not in ALLOWED_EXT:
        raise UploadError("Only JPG, PNG or WebP images are allowed.")
    data = _read_limited(storage, cfg["MAX_IMAGE_BYTES"])
    try:
        probe = Image.open(io.BytesIO(data))
        probe.verify()
        img = Image.open(io.BytesIO(data))
        if img.format not in ALLOWED_FORMATS:
            raise UploadError("The file content is not a valid JPG, PNG or WebP image.")
        img = ImageOps.exif_transpose(img)
        if img.width < 32 or img.height < 32:
            raise UploadError("The image is too small.")
        img = img.convert("RGB")
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError, SyntaxError):
        raise UploadError("The file is not a valid image.")
    if kind == "avatars":
        img = ImageOps.fit(img, (320, 320), Image.LANCZOS)
    else:
        img.thumbnail((1600, 1600), Image.LANCZOS)
    folder = Path(cfg["UPLOAD_DIR"]) / kind
    folder.mkdir(parents=True, exist_ok=True)
    fname = f"{secrets.token_hex(12)}.jpg"
    img.save(folder / fname, "JPEG", quality=85, optimize=True)
    return f"{kind}/{fname}"


def delete_file(relpath):
    if not relpath or ".." in relpath or relpath.startswith(("/", "\\")):
        return
    try:
        (Path(current_app.config["UPLOAD_DIR"]) / relpath).unlink(missing_ok=True)
    except OSError:
        pass
