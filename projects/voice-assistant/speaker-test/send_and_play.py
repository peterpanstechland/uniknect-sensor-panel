"""On the PC: python send_and_play.py COM4 [clip.mp3] (requires mpremote)."""

import argparse
import base64
import hashlib
from pathlib import Path

from mpremote.transport_serial import SerialTransport


def run(board, code, timeout=15):
    output, errors = board.exec_raw(code, timeout=timeout)
    if errors:
        raise RuntimeError(errors.decode("utf-8", "replace").strip())
    return output.decode("utf-8", "replace")


def send_and_play(port, clip):
    data = clip.read_bytes()
    if not data or clip.suffix.lower() != ".mp3":
        raise ValueError("Select a non-empty MP3 file")
    digest = hashlib.sha256(data).hexdigest()
    name = "edge_" + digest[:8] + ".mp3"
    board = SerialTransport(port)
    try:
        board.enter_raw_repl(soft_reset=False)
        run(board, "from quectel import File\nimport ubinascii, hashlib")
        listing = run(board, "print('PRESENT', any(i.name().split(':')[-1] == %r for i in File.listdir('*')))" % name)
        if "PRESENT False" in listing:
            run(board, "assert File.statvfs()[1] >= %d\nf = File.open(%r, 'w')" % (len(data), name))
            try:
                for offset in range(0, len(data), 1024):
                    chunk = data[offset:offset + 1024]
                    encoded = base64.b64encode(chunk)
                    run(board, "assert f.write(ubinascii.a2b_base64(%r)) == %d" % (encoded, len(chunk)))
            finally:
                run(board, "f.close()")
        elif "PRESENT True" not in listing:
            raise RuntimeError("Could not inspect the EC200U file list")

        verification = run(board, """
with File.open(%r, 'r') as f:
    h = hashlib.sha256()
    remaining = %d
    while remaining:
        block = f.read(min(1024, remaining))
        if not block:
            raise ValueError('Incomplete EC200U file')
        h.update(block)
        remaining -= len(block)
    assert not f.read(1)
    print('DIGEST', ubinascii.hexlify(h.digest()).decode())
""" % (name, len(data)), timeout=45)
        if "DIGEST " + digest not in verification:
            raise RuntimeError("EC200U audio checksum mismatch")
        print("Verified UFS:%s (%d bytes)" % (name, len(data)), flush=True)

        playback = Path(__file__).with_name("play_edge.py").read_text(encoding="utf-8")
        definitions = playback.split('if __name__ == "__main__":')[0]
        output = run(board, definitions + "\nplay(%r)" % ("UFS:" + name), timeout=30)
        for line in output.splitlines():
            if line.startswith("Speaker volume:") or line == "PLAY_END":
                print(line)
        if "PLAY_END" not in output.splitlines():
            raise RuntimeError("No playback completion received")
    finally:
        try:
            board.exit_raw_repl()
        finally:
            board.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("port")
    parser.add_argument("clip", type=Path, nargs="?", default=Path(__file__).with_name("edge-hello.mp3"))
    args = parser.parse_args()
    send_and_play(args.port, args.clip)
