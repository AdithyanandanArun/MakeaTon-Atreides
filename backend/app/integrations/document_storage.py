"""Validate uploads before the document repository stores the content."""

from io import BytesIO
from pathlib import PurePath
from typing import BinaryIO

from fastapi import HTTPException
from PIL import Image

MAX_UPLOAD_BYTES = 8 * 1024 * 1024
FILE_TYPES = {
    ".pdf": ("application/pdf", b"%PDF-"),
    ".jpg": ("image/jpeg", b"\xff\xd8\xff"),
    ".jpeg": ("image/jpeg", b"\xff\xd8\xff"),
    ".png": ("image/png", b"\x89PNG\r\n\x1a\n"),
}


def validate_image(content: bytes, *, signature: bool = False) -> None:
    """Check image structure, decode pixels and bound memory used by compressed uploads."""
    try:
        formats = ("PNG",) if signature else ("JPEG", "PNG")
        with Image.open(BytesIO(content), formats=formats) as image:
            if image.width * image.height > (2_000_000 if signature else 24_000_000):
                raise ValueError("Image dimensions too large")
            if getattr(image, "is_animated", False):
                raise ValueError("Expected a still image")
            image.verify()
        with Image.open(BytesIO(content), formats=formats) as image:
            image.load()
            if signature:
                rgba = image.convert("RGBA")
                background = Image.new("RGBA", rgba.size, "white")
                visible = Image.alpha_composite(background, rgba).convert("L")
                low, high = visible.getextrema()
                if low == high:
                    raise ValueError("Empty signature pad")
    except (OSError, ValueError, SyntaxError, Image.DecompressionBombError) as exc:
        message = ("Provide a legible PNG signature up to 2 megapixels." if signature
                   else "Provide a readable JPEG or PNG photo up to 24 megapixels.")
        raise HTTPException(422, message) from exc


def read_upload(stream: BinaryIO, filename: str | None) -> tuple[str, str, bytes]:
    name = PurePath((filename or "").replace("\\", "/")).name
    media_type, signature = FILE_TYPES.get(PurePath(name).suffix.lower(), ("", b""))
    if not media_type or len(name) > 180 or any(ord(character) < 32 for character in name):
        raise HTTPException(415, "Upload a PDF, JPEG, or PNG document with a valid file name.")

    content = stream.read(MAX_UPLOAD_BYTES + 1)
    if len(content) > MAX_UPLOAD_BYTES:
        raise HTTPException(413, "Documents must be at most 8 MiB.")
    if not content.startswith(signature):
        raise HTTPException(415, "The file contents do not match the document extension.")
    return name, media_type, content
