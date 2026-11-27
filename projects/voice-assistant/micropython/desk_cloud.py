"""Verified TLS and WebSocket transport for the STM32 over the EC200U cellular link."""

import gc
import json
import os
import re
import struct
import hashlib
import ssl
import time
import ubinascii
import usocket
from pyb import RTC


ZHIPU = "open.bigmodel.cn"
MAX_MESSAGE = 49152
MAX_AUDIO_MESSAGE = 2 * 1024 * 1024
DELTA_FIELD = re.compile(br'[,{}]\s*"delta"\s*:\s*"')


def connect(host, port):
    addr = usocket.getaddrinfo(host, port)[0][-1]
    sock = usocket.socket()
    try:
        sock.settimeout(30)
        sock.connect(addr)
        return sock
    except BaseException:
        sock.close()
        raise


def modem_connect(host, port):
    from desk_socket import BufferedTCP
    from desk_uart import ModemPort
    return BufferedTCP(ModemPort(), host, port)


def sync_clock():
    if time.gmtime()[0] >= 2026:
        return
    # The STM32 RTC can return to 2015 on power loss. Only fetch the public Date.
    months = "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split()
    for host in ("example.com", ZHIPU):
        sock = None
        try:
            sock = connect(host, 80)
            sock.write(("HEAD / HTTP/1.0\r\nHost: %s\r\n\r\n" % host).encode())
            for _ in range(40):
                line = sock.readline()
                if not line.strip():
                    break
                if line.lower().startswith(b"date:"):
                    _, weekday, day, month, year, clock, zone = line.decode().split()
                    hour, minute, second = map(int, clock.split(":"))
                    if zone == "GMT" and 2026 <= int(year) < 2100:
                        wd = "Mon Tue Wed Thu Fri Sat Sun".split().index(weekday[:3]) + 1
                        RTC().datetime((int(year), months.index(month)+1, int(day),
                                        wd, hour, minute, second, 0))
                        return
        except (OSError, ValueError):
            pass
        finally:
            if sock:
                sock.close()
    raise RuntimeError("4G clock sync failed")


def write_all(sock, data):
    view = memoryview(data)
    while view:
        n = sock.write(view)
        if not n:
            raise OSError("TLS write failed")
        view = view[n:]


def read_exact(sock, size):
    buf = bytearray()
    while len(buf) < size:
        data = sock.read(min(1024, size-len(buf)))
        if not data:
            raise OSError("Incomplete HTTP response")
        buf.extend(data)
    return buf


def b64(data):
    return ubinascii.b2a_base64(data).strip().decode()


class AudioMessage:
    """Keep JSON metadata in RAM and feed a large base64 field to the WAV writer."""

    def __init__(self, write_pcm):
        self.write_pcm = write_pcm
        self.meta = bytearray()
        self.in_delta = False
        self.done = False
        self.tail = b""

    def feed(self, block):
        if not self.in_delta:
            start = max(0, len(self.meta) - 40)
            self.meta.extend(block)
            if len(self.meta) > 8192:
                raise ValueError("Voice metadata too large")
            if self.done:
                return
            region = bytes(self.meta[start:])
            match = DELTA_FIELD.search(region)
            if match is None:
                return
            field = match.group(0)
            index = start + region.find(field) + len(field)
            block = bytes(self.meta[index:])
            self.meta = self.meta[:index]
            self.in_delta = True
        end = block.find(b'"')
        if end >= 0:
            self.meta.extend(block[end:])
            block = block[:end]
            self.in_delta = False
            self.done = True
        encoded = self.tail + bytes(block)
        count = len(encoded) - len(encoded) % 4
        if count:
            self.write_pcm(ubinascii.a2b_base64(encoded[:count]))
        self.tail = encoded[count:]
        if self.done and self.tail:
            raise ValueError("Incomplete base64 audio")

    def event(self):
        event = json.loads(self.meta)
        if not self.done or event.get("type") != "response.audio.delta":
            raise ValueError("Unexpected large voice event")
        return event


class Realtime:
    def __init__(self, api_key, connect_tcp=modem_connect):
        if not api_key or "\r" in api_key or "\n" in api_key:
            raise ValueError("Check Realtime key")
        gc.collect()
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        ctx.verify_mode = ssl.CERT_REQUIRED
        with open("/flash/sectigo-r46.der", "rb") as cert:
            ctx.load_verify_locations(cadata=cert.read())
        self.transport = connect_tcp(ZHIPU, 443)
        self.sock = self.transport
        try:
            self.sock = ctx.wrap_socket(self.sock, server_hostname=ZHIPU)
            nonce = b64(os.urandom(16))
            request = ("GET /api/paas/v4/realtime HTTP/1.1\r\nHost: %s\r\n"
                       "Upgrade: websocket\r\nConnection: Upgrade\r\nSec-WebSocket-Version: 13\r\n"
                       "Sec-WebSocket-Key: %s\r\nAuthorization: Bearer %s\r\n\r\n")
            write_all(self.sock, (request % (ZHIPU, nonce, api_key)).encode())
            first = self.sock.readline().split()
            if len(first) < 2 or first[1] != b"101":
                raise OSError("WSS HTTP " + (first[1].decode() if len(first)>1 else "no reply"))
            headers = {}
            for _ in range(48):
                line = self.sock.readline()
                if line == b"\r\n":
                    break
                name, value = line.split(b":", 1)
                headers[name.lower()] = value.strip()
            else:
                raise ValueError("Bad WSS headers")
            expected = b64(hashlib.sha1((nonce+"258EAFA5-E914-47DA-95CA-C5AB0DC85B11").encode()).digest())
            if (headers.get(b"sec-websocket-accept") != expected.encode()
                    or headers.get(b"upgrade", b"").lower() != b"websocket"
                    or b"upgrade" not in headers.get(b"connection", b"").lower()):
                raise ValueError("Bad WSS upgrade")
            self.send({"type":"session.update","session":{
                "model":"glm-realtime", "modalities":["text","audio"], "voice":"tongtong",
                "instructions":"你是桌面语音助手。用一到两句简短自然的中文回答，每次不超过五十个字。",
                "input_audio_format":"pcm16","output_audio_format":"pcm",
                "beta_fields":{"chat_mode":"audio","tts_source":"e2e","auto_search":False}}})
            for _ in range(16):
                if self.receive().get("type") == "session.updated":
                    break
            else:
                raise ValueError("No session update")
        except BaseException:
            self.close()
            raise

    def close(self):
        try:
            if self.sock is not self.transport:
                self.sock.close()
        finally:
            self.transport.close()

    def frame(self, opcode, data):
        length = len(data)
        mask = os.urandom(4)
        if length < 126:
            header = bytes((128|opcode, 128|length))
        else:
            header = bytes((128|opcode, 254)) + struct.pack(">H",length)
        payload = bytearray(data)
        for i in range(length):
            payload[i] ^= mask[i % 4]
        write_all(self.sock, header+mask)
        write_all(self.sock, payload)

    def send(self, event):
        self.frame(1, json.dumps(event).encode())

    def receive(self, write_pcm=None):
        message = bytearray()
        audio_message = None
        total = 0
        started = False
        while True:
            a,b = read_exact(self.sock,2)
            opcode, length = a & 15, b & 127
            if a & 112 or b & 128:
                raise ValueError("Unsupported WSS frame")
            if length == 126:
                length = struct.unpack(">H",read_exact(self.sock,2))[0]
            elif length == 127:
                length = int.from_bytes(read_exact(self.sock,8),"big")
            if opcode >= 8 and (length > 125 or not (a & 128)):
                raise ValueError("Invalid control frame")
            if opcode == 8:
                raise OSError("Voice session closed")
            if opcode == 9:
                self.frame(10,read_exact(self.sock,length))
                continue
            if opcode == 10:
                read_exact(self.sock,length)
                continue
            if opcode != (0 if started else 1):
                raise ValueError("Unexpected WSS frame")
            total += length
            if total > (MAX_AUDIO_MESSAGE if write_pcm else MAX_MESSAGE):
                raise ValueError("Voice packet too large: %d" % total)
            if write_pcm and total > 8192 and audio_message is None:
                audio_message = AudioMessage(write_pcm)
                if message:
                    audio_message.feed(message)
                message = None
            if audio_message:
                while length:
                    count = min(1024, length)
                    audio_message.feed(read_exact(self.sock, count))
                    length -= count
            else:
                message.extend(read_exact(self.sock,length))
            started = True
            if a & 128:
                event = audio_message.event() if audio_message else json.loads(message)
                if event.get("type") == "error":
                    code = event.get("error",{}).get("code","unknown")
                    raise RuntimeError("Voice API " + str(code)[:32])
                return event


