#!/usr/bin/env python3
"""Diagnose EC200U GNSS over its dedicated USB AT port. No firmware flashing."""

import argparse
import json
import math
import os
from pathlib import Path
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from gnss import ATClient, ATError, GNSS


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--list", action="store_true", help="List serial ports, without sending commands")
    parser.add_argument("--port", help="Dedicated EC200U USB AT port; not ST-LINK or CP2105")
    parser.add_argument("--baud", type=int, default=115200)
    parser.add_argument("--duration", type=float, default=180, help="Search window in seconds")
    parser.add_argument("--interval", type=float, default=2)
    parser.add_argument("--nmea", action="store_true", help="Read GGA/GSV every 10 seconds; restore nmeasrc on exit")
    parser.add_argument("--log", type=Path, help="Local JSONL log (can contain exact location)")
    args = parser.parse_args()
    if not all(math.isfinite(v) and v > 0 for v in (args.duration, args.interval)):
        parser.error("duration and interval must be finite and positive")
    try:
        import serial
        from serial.tools import list_ports
    except ImportError:
        parser.error("Install dependencies: python -m pip install -r tools/requirements.txt")
    if args.list:
        for port in list_ports.comports():
            print(port.device, port.description, port.hwid)
        return 0
    if not args.port:
        parser.error("Specify --port (use --list first)")

    log = None
    if args.log:
        args.log.parent.mkdir(parents=True, exist_ok=True)
        log = args.log.open("a", encoding="utf-8")

    def emit(event, **data):
        row = dict(event=event, timestamp=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), **data)
        line = json.dumps(row, ensure_ascii=False)
        print(line, flush=True)
        if log:
            log.write(line + "\n")
            log.flush()

    code = 2
    try:
        kwargs = {"exclusive": True} if os.name == "posix" else {}
        with serial.Serial(args.port, args.baud, timeout=0.1, write_timeout=2, **kwargs) as port:
            port.reset_input_buffer()
            client = ATClient(port)
            client.command("AT")
            emit("module", model=client.command("AT+CGMM"), firmware=client.command("AT+CGMR"))
            gps = GNSS(client)
            try:
                emit("capability", response=client.command("AT+QGPS=?"))
                gps.start()
                emit("engine_started", started_here=gps.started_here)
                if args.nmea:
                    gps.enable_nmea()
                start = time.monotonic()
                last_nmea = -10
                while time.monotonic() - start < args.duration:
                    result = gps.poll()
                    elapsed = round(time.monotonic() - start, 1)
                    emit("position", elapsed_s=elapsed, **result)
                    if args.nmea and elapsed - last_nmea >= 10:
                        for sentence in ("GGA", "GSV"):
                            try:
                                emit("nmea", sentence=sentence, lines=gps.nmea(sentence))
                            except ATError as err:
                                emit("nmea_error", error=str(err))
                        last_nmea = elapsed
                    if result["state"] == "fixed":
                        code = 0
                        break
                    time.sleep(min(args.interval, max(0, args.duration - (time.monotonic() - start))))
                if code != 0:
                    code = 1
                    emit("no_fix", message="No valid coordinates within test window; check J102 antenna and open sky. This does not prove unsupported hardware.")
            finally:
                try:
                    gps.close()
                    emit("restored", message="Restored NMEA setting and stopped GNSS only if this test started it.")
                except (OSError, ATError, ValueError) as err:
                    code = 2
                    emit("cleanup_error", error=str(err), message="Settings were not fully restored; check AT+QGPS? and nmeasrc after resynchronizing the port.")
    except KeyboardInterrupt:
        code = 130
        emit("interrupted")
    except (OSError, ATError, ValueError) as err:
        code = 2
        emit("error", error=str(err))
    finally:
        if log:
            log.close()
    return code


if __name__ == "__main__":
    sys.exit(main())
