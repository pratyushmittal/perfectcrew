"""Store chat images once in the workspace and inline them only for model requests."""

from __future__ import annotations

import base64
import re
from io import BytesIO
from typing import Any
from uuid import uuid4

from PIL import Image

from perfectcrew.core.hr import Employee

MAX_IMAGES = 4
MAX_BYTES = 10 * 1024 * 1024
_FORMATS = {"png": "PNG", "jpeg": "JPEG", "webp": "WEBP", "gif": "GIF"}


def _decode(url: str) -> tuple[str, bytes]:
    header, _, encoded = url.partition(",")
    match = re.fullmatch(r"data:image/(png|jpeg|webp|gif);base64", header)
    if not match:
        raise ValueError("Attach a PNG, JPEG, WebP or GIF image.")
    kind = match[1]
    try:
        raw = base64.b64decode(encoded, validate=True)
        with Image.open(BytesIO(raw), formats=[_FORMATS[kind]]) as image:
            if getattr(image, "is_animated", False):
                raise ValueError(
                    "Animated images are unsupported. Choose a still image."
                )
            image.verify()
    except (OSError, SyntaxError, Image.DecompressionBombError) as exc:
        raise ValueError("Cannot read this image. Choose a valid still image.") from exc
    return kind, raw


def save_images(employee: Employee, images: list[str]) -> list[str]:
    """Validate the whole batch before writing any files. Never use client filenames."""
    if len(images) > MAX_IMAGES:
        raise ValueError(f"Attach up to {MAX_IMAGES} images per message.")
    if sum(map(len, images)) > (MAX_BYTES * 4 // 3 + MAX_IMAGES * 40):
        raise ValueError("Images must total 10 MB or less.")
    decoded = [_decode(url) for url in images]
    if sum(len(raw) for _, raw in decoded) > MAX_BYTES:
        raise ValueError("Images must total 10 MB or less.")

    folder = employee.workspace_path / "chat-images"
    if folder.is_symlink():
        raise ValueError("The chat-images folder cannot be a symbolic link.")
    folder.mkdir(exist_ok=True)
    paths = []
    for kind, raw in decoded:
        path = folder / f"{uuid4().hex}.{kind}"
        with path.open("xb") as stream:
            stream.write(raw)
        paths.append(f"chat-images/{path.name}")
    return paths


def model_image(employee: Employee, path: str, *, stale: bool) -> dict[str, Any]:
    """Only read generated attachments belonging to this employee."""
    match = re.fullmatch(r"chat-images/[0-9a-f]{32}\.(png|jpeg|webp|gif)", path)
    if not match:
        raise ValueError("Invalid chat image path.")
    if stale:
        return {
            "type": "input_text",
            "text": f"[Earlier image: use load_image on {path} to view it.]",
        }
    file = employee.workspace_path / path
    if (
        file.parent.is_symlink()
        or file.is_symlink()
        or not file.is_file()
        or file.stat().st_size > MAX_BYTES
    ):
        return {"type": "input_text", "text": f"[Image unavailable: {path}]"}
    data = base64.b64encode(file.read_bytes()).decode("ascii")
    return {
        "type": "input_image",
        "image_url": f"data:image/{match[1]};base64,{data}",
        "detail": "auto",
    }
