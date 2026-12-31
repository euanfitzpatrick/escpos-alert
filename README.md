# escpos-alert

Prints alerts on 58mm ESC/POS thermal printers. Input is plain text, Markdown or JSON from the
command line, or webhooks from GitHub Actions, Zabbix and anything else that can send JSON.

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

This is `examples/alert.json` with a border added to show the paper edge. On paper the severity is
white on black at double height, the title is bold and the QR code is real.

## Install

Requires Python 3.11 or later. Printing and the server use only the standard library.

```sh
git clone https://github.com/euanfitzpatrick/escpos-alert.git
cd escpos-alert
pip install .            # printing, text preview and server
pip install '.[png]'     # adds PNG previews (Pillow and segno)
```

## Print from the command line

```sh
escpos-alert print -m "Backup finished" --dry-run
df -h | escpos-alert print --printer tcp://192.168.1.50
escpos-alert print -t "Backup failed" -s critical -m "Exit code 2" --qr https://example.com/run/7
escpos-alert print notes.md --dry-run --png notes.png
escpos-alert print payload.json --format zabbix
```

`.md` and `.json` files are recognised by extension. Use `--format` for stdin and for Zabbix or
GitHub payloads. Text becomes an alert when a title, severity, timestamp or QR code is given.

`--dry-run` prints the same lines the printer would receive, wrapped at 32 columns, with a box in
place of the QR code. The PNG shows a scannable code.

## Printer addresses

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

## Webhook server

```sh
escpos-alert serve --printer tcp://192.168.1.50
```

The server listens on `127.0.0.1:8058`. To accept requests from other machines, set a token:

```sh
export ESCPOS_ALERT_TOKEN="$(openssl rand -hex 32)"
escpos-alert serve --printer tcp://192.168.1.50 --host 0.0.0.0
```

Traffic is plain HTTP. Put a TLS reverse proxy in front if it crosses an untrusted network.

| Endpoint | Body |
| --- | --- |
| `POST /alert` | Generic JSON alert |
| `POST /zabbix` | Zabbix JSON |
| `POST /github` | GitHub `workflow_run` webhook |
| `POST /markdown` | Markdown |
| `POST /text` | Plain text |
| `GET /healthz` | Server status, without checking the printer |

A response of 200 means the data was sent to the printer, 202 that the event was ignored, and 502
that the printer could not be reached. Jobs are not queued or retried.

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

## Configuration

Flags override environment variables.

| Flag | Variable | Default |
| --- | --- | --- |
| `--printer` | `ESCPOS_ALERT_PRINTER` | none |
| `--baud` | `ESCPOS_ALERT_BAUD` | `9600` |
| `--codepage` | `ESCPOS_ALERT_CODEPAGE` | `cp437` |
| `--feed` | `ESCPOS_ALERT_FEED` | `4` |
| `--max-lines` | `ESCPOS_ALERT_MAX_LINES` | `120` |
| `--cut` | `ESCPOS_ALERT_CUT` | `false` |
| `--dry-run` | `ESCPOS_ALERT_DRY_RUN` | `false` |
| `--png` | `ESCPOS_ALERT_PNG` | none |
| `--host` | `ESCPOS_ALERT_HOST` | `127.0.0.1` |
| `--port` | `ESCPOS_ALERT_PORT` | `8058` |
| `--token` | `ESCPOS_ALERT_TOKEN` | none |
| `--github-secret` | `ESCPOS_ALERT_GITHUB_SECRET` | none |
| `--github-all` | `ESCPOS_ALERT_GITHUB_ALL` | `false` |

Prefer variables for the token and secret, as flags are visible in process listings.

## Printer notes

- If accented letters or the pound sign print incorrectly, try another `--codepage`. Characters the
  code page lacks are replaced with a close equivalent or `?`.
- The printer must support the native QR command (`GS ( k`). Data over 213 bytes prints as text.
- Most 58mm printers have no cutter, so `--cut` is off by default.

## Tests

```sh
pip install -e .
python -m unittest discover tests
```
