import re

from .receipt import Receipt

FENCE = re.compile(r"^\s*(`{3,}|~{3,})")
HEADING = re.compile(r"^(#{1,6})\s+(.*?)\s*#*$")
RULE = re.compile(r"^\s*([-*_])(\s*\1){2,}\s*$")
ITEM = re.compile(r"^(\s*)([-*+]|\d+[.)])\s+(.*)$")
QUOTE = re.compile(r"^\s*>\s?(.*)$")

INLINE = (
    (re.compile(r"!\[([^\]]*)\]\([^)]*\)"), r"[\1]"),
    (re.compile(r"\[([^\]]+)\]\(([^)\s]+)[^)]*\)"), r"\1 (\2)"),
    (re.compile(r"<(https?://[^>]+)>"), r"\1"),
    (re.compile(r"(\*\*|__)(?=\S)(.+?)(?<=\S)\1"), r"\2"),
    (re.compile(r"(?<![\w*\\])\*(?=\S)([^*]+?)(?<=\S)\*(?![\w*])"), r"\1"),
    (re.compile(r"(?<![\w\\])_(?=\S)([^_]+?)(?<=\S)_(?!\w)"), r"\1"),
    (re.compile(r"~~(.+?)~~"), r"\1"),
    (re.compile(r"\\([\\`*_{}\[\]()#+\-.!>~|])"), r"\1"),
)


def inline(text: str) -> str:
    parts = re.split(r"`([^`]+)`", text)
    for index in range(0, len(parts), 2):
        for pattern, replacement in INLINE:
            parts[index] = pattern.sub(replacement, parts[index])
    return "".join(parts)


def render(source: str, receipt: Receipt) -> None:
    paragraph: list[str] = []
    prefix = ("", "")
    fence = ""

    def flush() -> None:
        nonlocal prefix
        if paragraph:
            receipt.text(inline(" ".join(paragraph)), first=prefix[0], rest=prefix[1])
            paragraph.clear()
        prefix = ("", "")

    for line in source.expandtabs(4).splitlines():
        marker = FENCE.match(line)
        if fence:
            if marker and marker[1].startswith(fence):
                fence = ""
            else:
                receipt.code(line)
            continue
        if marker:
            flush()
            fence = marker[1]
        elif not line.strip():
            flush()
            receipt.blank()
        elif match := HEADING.match(line):
            flush()
            receipt.blank()
            top = len(match[1]) == 1
            receipt.text(inline(match[2]), bold=True, centre=top, tall=top)
        elif RULE.match(line):
            flush()
            receipt.rule()
        elif match := ITEM.match(line):
            flush()
            indent = " " * min(len(match[1]), 8)
            bullet = match[2] if match[2][0].isdigit() else "-"
            prefix = (f"{indent}{bullet} ", indent + " " * (len(bullet) + 1))
            paragraph.append(match[3])
        elif match := QUOTE.match(line):
            if prefix[0] != "> ":
                flush()
                prefix = ("> ", "> ")
            paragraph.append(match[1].strip())
        else:
            paragraph.append(line.strip())
            if line.endswith(("  ", "\\")):
                paragraph[-1] = paragraph[-1].rstrip("\\")
                keep = prefix[1]
                flush()
                prefix = (keep, keep)
    flush()
