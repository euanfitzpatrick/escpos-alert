from pathlib import Path

from .escpos import DOTS, qr_module_size
from .receipt import QR, WIDTH, Line, Receipt

CELL_W, CELL_H = DOTS // WIDTH, 24
MARGIN = 24
FONTS = ("consola.ttf", "DejaVuSansMono.ttf", "LiberationMono-Regular.ttf", "Menlo.ttc")


class PreviewError(RuntimeError):
    pass


def to_text(receipt: Receipt, *, ansi: bool = False) -> str:
    """Render the receipt as text. QR codes appear as a labelled box."""
    out = []
    for item in receipt.items:
        if isinstance(item, QR):
            box = ("+----------+", "|          |", "| QR  CODE |", "|          |", "+----------+")
            out.extend(row.center(WIDTH).rstrip() for row in box)
            continue
        text = item.text if ansi and item.invert else item.text.rstrip()
        codes = ("1;" if item.bold else "") + ("7;" if item.invert else "")
        if ansi and codes and text:
            text = f"\x1b[{codes[:-1]}m{text}\x1b[0m"
        out.append(text)
    return "\n".join(out) + "\n"


def to_png(receipt: Receipt, path: str | Path, *, feed: int = 4) -> None:
    try:
        import segno
        from PIL import Image, ImageDraw, ImageFont
    except ImportError as exc:
        raise PreviewError(
            f"PNG preview needs the '{exc.name}' package: pip install 'escpos-alert[png]'"
        ) from exc

    font = None
    for name in FONTS:
        try:
            font = ImageFont.truetype(name, 20)
            break
        except OSError:
            continue
    font = font or ImageFont.load_default(18)

    def draw_line(line: Line) -> Image.Image:
        image = Image.new("L", (DOTS, CELL_H), 255)
        draw = ImageDraw.Draw(image)
        if line.invert:
            draw.rectangle((0, 0, len(line.text) * CELL_W - 1, CELL_H), fill=0)
        for column, char in enumerate(line.text):
            draw.text(
                (column * CELL_W + CELL_W / 2, 18), char, font=font, anchor="ms",
                fill=255 if line.invert else 0, stroke_width=0.4 if line.bold else 0,
            )
        return image.resize((DOTS, CELL_H * 2)) if line.tall else image

    def draw_qr(code: QR) -> Image.Image:
        scale = qr_module_size(code.data)
        symbol = segno.make(code.data.encode("utf-8"), error="m", micro=False, boost_error=False)
        matrix = [bytes(255 * (1 - bit) for bit in row) for row in symbol.matrix]
        size = len(matrix)
        modules = Image.frombytes("L", (size, size), b"".join(matrix))
        modules = modules.resize((size * scale, size * scale), Image.Resampling.NEAREST)
        image = Image.new("L", (DOTS, modules.height + 8), 255)
        image.paste(modules, ((DOTS - modules.width) // 2, 4))
        return image

    strips = [draw_qr(i) if isinstance(i, QR) else draw_line(i) for i in receipt.items]
    height = sum(s.height for s in strips) + MARGIN + feed * CELL_H
    page = Image.new("L", (DOTS + 2 * MARGIN, height), 255)
    y = MARGIN
    for strip in strips:
        page.paste(strip, (MARGIN, y))
        y += strip.height
    try:
        page.save(path, format="PNG")
    except OSError as exc:
        raise PreviewError(f"cannot write {path}: {exc.strerror or exc}") from exc
