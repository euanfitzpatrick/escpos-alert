import contextlib
import hashlib
import hmac
import http.client
import io
import json
import os
import socket
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

from escpos_alert import transport
from escpos_alert.cli import main
from escpos_alert.preview import to_text
from escpos_alert.server import Server


class TransportTest(unittest.TestCase):
    def test_parse(self):
        cases = {
            "tcp://10.0.0.5": ("tcp", "10.0.0.5", 9100),
            "printer.lan:9101": ("tcp", "printer.lan", 9101),
            "tcp://[::1]:9100": ("tcp", "::1", 9100),
            "com3": ("com", "COM3", 0),
            r"\\.\COM12": ("com", "COM12", 0),
            r"\\desk\Receipt Printer": ("share", r"\\desk\Receipt Printer", 0),
            "//desk/receipt": ("share", r"\\desk\receipt", 0),
            "/dev/usb/lp0": ("device", "/dev/usb/lp0", 0),
        }
        for target, expected in cases.items():
            self.assertEqual(transport.parse(target), expected)
        for bad in ("", "tcp://", "host:port", "host:99999", "C:\\x", r"\\.\PhysicalDrive0", "http://x"):
            with self.assertRaises(transport.TransportError, msg=bad):
                transport.parse(bad)

    def test_tcp(self):
        received = []
        with socket.create_server(("127.0.0.1", 0)) as listener:
            def accept():
                conn, _ = listener.accept()
                with conn, conn.makefile("rb") as stream:
                    received.append(stream.read())
            thread = threading.Thread(target=accept)
            thread.start()
            transport.send(f"127.0.0.1:{listener.getsockname()[1]}", b"\x1b@hello")
            thread.join(5)
        self.assertEqual(received, [b"\x1b@hello"])

    @unittest.skipUnless(sys.platform == "win32", "Windows only")
    def test_windows_write(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder, "out.bin")
            path.touch()
            transport._send_windows(str(path), b"\x1b@data\x1a\n", None)
            self.assertEqual(path.read_bytes(), b"\x1b@data\x1a\n")
        with self.assertRaises(transport.TransportError):
            transport.send("COM250", b"x")

    @unittest.skipIf(sys.platform == "win32", "needs a pseudo-terminal")
    def test_serial_device(self):
        import pty
        master, slave = pty.openpty()
        try:
            with mock.patch.object(transport, "parse", return_value=("device", os.ttyname(slave), 0)):
                transport.send("tty", b"\x1b@a\n", baud=19200)
            self.assertEqual(os.read(master, 100), b"\x1b@a\n")
        finally:
            os.close(master)
            os.close(slave)


class ServerTest(unittest.TestCase):
    def setUp(self):
        self.printed = []
        self.server = Server(("127.0.0.1", 0), output=self.printed.append, codepage="cp437",
                             token="t0ken", github_secret="s3cret")
        threading.Thread(target=self.server.serve_forever, args=(0.02,), daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)

    def post(self, path, body, **headers):
        headers = {"Authorization": "Bearer t0ken"} | {k.replace("_", "-"): v for k, v in headers.items()}
        conn = http.client.HTTPConnection(*self.server.server_address, timeout=5)
        with contextlib.closing(conn):
            conn.request("POST", path, body, headers)
            return conn.getresponse().status

    def test_alert(self):
        self.assertEqual(self.post("/alert", b'{"title": "Hi"}'), 200)
        self.assertIn("Hi", to_text(self.printed[0]))

    def test_rejections(self):
        self.assertEqual(self.post("/alert", b"{}", Authorization="Bearer no"), 401)
        self.assertEqual(self.post("/alert", b"{}", Origin="https://evil.example"), 403)
        self.assertEqual(self.post("/nope", b"{}"), 404)
        self.assertEqual(self.post("/alert", b"{"), 400)
        self.assertEqual(self.post("/alert", b"[" * 200_000), 400)
        self.assertEqual(self.post("/text", b"\xff"), 400)
        self.assertEqual(self.post("/alert", b"", Content_Length="99999999"), 413)
        self.assertEqual(self.printed, [])

    def test_github_signature(self):
        run = {"name": "CI", "conclusion": "failure"}
        body = json.dumps({"action": "completed", "workflow_run": run}).encode()
        signature = "sha256=" + hmac.new(b"s3cret", body, hashlib.sha256).hexdigest()
        event = {"X_GitHub_Event": "workflow_run"}
        self.assertEqual(self.post("/github", body, **event), 401)
        self.assertEqual(self.post("/github", body, X_Hub_Signature_256=signature, **event), 200)
        self.assertEqual(self.post("/github", body, X_Hub_Signature_256=signature,
                                   X_GitHub_Event="ping"), 202)
        self.assertEqual(len(self.printed), 1)

    def test_printer_failure(self):
        self.server.output = mock.Mock(side_effect=transport.TransportError("offline"))
        with self.assertLogs("escpos_alert", "ERROR"):
            self.assertEqual(self.post("/text", b"hello"), 502)

    def test_public_bind_needs_token(self):
        with self.assertRaises(ValueError):
            Server(("0.0.0.0", 0), output=print, codepage="cp437")


class CliTest(unittest.TestCase):
    def run_cli(self, *args, env=None):
        out, err = io.StringIO(), io.StringIO()
        with (mock.patch.dict(os.environ, env or {}),
              contextlib.redirect_stdout(out), contextlib.redirect_stderr(err)):
            code = main(list(args))
        return code, out.getvalue(), err.getvalue()

    def test_dry_run(self):
        code, out, _ = self.run_cli("print", "-m", "hello", env={"ESCPOS_ALERT_DRY_RUN": "1"})
        self.assertEqual((code, out), (0, "hello\n"))

    def test_title_makes_alert(self):
        _, out, _ = self.run_cli("print", "--dry-run", "-m", "body", "-t", "T", "--timestamp", "noon")
        self.assertEqual(out, " " * 14 + "INFO\n\nT\nnoon\n" + "-" * 32 + "\nbody\n")

    def test_errors(self):
        code, _, err = self.run_cli("print", "--printer", "http://x", "-m", "a")
        self.assertEqual(code, 1)
        self.assertIn("invalid printer address", err)
        self.assertEqual(self.run_cli("print", "--dry-run", "missing.txt")[0], 1)


if __name__ == "__main__":
    unittest.main()
