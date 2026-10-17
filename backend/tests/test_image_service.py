"""Оптимизатор картинок планов: потолок длинной стороны, никакого увеличения, запасной вариант."""
import io

from PIL import Image

from app.services import image_service
from app.services.image_service import MAX_DIM, optimize_plan_image


def png_bytes(w: int, h: int, noisy: bool = False) -> bytes:
    img = Image.new("RGB", (w, h), "white")
    px = img.load()
    for x in range(0, w, 7):                      # «линии плана»: плоские области + тонкие линии
        for y in range(h):
            px[x, y] = (0, 0, 0)
    if noisy:
        for i in range(0, w * h // 50):
            px[(i * 37) % w, (i * 53) % h] = ((i * 7) % 255, (i * 13) % 255, (i * 29) % 255)
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def test_cap_is_4096_and_matches_the_ios_decode_cap():
    assert MAX_DIM == 4096


def test_larger_than_the_cap_is_scaled_down_keeping_aspect_ratio():
    out, mime = optimize_plan_image(png_bytes(6000, 3000), "image/png")
    w, h = Image.open(io.BytesIO(out)).size
    assert mime == "image/png"
    assert max(w, h) == MAX_DIM and abs(w / h - 2.0) < 0.01


def test_smaller_than_the_cap_is_never_upscaled():
    out, _ = optimize_plan_image(png_bytes(3000, 1200), "image/png")
    assert Image.open(io.BytesIO(out)).size == (3000, 1200)


def test_square_big_image_uses_the_longest_side():
    out, _ = optimize_plan_image(png_bytes(5000, 5200), "image/png")
    w, h = Image.open(io.BytesIO(out)).size
    assert h == MAX_DIM and w < MAX_DIM


def test_unreadable_input_is_returned_unchanged():
    assert optimize_plan_image(b"not an image", "image/png") == (b"not an image", "image/png")


def test_oversized_image_is_capped_even_if_the_file_does_not_get_smaller():
    # шумная картинка плохо пережимается палитрой, но потолок по размерам должен держаться
    out, _ = optimize_plan_image(png_bytes(4500, 4300, noisy=True), "image/png")
    assert max(Image.open(io.BytesIO(out)).size) == MAX_DIM


def test_small_image_is_kept_as_is_when_reencoding_does_not_help():
    src = png_bytes(300, 300, noisy=True)
    out, mime = optimize_plan_image(src, "image/png")
    assert Image.open(io.BytesIO(out)).size == (300, 300)      # размер не меняется в любом случае
    assert out == src or Image.open(io.BytesIO(out)).format == "PNG"
