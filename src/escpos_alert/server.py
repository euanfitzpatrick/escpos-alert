import hashlib
import hmac
import ipaddress
import json
import logging
from collections.abc import Callable
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from . import templates
from .preview import PreviewError
from .receipt import Receipt
from .transport import TransportError

MAX_BODY = 1024 * 1024
log = logging.getLogger("escpos_alert")


def is_loopback(host: str) -> bool:
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return host == "localhost"


class Server(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, address: tuple[str, int], *, output: Callable[[Receipt], None],
                 codepage: str, token: str = "", github_secret: str = "",
                 github_all: bool = False) -> None:
        if not token and not is_loopback(address[0]):
            raise ValueError("a token is required when listening beyond localhost")
        self.output = output
        self.codepage = codepage
        self.token = token
        self.github_secret = github_secret
        self.github_all = github_all
        super().__init__(address, Handler)


class Handler(BaseHTTPRequestHandler):
    server: Server
    server_version = "escpos-alert"
    sys_version = ""
    timeout = 10
    routes = ("/alert", "/zabbix", "/github", "/markdown", "/text")

    def log_message(self, format: str, *args: object) -> None:
        log.info("%s %s", self.client_address[0], format % args)

    def reply(self, status: int, message: str) -> None:
        body = json.dumps({"status": message}).encode() + b"\n"
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:
        if self.path == "/healthz":
            self.reply(200, "ok")
        else:
            self.reply(405 if self.path in self.routes else 404, "not available")

    def do_POST(self) -> None:
        # Browsers always send Origin on cross-site POSTs. Refusing it stops web
        # pages from printing through a listener on localhost.
        if self.headers.get("Origin"):
            return self.reply(403, "browser requests are not accepted")
        if self.path not in self.routes:
            return self.reply(404, "not found")
        signed = self.path == "/github" and bool(self.server.github_secret)
        if not signed and not self._token_ok():
            return self.reply(401, "invalid or missing token")
        length = self.headers.get("Content-Length", "")
        if not (length.isascii() and length.isdigit()):
            return self.reply(411, "Content-Length is required")
        if int(length) > MAX_BODY:
            return self.reply(413, "payload too large")
        try:
            body = self.rfile.read(int(length))
        except TimeoutError:
            return self.reply(408, "request timed out")
        if signed and not self._signature_ok(body):
            return self.reply(401, "invalid signature")

        receipt = Receipt(self.server.codepage)
        try:
            printable = self._render(body, receipt)
        except templates.PayloadError as exc:
            return self.reply(400, str(exc))
        if not printable:
            return self.reply(202, "ignored")
        try:
            self.server.output(receipt)
        except (TransportError, PreviewError) as exc:
            log.error("%s", exc)
            return self.reply(502, "printer unavailable")
        self.reply(200, "printed")

    def _token_ok(self) -> bool:
        expected = f"Bearer {self.server.token}".encode()
        given = self.headers.get("Authorization", "").encode("utf-8", "replace")
        return not self.server.token or hmac.compare_digest(given, expected)

    def _signature_ok(self, body: bytes) -> bool:
        digest = hmac.new(self.server.github_secret.encode(), body, hashlib.sha256)
        given = self.headers.get("X-Hub-Signature-256", "").encode("utf-8", "replace")
        return hmac.compare_digest(given, f"sha256={digest.hexdigest()}".encode())

    def _render(self, body: bytes, receipt: Receipt) -> bool:
        try:
            text = body.decode("utf-8")
        except UnicodeDecodeError:
            raise templates.PayloadError("body must be UTF-8") from None
        if self.path in ("/markdown", "/text"):
            if not text.strip():
                raise templates.PayloadError("body is empty")
            render = templates.markdown if self.path == "/markdown" else templates.plain
            render(text, receipt)
            return True
        if self.path == "/github" and self.headers.get("X-GitHub-Event") != "workflow_run":
            return False
        data = templates.parse_json(text)
        if self.path == "/github":
            return templates.github(data, receipt, every=self.server.github_all)
        render = templates.zabbix if self.path == "/zabbix" else templates.alert
        render(data, receipt)
        return True
