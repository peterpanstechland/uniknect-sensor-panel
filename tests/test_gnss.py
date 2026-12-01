import unittest
from unittest.mock import patch

from gnss import ATClient, ATError, GNSS, parse_location, panel_rows


FIX = "+QGPSLOC: 061951.000,31.84537,117.19882,0.7,62.2,3,000.00,0.0,0.0,011226,09"


class Port:
    def __init__(self, chunks):
        self.chunks = list(chunks)
        self.writes = []

    def write(self, data):
        self.writes.append(data)
        return len(data)

    def read(self, size):
        return self.chunks.pop(0) if self.chunks else b""


class Commands:
    def __init__(self, expected):
        self.expected = list(expected)

    def command(self, text):
        want, result = self.expected.pop(0)
        if want != text:
            raise AssertionError((want, text))
        if isinstance(result, Exception):
            raise result
        return result


class LocationTests(unittest.TestCase):
    def test_decimal_wgs84_and_hemispheres(self):
        value = parse_location(FIX.replace("31.84537,117.19882", "-31.84537,-117.19882"))
        self.assertAlmostEqual(value["latitude"], -31.84537)
        self.assertAlmostEqual(value["longitude"], -117.19882)
        self.assertEqual(value["satellites"], 9)
        self.assertEqual(value["datum"], "WGS84")

    def test_zero_coordinate_is_valid(self):
        self.assertEqual(parse_location(FIX.replace("31.84537,117.19882", "0,0"))["latitude"], 0)

    def test_rejects_invalid_fix_corrupt_fields_and_wrong_modes(self):
        for bad in [FIX.replace("31.84537", "nan"), FIX.replace("31.84537", "91"),
                    FIX.replace("117.19882", "inf"), FIX.replace(",3,000", ",1,000"),
                    FIX.replace("31.84537", "3150.7223N"), FIX.replace("31.84537", "3150.7223,N"),
                    FIX.replace("061951", "256199"), FIX.replace("011226", "011326"),
                    FIX.replace(",09", ",00"), FIX + ",extra"]:
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                parse_location(bad)

    def test_panel_fits_screen(self):
        for value in [parse_location(FIX), {"state": "searching"}, {"state": "error"}, {"state": "stale"}]:
            rows = panel_rows(value)
            self.assertLessEqual(len(rows), 7)
            self.assertTrue(all(len(row) <= 20 for row in rows))


class TransportTests(unittest.TestCase):
    def test_fragmented_reply_echo_and_urc(self):
        port = Port([b"AT+QGPSLOC=2\r\r\n+CEREG: 1\r\n+QGPS", b"LOC: " + FIX.split(": ")[1].encode() + b"\r\nO", b"K\r\n"])
        lines = ATClient(port).command("AT+QGPSLOC=2")
        self.assertEqual(lines[-1], FIX)
        self.assertEqual(port.writes, [b"AT+QGPSLOC=2\r"])

    def test_cme_error(self):
        with self.assertRaises(ATError) as error:
            ATClient(Port([b"\r\n+CME ERROR: 516\r\n"])).command("AT+QGPSLOC=2")
        self.assertEqual(error.exception.code, 516)

    def test_missing_ok_is_not_success_and_late_ok_cannot_leak(self):
        port = Port([(FIX + "\r\n").encode()])
        client = ATClient(port, timeout_ms=1)
        with self.assertRaises(ATError):
            client.command("AT+QGPSLOC=2")
        port.chunks.append(b"OK\r\n")
        with self.assertRaises(ATError):
            client.command("AT+QGPS?")
        self.assertEqual(len(port.writes), 1)

    def test_short_write_and_oversize_are_errors(self):
        port = Port([])
        port.write = lambda data: 1
        with self.assertRaises(OSError):
            ATClient(port).command("AT")
        with self.assertRaises(OSError):
            ATClient(Port([b"x" * 8193])).command("AT")


class LifecycleTests(unittest.TestCase):
    def test_own_start_and_restore_nmea(self):
        commands = Commands([
            ("AT+QGPS?", ["+QGPS: 0"]), ("AT+QGPS=1", []),
            ('AT+QGPSCFG="nmeasrc"', ['+QGPSCFG: "nmeasrc",0']),
            ('AT+QGPSCFG="nmeasrc",1', []),
            ('AT+QGPSCFG="nmeasrc",0', []), ("AT+QGPSEND", [])])
        gps = GNSS(commands)
        gps.start()
        gps.enable_nmea()
        gps.close()
        gps.close()
        self.assertEqual(commands.expected, [])

    def test_preserve_running_engine(self):
        commands = Commands([("AT+QGPS?", ["+QGPS: 1"])])
        gps = GNSS(commands)
        gps.start()
        gps.close()
        self.assertEqual(commands.expected, [])

    def test_start_race_does_not_take_ownership(self):
        commands = Commands([("AT+QGPS?", ["+QGPS: 0"]),
                             ("AT+QGPS=1", ATError("AT+QGPS=1", "+CME ERROR: 504"))])
        gps = GNSS(commands)
        gps.start()
        gps.close()
        self.assertFalse(gps.started_here)

    def test_searching_after_fix_does_not_return_old_coordinates(self):
        commands = Commands([("AT+QGPSLOC=2", [FIX]),
                             ("AT+QGPSLOC=2", ATError("AT+QGPSLOC=2", "+CME ERROR: 516"))])
        gps = GNSS(commands)
        self.assertEqual(gps.poll()["state"], "fixed")
        result = gps.poll()
        self.assertEqual(result["state"], "searching")
        self.assertNotIn("latitude", result)

    def test_frozen_utc_becomes_stale(self):
        commands = Commands([("AT+QGPSLOC=2", [FIX])] * 2)
        gps = GNSS(commands)
        with patch("gnss.ticks_ms", side_effect=[100, 10101]):
            self.assertEqual(gps.poll()["state"], "fixed")
            self.assertEqual(gps.poll(), {"state": "stale", "source": "GNSS"})

    def test_other_errors_remain_distinguishable(self):
        for code in (502, 503, 505, 507):
            gps = GNSS(Commands([("AT+QGPSLOC=2", ATError("AT+QGPSLOC=2", "+CME ERROR: %d" % code))]))
            with self.subTest(code=code), self.assertRaises(ATError) as err:
                gps.poll()
            self.assertEqual(err.exception.code, code)


if __name__ == "__main__":
    unittest.main()
