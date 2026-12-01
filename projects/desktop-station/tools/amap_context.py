"""Optional PC/service-side AMap adapter. Keep the Web Service key out of firmware."""
import argparse
import json
import math
import os
from pathlib import Path
import urllib.error
import urllib.parse
import urllib.request


class AMapError(RuntimeError):
    pass


def text_value(value):
    # AMap may return [] for absent city/address fields.
    return value if isinstance(value, str) else ""


class AMap:
    def __init__(self, key, opener=None):
        if not key or not key.strip():
            raise AMapError("Configure AMAP_KEY with a Web Service API key")
        self.key = key.strip()
        self.opener = opener or urllib.request.urlopen

    def request(self, path, **parameters):
        query = urllib.parse.urlencode(dict(parameters, key=self.key, output="JSON"))
        request = urllib.request.Request("https://restapi.amap.com" + path + "?" + query,
                                        headers={"User-Agent": "UniKnect-DeskStation/2.0"})
        try:
            with self.opener(request, timeout=12) as response:
                data = json.loads(response.read(1024 * 1024))
        except (OSError, ValueError, urllib.error.URLError):
            # Do not surface request URLs: they include the secret key.
            raise AMapError("AMap request failed; check network and account configuration") from None
        if data.get("status") != "1":
            code = str(data.get("infocode", "unknown"))
            if not code.isdigit():
                code = "unknown"
            raise AMapError("AMap rejected request; infocode=" + code)
        return data

    def context(self, latitude, longitude):
        if not (math.isfinite(latitude) and math.isfinite(longitude)
                and -90 <= latitude <= 90 and -180 <= longitude <= 180):
            raise ValueError("Invalid WGS84 coordinate")
        conversion = self.request("/v3/assistant/coordinate/convert",
                                  locations="%.6f,%.6f" % (longitude, latitude), coordsys="gps")
        converted = text_value(conversion.get("locations"))
        try:
            lon, lat = (float(x) for x in converted.split(","))
            if not (math.isfinite(lon) and math.isfinite(lat) and -180 <= lon <= 180 and -90 <= lat <= 90):
                raise ValueError()
        except ValueError:
            raise AMapError("AMap returned an invalid converted coordinate") from None
        place = self.request("/v3/geocode/regeo", location=converted, extensions="all", radius=1000)
        geocode = place.get("regeocode") or {}
        address = geocode.get("addressComponent") or {}
        adcode = text_value(address.get("adcode"))
        if len(adcode) != 6 or not adcode.isdigit():
            raise AMapError("No usable administrative code for weather query")
        weather = self.request("/v3/weather/weatherInfo", city=adcode, extensions="base")
        live = (weather.get("lives") or [{}])[0]
        return {
            "source": "AMap", "coordinate_system": "GCJ-02",
            "city": text_value(address.get("city")) or text_value(address.get("province")),
            "district": text_value(address.get("district")), "adcode": adcode,
            "weather": {key: text_value(live.get(key)) for key in
                        ("weather", "temperature", "humidity", "winddirection", "windpower", "reporttime")},
            "nearby": [{"name": text_value(p.get("name")), "distance_m": text_value(p.get("distance"))}
                       for p in (geocode.get("pois") or [])[:5]],
            "map_url": "https://uri.amap.com/marker?" + urllib.parse.urlencode(
                {"markers": converted + ",UniKnect", "src": "uniknect-desktop-station", "callnative": "1"})
        }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fix-file", type=Path, required=True,
                        help="Private JSON file with latitude and longitude in WGS84")
    parser.add_argument("--output", type=Path, default=Path("local/amap-context.json"))
    parser.add_argument("--config", type=Path, default=Path(__file__).resolve().parents[1]/"local/amap-config.json")
    parser.add_argument("--allow-location-sharing", action="store_true",
                        help="Send this GPS position to AMap for conversion, reverse geocoding and weather")
    args = parser.parse_args()
    if not args.allow_location_sharing:
        parser.error("This query sends the position to AMap; add --allow-location-sharing to request it")
    try:
        fix = json.loads(args.fix_file.read_text())
        key = os.environ.get("AMAP_KEY", "")
        if not key and args.config.exists():
            key = json.loads(args.config.read_text()).get("key", "")
        result = AMap(key).context(float(fix["latitude"]), float(fix["longitude"]))
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n")
        os.chmod(args.output, 0o600)
        print("Saved private location/weather context:", args.output)
    except (AMapError, OSError, ValueError, KeyError) as err:
        # No API-key-bearing URL or exact coordinate is printed.
        parser.exit(2, "AMap adapter: " + str(err) + "\n")


if __name__ == "__main__":
    main()
