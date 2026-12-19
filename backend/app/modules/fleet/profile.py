"""Normalize uploaded photos and separate manual readings from calculated scores."""
import base64
from io import BytesIO
from uuid import uuid4

from fastapi import HTTPException
from PIL import Image, ImageOps
from pydantic import BaseModel, ConfigDict, Field

from app.api.dependencies import staff


class ReportedStats(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False, strict=True)
    rating: float | None = Field(None, ge=0, le=5)
    mileage: float | None = Field(None, gt=0, le=250)
    odometer: int | None = Field(None, ge=0, le=9999999)


class VehicleProfile(BaseModel):
    photo_data: str | None = Field(None, max_length=11200000, repr=False)
    reported_stats: ReportedStats | None = None


def normalized_photo(data: str) -> bytes:
    try:
        header, encoded = data.split(",", 1)
        if header not in ("data:image/jpeg;base64", "data:image/png;base64", "data:image/webp;base64"):
            raise ValueError
        raw = base64.b64decode(encoded, validate=True)
        if len(raw) > 8 * 1024 * 1024:
            raise ValueError
        with Image.open(BytesIO(raw), formats=("JPEG", "PNG", "WEBP")) as image:
            if image.width * image.height > 25000000 or getattr(image, "is_animated", False):
                raise ValueError
            image.thumbnail((1200, 900))
            photo = ImageOps.exif_transpose(image).convert("RGB")
            output = BytesIO()
            photo.save(output, format="JPEG", quality=86)
            return output.getvalue()
    except (ValueError, OSError, SyntaxError, Image.DecompressionBombError) as exc:
        raise HTTPException(422, "Use a valid JPEG, PNG or WebP up to 8 MB and 25 megapixels.") from exc


def profile_fields(payload, user):
    fields = payload.model_dump(exclude_unset=True, exclude={"photo_data", "reported_stats"})
    if payload.model_fields_set & {"photo_data", "reported_stats"}:
        staff(user, manager=True)
    if "photo_data" in payload.model_fields_set:
        fields["photo"] = normalized_photo(payload.photo_data) if payload.photo_data is not None else None
        fields["photo_version"] = uuid4().hex if fields["photo"] else None
    if "reported_stats" in payload.model_fields_set:
        stats = payload.reported_stats
        fields["reported_stats"] = (stats.model_dump(exclude_none=True) or None) if stats else None
    return fields
