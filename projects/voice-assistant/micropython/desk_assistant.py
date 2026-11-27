"""Boot application for the UniKnect Gen1 Pro. Run directly on the STM32."""

import gc
import json
import struct
import time
from machine import ADC, Pin, SPI
from quectel import Audio, File, Log, Network
from st7735 import LCD
import desk_cloud as cloud
import desk_audio as codec

RECORDING = "UFS:deskai_turn.wav"
REPLY = "UFS:deskai_reply.wav"
SECONDS = 6


def config():
    try:
        with open("/flash/desk_config.json") as f:
            cfg = json.load(f)
    except OSError as e:
        if e.args[0] == 2:
            return None
        raise
    if cfg.get("provider") != "zhipu-realtime" or not cfg.get("key"):
        raise ValueError("Check API config")
    return cfg


class Assistant:
    def __init__(self):
        # Modem debug logging can include payloads. Silence it before handling keys or voice.
        self.log = Log()
        self.log.set_level(Log.NONE)
        self.key = ADC(Pin("C1"))
        spi = SPI(1, baudrate=10000000, polarity=0, phase=0)
        self.lcd = LCD(spi, dc_pin="F12", cs_pin="D14")
        self.lcd.set_rotation(3)
        self.event = None
        self.audio = Audio()
        if not self.audio.init(self.on_event):
            raise RuntimeError("Audio init failed")
        self.net = Network()
        self.net_started = False
        self.session = None
        self.last_used = 0

    def on_event(self, event):
        self.event = event

    def screen(self, state, hint=""):
        lcd = self.lcd
        print("Voice:", state)
        lcd.fill_screen(lcd.BLACK)
        for y, text, color in ((4, "UniKnect Voice", lcd.CYAN), (42, state, lcd.WHITE), (82, hint, lcd.WHITE)):
            if text:
                line = "".join(c if " " <= c <= "~" else "?" for c in text[:19])
                lcd.show_string(0, y, line, color, lcd.BLACK, 16)
        lcd.flush()

    def pressed(self):
        return self.key.read_u16() < 60000

    def wait_key(self):
        while self.pressed():
            time.sleep_ms(40)
        while True:
            if self.pressed():
                time.sleep_ms(40)
                if self.pressed():
                    return
            time.sleep_ms(40)

    def remove(self, filename):
        try:
            File.remove(filename)
        except OSError as err:
            if err.args != (2,):
                raise

    def record(self, seconds=SECONDS):
        self.remove(RECORDING)
        if File.statvfs()[1] < (seconds+1)*32000:
            raise RuntimeError("UFS space low")
        self.audio.record_start(RECORDING)
        try:
            self.screen("Listening...", "Tap to finish")
            start = time.ticks_ms()
            released = False
            while time.ticks_diff(time.ticks_ms(), start) < seconds*1000:
                if not self.pressed():
                    released = True
                elif released and time.ticks_diff(time.ticks_ms(), start) > 500:
                    break
                time.sleep_ms(50)
        finally:
            self.audio.record_stop()
        # The EC200U file binding can omit a completed recording from listdir.
        for _ in range(25):
            try:
                with File.open(RECORDING, "r") as src:
                    header = src.read(44)
                if header and len(header) == 44:
                    payload = struct.unpack_from("<I", header, 40)[0]
                    if payload and header == codec.wav_header(payload):
                        return 44 + payload
            except OSError as err:
                if err.args != (2,):
                    raise
            time.sleep_ms(100)
        raise RuntimeError("No recording file")

    def online(self):
        self.screen("Connecting 4G")
        if not self.net_started:
            self.net.init()
            self.net_started = True
        if not self.net.is_connected():
            self.net.attach()
        for _ in range(30):
            if self.net.is_connected():
                cloud.sync_clock()
                return
            time.sleep(1)
        raise OSError("LTE unavailable")

    def wait_audio(self, end, stop, cancel, timeout):
        started = time.ticks_ms()
        while self.event != end:
            if self.event == stop:
                raise RuntimeError("Audio interrupted")
            if time.ticks_diff(time.ticks_ms(), started) > timeout:
                cancel()
                raise RuntimeError("Audio timed out")
            time.sleep_ms(50)

    def end_session(self):
        if self.session:
            self.session.close()
            self.session = None

    def play(self, filename, timeout):
        self.event = None
        self.audio.play_local(filename, False)
        self.wait_audio(Audio.PLAY_END, Audio.PLAY_STOP, self.audio.play_stop, timeout)

    def turn(self, cfg):
        try:
            codec.discard(codec.INPUT)
            codec.discard(codec.OUTPUT)
            self.remove(REPLY)
            size = self.record()
            if cfg is None:
                self.screen("Mic playback", "Setup key for AI")
                self.play(RECORDING, 15000)
                return
            codec.stage_input(RECORDING, size)
            self.online()
            if self.session and time.ticks_diff(time.ticks_ms(),self.last_used)>30000:
                self.end_session()
            if self.session is None:
                self.session = cloud.Realtime(cfg["key"])
            self.screen("Sending voice...")
            codec.upload(self.session, codec.INPUT)
            codec.discard(codec.INPUT)
            self.screen("Receiving voice...")
            size = codec.download(self.session, codec.OUTPUT)
            codec.stage_playback(REPLY, size + 44)
            self.screen("Speaking...")
            self.play(REPLY, 30000)
            print("Voice: PLAY_END")
            self.last_used = time.ticks_ms()
        except BaseException:
            self.end_session()
            raise
        finally:
            codec.discard(codec.INPUT)
            codec.discard(codec.OUTPUT)
            self.remove(RECORDING)
            self.remove(REPLY)

    def loop(self):
        while True:
            gc.collect()
            try:
                cfg = config()
                if cfg is None:
                    self.screen("Mic test only", "Press key to record")
                else:
                    self.screen("Ready", "Press key to talk")
                self.wait_key()
                self.turn(cfg)
            except Exception as e:
                # Never log credentials, transcripts or modem request data.
                self.screen("Try again", str(e)[:19])
                print("Voice error:", type(e).__name__, str(e)[:100])
                time.sleep(3)


def main():
    assistant = Assistant()
    print("UniKnect desk voice started")
    assistant.loop()
