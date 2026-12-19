"""Validate uploads before the document repository stores the content."""

from pathlib import PurePath
from typing import BinaryIO

from fastapi import HTTPException

MAX_UPLOAD_BYTES = 8 * 1024 * 1024
FILE_TYPES = {
    ".pdf": ("application/pdf", b"%PDF-"),
    ".jpg": ("image/jpeg", b"\xff\xd8\xff"),
    ".jpeg": ("image/jpeg", b"\xff\xd8\xff"),
    ".png": ("image/png", b"\x89PNG\r\n\x1a\n"),
}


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
