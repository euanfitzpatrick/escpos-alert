import json
import unittest
from pathlib import Path

from escpos_alert import templates
from escpos_alert.escpos import CODEPAGES, encode, qr_module_size
from escpos_alert.markdown import inline
from escpos_alert.preview import to_text
from escpos_alert.receipt import QR, WIDTH, Line, Receipt, clean

EXAMPLES = Path(__file__).parent.parent / "examples"


def text_of(template, data, **kwargs):
    receipt = Receipt()
    template(data, receipt, **kwargs)
    return to_text(receipt)


class LayoutTest(unittest.TestCase):
    def test_no_line_exceeds_width(self):
        receipt = Receipt()
        receipt.text("x" * 100 + " caf\u00e9 \u4e16\u754c \u2026 " + "word " * 30)
        receipt.code("y" * 70)
        receipt.text("- " + "z" * 40, first="  - ", rest="    ")
        for name in ("notes.md",):
            templates.markdown((EXAMPLES / name).read_text("utf-8"), receipt)
        for line in receipt.items:
            self.assertLessEqual(len(line.text), WIDTH)
            self.assertEqual(len(line.text.encode("cp437")), len(line.text))

    def test_control_bytes_never_reach_printer(self):
        for codepage in CODEPAGES:
            hostile = "a\x1b@\x1dV\x00\x07\x7f\x9b\u200b\u202eb"
            self.assertEqual(clean(hostile, codepage), "a@Vb", codepage)

    def test_transliteration(self):
        self.assertEqual(clean("\u201cok\u201d \u2013 \u20ac5\u2026 \u00a39", "cp437"),
                         '"ok" - EUR5... \u00a39')
        self.assertEqual(clean("\u0141\u015b \U0001f525", "cp437"), "?s ?")
        self.assertEqual(clean("\u20ac5", "cp858"), "\u20ac5")

    def test_truncate_keeps_qr(self):
        receipt = Receipt()
        receipt.text("\n".join("abcdef"))
        receipt.qr("x")
        receipt.truncate(3)
        self.assertEqual(len(receipt.items), 5)
        self.assertIsInstance(receipt.items[-1], QR)

    def test_oversized_qr_becomes_text(self):
        receipt = Receipt()
        receipt.qr("x" * 214)
        self.assertIsInstance(receipt.items[0], Line)


class EscposTest(unittest.TestCase):
    def test_stream(self):
        receipt = Receipt(items=[Line("hi", bold=True)])
        self.assertEqual(encode(receipt, feed=2, cut=True),
                         b"\x1b@\x1bt\x00\x1bE\x01hi\n\x1bE\x00\x1bd\x02\x1dVB\x00")

    def test_non_ascii_leaves_chinese_mode(self):
        self.assertTrue(encode(Receipt(items=[Line("\u00a3")])).startswith(b"\x1b@\x1c.\x1bt\x00\x9c"))

    def test_qr_length_field(self):
        data = "x" * 200
        stream = encode(Receipt(items=[QR(data)]))
        self.assertIn(b"\x1d(k" + (203).to_bytes(2, "little") + b"1P0" + data.encode(), stream)

    def test_qr_fits_paper(self):
        for size in (1, 14, 15, 106, 213):
            self.assertIn(qr_module_size("x" * size), (5, 6))


class MarkdownTest(unittest.TestCase):
    def test_inline(self):
        cases = {
            "**a** _b_ ~~c~~ `**d**`": "a b c **d**",
            "[t](http://x/y)": "t (http://x/y)",
            "snake_case_name 2 * 3 * 4": "snake_case_name 2 * 3 * 4",
            r"\*literal\*": "*literal*",
        }
        for source, expected in cases.items():
            self.assertEqual(inline(source), expected)

    def test_blocks(self):
        out = text_of(templates.markdown, "1. one two three four five six seven\n\n```\na  *b*\n```\n> q\n> r")
        self.assertEqual(out, "1. one two three four five six\n   seven\n\na  *b*\n> q r\n")


class TemplateTest(unittest.TestCase):
    def load(self, name):
        return json.loads((EXAMPLES / name).read_text("utf-8"))

    def test_alert(self):
        receipt = Receipt()
        templates.alert(self.load("alert.json"), receipt)
        self.assertEqual(receipt.items[0].text, "CRITICAL".center(WIDTH))
        self.assertTrue(receipt.items[0].invert)
        self.assertEqual(receipt.items[-1], QR("https://status.example.com/i/1042"))

    def test_alert_rejects_bad_payloads(self):
        for bad in ([], "x", {}, {"title": {}}, {"severity": "high"}):
            with self.assertRaises(templates.PayloadError):
                templates.alert(bad, Receipt())

    def test_zabbix(self):
        out = text_of(templates.zabbix, self.load("zabbix.json"))
        self.assertIn("Resolved: 14 Mar 2026 09:41:10\nDuration: 14m 17s", out)
        out = text_of(templates.zabbix, {
            "status": "1", "name": "Down", "severity": "High", "opdata": "{EVENT.OPDATA}"})
        self.assertIn("PROBLEM: HIGH", out)
        self.assertNotIn("OPDATA", out)
        with self.assertRaises(templates.PayloadError):
            templates.zabbix({"name": "x", "status": "maybe"}, Receipt())

    def test_github(self):
        data = self.load("github.json")
        self.assertIn("Commit: 4f2a9c1\n", text_of(templates.github, data))
        data["workflow_run"]["conclusion"] = "success"
        self.assertFalse(templates.github(data, Receipt(), every=False))
        self.assertFalse(templates.github({"action": "requested"}, Receipt()))
        with self.assertRaises(templates.PayloadError):
            templates.github({"action": "completed", "workflow_run": []}, Receipt())


if __name__ == "__main__":
    unittest.main()
