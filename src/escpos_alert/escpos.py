from .receipt import QR, QR_CAPACITY, Line, Receipt

ESC, GS, FS = b"\x1b", b"\x1d", b"\x1c"

DOTS = 384
CODEPAGES = {"cp437": 0, "cp850": 2, "cp860": 3, "cp863": 4, "cp865": 5,
             "cp1252": 16, "cp866": 17, "cp852": 18, "cp858": 19}


def qr_module_size(data: str) -> int:
    size = len(data.encode("utf-8"))
    version = next(v for v, cap in enumerate(QR_CAPACITY, 1) if size <= cap)
    modules = 17 + 4 * version
    return min(6, DOTS // (modules + 8))


def _qr(data: str) -> bytes:
    def command(function: int, payload: bytes) -> bytes:
        body = b"1" + bytes([function]) + payload
        return GS + b"(k" + len(body).to_bytes(2, "little") + body

    return b"".join((
        ESC + b"a\x01",
        command(65, b"2\x00"),
        command(67, bytes([qr_module_size(data)])),
        command(69, b"1"),
        command(80, b"0" + data.encode("utf-8")),
        command(81, b"0"),
        b"\n",
        ESC + b"a\x00",
    ))


def _line(line: Line, codepage: str) -> bytes:
    text = line.text.encode(codepage) + b"\n"
    before = after = b""
    if line.bold:
        before += ESC + b"E\x01"
        after += ESC + b"E\x00"
    if line.invert:
        before += GS + b"B\x01"
        after += GS + b"B\x00"
    if line.tall:
        before += GS + b"!\x01"
        after += GS + b"!\x00"
    return before + text + after


def encode(receipt: Receipt, *, feed: int = 4, cut: bool = False) -> bytes:
    lines = b"".join(
        _qr(item.data) if isinstance(item, QR) else _line(item, receipt.codepage)
        for item in receipt.items
    )
    head = ESC + b"@"
    if any(isinstance(i, Line) and not i.text.isascii() for i in receipt.items):
        # Many low-cost 58mm printers start in GBK mode and pair up high bytes.
        # FS . turns that off, and has to come before the code page is chosen.
        head += FS + b"."
    head += ESC + b"t" + bytes([CODEPAGES[receipt.codepage]])
    tail = ESC + b"d" + bytes([feed])
    if cut:
        tail += GS + b"VB\x00"
    return head + lines + tail
