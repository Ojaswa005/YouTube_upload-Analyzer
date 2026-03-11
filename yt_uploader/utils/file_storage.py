import shutil
import tempfile
from io import BytesIO
from pathlib import Path
from typing import Optional, Tuple

from fastapi import UploadFile
from PIL import Image, ImageEnhance, ImageFilter, ImageOps

from ..core.config import ALLOWED_THUMBNAIL_SUFFIXES, THUMBNAIL_MAX_BYTES, UPLOAD_DIR


def save_uploaded_video(upload: UploadFile) -> Path:
    suffix = Path(upload.filename or "upload.mp4").suffix or ".mp4"
    with tempfile.NamedTemporaryFile(dir=UPLOAD_DIR, delete=False, suffix=suffix) as tmp_file:
        shutil.copyfileobj(upload.file, tmp_file)
        tmp_path = Path(tmp_file.name)
    return tmp_path


def save_thumbnail_image(upload: UploadFile) -> Path:
    filename = upload.filename or "thumbnail.jpg"
    suffix = Path(filename).suffix.lower() or ".jpg"
    if suffix not in ALLOWED_THUMBNAIL_SUFFIXES:
        allowed = ", ".join(sorted(ALLOWED_THUMBNAIL_SUFFIXES))
        raise ValueError(f"Thumbnail must be one of: {allowed}")

    bytes_written = 0
    tmp_path: Optional[Path] = None
    try:
        with tempfile.NamedTemporaryFile(dir=UPLOAD_DIR, delete=False, suffix=suffix) as tmp_file:
            tmp_path = Path(tmp_file.name)
            while True:
                chunk = upload.file.read(1024 * 1024)
                if not chunk:
                    break
                bytes_written += len(chunk)
                if bytes_written > THUMBNAIL_MAX_BYTES:
                    raise ValueError("Thumbnail must be 2 MB or smaller.")
                tmp_file.write(chunk)
        if bytes_written == 0:
            raise ValueError("Thumbnail file is empty.")
        return tmp_path
    except Exception:
        if tmp_path is not None:
            tmp_path.unlink(missing_ok=True)
        raise


def save_generated_thumbnail(image_bytes: bytes, suffix: str = ".jpg") -> Path:
    clean_suffix = (suffix or ".jpg").lower()
    if clean_suffix not in ALLOWED_THUMBNAIL_SUFFIXES:
        clean_suffix = ".jpg"

    payload = image_bytes or b""
    if not payload:
        raise ValueError("Generated thumbnail is empty.")
    if len(payload) > THUMBNAIL_MAX_BYTES:
        raise ValueError("Generated thumbnail must be 2 MB or smaller.")

    with tempfile.NamedTemporaryFile(dir=UPLOAD_DIR, delete=False, suffix=clean_suffix) as tmp_file:
        tmp_file.write(payload)
        tmp_path = Path(tmp_file.name)
    return tmp_path


def normalize_generated_thumbnail(
    image_bytes: bytes,
    target_width: int = 1280,
    target_height: int = 720,
) -> Tuple[bytes, str]:
    payload = image_bytes or b""
    if not payload:
        raise ValueError("Generated thumbnail is empty.")

    try:
        source_image = Image.open(BytesIO(payload))
    except Exception as exc:
        raise ValueError(f"Generated thumbnail is not a valid image: {exc}") from exc

    image = ImageOps.exif_transpose(source_image).convert("RGB")
    source_width, source_height = image.size
    if source_width <= 0 or source_height <= 0:
        raise ValueError("Generated thumbnail has invalid dimensions.")

    # Preserve all details: fit image inside 16:9 canvas without cropping.
    # Background uses a blurred cover version so side/top bars look intentional.
    fitted = ImageOps.contain(image, (target_width, target_height), Image.Resampling.LANCZOS)
    background = ImageOps.fit(image, (target_width, target_height), Image.Resampling.LANCZOS)
    background = background.filter(ImageFilter.GaussianBlur(radius=18))
    background = ImageEnhance.Brightness(background).enhance(0.62)

    offset_x = (target_width - fitted.width) // 2
    offset_y = (target_height - fitted.height) // 2
    background.paste(fitted, (offset_x, offset_y))
    resized = background

    # JPEG output keeps compatibility and helps keep file size under 2MB.
    for quality in (92, 88, 84, 80, 76, 72, 68, 64):
        output = BytesIO()
        resized.save(output, format="JPEG", quality=quality, optimize=True, progressive=False)
        encoded = output.getvalue()
        if len(encoded) <= THUMBNAIL_MAX_BYTES:
            return encoded, ".jpg"

    raise ValueError("Generated thumbnail is too large even after compression.")
