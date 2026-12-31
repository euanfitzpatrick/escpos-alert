import os
import re
import select
import socket
import stat
import sys
import time
from urllib.parse import urlsplit

TIMEOUT = 5.0
COM_PORT = re.compile(r"^(?:\\\\\.\\)?(COM\d+):?$", re.IGNORECASE)
SHARE = re.compile(r"^[\\/]{2}[^\\/.?][^\\/]*[\\/][^\\/]+$")


class TransportError(RuntimeError):
    pass


def parse(target: str) -> tuple[str, str, int]:
    """Return (kind, address, port) for a printer address."""
    if match := COM_PORT.match(target):
        return "com", match[1].upper(), 0
    if SHARE.match(target):
        return "share", target.replace("/", "\\"), 0
    if target.startswith("/dev/"):
        return "device", target, 0
    if "\\" not in target and "/" not in target.removeprefix("tcp://"):
        try:
            url = urlsplit(target if target.startswith("tcp://") else f"tcp://{target}")
            port = 9100 if url.port is None else url.port
        except ValueError as exc:
            raise TransportError(f"invalid printer address '{target}': {exc}") from exc
        if url.hostname:
            return "tcp", url.hostname, port
    raise TransportError(
        f"invalid printer address '{target}': expected tcp://host[:port], COMn, "
        r"\\server\share or /dev/..."
    )


def send(target: str, data: bytes, *, baud: int = 9600) -> None:
    kind, address, port = parse(target)
    try:
        if kind == "tcp":
            _send_tcp(address, port, data)
        elif kind == "device":
            _send_device(address, data, baud)
        elif sys.platform == "win32":
            _send_windows(address, data, baud if kind == "com" else None)
        else:
            raise TransportError(f"{target} is only available on Windows")
    except OSError as exc:
        raise TransportError(f"cannot print to {target}: {exc.strerror or exc}") from exc


def _send_tcp(host: str, port: int, data: bytes) -> None:
    with socket.create_connection((host, port), timeout=TIMEOUT) as conn:
        conn.sendall(data)
        # Closing with unread status bytes sends RST, and some print servers
        # then discard the job. Half-close and drain first.
        conn.shutdown(socket.SHUT_WR)
        conn.settimeout(1.0)
        deadline = time.monotonic() + 1.0
        try:
            while time.monotonic() < deadline and conn.recv(256):
                pass
        except OSError:
            pass


def _send_device(path: str, data: bytes, baud: int) -> None:
    if sys.platform == "win32":
        raise TransportError(f"{path} is not available on Windows")
    import termios
    import tty

    fd = os.open(path, os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK)
    try:
        if not stat.S_ISCHR(os.fstat(fd).st_mode):
            raise TransportError(f"{path} is not a character device")
        serial = os.isatty(fd)
        if serial:
            speed = getattr(termios, f"B{baud}", None)
            if speed is None:
                raise TransportError(f"unsupported baud rate {baud}")
            tty.setraw(fd)
            attrs = termios.tcgetattr(fd)
            attrs[2] |= termios.CLOCAL
            attrs[4] = attrs[5] = speed
            termios.tcsetattr(fd, termios.TCSANOW, attrs)
        while data:
            if not select.select([], [fd], [], TIMEOUT)[1]:
                raise TransportError(f"{path} timed out, check paper and power")
            try:
                data = data[os.write(fd, data):]
            except BlockingIOError:
                continue
        if serial:
            termios.tcdrain(fd)
    finally:
        os.close(fd)


def _send_windows(name: str, data: bytes, baud: int | None) -> None:
    import ctypes
    from ctypes import wintypes

    class DCB(ctypes.Structure):
        _fields_ = [
            ("DCBlength", wintypes.DWORD), ("BaudRate", wintypes.DWORD),
            ("flags", wintypes.DWORD), ("wReserved", wintypes.WORD),
            ("XonLim", wintypes.WORD), ("XoffLim", wintypes.WORD),
            ("ByteSize", wintypes.BYTE), ("Parity", wintypes.BYTE),
            ("StopBits", wintypes.BYTE), ("chars", ctypes.c_char * 5),
            ("wReserved1", wintypes.WORD),
        ]

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.CreateFileW.argtypes = (
        wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, wintypes.LPVOID,
        wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE,
    )
    kernel32.CreateFileW.restype = wintypes.HANDLE
    kernel32.CloseHandle.argtypes = (wintypes.HANDLE,)
    kernel32.GetCommState.argtypes = (wintypes.HANDLE, ctypes.POINTER(DCB))
    kernel32.SetCommState.argtypes = (wintypes.HANDLE, ctypes.POINTER(DCB))
    kernel32.BuildCommDCBW.argtypes = (wintypes.LPCWSTR, ctypes.POINTER(DCB))
    kernel32.SetCommTimeouts.argtypes = (wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD * 5))
    kernel32.WriteFile.argtypes = (
        wintypes.HANDLE, ctypes.c_char_p, wintypes.DWORD,
        ctypes.POINTER(wintypes.DWORD), wintypes.LPVOID,
    )

    def check(result: int) -> None:
        if not result:
            raise ctypes.WinError(ctypes.get_last_error())

    generic_read, generic_write, open_existing = 0x80000000, 0x40000000, 3
    serial = baud is not None
    # COM10 and above only open through the \\.\ device namespace.
    path = rf"\\.\{name}" if serial else name
    access = generic_write | (generic_read if serial else 0)
    handle = kernel32.CreateFileW(path, access, 0, None, open_existing, 0, None)
    if handle == wintypes.HANDLE(-1).value:
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        if serial:
            dcb = DCB(DCBlength=ctypes.sizeof(DCB))
            check(kernel32.GetCommState(handle, ctypes.byref(dcb)))
            settings = f"baud={baud} parity=N data=8 stop=1 xon=off odsr=off octs=off dtr=on rts=on"
            check(kernel32.BuildCommDCBW(settings, ctypes.byref(dcb)))
            check(kernel32.SetCommState(handle, ctypes.byref(dcb)))
            allowed = int(TIMEOUT * 1000 + len(data) * 10_000 / baud)
            timeouts = (wintypes.DWORD * 5)(0, 0, 0, 0, allowed)
            check(kernel32.SetCommTimeouts(handle, ctypes.byref(timeouts)))
        written = wintypes.DWORD()
        while data:
            check(kernel32.WriteFile(handle, data, len(data), ctypes.byref(written), None))
            if not written.value:
                raise TransportError(f"{name} timed out, check paper and power")
            data = data[written.value:]
    finally:
        kernel32.CloseHandle(handle)
