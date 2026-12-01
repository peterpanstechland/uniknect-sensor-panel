"""Exercise the real station over its console and optionally capture its framebuffer."""
import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import re
import secrets
import sys
import time

import serial

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT.parents[1]))
from gnss import ATClient


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--console", required=True)
    parser.add_argument("--at", required=True)
    parser.add_argument("--capture", action="store_true")
    parser.add_argument("--elf", type=Path, default=ROOT/"build/station.elf")
    args = parser.parse_args()
    (ROOT/"local").mkdir(exist_ok=True)
    events = []
    latencies = []
    states = []

    with serial.Serial(args.console, 115200, timeout=.1, exclusive=True) as port:
        port.reset_input_buffer()

        def read_until(predicate, timeout=5):
            end = time.monotonic() + timeout
            while time.monotonic() < end:
                line = port.readline().decode("utf-8", errors="replace").strip()
                if not line:
                    continue
                events.append(dict(time=datetime.now(timezone.utc).isoformat(), line=line))
                if line.startswith("STATE "):
                    state = {key: int(value) for key, value in re.findall(r"(\w+)=(-?\d+)(?= |$)", line)}
                    states.append((time.monotonic(), state))
                if predicate(line):
                    return line
            raise TimeoutError("Expected station response did not arrive")

        def status():
            port.write(b"STATUS\r")
            read_until(lambda line: line.startswith("STATE "))
            return states[-1][1]

        def command(text):
            start = time.monotonic()
            port.write((text + "\r").encode())
            read_until(lambda line: line.startswith("INPUT "))
            latencies.append(time.monotonic() - start)
            return status()

        sync = "SYNC " + secrets.token_hex(8)
        for attempt in range(3):
            port.write(("\r" + sync + "\r").encode())
            try:
                read_until(lambda line: line == sync, timeout=2)
                break
            except TimeoutError:
                if attempt == 2:
                    raise
        events.clear()
        states.clear()
        state = status()
        for _ in range(state["page"]):
            command("LEFT")
        for page in (1, 2, 3, 4, 5, 0):
            assert command("RIGHT")["page"] == page, "Page control failed"
        assert command("LEFT")["page"] == 5
        state = status()
        for _ in range(state["sel"]):
            command("UP")
        if not status()["sound"]:
            command("OK")
        assert command("OK")["sound"] == 0
        time.sleep(.5)
        with serial.Serial(args.at, 115200, timeout=.1, exclusive=True) as modem:
            assert ATClient(modem).command("AT+CLVL?") == ["+CLVL: 0"], "Mute did not reach module"
        assert command("OK")["sound"] == 1
        time.sleep(.5)
        with serial.Serial(args.at, 115200, timeout=.1, exclusive=True) as modem:
            assert ATClient(modem).command("AT+CLVL?") == ["+CLVL: 3"], "Volume not restored"
        assert command("DOWN")["sel"] == 1
        assert command("OK")["auto"] == 1
        assert command("OK")["auto"] == 0
        assert command("DOWN")["sel"] == 2
        assert command("OK")["private"] == 0
        assert command("OK")["private"] == 1
        command("UP")
        command("UP")
        assert command("RIGHT")["page"] == 0
        command("OK")
        read_until(lambda line: "AUDIO START prompt=1 " in line, timeout=15)
        read_until(lambda line: line.startswith("AUDIO END"), timeout=15)
        state = status()
        assert state["climate"] == 1 and state["motion"] == 1
        assert state["gps"] == 1 and state["sats"] >= 6
        command("LEFT")
        command("LEFT")
        command("LEFT")
        assert command("UP")["anchor"] == 1
        assert command("DOWN")["fence"] == 1
        assert command("DOWN")["fence"] == 0

        if args.capture:
            from elftools.elf.elffile import ELFFile
            from pyocd.core.helpers import ConnectHelper
            from PIL import Image
            image_elf = args.elf if args.elf.exists() else ROOT/"releases/desktop-station-2.0-sram.elf"
            with image_elf.open("rb") as file:
                elf = ELFFile(file)
                address = elf.get_section_by_name(".symtab").get_symbol_by_name("framebuffer")[0]["st_value"]
            output = ROOT/"docs/images"
            output.mkdir(parents=True, exist_ok=True)
            session = ConnectHelper.session_with_chosen_probe(return_first=True, target_override="cortex_m",
                                                             connect_mode="attach", auto_unlock=False)
            if session is None:
                raise RuntimeError("ST-LINK not available for capture")
            with session:
                for page, name in enumerate(("environment", "gps", "daylight", "outing", "weather", "settings")):
                    while status()["page"] != page:
                        command("RIGHT")
                    assert status()["private"] == 1
                    time.sleep(.3)
                    # Stop only while a completed framebuffer is being sent to
                    # the LCD (CS low, DC high), never halfway through render().
                    for _ in range(30):
                        session.target.halt()
                        if not session.target.read32(0x40020c14) & 0x4000 and session.target.read32(0x40021414) & 0x1000:
                            break
                        session.target.resume()
                        time.sleep(.01)
                    else:
                        raise RuntimeError("Could not capture a complete LCD frame")
                    try:
                        data = bytes(session.target.read_memory_block8(address, 160*128*2))
                    finally:
                        session.target.resume()
                    pixels = []
                    for i in range(0, len(data), 2):
                        value = data[i] | data[i+1] << 8
                        pixels.append(((value >> 11)*255//31, ((value >> 5)&63)*255//63, (value&31)*255//31))
                    image = Image.new("RGB", (160, 128))
                    image.putdata(pixels)
                    image.resize((480, 384), resample=Image.Resampling.NEAREST).save(output/("board-buffer-"+name+".png"))
        while status()["page"] != 0:
            command("RIGHT")
        state = status()
        span = ((state["uptime_ms"] - states[0][1]["uptime_ms"]) % 2**32) / 1000
        result = dict(passed=True, page_controls=True, mute_readback=True, playback_completed=True,
                      privacy_toggle=True, anchor_and_fence_controls=True,
                      serial_input_max_latency_ms=round(max(latencies)*1000, 1),
                      average_frames_per_second=round((state["frames"]-states[0][1]["frames"])/span, 2),
                      final_state=state, capture_kind="STM32 framebuffer, not a photograph")
        (ROOT/"local/board-check.json").write_text(json.dumps(result, indent=2)+"\n")
        (ROOT/"local/board-events.jsonl").write_text("".join(json.dumps(e, ensure_ascii=False)+"\n" for e in events))
        print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
