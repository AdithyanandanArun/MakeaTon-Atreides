"""Pure rules for phone matching, signature decoding and enrolment form versions."""

import base64
from hashlib import sha256

import pytest
from image_samples import sample_image
from fastapi import HTTPException

from app.modules.students.phone import digits_only, same_phone
from app.modules.students.signatures import CURRENT_VERSION, decode_signature, form_view

PNG = sample_image()


def data_url(content: bytes, prefix: str = "data:image/png;base64,") -> str:
    return prefix + base64.b64encode(content).decode()


def test_phone_numbers_match_by_digits_regardless_of_formatting():
    assert digits_only("+91 98765-43210") == "919876543210"
    assert same_phone("+91 98765-43210", "9876543210")
    assert same_phone("15550100", "+1 555 0100")
    assert not same_phone("9876543210", "9876543211")


def test_short_numbers_must_match_exactly():
    assert same_phone("5550100", "5550100")
    assert not same_phone("5550100", "15550100")
    assert not same_phone("", "")


def test_signature_must_be_a_png_under_the_size_limit():
    assert decode_signature(data_url(PNG)) == PNG
    with pytest.raises(HTTPException) as jpeg:
        decode_signature(data_url(b"\xff\xd8\xff", prefix="data:image/jpeg;base64,"))
    assert jpeg.value.status_code == 422
    with pytest.raises(HTTPException) as fake:
        decode_signature(data_url(b"not a png at all"))
    assert fake.value.status_code == 422
    with pytest.raises(HTTPException) as broken:
        decode_signature("data:image/png;base64,@@@not-base64@@@")
    assert broken.value.status_code == 422
    with pytest.raises(HTTPException) as large:
        decode_signature(data_url(PNG + b"0" * (256 * 1024)))
    assert large.value.status_code == 422


def test_form_version_digest_matches_its_text():
    form = form_view(CURRENT_VERSION)
    assert form.version == CURRENT_VERSION
    assert form.sha256 == sha256(form.body.encode()).hexdigest()
    with pytest.raises(HTTPException) as missing:
        form_view("1999-01")
    assert missing.value.status_code == 404


@pytest.mark.parametrize("content", [sample_image(blank=True), PNG[:40], PNG[:-20]])
def test_signature_rejects_blank_or_corrupt_image(content):
    with pytest.raises(HTTPException) as invalid:
        decode_signature(data_url(content))
    assert invalid.value.status_code == 422
