"""Synthetic exhibits only. No application state, external services or original files."""

import fitz
import pytest
from PIL import Image, ImageDraw

from backend import folder_organizer_images as images


def _screen(path, offset=0, mode="RGB"):
    image = Image.new(mode, (720, 1280), "white")
    draw = ImageDraw.Draw(image)
    for n in range(12):
        x = (40 if n % 2 else 240) + offset
        y = n * 100 + 25
        draw.rounded_rectangle((x, y, x + 390, y + 80), 15, (188, 194, 205))
        for j in range(3):
            draw.line((x + 20, y + 20 + j * 15, x + 345 - 10 * n, y + 20 + j * 15), "black", 4)
    image.save(path)
    return path


def _pdf(path, *pages, scale=1.0, note=None):
    with fitz.open() as doc:
        for attachments in pages:
            page = doc.new_page(width=720, height=1280)
            if attachments:
                files = attachments if isinstance(attachments, list) else [attachments]
                width = 720 * scale / len(files)
                for i, picture in enumerate(files):
                    rect = fitz.Rect(i * width, 0, (i + 1) * width, 1280 * scale)
                    page.insert_image(rect, filename=str(picture))
            if note:
                page.insert_text((10, 100), note)
        doc.save(path, deflate=True)
    return path


def test_compilation_skips_irrelevant_sizes_without_loosening_the_image_limit(tmp_path, monkeypatch):
    source = _screen(tmp_path / "chat.png")
    other = tmp_path / "another.png"
    with Image.open(source) as image:
        image.resize((480, 840)).save(other)
    monkeypatch.setattr(images, "_MAX_IMAGES", 2)
    index = images.ImageIndex()
    index.add_book(_pdf(tmp_path / "formal.pdf", other), "book")
    assert not index.match(source, partial=[])
    assert index.add_compilation(_pdf(tmp_path / "compilation.pdf", other, other, source), "chat")
    assert index.match(source) == [("chat", 3)]
    assert index.match(other) == [("book", 1)]


def test_recompressed_screenshot_and_shared_book_references(tmp_path):
    source = _screen(tmp_path / "one.png")
    another = _screen(tmp_path / "two.png", offset=35)
    jpeg = tmp_path / "compressed.jpg"
    with Image.open(source) as image:
        image.save(jpeg, quality=84)
    book = _pdf(tmp_path / "book.pdf", None, [another, jpeg], jpeg)
    index = images.ImageIndex()
    index.add_book(book, "a")
    index.add_book(book, "a")
    index.add_book(_pdf(tmp_path / "second.pdf", source), "b")
    before = {p.name: p.read_bytes() for p in tmp_path.iterdir()}
    assert index.match(source) == [("a", 2), ("a", 3), ("b", 1)]
    assert index.match(jpeg) == index.match(source)
    assert index.match(another) == [("a", 2)]
    assert before == {p.name: p.read_bytes() for p in tmp_path.iterdir()}


def test_same_book_must_cover_every_page_and_image(tmp_path):
    first = _screen(tmp_path / "one.png")
    second = _screen(tmp_path / "two.png", offset=30)
    index = images.ImageIndex()
    index.add_book(_pdf(tmp_path / "left.pdf", first), "l")
    index.add_book(_pdf(tmp_path / "right.pdf", second), "r")
    original = _pdf(tmp_path / "source.pdf", first, second)
    assert not index.match(original)
    assert not index.match(_pdf(tmp_path / "combined.pdf", [first, second]))
    assert not index.match(_pdf(tmp_path / "blank.pdf", first, None))
    assert not index.match(
        _pdf(tmp_path / "text.pdf", first, note="Unrelated document containing a shared logo")
    )
    index.add_book(_pdf(tmp_path / "whole.pdf", None, [first, second]), "w")
    assert index.match(original) == [("w", 2)]


def test_small_changes_or_low_information_are_not_enough(tmp_path):
    screen = _screen(tmp_path / "full.png")
    edited = tmp_path / "edited.png"
    with Image.open(screen) as image:
        ImageDraw.Draw(image).rectangle((130, 144, 164, 154), fill="white")
        image.save(edited)
    blank = tmp_path / "blank.png"
    page = Image.new("RGB", (720, 1280), "white")
    page.save(blank)
    logo = tmp_path / "letterhead.png"
    with Image.open(screen) as image:
        page.paste(image.resize((180, 270)), (0, 0))
    page.save(logo)
    index = images.ImageIndex()
    index.add_book(_pdf(tmp_path / "small.pdf", screen, scale=0.1), "small")
    index.add_book(_pdf(tmp_path / "main.pdf", blank, logo, screen), "main")
    assert index.match(screen) == [("main", 3)]
    assert not index.match(edited)
    assert not index.match(blank)
    assert not index.match(logo)
    assert not index.match(_pdf(tmp_path / "small2.pdf", screen, scale=0.1))


def test_alpha_masks_are_only_usable_when_opaque(tmp_path):
    opaque = _screen(tmp_path / "opaque.png", mode="RGBA")
    hidden = tmp_path / "hidden.png"
    with Image.open(opaque) as pic:
        pic.putalpha(0)
        pic.save(hidden)
    index = images.ImageIndex()
    index.add_book(_pdf(tmp_path / "book.pdf", opaque, hidden), "a")
    assert index.match(opaque) == [("a", 1)]
    assert not index.match(hidden)
    assert not index.match(_pdf(tmp_path / "invisible.pdf", hidden))


@pytest.mark.parametrize("limit", ["_MAX_BYTES", "_MAX_PIXELS", "_MAX_IMAGES"])
def test_invalid_inputs_and_limits_return_no_matches(tmp_path, monkeypatch, limit):
    index = images.ImageIndex()
    invalid = tmp_path / "invalid.pdf"
    invalid.write_bytes(b"broken")
    source = _screen(tmp_path / "sample.jpg")
    other = _screen(tmp_path / "other.jpg", offset=60)
    index.add_book(_pdf(tmp_path / "full.pdf", other), "good")
    assert not index.match(invalid)
    assert not index.match(tmp_path / "missing.jpg")
    assert index.match(other) == [("good", 1)]
    monkeypatch.setattr(images, limit, 1)
    index.add_book(_pdf(tmp_path / "sample.pdf", source), "limited")
    assert not index.complete
    assert not index.match(source)
    assert not index.match(other)


@pytest.mark.parametrize("fault", ["corrupt", "timeout"])
def test_incomplete_book_disables_even_valid_previous_matches(tmp_path, fault):
    source = _screen(tmp_path / "sample.jpg")
    valid = _pdf(tmp_path / "book.pdf", source)
    broken = tmp_path / "invalid.pdf"
    broken.write_bytes(b"not a document")
    index = images.ImageIndex()
    index.add_book(valid, "a")
    assert index.complete and index.match(source)
    if fault == "timeout":
        index._remaining = 0
    index.add_book(valid if fault == "timeout" else broken, "b")
    assert not index.complete
    assert not index.match(source)


def _clipped_book(path, source, *pages):
    """Repeat the same image resource with distinct rectangular clipping paths."""
    with fitz.open() as doc:
        for slices in pages:
            page = doc.new_page(width=720, height=1280)
            page.insert_image(page.rect, filename=str(source))
            stream = page.get_contents()[0]
            draw = page.read_contents()
            doc.update_stream(
                stream,
                b"".join(
                    f"q 0 {bottom} 720 {height} re W n ".encode() + draw + b" Q\n"
                    for bottom, height in slices
                ),
            )
        doc.save(path, deflate=True)
    return path


def _cropped_source(path, source, *tops):
    with fitz.open() as doc:
        for top in tops:
            page = doc.new_page(width=720, height=1280)
            page.insert_image(page.rect, filename=str(source))
            page.set_cropbox(fitz.Rect(0, top, 720, top + 320))
        doc.save(path, deflate=True)
    return path


def test_embedded_long_image_is_not_the_same_as_its_first_visible_slice(tmp_path):
    source = _screen(tmp_path / "long.jpg")
    index = images.ImageIndex()
    index.add_book(_clipped_book(tmp_path / "top.pdf", source, [(960, 320)]), "top")
    first = _cropped_source(tmp_path / "first.pdf", source, 0)
    whole = _cropped_source(tmp_path / "four.pdf", source, 0, 320, 640, 960)
    assert index.match(first) == [("top", 1)]
    assert not index.match(source)
    assert not index.match(whole)
    # A matching second book cannot fill missing pages in the first.
    index.add_book(_clipped_book(tmp_path / "rest.pdf", source, [(0, 960)]), "rest")
    assert not index.match(whole)
    index.add_book(_clipped_book(tmp_path / "all.pdf", source, [(960, 320), (640, 320)], [(0, 640)]), "all")
    assert index.match(source) == [("all", 1), ("all", 2)]
    assert index.match(whole) == index.match(source)
    assert index.match(first) == [("all", 1), ("top", 1)]


def test_offscreen_images_and_gaps_do_not_cover_full_screenshot(tmp_path):
    source = _screen(tmp_path / "long.png")
    index = images.ImageIndex()
    index.add_book(_clipped_book(tmp_path / "hidden.pdf", source, [(1500, 500)]), "hidden")
    index.add_book(_clipped_book(tmp_path / "gap.pdf", source, [(970, 310), (0, 960)]), "gap")
    assert index.complete
    assert not index.match(source)


def test_default_uncompressed_pdf_and_obscured_photo(tmp_path):
    source = _screen(tmp_path / "screen.png")
    index = images.ImageIndex()
    with fitz.open() as doc:
        page = doc.new_page(width=720, height=1280)
        page.insert_image(page.rect, filename=str(source))
        doc.save(tmp_path / "visible.pdf")
        page.draw_rect(page.rect, color=None, fill=(1, 1, 1))
        doc.save(tmp_path / "covered.pdf")
    index.add_book(tmp_path / "visible.pdf", "plain")
    assert index.complete
    assert index.match(source) == [("plain", 1)]
    assert not index.match(tmp_path / "covered.pdf")
    index.add_book(tmp_path / "covered.pdf", "covered")
    assert not index.complete
    assert not index.match(source)


def test_single_brightened_photo_only_offers_a_lookup_and_rejects_ties(tmp_path):
    from PIL import ImageEnhance
    from time import monotonic

    src = _screen(tmp_path / "photo.jpg")
    scan = tmp_path / "scan.jpg"
    with Image.open(src) as image:
        ImageEnhance.Brightness(image).enhance(0.65).save(scan)
    index = images.ImageIndex()
    index.add_book(_pdf(tmp_path / "a.pdf", scan), "one")
    assert not index.match(src)
    assert not index.similar_photo(src, monotonic() - 1)
    assert index.similar_photo(src, monotonic() + 2) == [("one", 1)]
    index.add_book(_pdf(tmp_path / "b.pdf", scan), "two")
    assert not index.similar_photo(src, monotonic() + 2)
