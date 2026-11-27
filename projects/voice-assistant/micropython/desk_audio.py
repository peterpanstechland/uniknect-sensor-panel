"""Translate the EC200U recorder's PCM WAV to GLM input and its reply to an 8 kHz WAV."""

import struct
import time
import os
import ubinascii
from quectel import File
from desk_cloud import b64, read_exact

INPUT = "/flash/desk_turn.tmp"
OUTPUT = "/flash/desk_reply.tmp"


def discard(path):
    try:
        os.remove(path)
    except OSError as err:
        if err.args[0] != 2:
            raise


def copy_audio(source, dest, size):
    while size:
        block = read_exact(source, min(size, 1024))
        if dest.write(block) != len(block):
            raise OSError("Short audio copy")
        size -= len(block)


def stage_input(path, size):
    space = os.statvfs("/flash")
    if size + 8192 > space[0] * space[3]:
        raise OSError("Audio staging full")
    with File.open(path, "r") as src, open(INPUT, "wb") as dest:
        copy_audio(src, dest, size)


def stage_playback(path, size):
    if size > File.statvfs()[1]:
        raise OSError("Speaker storage full")
    with open(OUTPUT, "rb") as src, File.open(path, "w") as dest:
        copy_audio(src, dest, size)


def wav_header(size):
    return struct.pack("<4sI4s4sIHHIIHH4sI", b"RIFF", size+36, b"WAVE", b"fmt ",
                       16,1,1,8000,16000,2,16,b"data",size)


def upload(ws, path):
    with open(path,"rb") as src:
        # The EC200U firmware writes PCM mono, 8 kHz, with a 44-byte WAV header.
        header = read_exact(src,44)
        remaining = struct.unpack_from("<I",header,40)[0]
        if header != wav_header(remaining) or remaining % 2:
            raise ValueError("Unsupported mic WAV")
        previous = None
        while remaining:
            raw = read_exact(src,min(1600,remaining))
            remaining -= len(raw)
            pcm = bytearray(len(raw)*2)
            for i in range(0,len(raw),2):
                sample = struct.unpack_from("<h",raw,i)[0]
                if previous is None:
                    previous = sample
                struct.pack_into("<hh",pcm,i*2,(sample+previous)//2,sample)
                previous = sample
            ws.send({"type":"input_audio_buffer.append","audio":b64(pcm)})
    ws.send({"type":"input_audio_buffer.commit"})
    ws.send({"type":"response.create"})


def write_file(file, data):
    for offset in range(0,len(data),1024):
        block = data[offset:offset+1024]
        if file.write(block) != len(block):
            raise OSError("Short UFS write")


def download(ws, path):
    space = os.statvfs("/flash")
    limit = min(384000, space[0] * space[3] - 8192)
    size = 0
    last_audio = time.ticks_ms()
    tail = b""
    with open(path,"wb") as dest:
        def write_pcm(block):
            nonlocal size, tail, last_audio
            if block:
                last_audio = time.ticks_ms()
            data = tail + block
            end = len(data) - len(data) % 6
            tail = data[end:]
            out = bytearray(end // 3)
            for i in range(0, end, 6):
                x, y, z = struct.unpack_from("<hhh", data, i)
                struct.pack_into("<h", out, i // 3, (x + y + z) // 3)
            size += len(out)
            if size > limit:
                raise OSError("Voice reply too long")
            write_file(dest, out)

        write_file(dest,wav_header(0))
        while time.ticks_diff(time.ticks_ms(), last_audio) < 90000:
            event = ws.receive(write_pcm)
            kind = event.get("type","")
            if kind == "response.done":
                if event.get("response",{}).get("status") != "completed" or not size or len(tail)%2:
                    raise ValueError("Incomplete reply")
                dest.seek(0)
                write_file(dest,wav_header(size))
                return size
            if kind != "response.audio.delta":
                continue
            if event.get("delta"):
                write_pcm(ubinascii.a2b_base64(event["delta"]))
    raise OSError("Model reply timeout")
