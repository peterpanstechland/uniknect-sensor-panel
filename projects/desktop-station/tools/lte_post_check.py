"""Send anonymous diagnostic JSON using EC200U's own HTTP client over LTE.

This is an HTTP echo smoke test, not a production telemetry/authentication client.
It has no option for uploading GPS coordinates, credentials, or user files.
"""
import argparse
import csv
import json
from pathlib import Path
import secrets
import time

import serial
from upload_audio import Files

URL = b"http://httpbin.org/post"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", required=True)
    parser.add_argument("--count", type=int, default=3)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    if not 1 <= args.count <= 10:
        parser.error("count must be 1..10")
    results = []
    with serial.Serial(args.port, 115200, timeout=.2, write_timeout=5, exclusive=True) as port:
        files = Files(port)

        def config(name):
            files.send('AT+QHTTPCFG="%s"' % name)
            values = []
            received = False
            deadline = time.monotonic()+5
            while time.monotonic()<deadline:
                line = port.readline().decode("utf-8", errors="strict").strip()
                if line == "OK":
                    # Empty custom-header lists are reported as just OK.
                    if not received and name != "header":
                        raise RuntimeError("Missing HTTP configuration response")
                    return values
                if line.startswith("+QHTTPCFG:"):
                    fields = next(csv.reader([line.split(":", 1)[1].strip()], skipinitialspace=True))
                    if fields[0] != name:
                        raise RuntimeError("Unexpected HTTP configuration response")
                    received = True
                    values.extend(fields[1:])
                elif line == "ERROR" or line.startswith("+CME ERROR:"):
                    raise RuntimeError("HTTP configuration query failed")
            raise TimeoutError("HTTP configuration query timed out")

        # Never echo an existing authenticated profile to an unrelated server.
        if any(value.strip() not in ("", ":") for value in config("auth")):
            raise RuntimeError("HTTP authentication is configured; anonymous echo test refused")
        if any(value.strip() for value in config("header")):
            raise RuntimeError("Custom HTTP headers are configured; anonymous echo test refused")
        flags = {"requestheader": 0, "responseheader": 0, "rspout/auto": 0, "contenttype": 4}
        previous = {name: int(config(name)[0]) for name in flags}
        changed = []
        input_pending = False
        try:
            for name, value in flags.items():
                if previous[name] != value:
                    files.command('AT+QHTTPCFG="%s",%d' % (name, value))
                    changed.append(name)
            for sequence in range(1, args.count+1):
                payload = dict(demo=True, source="EC200U", purpose="4g-uplink-test",
                               sequence=sequence, nonce=secrets.token_hex(8))
                body = json.dumps(payload, separators=(",", ":")).encode()
                input_pending = True
                files.send("AT+QHTTPURL=%d,10" % len(URL))
                files.expect(b"CONNECT")
                if port.write(URL) != len(URL):
                    raise IOError("Short URL write")
                input_pending = False
                files.expect(b"OK")
                started = time.monotonic()
                input_pending = True
                files.send("AT+QHTTPPOST=%d,10,45" % len(body))
                files.expect(b"CONNECT")
                if port.write(body) != len(body):
                    raise IOError("Short body write")
                input_pending = False
                files.expect(b"OK")
                fields = [int(v.strip()) for v in files.expect(b"+QHTTPPOST:", 50).split(b":")[1].split(b",")]
                if len(fields) != 3 or fields[:2] != [0, 200] or not 0 < fields[2] <= 8192:
                    raise RuntimeError("HTTP echo failed: " + str(fields))
                files.send("AT+QHTTPREAD=15")
                files.expect(b"CONNECT")
                response = files.exact(fields[2])
                files.expect(b"OK")
                files.expect(b"+QHTTPREAD: 0")
                echoed = json.loads(response)
                if echoed.get("json") != payload:
                    raise RuntimeError("Echo payload did not match")
                record = dict(sequence=sequence, http_status=200, payload_bytes=len(body),
                              response_bytes=len(response), echo_matches=True,
                              seconds=round(time.monotonic()-started, 2),
                              via="EC200U internal HTTP client / LTE", tls=False)
                results.append(record)
                print(json.dumps(record), flush=True)
                if sequence < args.count:
                    time.sleep(3)
        finally:
            if input_pending:
                time.sleep(11)  # Allow the bounded data-input mode to expire.
            errors = []
            for name in reversed(changed):
                try:
                    files.command('AT+QHTTPCFG="%s",%d' % (name, previous[name]))
                    if int(config(name)[0]) != previous[name]:
                        raise RuntimeError("Readback mismatch")
                except Exception:
                    errors.append(name)
            if errors:
                raise RuntimeError("HTTP configuration restore failed: " + ",".join(errors))
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(results, indent=2)+"\n")


if __name__ == "__main__":
    main()
