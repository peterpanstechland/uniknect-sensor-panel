"""EC200U standard AT firmware GNSS, for CPython and STM32 MicroPython.

The caller must own the AT channel exclusively. No SIM or LTE attach is needed.
Coordinates returned by QGPSLOC=2 are decimal degrees in WGS84.
"""

import time


def ticks_ms():
    if hasattr(time, "ticks_ms"):
        return time.ticks_ms()
    return int(time.monotonic() * 1000)


def ticks_diff(new, old):
    if hasattr(time, "ticks_diff"):
        return time.ticks_diff(new, old)
    return new - old


class ATError(Exception):
    def __init__(self, command, response):
        self.command = command
        self.response = response
        self.code = None
        if response.startswith(("+CME ERROR:", "+CMS ERROR:")):
            try:
                self.code = int(response.split(":", 1)[1].strip())
            except ValueError:
                pass
        super().__init__("%s -> %s" % (command, response))


class ATClient:
    """Transport needs write(bytes) and read(size), with a short read timeout.

    A timeout poisons the client: a late OK must never complete the next command.
    Reopen/resynchronize the transport before creating another client.
    """

    def __init__(self, port, timeout_ms=2000):
        self.port = port
        self.timeout_ms = timeout_ms
        self.failed = False
        self.pending = b""

    def command(self, command):
        if self.failed:
            raise ATError(command, "AT channel needs resynchronization")
        if not command.startswith("AT") or "\r" in command or "\n" in command:
            raise ValueError("Expected one AT command")
        packet = (command + "\r").encode()
        started = ticks_ms()
        lines = []
        size = 0
        try:
            if self.port.write(packet) != len(packet):
                raise OSError("Short AT write")
            while ticks_diff(ticks_ms(), started) < self.timeout_ms:
                if b"\n" not in self.pending:
                    chunk = self.port.read(128)
                    if not chunk:
                        time.sleep(0.01)
                        continue
                    self.pending += chunk
                    size += len(chunk)
                    if size > 8192:
                        raise OSError("AT response too large or channel is busy")
                while b"\n" in self.pending:
                    raw, self.pending = self.pending.split(b"\n", 1)
                    line = raw.decode().strip()
                    if not line or line == command:
                        continue
                    if line == "OK":
                        return lines
                    if line == "ERROR" or line.startswith(("+CME ERROR:", "+CMS ERROR:")):
                        raise ATError(command, line)
                    lines.append(line)
            self.failed = True
            raise ATError(command, "Timeout waiting for complete AT response")
        except ATError:
            raise
        except BaseException:
            self.failed = True
            raise


def _field(lines, prefix):
    matches = [line[len(prefix):].strip() for line in lines if line.startswith(prefix)]
    if len(matches) != 1:
        raise ValueError("Expected one " + prefix + " response")
    return matches[0]


def _number(text, low, high):
    value = float(text)
    # This also rejects NaN and infinities.
    if not low <= value <= high:
        raise ValueError("Invalid numeric field: " + text)
    return value


def parse_location(line):
    """Parse exactly the 11 fields of AT+QGPSLOC=2; reject other modes."""
    value = _field([line], "+QGPSLOC:")
    fields = [part.strip() for part in value.split(",")]
    if len(fields) != 11:
        raise ValueError("Expected 11 QGPSLOC=2 fields")
    utc, lat, lon, hdop, alt, fix, course, speed, knots, date, sats = fields
    if len(utc.split(".")[0]) != 6 or not utc.replace(".", "", 1).isdigit():
        raise ValueError("Invalid UTC time")
    if int(utc[:2]) > 23 or int(utc[2:4]) > 59 or float(utc[4:]) >= 61:
        raise ValueError("Invalid UTC time")
    if len(date) != 6 or not date.isdigit():
        raise ValueError("Invalid UTC date")
    if not 1 <= int(date[:2]) <= 31 or not 1 <= int(date[2:4]) <= 12:
        raise ValueError("Invalid UTC date")
    fix = int(fix)
    satellites = int(sats)
    if fix not in (2, 3) or not 1 <= satellites <= 99:
        raise ValueError("QGPSLOC did not report a valid fix")
    return {
        "state": "fixed", "source": "GNSS", "datum": "WGS84",
        "utc": utc, "date": date,
        "latitude": _number(lat, -90, 90),
        "longitude": _number(lon, -180, 180),
        "hdop": _number(hdop, 0, 100),
        "altitude_m": _number(alt, -10000, 100000),
        "fix": fix, "satellites": satellites,
        "speed_kmh": _number(speed, 0, 10000),
    }


class GNSS:
    def __init__(self, client):
        self.client = client
        self.started_here = False
        self.nmea_original = None
        self.last_utc = None
        self.last_changed = None

    def start(self):
        state = _field(self.client.command("AT+QGPS?"), "+QGPS:")
        if state not in ("0", "1"):
            raise ValueError("Unknown GNSS state: " + state)
        if state == "0":
            try:
                self.client.command("AT+QGPS=1")
                self.started_here = True
            except ATError as err:
                if err.code != 504:  # Another channel may have started it.
                    raise

    def poll(self):
        try:
            value = _field(self.client.command("AT+QGPSLOC=2"), "+QGPSLOC:")
        except ATError as err:
            if err.code == 516:
                return {"state": "searching", "source": "GNSS", "error_code": 516}
            raise
        result = parse_location("+QGPSLOC: " + value)
        stamp = result["date"] + result["utc"]
        now = ticks_ms()
        if stamp != self.last_utc:
            self.last_utc, self.last_changed = stamp, now
        if ticks_diff(now, self.last_changed) > 10000:
            return {"state": "stale", "source": "GNSS"}
        return result

    def enable_nmea(self):
        value = _field(self.client.command('AT+QGPSCFG="nmeasrc"'), "+QGPSCFG:")
        parts = value.split(",")
        if len(parts) != 2 or parts[0] != '"nmeasrc"' or parts[1].strip() not in ("0", "1"):
            raise ValueError("Unknown nmeasrc setting")
        original = int(parts[1])
        if original == 0:
            self.client.command('AT+QGPSCFG="nmeasrc",1')
            self.nmea_original = original

    def nmea(self, sentence):
        if sentence not in ("GGA", "RMC", "GSV", "GSA"):
            raise ValueError("Unsupported diagnostic sentence")
        return self.client.command('AT+QGPSGNMEA="%s"' % sentence)

    def close(self):
        # Leave an engine started by someone else running. Restore only our edits.
        try:
            if self.nmea_original is not None:
                self.client.command('AT+QGPSCFG="nmeasrc",%d' % self.nmea_original)
                self.nmea_original = None
        finally:
            if self.started_here:
                self.client.command("AT+QGPSEND")
                self.started_here = False


def panel_rows(result):
    state = result.get("state", "error")
    if state == "fixed":
        return ["GPS %dD SAT:%02d" % (result["fix"], result["satellites"]),
                "Lat: %.5f" % result["latitude"],
                "Lon: %.5f" % result["longitude"],
                "HDOP: %.1f" % result["hdop"],
                "Alt: %.1fm" % result["altitude_m"],
                "UTC " + result["utc"].split(".")[0], "WGS84"]
    if state == "searching":
        return ["GPS searching", "No fix yet (516)", "Check J102 antenna", "Use open sky"]
    if state == "stale":
        return ["GPS data stale", "UTC not advancing", "No current position"]
    return ["GPS error", "See serial console"]
