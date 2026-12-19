"""Small, fully decodable signature and document fixtures."""
from io import BytesIO

from PIL import Image, ImageDraw


def sample_image(fmt="PNG", blank=False):
    image = Image.new("RGB", (48, 24), "white")
    if not blank:
        ImageDraw.Draw(image).line([(3, 20), (15, 3), (10, 18), (42, 9)], fill="black", width=2)
    stream = BytesIO()
    image.save(stream, format=fmt)
    return stream.getvalue()
