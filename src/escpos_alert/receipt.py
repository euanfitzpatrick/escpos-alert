"""Receipt model. All wrapping and alignment happens here, so the printer
and the previews consume identical 32-column lines."""

import textwrap
import unicodedata
from dataclasses import dataclass, field

WIDTH = 32

# Byte-mode capacity at error correction level M for QR versions 1 to 10.
QR_CAPACITY = (14, 26, 42, 62, 84, 106, 122, 152, 180, 213)

REPLACEMENTS = str.maketrans({
    "\u2018": "'", "\u2019": "'", "\u201c": '"', "\u201d": '"',
    "\u2010": "-", "\u2011": "-", "\u2012": "-", "\u2013": "-",
    "\u2014": "-", "\u2212": "-", "\u2026": "...", "\u2022": "*",
    "\u00a0": " ", "\u2192": "->", "\u2190": "<-", "\u20ac": "EUR",
    "\u2713": "[x]", "\u2714": "[x]", "\u2717": "[ ]", "\t": "    ",
})


@dataclass(frozen=True)
class Line:
    text: str = ""
    bold: bool = False
    invert: bool = False
    tall: bool = False


@dataclass(frozen=True)
class QR:
    data: str


def _encodable(text: str, codepage: str) -> bool:
    try:
        text.encode(codepage)
    except UnicodeEncodeError:
        return False
    return True


def clean(text: str, codepage: str) -> str:
    """Reduce text to printable characters that occupy one column each.

    Control characters are dropped: an ESC or GS byte in webhook input would
    otherwise reach the printer as a command.
    """
    out = []
    for char in unicodedata.normalize("NFC", text):
        if char == "\n":
            out.append(char)
            continue
        if not _encodable(char, codepage):
            char = char.translate(REPLACEMENTS)
        elif char in "\t\u00a0":
            char = char.translate(REPLACEMENTS)
        if not _encodable(char, codepage):
            char = "".join(
                c for c in unicodedata.normalize("NFKD", char)
                if not unicodedata.combining(c)
            )
            if not _encodable(char, codepage):
                char = "" if unicodedata.category(char[0])[0] in "CM" else "?"
        out.extend(c for c in char if unicodedata.category(c)[0] != "C")
    return "".join(out)


@dataclass
class Receipt:
    codepage: str = "cp437"
    items: list[Line | QR] = field(default_factory=list)

    def text(self, text: str, *, first: str = "", rest: str = "",
             centre: bool = False, **style: bool) -> None:
        """Add word-wrapped text, keeping the line breaks in the input."""
        text = clean(text.replace("\r\n", "\n").replace("\r", "\n"), self.codepage)
        for source in text.split("\n"):
            lines = textwrap.wrap(
                source, WIDTH, initial_indent=first, subsequent_indent=rest,
                break_on_hyphens=False,
            ) or [""]
            for line in lines:
                self._line(line, centre, style)
            first = rest

    def code(self, text: str) -> None:
        """Add preformatted text, split at the column limit."""
        for source in clean(text, self.codepage).split("\n"):
            source = source.rstrip()
            for start in range(0, max(len(source), 1), WIDTH):
                self._line(source[start:start + WIDTH], False, {})

    def field(self, label: str, value: str) -> None:
        self.text(value.replace("\n", " "), first=f"{label}: ", rest="  ")

    def _line(self, text: str, centre: bool, style: dict[str, bool]) -> None:
        if centre:
            text = text.strip().center(WIDTH)
        if style.get("invert"):
            text = text.ljust(WIDTH)
        self.items.append(Line(text, **style))

    def blank(self) -> None:
        if self.items and self.items[-1] != Line():
            self.items.append(Line())

    def rule(self, char: str = "-") -> None:
        self.items.append(Line(char * WIDTH))

    def qr(self, data: str) -> None:
        if len(data.encode("utf-8")) <= QR_CAPACITY[-1]:
            self.items.append(QR(data))
        else:
            self.text(data)

    def truncate(self, limit: int) -> None:
        if limit and len(self.items) > limit:
            codes = [i for i in self.items[limit:] if isinstance(i, QR)]
            self.items = self.items[:limit] + [Line("[truncated]".center(WIDTH))] + codes
