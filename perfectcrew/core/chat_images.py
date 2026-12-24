"""Validate, store, and expand chat image attachments inside an employee workspace."""

from __future__ import annotations

import base64
import binascii
import re
from contextlib import ExitStack
from typing import Any
from uuid import uuid4

from perfectcrew.core.hr import Employee

MAX_IMAGES = 4
MAX_BYTES = 10 * 1024 * 1024  # 10 MB total per chat message

_MIME_TO_EXT = {
    "data:image/png;base64": "png",
    "data:image/jpeg;base64": "jpeg",
    "data:image/webp;base64": "webp",
    "data:image/gif;base64": "gif",
}
_REL_PATH_RE = re.compile(r"^chat-images/[0-9a-f]{32}\.(png|jpeg|webp|gif)$")


def _matches_magic(kind: str, raw: bytes) -> bool:
    if kind == "png":
        return raw.startswith(b"\x89PNG\r\n\x1a\n")
    if kind == "jpeg":
        return raw.startswith(b"\xff\xd8\xff")
    if kind == "webp":
        return len(raw) >= 12 and raw[:4] == b"RIFF" and raw[8:12] == b"WEBP"
    if kind == "gif":
        return raw.startswith((b"GIF87a", b"GIF89a"))
    return False


def _decode_one(data_url: str, remaining_bytes: int) -> tuple[str, bytes]:
    header, sep, encoded = data_url.partition(",")
    kind = _MIME_TO_EXT.get(header) if sep else None
    if not kind:
        raise ValueError("Attach a PNG, JPEG, WebP, or GIF image.")
    # Reject obviously oversized base64 before decoding into memory.
    if len(encoded) > 4 * ((remaining_bytes + 2) // 3):
        raise ValueError("Images must total 10 MB or less.")
    try:
        raw = base64.b64decode(encoded, validate=True)
    except binascii.Error as exc:
        raise ValueError("Invalid image data.") from exc
    if not raw or not _matches_magic(kind, raw):
        raise ValueError(
            "Cannot read this image. Choose a valid PNG, JPEG, WebP, or GIF."
        )
    if len(raw) > remaining_bytes:
        raise ValueError("Images must total 10 MB or less.")
    return kind, raw


def decode_images(data_urls: list[str]) -> list[tuple[str, bytes]]:
    """Base64-decode `data:image/...;base64,...` strings into `(ext, raw_bytes)` tuples.

    Validates image count, total byte size, and PNG/JPEG/WebP/GIF magic headers before
    anything is written to disk.
    """
    if len(data_urls) > MAX_IMAGES:
        raise ValueError(f"Attach up to {MAX_IMAGES} images per message.")
    remaining = MAX_BYTES
    decoded: list[tuple[str, bytes]] = []
    for url in data_urls:
        kind, raw = _decode_one(url, remaining)
        remaining -= len(raw)
        decoded.append((kind, raw))
    return decoded


def save_images(employee: Employee, images: list[tuple[str, bytes]]) -> list[str]:
    """Save decoded images into `workspace/chat-images/` and return their workspace-relative paths."""
    folder = employee.workspace_path / "chat-images"
    if folder.is_symlink():
        raise ValueError("The chat-images folder cannot be a symbolic link.")
    folder.mkdir(parents=True, exist_ok=True)
    saved_paths: list[str] = []
    with ExitStack() as rollback:
        for kind, raw in images:
            dest = folder / f"{uuid4().hex}.{kind}"
            with dest.open("xb") as handle:
                rollback.callback(dest.unlink, missing_ok=True)
                handle.write(raw)
            saved_paths.append(f"chat-images/{dest.name}")
        rollback.pop_all()
    return saved_paths


def resolve_model_image(
    employee: Employee, rel_path: str, *, stale: bool
) -> dict[str, Any]:
    """Expand a saved `chat-images/` attachment for the LLM, or emit a `load_image` hint if stale."""
    unavailable = {"type": "input_text", "text": "[Earlier image unavailable]"}
    match = _REL_PATH_RE.match(rel_path)
    if not match:
        return unavailable
    if stale:
        return {
            "type": "input_text",
            "text": f"[Earlier image: use `load_image` on `{rel_path}` to view it.]",
        }
    file_path = employee.workspace_path / rel_path
    try:
        if (
            file_path.parent.is_symlink()
            or file_path.is_symlink()
            or not file_path.is_file()
        ):
            return unavailable
        with file_path.open("rb") as handle:
            raw = handle.read(MAX_BYTES + 1)
    except OSError:
        return unavailable
    if not raw or len(raw) > MAX_BYTES:
        return unavailable
    encoded = base64.b64encode(raw).decode("ascii")
    return {
        "type": "input_image",
        "image_url": f"data:image/{match.group(1)};base64,{encoded}",
        "detail": "auto",
    }
