"""Store chat images once in the workspace and inline them only for model requests."""

from __future__ import annotations

import base64
import re
from contextlib import ExitStack
from io import BytesIO
from typing import Any
from uuid import uuid4

from PIL import Image

from perfectcrew.core.hr import Employee

MAX_IMAGES = 4
MAX_BYTES = 10 * 1024 * 1024
_FORMATS = {"png": "PNG", "jpeg": "JPEG", "webp": "WEBP", "gif": "GIF"}
_HEADERS = {f"data:image/{kind};base64": kind for kind in _FORMATS}
_SIZE_ERROR = "Images must total 10 MB or less."


def _decode(url: str, remaining: int) -> tuple[str, bytes]:
    header, _, encoded = url.partition(",")
    kind = _HEADERS.get(header)
    if not kind:
        raise ValueError("Attach a PNG, JPEG, WebP or GIF image.")
    # Each four base64 characters encode up to three bytes, including padding.
    if len(encoded) > 4 * ((remaining + 2) // 3):
        raise ValueError(_SIZE_ERROR)
    try:
        raw = base64.b64decode(encoded, validate=True)
        if len(raw) > remaining:
            raise ValueError(_SIZE_ERROR)
        if kind == "png":
            with Image.open(BytesIO(raw), formats=["PNG"]) as png:
                png.verify()
        with Image.open(BytesIO(raw), formats=[_FORMATS[kind]]) as image:
            if getattr(image, "is_animated", False):
                raise ValueError(
                    "Animated images are unsupported. Choose a still image."
                )
            # verify() alone accepts JPEGs whose pixel data was cut short.
            image.load()
    except (OSError, SyntaxError, Image.DecompressionBombError) as exc:
        raise ValueError("Cannot read this image. Choose a valid still image.") from exc
    return kind, raw


def decode_images(images: list[str]) -> list[tuple[str, bytes]]:
    """Validate the entire batch off the event loop, before touching the workspace."""
    if len(images) > MAX_IMAGES:
        raise ValueError(f"Attach up to {MAX_IMAGES} images per message.")
    remaining = MAX_BYTES
    decoded = []
    for url in images:
        kind, raw = _decode(url, remaining)
        remaining -= len(raw)
        decoded.append((kind, raw))
    return decoded


def save_images(employee: Employee, images: list[tuple[str, bytes]]) -> list[str]:
    folder = employee.workspace_path / "chat-images"
    if folder.is_symlink():
        raise ValueError("The chat-images folder cannot be a symbolic link.")
    folder.mkdir(exist_ok=True)
    paths = []
    with ExitStack() as rollback:
        for kind, raw in images:
            path = folder / f"{uuid4().hex}.{kind}"
            with path.open("xb") as stream:
                rollback.callback(path.unlink, missing_ok=True)
                stream.write(raw)
            paths.append(f"chat-images/{path.name}")
        rollback.pop_all()
    return paths


def model_image(employee: Employee, path: str, *, stale: bool) -> dict[str, Any]:
    """Only read generated attachments belonging to this employee."""
    unavailable = {"type": "input_text", "text": "[Earlier image unavailable]"}
    match = re.fullmatch(r"chat-images/[0-9a-f]{32}\.(png|jpeg|webp|gif)", path)
    if not match:
        return unavailable
    if stale:
        return {
            "type": "input_text",
            "text": f"[Earlier image: use load_image on {path} to view it.]",
        }
    file = employee.workspace_path / path
    try:
        if file.parent.is_symlink() or file.is_symlink() or not file.is_file():
            return unavailable
        with file.open("rb") as stream:
            raw = stream.read(MAX_BYTES + 1)
    except OSError:
        return unavailable
    if not raw or len(raw) > MAX_BYTES:
        return unavailable
    data = base64.b64encode(raw).decode("ascii")
    return {
        "type": "input_image",
        "image_url": f"data:image/{match[1]};base64,{data}",
        "detail": "auto",
    }
