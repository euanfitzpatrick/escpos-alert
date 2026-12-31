<div align="center">

# ESC/POS Alerts

Print alerts, Markdown and webhooks on 58mm ESC/POS thermal printers.

[![CI](https://img.shields.io/github/actions/workflow/status/euanfitzpatrick/escpos-alert/ci.yml?branch=main&label=CI)](https://github.com/euanfitzpatrick/escpos-alert/actions/workflows/ci.yml)
[![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-3776AB)](pyproject.toml)
[![Licence: MIT](https://img.shields.io/badge/licence-MIT-green)](LICENSE)
[![Runtime dependencies: none](https://img.shields.io/badge/runtime_dependencies-none-lightgrey)](pyproject.toml)

<img src="docs/hero.png" alt="Three receipts: a critical disk space alert, a Zabbix problem and a failed GitHub Actions run" width="860">

</div>

## Overview

`escpos-alert` is a command line tool and webhook server. It lays out text, Markdown and JSON at
32 columns and sends the result to a receipt printer over the network, a serial port, USB or a
Windows printer share.

- Templates for generic alerts, Zabbix problems and recoveries, GitHub Actions runs and Markdown
- Dry-run mode that shows the printed layout in the terminal, with optional PNG output
- QR codes drawn by the printer
- Bearer token and GitHub signature checks on webhooks
- Standard library only for printing and serving; Pillow and segno are needed only for PNG previews

## Quick start

Requires Python 3.11 or later. No printer is needed to try it.

```sh
git clone https://github.com/euanfitzpatrick/escpos-alert.git
cd escpos-alert
pip install ".[png]"
escpos-alert print examples/alert.json --dry-run
```

```
+----------------------------------+
|             CRITICAL             |
|                                  |
| Disk space low on nas-01         |
| 14 Mar 2026 09:26:53             |
| Source: backup-monitor           |
| -------------------------------- |
| /volume1 is 94% full.            |
| Estimated time to full: 6 hours. |
|                                  |
|           +----------+           |
|           |          |           |
|           | QR  CODE |           |
|           |          |           |
|           +----------+           |
+----------------------------------+
```

The border is added here to show the paper edge. The QR code is a placeholder in text output and is
drawn in full on paper and in PNG previews.

Print the same alert, then start the webhook server:

```sh
escpos-alert print examples/alert.json --printer tcp://192.168.1.50
escpos-alert serve --printer tcp://192.168.1.50
```

Use `pip install .` to leave out the PNG preview packages.

## Reference

### Printer addresses

| Connection | Address |
| --- | --- |
| Network | `tcp://192.168.1.50` (port 9100) or `tcp://192.168.1.50:9101` |
| Windows serial or Bluetooth | `COM3` |
| Windows printer share | `\\localhost\Receipt` |
| Linux USB | `/dev/usb/lp0` |
| Linux serial | `/dev/ttyUSB0` |

- A USB printer on Windows must be shared first: Printer properties, Sharing. Use the share name.
- Serial ports use 8 data bits, no parity and one stop bit. Set the speed with `--baud`.
- On Linux, add your user to the `lp` group for USB or `dialout` for serial.

### Input formats

`print` reads a file, stdin (`-`, the default) or `--message`.

| `--format` | Input | Chosen automatically for |
| --- | --- | --- |
| `text` | Plain text | Stdin, `--message` and other files |
| `markdown` | Markdown | `.md`, `.markdown` |
| `json` | Generic alert | `.json` |
| `zabbix` | Zabbix payload | Never |
| `github` | `workflow_run` payload | Never |

### Print options

Text becomes an alert when any of `--title`, `--severity`, `--timestamp` or `--qr` is given.

| Flag | Purpose |
| --- | --- |
| `-m`, `--message` | Text to print instead of a file |
| `-f`, `--format` | Input format, `auto` by default |
| `-t`, `--title` | Alert title |
| `-s`, `--severity` | Alert severity |
| `--timestamp` | Alert time, now by default |
| `--qr` | QR code content |

### Configuration

Flags override environment variables. The last five apply to `serve` only.

| Flag | Variable | Default | Purpose |
| --- | --- | --- | --- |
| `--printer` | `ESCPOS_ALERT_PRINTER` | none | Printer address, required unless `--dry-run` is set |
| `--baud` | `ESCPOS_ALERT_BAUD` | `9600` | Serial speed |
| `--codepage` | `ESCPOS_ALERT_CODEPAGE` | `cp437` | Printer character set |
| `--feed` | `ESCPOS_ALERT_FEED` | `4` | Blank lines after the receipt |
| `--max-lines` | `ESCPOS_ALERT_MAX_LINES` | `120` | Truncate longer receipts, `0` for no limit |
| `--cut` | `ESCPOS_ALERT_CUT` | `false` | Cut the paper after printing |
| `--dry-run` | `ESCPOS_ALERT_DRY_RUN` | `false` | Write to stdout instead of printing |
| `--png` | `ESCPOS_ALERT_PNG` | none | Also save a PNG preview to this path |
| `--host` | `ESCPOS_ALERT_HOST` | `127.0.0.1` | Listen address |
| `--port` | `ESCPOS_ALERT_PORT` | `8058` | Listen port |
| `--token` | `ESCPOS_ALERT_TOKEN` | none | Bearer token, required beyond localhost |
| `--github-secret` | `ESCPOS_ALERT_GITHUB_SECRET` | none | GitHub webhook secret |
| `--github-all` | `ESCPOS_ALERT_GITHUB_ALL` | `false` | Print every completed run, not only failures |

Supported code pages: `cp437`, `cp850`, `cp852`, `cp858`, `cp860`, `cp863`, `cp865`, `cp866`,
`cp1252`.

### Endpoints

| Endpoint | Body | Authentication |
| --- | --- | --- |
| `POST /alert` | Generic JSON alert | Token |
| `POST /zabbix` | Zabbix JSON | Token |
| `POST /github` | GitHub `workflow_run` webhook | Signature if a secret is set, otherwise token |
| `POST /markdown` | Markdown | Token |
| `POST /text` | Plain text | Token |
| `GET /healthz` | None | None |

Token checks apply only when a token is set. `/healthz` does not check the printer.

| Status | Meaning |
| --- | --- |
| 200 | Data sent to the printer |
| 202 | Event ignored, such as a successful run without `--github-all` |
| 400 | Payload cannot be rendered |
| 401 | Missing or invalid token or signature |
| 403 | Request came from a browser |
| 413 | Body over 1 MiB |
| 502 | Printer unavailable |

### Rendered templates

| Zabbix recovery | Markdown |
| --- | --- |
| <img src="docs/zabbix-recovery.png" alt="Zabbix recovery receipt" width="320"> | <img src="docs/markdown.png" alt="Markdown receipt" width="320"> |

Sources: [`examples/zabbix.json`](examples/zabbix.json) and [`examples/notes.md`](examples/notes.md).

## Architecture

```mermaid
flowchart LR
    CLI["print: file, stdin, message"] --> T
    HTTP["serve: webhooks"] --> A["Token or signature check"] --> T
    T["Templates and Markdown"] --> R["Receipt: 32-column lines and QR codes"]
    R --> E["ESC/POS encoder"]
    R --> P["Text and PNG preview"]
    E --> N["TCP"]
    E --> S["Serial or USB device"]
    E --> W["Windows printer share"]
```

Wrapping, alignment and character replacement happen once, in the receipt model. The encoder and
the previews use the same lines, so a dry run matches the printed layout.

## Usage

### Command line

```sh
escpos-alert print -m "Backup finished" --dry-run
df -h | escpos-alert print --printer tcp://192.168.1.50
escpos-alert print -t "Backup failed" -s critical -m "Exit code 2" --qr https://example.com/run/7
escpos-alert print examples/notes.md --dry-run --png notes.png
escpos-alert print examples/zabbix.json --format zabbix
```

Commands without `--printer` or `--dry-run` expect `ESCPOS_ALERT_PRINTER` to be set.

### Webhook server

The server listens on `127.0.0.1:8058`. To accept requests from other machines, set a token:

```sh
export ESCPOS_ALERT_TOKEN="$(openssl rand -hex 32)"
escpos-alert serve --printer tcp://192.168.1.50 --host 0.0.0.0
```

### Generic alert

```sh
curl http://127.0.0.1:8058/alert \
  -H "Authorization: Bearer $ESCPOS_ALERT_TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"severity": "warning", "title": "UPS on battery", "body": "Load 41%", "qr": "https://example.com/ups"}'
```

`title` or `body` is required. `severity`, `source`, `timestamp` (ISO 8601 or Unix time) and `qr`
are optional. The `Authorization` header is only needed when a token is set.

### Markdown

```sh
curl http://127.0.0.1:8058/markdown \
  -H "Authorization: Bearer $ESCPOS_ALERT_TOKEN" \
  -H "Content-Type: text/markdown" \
  --data-binary @examples/notes.md
```

Headings, lists, quotes, code blocks and rules are laid out for the paper. Bold and italic markers
inside a paragraph are removed. Tables are not supported.

### Zabbix

```sh
curl http://127.0.0.1:8058/zabbix \
  -H "Authorization: Bearer $ESCPOS_ALERT_TOKEN" \
  -H "Content-Type: application/json" \
  -d @examples/zabbix.json
```

Create a media type of type Webhook, paste in `examples/zabbix-media-type.js`, and set:

| Parameter | Value |
| --- | --- |
| `endpoint` | `http://192.168.1.20:8058/zabbix` |
| `token` | The server token |
| `status` | `{EVENT.VALUE}` |
| `name` | `{EVENT.NAME}` |
| `host` | `{HOST.NAME}` |
| `severity` | `{EVENT.SEVERITY}` |
| `time` | `{EVENT.DATE} {EVENT.TIME}` |
| `recovery_time` | `{EVENT.RECOVERY.DATE} {EVENT.RECOVERY.TIME}` |
| `duration` | `{EVENT.DURATION}` |
| `opdata` | `{EVENT.OPDATA}` |
| `event_id` | `{EVENT.ID}` |
| `url` | `https://zabbix.example.com/tr_events.php?triggerid={TRIGGER.ID}&eventid={EVENT.ID}` |

Add problem and recovery message templates to the media type, then use it in a trigger action.

### GitHub Actions

Add a repository webhook with the payload URL `https://your-host/github`, content type
`application/json`, a secret, and only the "Workflow runs" event. Start the server with the same
secret in `ESCPOS_ALERT_GITHUB_SECRET`. GitHub requests are then checked by signature instead of
by token.

Only failed runs are printed. Use `--github-all` to print every completed run.

```sh
body=examples/github.json
signature=$(openssl dgst -sha256 -hmac "$ESCPOS_ALERT_GITHUB_SECRET" "$body" | sed 's/.* //')
curl http://127.0.0.1:8058/github \
  -H "X-GitHub-Event: workflow_run" \
  -H "X-Hub-Signature-256: sha256=$signature" \
  -H "Content-Type: application/json" \
  --data-binary @"$body"
```

## Limitations and security

- Traffic is plain HTTP. Use a TLS reverse proxy on untrusted networks.
- Prefer environment variables for the token and secret, as flags are visible in process listings.
- Control characters are removed from input, so a payload cannot send printer commands.
- Jobs are not queued or retried. A 200 response does not confirm that paper came out.
- The layout is fixed at 32 columns.
- The printer must support the native QR command (`GS ( k`). Data over 213 bytes prints as text.
- Characters the code page lacks are replaced with a close equivalent or `?`. If accented letters or
  the pound sign print incorrectly, try another `--codepage`.
- Most 58mm printers have no cutter, so `--cut` is off by default.
- Serial, USB and printer share output has not been verified on physical printers.

## Contributing

Open an issue before starting a large change. For printer problems, include the model, connection
type and code page. Run the tests before opening a pull request:

```sh
pip install -e ".[png]"
python -m unittest discover tests
```

CI runs them on Linux and Windows with Python 3.11 and 3.14.

## Licence

Released under the [MIT Licence](LICENSE).

---

<div align="center">

[Issues](https://github.com/euanfitzpatrick/escpos-alert/issues) | [CI](https://github.com/euanfitzpatrick/escpos-alert/actions/workflows/ci.yml) | [Licence](LICENSE)

</div>
