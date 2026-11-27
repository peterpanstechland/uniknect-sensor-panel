"""Run on the UniKnect STM32 after the audio has been copied to the EC200U."""

import time
from quectel import Audio


def play(filename="UFS:edge_b0377c9b.mp3", timeout_ms=20000):
    result = [None]

    def on_event(event):
        if event in (Audio.PLAY_END, Audio.PLAY_STOP):
            result[0] = event

    speaker = Audio()
    if not speaker.init(on_event):
        raise RuntimeError("Audio.init failed")
    try:
        print("Speaker volume:", speaker.get_speaker_volume())
        speaker.play_local(filename, False)
        start = time.ticks_ms()
        while result[0] is None:
            if time.ticks_diff(time.ticks_ms(), start) >= timeout_ms:
                speaker.play_stop()
                raise RuntimeError("Playback completion timed out")
            time.sleep_ms(50)
        if result[0] != Audio.PLAY_END:
            raise RuntimeError("Playback interrupted")
        print("PLAY_END")
    finally:
        speaker.deinit()


if __name__ == "__main__":
    play()
