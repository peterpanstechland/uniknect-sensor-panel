"""Buffered EC200U TCP stream for TLS. The caller supplies an exclusive AT port."""

import io
from time import ticks_ms, ticks_diff, sleep_ms
from ubinascii import hexlify


class BufferedTCP(io.IOBase):
    """Use PDP context 1. The UART must have a bounded read timeout."""

    def __init__(self, uart, host, port, socket_id=11):
        if not host or any(c not in "abcdefghijklmnopqrstuvwxyz0123456789.-" for c in host):
            raise ValueError("Invalid hostname")
        if not 1 <= port <= 65535 or not 0 <= socket_id <= 11:
            raise ValueError("Invalid socket parameters")
        self.uart = uart
        self.socket_id = socket_id
        self.active = False
        self.remote_closed = False
        self.closed_urc = b'+QIURC: "closed",%d' % socket_id
        self.command("AT+QISTATE=1,%d" % socket_id)
        if self.wait(b"OK", b"+QISTATE:").startswith(b"+QISTATE:"):
            self.wait(b"OK")
            raise OSError("Modem socket already in use")
        self.command('AT+QIOPEN=1,%d,"TCP","%s",%d,0,0' % (socket_id, host, port))
        self.wait(b"OK")
        result = self.wait(b"+QIOPEN: %d," % socket_id, timeout=85000)
        if int(result.split(b",")[-1]):
            raise OSError("Modem TCP open failed")
        self.active = True

    def command(self, command):
        packet = command.encode() + b"\r"
        if self.uart.write(packet) != len(packet):
            raise OSError("Incomplete AT command")

    def wait(self, expected, alternate=None, timeout=12000):
        start = ticks_ms()
        while ticks_diff(ticks_ms(), start) < timeout:
            raw = self.uart.readline()
            if not raw:
                continue
            line = raw.strip()
            if line == self.closed_urc:
                self.remote_closed = True
            if line in (b"ERROR", b"SEND FAIL") or line.startswith(b"+CME ERROR:"):
                raise OSError("Modem rejected socket operation")
            if line == expected or (expected[-1:] in (b":", b",") and line.startswith(expected)):
                return line
            if alternate and line.startswith(alternate):
                return line
        raise OSError("Modem response timeout")

    def write(self, data):
        if not self.active:
            raise OSError("Socket closed")
        length = min(512, len(data))
        if length:
            self.command('AT+QISENDEX=%d,"%s"' % (
                self.socket_id, hexlify(data[:length]).decode()))
            self.wait(b"SEND OK")
        return length

    def readinto(self, buf):
        if not self.active or not len(buf):
            return 0
        # Leave headroom for framing and URCs in the 1 KiB STM32 DMA ring.
        wanted = min(len(buf), 512)
        start = ticks_ms()
        while ticks_diff(ticks_ms(), start) < 30000:
            self.command("AT+QIRD=%d,%d" % (self.socket_id, wanted))
            count = int(self.wait(b"+QIRD:").split(b":", 1)[1])
            if not 0 <= count <= wanted:
                raise OSError("Invalid modem byte count")
            offset = 0
            while offset < count:
                data = self.uart.read(count - offset)
                if not data:
                    raise OSError("Truncated modem payload")
                buf[offset:offset + len(data)] = data
                offset += len(data)
            self.wait(b"OK")
            if count or self.remote_closed:
                return count
            sleep_ms(20)
        raise OSError("TCP receive timeout")

    def close(self):
        if self.active:
            self.active = False
            self.command("AT+QICLOSE=%d,1" % self.socket_id)
            self.wait(b"OK")

    def ioctl(self, request, arg):
        if request == 4:  # MicroPython MP_STREAM_CLOSE
            self.close()
            return 0
        return -1
