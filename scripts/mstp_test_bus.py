"""A two-ended OS pseudo-terminal wire for native MS/TP integration tests.

Only bytes are forwarded. No BACnet requests/replies, CRCs, timing decisions or
MS/TP token state are manufactured here. This is not an RS-485 electrical test.
"""
import asyncio
import errno
import os
import pty
import struct
import tty
from collections import deque


class SerialBus:
    def __init__(self):
        self.ends = [pty.openpty(), pty.openpty()]
        self.devices = [os.ttyname(slave) for _, slave in self.ends]
        self.frames = deque(maxlen=4096)
        self.buffers = [bytearray(), bytearray()]
        self.loop = None
        self.closed = False
        self.drop = False
        for master, slave in self.ends:
            tty.setraw(slave)
            os.set_blocking(master, False)

    def start(self):
        self.loop = asyncio.get_running_loop()
        for index, (master, _) in enumerate(self.ends):
            self.loop.add_reader(master, self._forward, index)
        return self

    def _forward(self, index):
        try:
            data = os.read(self.ends[index][0], 8192)
        except OSError as exc:
            if exc.errno in {errno.EAGAIN, errno.EIO, errno.EBADF}:
                return
            raise
        if not data:
            return
        buffer = self.buffers[index]
        buffer.extend(data)
        while len(buffer) >= 8:
            start = buffer.find(b'\x55\xff')
            if start < 0:
                del buffer[:-1]
                break
            if start:
                del buffer[:start]
            if len(buffer) < 8:
                break
            length = struct.unpack('!H', buffer[5:7])[0]
            if length > 1500:
                del buffer[:2]
                continue
            total = 8 + length + (2 if length else 0)
            if len(buffer) < total:
                break
            self.frames.append({'direction':index,'type':buffer[2],'destination':buffer[3],
                                'source':buffer[4],'length':length,'raw':bytes(buffer[:total])})
            del buffer[:total]
        if not self.drop:
            os.write(self.ends[1-index][0], data)

    def close(self):
        if self.closed:
            return
        self.closed = True
        for master, slave in self.ends:
            if self.loop:
                self.loop.remove_reader(master)
            for fd in (master, slave):
                try:
                    os.close(fd)
                except OSError:
                    pass

    def __enter__(self):
        return self.start()

    def __exit__(self, *args):
        self.close()
