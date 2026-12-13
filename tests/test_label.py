"""Box-label photo -> SFS product: OCR (PP-OCRv4) plus a check against article numbers and product codes."""

import io

import pytest

pytest.importorskip("rapidocr_onnxruntime")
PIL = pytest.importorskip("PIL")
from PIL import Image, ImageDraw, ImageFilter, ImageFont  # noqa: E402
from src.sfs_assistant import label  # noqa: E402
from src.sfs_assistant.config import SETTINGS  # noqa: E402

needs_db = pytest.mark.skipif(
    not SETTINGS.db_path.exists() or SETTINGS.db_path.stat().st_size == 0,  # sqlite leaves an empty file on connect
    reason="derived SFS database not available",
)


def _label(lines: list[str]) -> bytes:
    im = Image.new("RGB", (1200, 120 + 90 * len(lines)), "white")
    d = ImageDraw.Draw(im)
    try:
        font = ImageFont.truetype("arialbd.ttf", 56)
    except OSError:
        font = ImageFont.load_default(size=56)
    for i, t in enumerate(lines):
        d.text((60, 60 + 90 * i), t, font=font, fill="black")
    im = im.rotate(3, expand=True, fillcolor=(120, 120, 120)).filter(ImageFilter.GaussianBlur(1))
    buf = io.BytesIO()
    im.save(buf, "JPEG", quality=80)
    return buf.getvalue()


def _db_or_skip():
    try:
        from src.sfs_assistant.retrieval import facts

        facts.code_index()
    except Exception:  # noqa: BLE001
        pytest.skip("fact database not available")


@needs_db
def test_article_number_gives_exact_product_with_its_page():
    _db_or_skip()
    r = label.read(_label(["SFS isofast", "BS-6,1x100", "Art.-Nr. 2155075", "500 Stk."]))
    hit = next(p for p in r["products"] if p["via"] == "art_no")
    assert hit["code"] == "BS-6,1×100" and hit["art_no"] == "2155075" and "p. 2" in (hit["source"] or "")


def test_text_without_sfs_product_gives_nothing():
    _db_or_skip()
    r = label.read(_label(["Mineralwolle 035", "Charge 24-1187", "Made in Switzerland"]))
    assert r["products"] == []


def test_not_an_image():
    with pytest.raises(ValueError):
        label.read(b"not an image")
