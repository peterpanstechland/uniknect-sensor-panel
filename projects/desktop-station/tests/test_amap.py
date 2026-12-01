import importlib.util
import io
import json
from pathlib import Path
import unittest
from urllib.parse import parse_qs, urlsplit

spec = importlib.util.spec_from_file_location("amap_context", Path(__file__).resolve().parents[1]/"tools/amap_context.py")
amap = importlib.util.module_from_spec(spec)
spec.loader.exec_module(amap)


class TestAMap(unittest.TestCase):
    def test_conversion_precedes_reverse_lookup_and_weather_uses_adcode(self):
        calls = []
        responses = [dict(status="1", locations="114.065000,22.547000"),
                     dict(status="1", regeocode=dict(addressComponent=dict(city=[], province="测试市", district="测试区", adcode="440300"), pois=[])),
                     dict(status="1", lives=[dict(weather="晴", temperature="24", reporttime="2026-12-01 12:00:00")])]
        def opener(request, timeout):
            calls.append((urlsplit(request.full_url).path, parse_qs(urlsplit(request.full_url).query)))
            self.assertEqual(timeout, 12)
            return io.BytesIO(json.dumps(responses.pop(0)).encode())
        result = amap.AMap("test-key", opener).context(22.55, 114.06)
        self.assertEqual(calls[0][1]["locations"], ["114.060000,22.550000"])
        self.assertEqual(calls[0][1]["coordsys"], ["gps"])
        self.assertEqual(calls[1][1]["location"], ["114.065000,22.547000"])
        self.assertEqual(calls[2][1]["city"], ["440300"])
        self.assertEqual(result["city"], "测试市")
        self.assertEqual(result["weather"]["temperature"], "24")
        self.assertNotIn("test-key", json.dumps(result))

    def test_failure_does_not_leak_key(self):
        def opener(request, timeout):
            raise OSError(request.full_url)
        with self.assertRaises(amap.AMapError) as caught:
            amap.AMap("must-not-leak", opener).context(22.55, 114.06)
        self.assertNotIn("must-not-leak", str(caught.exception))

    def test_invalid_position_is_rejected_before_network(self):
        def opener(*args, **kwargs):self.fail("network should not be called")
        for lat, lon in [(float("nan"), 114), (91, 114), (22, 181)]:
            with self.assertRaises(ValueError):amap.AMap("test", opener).context(lat, lon)


if __name__ == "__main__": unittest.main()
