import argparse
import logging
import os
import sys
import threading
from collections.abc import Callable
from pathlib import Path

from . import __version__, templates, transport
from .escpos import CODEPAGES, encode
from .preview import PreviewError, to_png, to_text
from .receipt import Receipt
from .server import Server

PREFIX = "ESCPOS_ALERT_"
FORMATS = ("auto", "text", "markdown", "json", "zabbix", "github")


def env(name: str, default: str = "") -> str:
    return os.environ.get(PREFIX + name) or default


def env_flag(name: str) -> bool:
    value = env(name).lower()
    if value not in {"", "0", "1", "true", "false", "yes", "no", "on", "off"}:
        raise ValueError(f"{PREFIX}{name} must be true or false")
    return value in {"1", "true", "yes", "on"}


def bounded(low: int, high: int) -> Callable[[str], int]:
    def number(value: str) -> int:
        result = int(value)
        if not low <= result <= high:
            raise argparse.ArgumentTypeError(f"must be between {low} and {high}")
        return result
    return number


def build_parser() -> argparse.ArgumentParser:
    common = argparse.ArgumentParser(add_help=False)
    group = common.add_argument_group("printer options")
    toggle = argparse.BooleanOptionalAction
    group.add_argument("--printer", default=env("PRINTER"), metavar="ADDRESS",
                       help=r"tcp://host[:port], COMn, \\server\share or /dev/...")
    group.add_argument("--baud", type=bounded(1, 4_000_000), default=env("BAUD", "9600"),
                       help="serial speed (default: 9600)")
    group.add_argument("--codepage", choices=CODEPAGES, default=env("CODEPAGE", "cp437"),
                       help="printer character set (default: cp437)")
    group.add_argument("--feed", type=bounded(0, 255), default=env("FEED", "4"),
                       help="blank lines after the receipt (default: 4)")
    group.add_argument("--max-lines", type=bounded(0, 10_000), default=env("MAX_LINES", "120"),
                       help="truncate longer receipts, 0 for no limit (default: 120)")
    group.add_argument("--cut", action=toggle, default=env_flag("CUT"),
                       help="cut the paper after printing")
    group.add_argument("--dry-run", action=toggle, default=env_flag("DRY_RUN"),
                       help="write the receipt to stdout instead of printing")
    group.add_argument("--png", default=env("PNG"), metavar="PATH",
                       help="also save a PNG preview")

    parser = argparse.ArgumentParser(
        prog="escpos-alert",
        description="Print alerts, Markdown and webhooks on 58mm ESC/POS printers.",
        epilog=f"Printer and server options can also be set as {PREFIX}* variables.",
    )
    parser.add_argument("--version", action="version", version=__version__)
    commands = parser.add_subparsers(dest="command", required=True)

    show = commands.add_parser("print", parents=[common], help="print a file, stdin or message")
    show.add_argument("file", nargs="?", default="-", help="input file, or - for stdin")
    show.add_argument("-m", "--message", help="text to print instead of a file")
    show.add_argument("-f", "--format", choices=FORMATS, default="auto",
                      help="input format (default: from the file extension, else text)")
    show.add_argument("-t", "--title", help="alert title, for text input")
    show.add_argument("-s", "--severity", help="alert severity, for text input")
    show.add_argument("--timestamp", help="alert time, for text input (default: now)")
    show.add_argument("--qr", metavar="DATA", help="QR code content, for text input")

    serve = commands.add_parser("serve", parents=[common], help="run the webhook server")
    serve.add_argument("--host", default=env("HOST", "127.0.0.1"),
                       help="listen address (default: 127.0.0.1)")
    serve.add_argument("--port", type=bounded(0, 65535), default=env("PORT", "8058"),
                       help="listen port (default: 8058)")
    serve.add_argument("--token", default=env("TOKEN"),
                       help="bearer token, required unless listening on localhost")
    serve.add_argument("--github-secret", default=env("GITHUB_SECRET"),
                       help="GitHub webhook secret")
    serve.add_argument("--github-all", action=toggle, default=env_flag("GITHUB_ALL"),
                       help="print every completed workflow, not only failures")
    return parser


def make_output(args: argparse.Namespace) -> Callable[[Receipt], None]:
    lock = threading.Lock()

    def output(receipt: Receipt) -> None:
        receipt.truncate(args.max_lines)
        with lock:
            if args.dry_run:
                ansi = sys.stdout.isatty() and "NO_COLOR" not in os.environ
                sys.stdout.write(to_text(receipt, ansi=ansi))
                sys.stdout.flush()
            else:
                data = encode(receipt, feed=args.feed, cut=args.cut)
                transport.send(args.printer, data, baud=args.baud)
            if args.png:
                to_png(receipt, args.png, feed=args.feed)
    return output


def read_input(args: argparse.Namespace) -> str:
    if args.message is not None:
        return args.message
    raw = sys.stdin.buffer.read() if args.file == "-" else Path(args.file).read_bytes()
    # utf-8-sig: Windows PowerShell adds a byte order mark when piping or saving.
    return raw.decode("utf-8-sig", "replace")


def render(args: argparse.Namespace) -> Receipt:
    source = read_input(args)
    kind = args.format
    if kind == "auto":
        suffix = "" if args.message is not None else Path(args.file).suffix.lower()
        kind = {".md": "markdown", ".markdown": "markdown", ".json": "json"}.get(suffix, "text")

    receipt = Receipt(args.codepage)
    details = {"title": args.title, "severity": args.severity,
               "timestamp": args.timestamp, "qr": args.qr}
    if any(details.values()):
        if kind != "text":
            raise templates.PayloadError(
                "--title, --severity, --timestamp and --qr only apply to text input")
        templates.alert({**details, "body": source.strip("\r\n")}, receipt)
        return receipt
    if not source.strip():
        raise templates.PayloadError("input is empty")
    if kind == "text":
        templates.plain(source, receipt)
    elif kind == "markdown":
        templates.markdown(source, receipt)
    else:
        data = templates.parse_json(source)
        template = {"json": templates.alert, "zabbix": templates.zabbix,
                    "github": templates.github}[kind]
        if template(data, receipt) is False:
            raise templates.PayloadError("not a completed workflow_run event")
    return receipt


def serve(args: argparse.Namespace) -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    server = Server(
        (args.host, args.port), output=make_output(args), codepage=args.codepage,
        token=args.token, github_secret=args.github_secret, github_all=args.github_all,
    )
    with server:
        logging.info("listening on %s:%d", *server.server_address[:2])
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="replace")
    try:
        parser = build_parser()
        args = parser.parse_args(argv)
        if args.codepage not in CODEPAGES:
            parser.error(f"unknown codepage '{args.codepage}'")
        if not args.dry_run:
            if not args.printer:
                parser.error(f"set --printer or {PREFIX}PRINTER, or use --dry-run")
            transport.parse(args.printer)
        if args.command == "serve":
            serve(args)
        else:
            make_output(args)(render(args))
    except (OSError, ValueError, transport.TransportError, PreviewError) as exc:
        print(f"escpos-alert: {exc}", file=sys.stderr)
        return 1
    return 0
