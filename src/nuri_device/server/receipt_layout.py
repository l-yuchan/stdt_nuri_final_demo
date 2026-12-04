"""Compose a saved ticket in the printer's printable pixel area."""

from __future__ import annotations

from base64 import b64decode
from io import BytesIO
from math import ceil
from os import environ
from pathlib import Path
from typing import TYPE_CHECKING

import qrcode
from PIL import Image, ImageDraw, ImageFont

from .demo_receipts import valid_ticket_code

if TYPE_CHECKING:
    from collections.abc import Iterator

    from .demo_receipts import SavedReceipt


class ReceiptLayoutError(RuntimeError):
    """A user-facing failure to lay out the saved ticket."""


_PAPER_ERROR = (
    "영수증을 읽을 수 있게 인쇄할 공간이 부족합니다. 프린터의 용지 크기 설정을 확인해 주세요."
)
_SNAPSHOT_ERROR = "저장된 영수증 데이터가 손상되어 인쇄할 수 없습니다."
_PNG_PREFIX = "data:image/png;base64,"


def _font(size: int) -> ImageFont.FreeTypeFont:
    try:
        return ImageFont.truetype(str(Path(environ["WINDIR"]) / "Fonts" / "malgun.ttf"), size)
    except (KeyError, OSError) as exc:
        raise ReceiptLayoutError("한글 인쇄에 필요한 맑은 고딕 글꼴을 찾을 수 없습니다.") from exc


def _text_width(text: str, font: ImageFont.FreeTypeFont) -> int:
    left, _, right, _ = font.getbbox(text)
    return right - left


def _lines(text: str, font: ImageFont.FreeTypeFont, width: int) -> Iterator[str]:
    line = ""
    for word in text.split():
        combined = f"{line} {word}" if line else word
        if _text_width(combined, font) <= width:
            line = combined
            continue
        if line:
            yield line
            line = ""
        if _text_width(word, font) <= width:
            line = word
            continue
        # Korean titles can contain long runs without spaces.
        for char in word:
            if line and _text_width(line + char, font) > width:
                yield line
                line = ""
            if not line and _text_width(char, font) > width:
                raise ReceiptLayoutError(_PAPER_ERROR)
            line += char
    if line:
        yield line


def _activity_lines(
    activities: object, font: ImageFont.FreeTypeFont, width: int, margin: int, gap: int,
) -> tuple[list[tuple[int, int, str]], int]:
    if not isinstance(activities, list) or len(activities) != 5:
        raise ValueError
    entries = []
    for activity in activities:
        title = activity["title"]
        floor = activity["floor"]
        if not isinstance(title, str) or not title.strip() or not title.isprintable():
            raise ValueError
        if type(floor) is not int:
            raise ValueError
        entries.append((title, f"지하 {-floor}층" if floor < 0 else f"{floor}층"))

    orders = [f"{number}." for number in range(1, len(entries) + 1)]
    title_x = margin + max(_text_width(order, font) for order in orders) + gap
    right_x = width - margin
    title_width = right_x - max(_text_width(floor, font) for _, floor in entries) - gap - title_x
    text = []
    y = 0
    ascent, descent = font.getmetrics()
    for order, (title, floor) in zip(orders, entries, strict=True):
        for index, line in enumerate(_lines(title, font, title_width)):
            labels = [(title_x, line)]
            if index == 0:
                labels.extend(((margin, order), (right_x - _text_width(floor, font), floor)))
            bounds = [font.getbbox(label, anchor="ls") for _, label in labels]
            baseline = y + max(ascent, -min(top for _, top, _, _ in bounds))
            text.extend(
                (x - left, baseline, label)
                for (x, label), (left, _, _, _) in zip(labels, bounds, strict=True)
            )
            y = baseline + max(descent, max(bottom for _, _, _, bottom in bounds))
        y += gap
    return text, y - gap


def _silhouette(url: object, width: int, height: int, minimum: int) -> Image.Image:
    if not isinstance(url, str) or not url.startswith(_PNG_PREFIX):
        raise ValueError
    raw = b64decode(url[len(_PNG_PREFIX):], validate=True)
    with Image.open(BytesIO(raw), formats=("PNG",)) as png:
        alpha = png.getchannel("A")
    bounds = alpha.getbbox()
    if bounds is None:
        raise ValueError
    if bounds != (0, 0, alpha.width, alpha.height):
        alpha = alpha.crop(bounds)
    scale = min(width / alpha.width, height / alpha.height)
    size = (round(alpha.width * scale), round(alpha.height * scale))
    if min(size) < 1 or max(size) < minimum:
        raise ReceiptLayoutError(_PAPER_ERROR)
    # Only the shape's alpha prints; never dither, print a background, or use color art.
    return alpha.resize(size, Image.Resampling.LANCZOS).convert("1", dither=Image.Dither.NONE)


def _qr(code: str, width: int, minimum_module: int) -> qrcode.QRCode:
    if not isinstance(code, str) or not valid_ticket_code(code):
        raise ValueError
    border = 4  # Quiet zone, in whole modules, on every side.
    qr = qrcode.QRCode(border=border)
    qr.add_data(code)
    qr.make(fit=True)
    qr.box_size = width // (qr.modules_count + 2 * border)
    if qr.box_size < minimum_module:
        raise ReceiptLayoutError(_PAPER_ERROR)
    return qr


def render_receipt(receipt: SavedReceipt, width: int, max_height: int, dpi: int) -> Image.Image:
    """Return a monochrome ticket at native scale, or fail without clipping content."""
    if min(width, max_height, dpi) <= 0:
        raise ReceiptLayoutError(_PAPER_ERROR)

    def mm(length: float) -> int:
        return ceil(length * dpi / 25.4)

    margin = mm(2)
    minimum_art = mm(36)
    if min(width, max_height) - 2 * margin < minimum_art:
        raise ReceiptLayoutError(_PAPER_ERROR)
    try:
        qr = _qr(receipt.code, width, max(3, mm(0.6)))
        qr_size = (qr.modules_count + 2 * qr.border) * qr.box_size
        font = _font(ceil(12 * dpi / 72))
        text, activity_height = _activity_lines(
            receipt.display["recommendation"]["activities"], font, width, margin, mm(1),
        )
        # Protect the full QR and the readable list before sizing the silhouette.
        fixed_height = 4 * margin + qr_size + activity_height
        art_height = min(mm(74), max_height - fixed_height)
        if art_height < minimum_art:
            raise ReceiptLayoutError(_PAPER_ERROR)
        art = _silhouette(
            receipt.display["character"]["silhouette_url"], width - 2 * margin,
            art_height, minimum_art,
        )
    except (
        KeyError, TypeError, ValueError, OverflowError, OSError, Image.DecompressionBombError
    ) as exc:
        raise ReceiptLayoutError(_SNAPSHOT_ERROR) from exc

    page = Image.new("1", (width, fixed_height + art.height), 255)
    art_x = (width - art.width) // 2
    page.paste(0, (art_x, margin, art_x + art.width, margin + art.height), art)
    qr_top = 2 * margin + art.height
    page.paste(qr.make_image().get_image(), ((width - qr_size) // 2, qr_top))
    draw = ImageDraw.Draw(page)
    text_top = qr_top + qr_size + margin
    for x, baseline, label in text:
        draw.text((x, text_top + baseline), label, font=font, anchor="ls", fill=0)
    return page
