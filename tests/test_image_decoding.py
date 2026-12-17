"""Phone photos are decoded no larger than reading them needs."""

from io import BytesIO

import pytest
from PIL import Image

from src.core import ocr_engine


def photo(width, height, kind="JPEG", **options):
    stream = BytesIO()
    Image.new("RGB", (width, height), "white").save(stream, kind, **options)
    stream.seek(0)
    return stream


@pytest.mark.parametrize(
    "size, decoded",
    [((1240, 1754), (1754, 1240)), ((3024, 4032), (2016, 1512)), ((6000, 8000), (2000, 1500))],
)
def test_large_photos_are_decoded_at_a_fraction(size, decoded):
    assert ocr_engine.get_image_from_stream(photo(*size)).shape[:2] == decoded


def test_a_sideways_phone_photo_is_turned_upright():
    exif = Image.Exif()
    exif[0x0112] = 6
    assert ocr_engine.get_image_from_stream(photo(4000, 3000, exif=exif)).shape[:2] == (2000, 1500)


def test_an_image_too_large_to_be_a_photo_is_not_decoded(monkeypatch):
    monkeypatch.setattr(ocr_engine, "MAX_IMAGE_PIXELS", 10_000)
    assert ocr_engine.get_image_from_stream(photo(200, 200)) is None


def test_a_file_that_is_not_an_image_is_unreadable():
    assert ocr_engine.get_image_from_stream(BytesIO(b"not an image")) is None
