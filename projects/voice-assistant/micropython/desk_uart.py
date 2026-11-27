"""Borrow the initialized UniKnect F413 modem UART between vendor API calls."""

import os
import time
import machine
import uctypes


class ModemPort:
    # This firmware already receives USART6 on DMA2 stream 1 in a 1024-byte
    # circular buffer. Reinitializing pyb.UART(6) disables the vendor receiver.
    STATUS = 0x40011400
    DATA = 0x40011404
    STREAM = 0x40026428
    CAPACITY = 1024

    def __init__(self):
        reg = machine.mem32
        flags = reg[self.STREAM]
        self.base = reg[self.STREAM + 12]
        if ("F413" not in os.uname().machine or reg[self.STREAM + 8] != self.DATA
                or (flags & 0x701) != 0x501 or (flags >> 25) & 7 != 5
                or not 0x20000000 <= self.base <= 0x20050000 - self.CAPACITY
                or reg[self.STREAM + 4] > self.CAPACITY):
            raise OSError("Unsupported modem DMA configuration")
        self.pending = b""
        self.cursor = self.position()
        self.write(b"AT\r")
        if self.readline() != b"\r\n" or self.readline() != b"OK\r\n":
            raise OSError("Modem UART buffer check failed")

    def position(self):
        return (self.CAPACITY - machine.mem32[self.STREAM + 4]) % self.CAPACITY

    def write(self, data):
        # Other vendor calls (audio, UFS) may have used the port in between
        # transactions. Only consume the response to this command.
        self.cursor = self.position()
        self.pending = b""
        start = time.ticks_ms()
        for value in data:
            while not machine.mem32[self.STATUS] & 128:
                if time.ticks_diff(time.ticks_ms(), start) > 1500:
                    raise OSError("USART6 transmit timeout")
            machine.mem32[self.DATA] = value
        return len(data)

    def poll(self):
        end = self.position()
        pos = self.cursor
        if end == pos:
            return
        if end < pos:
            self.pending += uctypes.bytes_at(self.base + pos, self.CAPACITY - pos)
            pos = 0
        if end > pos:
            self.pending += uctypes.bytes_at(self.base + pos, end - pos)
        self.cursor = end

    def take(self, size):
        data = self.pending[:size]
        self.pending = self.pending[size:]
        return data

    def read(self, size):
        start = time.ticks_ms()
        while not self.pending and time.ticks_diff(time.ticks_ms(), start) < 500:
            self.poll()
            if not self.pending:
                time.sleep_ms(1)
        return self.take(size)

    def readline(self):
        start = time.ticks_ms()
        while time.ticks_diff(time.ticks_ms(), start) < 500:
            self.poll()
            end = self.pending.find(b"\n")
            if end >= 0:
                return self.take(end + 1)
            if len(self.pending) > 512:
                raise OSError("Invalid AT response line")
            time.sleep_ms(1)
        return b""
