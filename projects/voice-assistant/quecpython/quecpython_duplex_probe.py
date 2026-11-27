"""Run manually on EC200U QuecPython. Listen for the tone and speak during it.

This local test discards microphone data after measuring it. No network or files.
See https://developer.quectel.com/doc/quecpython/API_reference/zh/medialib/audio.PCM.html
"""

from utime import ticks_ms, ticks_diff, sleep_ms


def main():
    try:
        from audio import Audio
        pcm_type = Audio.PCM
    except (ImportError, AttributeError):
        print("This test needs EC200U QuecPython firmware exposing audio.Audio.PCM.")
        return

    rate = 16000
    frame_ms = 20
    # A quiet 500 Hz square wave, 20 ms of signed 16-bit mono PCM.
    tone = bytearray((b"\x00\x02" * 16 + b"\x00\xfe" * 16) * 10)
    window_ms = 500
    windows = 6
    received = [0] * windows
    sent = [0] * windows
    peaks = [0] * windows
    written = 0
    print("Speak while the test tone plays for three seconds.")
    pcm = pcm_type(2, pcm_type.MONO, rate, pcm_type.WRITEREAD, pcm_type.NOBLOCK, 4)
    old_volume = None
    try:
        old_volume = pcm.getVolume()
        if not 0 <= old_volume <= 11 or pcm.setVolume(3) != 0:
            raise RuntimeError("Cannot set test volume")
        start = ticks_ms()
        while True:
            elapsed = ticks_diff(ticks_ms(), start)
            index = elapsed // window_ms
            if index >= windows:
                break
            if written < (1 + elapsed // frame_ms) * len(tone):
                offset = written % len(tone)
                count = pcm.write(tone[offset:] if offset else tone)
                if count > 0:
                    written += count
                    sent[index] += count
            data = pcm.read(len(tone))
            if isinstance(data, (bytes, bytearray)) and data:
                received[index] += len(data)
                for i in range(0, len(data) - 1, 2):
                    sample = data[i] | (data[i + 1] << 8)
                    magnitude = min(sample, 65536 - sample)
                    if magnitude > peaks[index]:
                        peaks[index] = magnitude
            sleep_ms(2)
    finally:
        try:
            if old_volume is not None and 0 <= old_volume <= 11:
                pcm.setVolume(old_volume)
        finally:
            pcm.close()
    print("500 ms windows | microphone bytes | speaker bytes accepted | mic peak")
    for i in range(windows):
        print(i + 1, received[i], sent[i], peaks[i])
    print("At 16 kHz mono, each full window corresponds to 16000 bytes per direction.")


if __name__ == "__main__":
    main()
