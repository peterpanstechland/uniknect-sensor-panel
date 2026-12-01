"""Refresh the board's city/weather/map card using a private PC-side AMap key.

No key is sent to the STM32, EC200U, repository, or public article.
"""
import argparse
import asyncio
from datetime import datetime, timedelta, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import subprocess
import sys
import time

import edge_tts
from PIL import Image, ImageDraw, ImageFont
import qrcode
import serial

from amap_context import AMap, AMapError
from upload_audio import Files

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT.parents[1]))
from gnss import ATClient, GNSS


def private_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as stream:
        json.dump(data, stream, ensure_ascii=False, indent=2)
    os.chmod(path, 0o600)


def bits(matrix):
    values = [bool(v) for row in matrix for v in row]
    out = bytearray((len(values) + 7)//8)
    for i, value in enumerate(values):
        if value:
            out[i//8] |= 1 << (i % 8)
    return out.hex()


def city_image(city):
    font = ImageFont.truetype("/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc", 12, index=2)
    image = Image.new("L", (128, 14))
    ImageDraw.Draw(image).text((0, -font.getbbox("国")[1]), city[:10], font=font, fill=255)
    return bits([[image.getpixel((x, y)) >= 90 for x in range(128)] for y in range(14)])


def weather_code(text):
    for token, code in (("雷", 4), ("雪", 5), ("雨", 3), ("雾", 6), ("霾", 6),
                        ("风", 7), ("多云", 1), ("阴", 2), ("晴", 0)):
        if token in text:
            return code
    return 8


def console_command(port, text, prefix, timeout=6):
    # ST-LINK can drop the first write after opening the VCP. Retry only the
    # idempotent synchronization marker; never replay a key press blindly.
    attempts = 3 if text.startswith("SYNC ") else 1
    for _ in range(attempts):
        port.write(("\r" + text + "\r").encode("ascii"))
        end = time.monotonic() + (2 if attempts > 1 else timeout)
        while time.monotonic() < end:
            line = port.readline().decode("utf-8", errors="replace").strip()
            if line.startswith(prefix):
                return line
            if line.startswith("ERROR "):
                raise RuntimeError("Board rejected context update")
    raise TimeoutError("Board did not acknowledge " + prefix)


async def weather_audio(text):
    cache = ROOT/"local/weather-audio"
    cache.mkdir(parents=True, exist_ok=True)
    cache_id = hashlib.sha256(("Xiaoxiao+10%/24k/" + text).encode()).hexdigest()[:16]
    path = cache/(cache_id + ".mp3")
    if not path.exists():
        raw = cache/(cache_id + ".raw.mp3")
        await edge_tts.Communicate(text, "zh-CN-XiaoxiaoNeural", rate="+10%").save(str(raw))
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(raw), "-ar", "24000", "-ac", "1", "-b:a", "24k", str(path)], check=True)
        raw.unlink()
    data = path.read_bytes()
    if len(data)>40000:
        raise RuntimeError("Weather announcement is too long for the reserved cache")
    return "dw_" + hashlib.sha256(data).hexdigest()[:12] + ".mp3", data, path.name


def upload_weather(files, name, audio, cache_name, current_file):
    ownership = ROOT/"local/weather-owned.json"
    owned = json.loads(ownership.read_text()) if ownership.exists() else []
    listing = files.listed(name)
    if listing and int(listing[0].rsplit(b',', 1)[1]) != len(audio):
        raise RuntimeError("Weather filename collision; no file overwritten")
    def available():
        return int(files.command('AT+QFLDS="UFS"', b'+QFLDS:').split(b':')[1].split(b',')[0])
    free = available()
    # Keep the currently referenced weather file until a new one is verified.
    # Evict only older files created by this tool, with exact local/remote hashes.
    while not listing and len(audio)+8192>free:
        candidates = [item for item in owned if item['file'] not in (name, current_file)]
        if not candidates:
            break
        old = candidates[0]
        if not re.fullmatch(r'dw_[0-9a-f]{12}\.mp3', old['file']) or not re.fullmatch(r'[0-9a-f]{16}\.mp3', old['cache']):
            raise RuntimeError("Invalid weather-cache ownership record")
        data = (ROOT/'local/weather-audio'/old['cache']).read_bytes()
        if hashlib.sha256(data).hexdigest()!=old['sha256']:
            raise RuntimeError("Weather cache changed; nothing deleted")
        existing = files.listed(old['file'])
        if existing:
            if int(existing[0].rsplit(b',',1)[1])!=len(data) or files.copy(old['file'],data,True)!=old['sha256']:
                raise RuntimeError("Remote weather cache changed; nothing deleted")
            if files.command('AT+QAUDPLAY?', b'+QAUDPLAY:').split(b':')[1].strip()!=b'0':
                raise RuntimeError("Player busy; retry after playback to rotate weather cache")
            files.command('AT+QFDEL="UFS:%s"'%old['file'])
        owned.remove(old)
        private_json(ownership,owned)
        free=available()
    if not listing and len(audio)+8192>free:
        raise RuntimeError("Not enough space; unrelated and current weather files were preserved")
    digest = files.copy(name, audio, bool(listing))
    owned = [item for item in owned if item['file']!=name]
    owned.append(dict(file=name,cache=cache_name,sha256=digest))
    private_json(ownership,owned)
    return digest


def refresh(args, console):
    key = os.environ.get("AMAP_KEY", "")
    if not key:
        key = json.loads(args.config.read_text()).get("key", "")
    sync = "SYNC " + secrets.token_hex(8)
    console_command(console, sync, sync)
    current_file = console_command(console, "WEATHERFILE", "WEATHERFILE ").split(" ", 1)[1]
    if current_file != "none" and not re.fullmatch(r'dw_[0-9a-f]{12}\.mp3', current_file):
        raise RuntimeError("Unexpected board weather file")
    with serial.Serial(args.at, 115200, timeout=.2, write_timeout=5, exclusive=True) as modem:
        gps = GNSS(ATClient(modem))
        first = gps.poll()
        time.sleep(1.2)
        fix = gps.poll()
        if first.get("state") != "fixed" or fix.get("state") != "fixed" or first["utc"] == fix["utc"]:
            raise RuntimeError("Need a fresh, advancing GNSS fix before calling AMap")
        context = AMap(key).context(fix["latitude"], fix["longitude"])
        private_json(ROOT/"local/amap-context.json", context)
        weather = context["weather"]
        temperature = round(float(weather["temperature"]) * 10)
        humidity = round(float(weather["humidity"]))
        report = datetime.strptime(weather["reporttime"], "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone(timedelta(hours=8)))
        age = max(0, int((datetime.now(timezone.utc)-report).total_seconds()/60))
        spoken = "%s，%s，室外%s度，湿度百分之%s。高德%d时%d分发布。" % (
            context["city"][:10], weather["weather"][:10], weather["temperature"], weather["humidity"], report.hour, report.minute)
        name, audio, cache_name = asyncio.run(weather_audio(spoken))
        files = Files(modem)
        digest = upload_weather(files, name, audio, cache_name, current_file)
    qr = qrcode.QRCode(error_correction=qrcode.constants.ERROR_CORRECT_L, border=0)
    qr.add_data(context["map_url"])
    qr.make(fit=True)
    matrix = qr.get_matrix()
    if len(matrix) > 45:
        raise RuntimeError("Map URL is too long for the board QR card")
    sync = "SYNC " + secrets.token_hex(8)
    console_command(console, sync, sync)
    command = "WEATHER %d %d %d %s %s %d %d" % (
        temperature, humidity, weather_code(weather["weather"]), context["adcode"],
        report.strftime("%Y%m%d"), report.hour*60+report.minute, age)
    console_command(console, command, "ACK WEATHER")
    console_command(console, "CITY " + city_image(context["city"]), "ACK CITY")
    console_command(console, "MAP %d %s" % (len(matrix), bits(matrix)), "ACK MAP")
    console_command(console, "VOICE " + name, "ACK VOICE")
    if console_command(console, "WEATHERFILE", "WEATHERFILE ") != "WEATHERFILE " + name:
        raise RuntimeError("Board weather audio binding mismatch")
    if args.show:
        for _ in range(6):
            state = console_command(console, "STATUS", "STATE ")
            if re.search(r"page=4(?: |$)", state):
                break
            console_command(console, "RIGHT", "INPUT ")
    if args.speak:
        console_command(console, "SPEAKWEATHER", "ACK SPEAKWEATHER")
    result = dict(city=context["city"], weather=weather["weather"],
                  temperature=weather["temperature"], humidity=weather["humidity"],
                  reporttime=weather["reporttime"], nearby_count=len(context["nearby"]),
                  audio_bytes=len(audio), audio_sha256=digest, qr_modules=len(matrix), board_updated=True)
    private_json(ROOT/"local/weather-bridge-result.json", result)
    print(json.dumps(result, ensure_ascii=False), flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--console", required=True)
    parser.add_argument("--at", required=True)
    parser.add_argument("--config", type=Path, default=ROOT/"local/amap-config.json")
    parser.add_argument("--allow-location-sharing", action="store_true")
    parser.add_argument("--show", action="store_true")
    parser.add_argument("--speak", action="store_true")
    parser.add_argument("--watch", action="store_true", help="Stay connected; refresh on Down key or every 15 minutes")
    args = parser.parse_args()
    if not args.allow_location_sharing:
        parser.error("Location is sent to AMap; use --allow-location-sharing to request it")
    try:
        with serial.Serial(args.console, 115200, timeout=.2, write_timeout=2, exclusive=True) as console:
            refresh(args, console)
            refreshed = time.monotonic()
            while args.watch:
                line = console.readline().decode("utf-8", errors="replace").strip()
                elapsed = time.monotonic() - refreshed
                if elapsed >= 900 or (line == "REQUEST WEATHER" and elapsed >= 60):
                    refresh(args, console)
                    refreshed = time.monotonic()
    except KeyboardInterrupt:
        return
    except (AMapError, OSError, ValueError, KeyError, RuntimeError) as err:
        parser.exit(2, "Weather bridge: " + str(err) + "\n")


if __name__ == "__main__":
    main()
