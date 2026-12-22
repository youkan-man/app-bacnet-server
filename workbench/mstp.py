"""Native MS/TP link: BACpypes NPDU <-> isolated pinned C token/RS-485 stack.

No shell, UDP/IP tunnelling, fake APDU replies or Python token-state machine.
The native bridge's SEND ACK means queue acceptance, never remote application ACK.
"""
from __future__ import annotations

import asyncio
from collections import deque
from pathlib import Path
import os
import stat
import struct
import sys

from bacpypes3.basetypes import NetworkType
from bacpypes3.comm import Server
from bacpypes3.local.device import DeviceObject
from bacpypes3.local.networkport import NetworkPortObject
from bacpypes3.pdu import LocalBroadcast, LocalStation, PDU
from bacpypes3.primitivedata import ObjectType
from bacpypes3.vendor import get_vendor_info
from .errors import WorkbenchError

MAX_NPDU = 501
COUNTERS = ("transmitted_frames", "received_valid_frames", "received_invalid_frames",
            "received_other_frames", "transmitted_pdus", "received_pdus", "lost_tokens",
            "bad_crc", "poll_for_master")


def station(value: str, master: bool = False) -> LocalStation:
    if not isinstance(value, str) or not value.isascii() or not value.isdecimal():
        raise WorkbenchError("invalid_mstp_address", "Use a decimal MS/TP MAC address", 422)
    number = int(value)
    if not 0 <= number <= (127 if master else 254):
        raise WorkbenchError("invalid_mstp_address", "MS/TP MAC is outside its valid range", 422)
    return LocalStation(bytes([number]))


class MSTPLink(Server[PDU]):
    def __init__(self, network, helper: Path, event_sink=None):
        super().__init__()
        self.network, self.helper, self.event_sink = network, Path(helper), event_sink
        self.address = station(network.address, master=True)
        self.process = None
        self._ready = asyncio.Event()
        self._started = False
        self._closing = False
        self._close_task = None
        self._tasks: list[asyncio.Task] = []
        self._pending = {}
        self._next_id = 0
        self._write_lock = asyncio.Lock()
        self._slots = asyncio.Semaphore(8)
        self._incoming = asyncio.Queue(maxsize=128)
        self._stderr = deque(maxlen=8)
        self.last_error = None
        self.counters = dict.fromkeys(COUNTERS, 0)
        self.dropped_pdus = 0
        self._stats_future = None

    @property
    def is_ready(self):
        return self._ready.is_set() and not self._closing and self.process is not None and self.process.returncode is None and self.last_error is None

    def status(self):
        return {"ready": self.is_ready, "device": self.network.mstp.device,
                "mac": int.from_bytes(self.address.addrAddr, "big"),
                "baud": self.network.mstp.baud, "max_master": self.network.mstp.max_master,
                "max_info_frames": self.network.mstp.max_info_frames,
                "last_error": self.last_error, "dropped_pdus": self.dropped_pdus,
                "counters": dict(self.counters)}

    async def ready(self):
        if not self._started:
            self._started = True
            if sys.platform != "linux":
                raise WorkbenchError("mstp_platform", "Native MS/TP requires Linux", 422)
            device = Path(self.network.mstp.device).resolve(strict=True)
            if not device.is_relative_to("/dev") or not stat.S_ISCHR(device.stat().st_mode):
                raise WorkbenchError("mstp_device", "MS/TP requires a /dev/ character TTY, not a file", 422)
            if not self.helper.is_absolute() or not self.helper.is_file() or not os.access(self.helper, os.X_OK):
                raise WorkbenchError("mstp_helper_missing", "Native MS/TP bridge is not installed; use the MS/TP-enabled image", 422)
            cfg = self.network.mstp
            self.process = await asyncio.create_subprocess_exec(
                str(self.helper), str(device), str(int.from_bytes(self.address.addrAddr, "big")),
                str(cfg.baud), str(cfg.max_master), str(cfg.max_info_frames),
                stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE, limit=4096,
            )
            self._tasks = [asyncio.create_task(self._read_messages(), name="mstp-ipc"),
                           asyncio.create_task(self._receive_pdus(), name="mstp-npdu"),
                           asyncio.create_task(self._read_errors(), name="mstp-stderr")]
        await self._ready.wait()
        if not self.is_ready:
            raise WorkbenchError("mstp_startup_failed", self.last_error or "MS/TP helper exited before readiness", 422)

    async def _read_errors(self):
        try:
            # Drain bounded chunks so a noisy native process cannot deadlock or
            # grow memory. Details are never interpreted as protocol data.
            while chunk := await self.process.stderr.read(512):
                self._stderr.append(chunk.decode("utf-8", "replace"))
        except asyncio.CancelledError:
            raise

    def _fail(self, message):
        if not self._closing:
            self.last_error = message[:512]
            if self.event_sink:
                self.event_sink("mstp.transport_failed", {"error": self.last_error})
        self._ready.set()  # Wake an incomplete startup without claiming ready.
        for future in list(self._pending.values()):
            if not future.done():
                future.set_exception(WorkbenchError("mstp_disconnected", message, 503, "unknown"))
        if self._stats_future and not self._stats_future.done():
            self._stats_future.set_exception(WorkbenchError("mstp_disconnected", message, 503))

    async def _read_messages(self):
        try:
            seen_ready = False
            while True:
                kind, size = struct.unpack("!BH", await self.process.stdout.readexactly(3))
                if size > MAX_NPDU + 2:
                    raise ValueError("Oversized native MS/TP frame")
                body = await self.process.stdout.readexactly(size)
                if kind == 0 and body == struct.pack("!BH", 1, MAX_NPDU) and not seen_ready:
                    seen_ready = True
                    self._ready.set()
                elif kind == 2 and size == 5 and seen_ready:
                    identifier, accepted = struct.unpack("!IB", body)
                    if accepted not in (0, 1):
                        raise ValueError("Invalid native queue acknowledgement")
                    pending = self._pending.get(identifier)
                    if pending and not pending.done():
                        pending.set_result(bool(accepted))
                elif kind == 3 and 4 <= size <= MAX_NPDU + 2 and seen_ready:
                    if body[0] == 255 or body[2] != 1 or body[1] not in (self.address.addrAddr[0], 255):
                        raise ValueError("Invalid source or NPDU from native bridge")
                    pdu = PDU(body[2:], source=LocalStation(body[:1]),
                              destination=LocalBroadcast() if body[1] == 255 else self.address)
                    try:
                        self._incoming.put_nowait(pdu)
                    except asyncio.QueueFull:
                        self.dropped_pdus += 1
                elif kind == 4 and size == 36 and seen_ready:
                    self.counters = dict(zip(COUNTERS, struct.unpack("!9I", body)))
                    if self._stats_future and not self._stats_future.done():
                        self._stats_future.set_result(dict(self.counters))
                else:
                    raise ValueError("Malformed native MS/TP protocol response")
        except asyncio.CancelledError:
            raise
        except (asyncio.IncompleteReadError, OSError, ValueError) as exc:
            if isinstance(exc, asyncio.IncompleteReadError):
                code = await self.process.wait()
                detail = "".join(self._stderr)[-320:].strip()
                self._fail(f"Native MS/TP helper exited ({code}): {detail}")
            else:
                self._fail(str(exc) or "Native MS/TP connection closed")
            if self.process.returncode is None:
                self.process.terminate()

    async def _receive_pdus(self):
        while True:
            pdu = await self._incoming.get()
            try:
                # Separate worker: processing an APDU can send a reply and await
                # queue ACK; the reader must remain free to consume that ACK.
                await self.response(pdu)
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                self.dropped_pdus += 1
                if self.event_sink:
                    self.event_sink("mstp.npdu_rejected", {"error": str(exc)[:256]})
            finally:
                self._incoming.task_done()

    async def _send(self, kind, body=b""):
        if not self.is_ready:
            raise WorkbenchError("mstp_disconnected", self.last_error or "MS/TP is not open", 503)
        async with self._write_lock:
            try:
                self.process.stdin.write(struct.pack("!BH", kind, len(body)) + body)
                await self.process.stdin.drain()
            except (BrokenPipeError, ConnectionResetError) as exc:
                self._fail("MS/TP helper pipe disconnected")
                raise WorkbenchError("mstp_disconnected", "MS/TP helper disconnected", 503, "unknown") from exc

    async def indication(self, pdu):
        raw = bytes(pdu.pduData)
        if not 2 <= len(raw) <= MAX_NPDU or raw[0] != 1:
            raise WorkbenchError("mstp_npdu_size", "MS/TP NPDU must be 2..501 bytes", 422)
        destination = pdu.pduDestination
        if isinstance(destination, LocalBroadcast):
            mac = 255
        elif isinstance(destination, LocalStation) and len(destination.addrAddr) == 1:
            mac = destination.addrAddr[0]
            if mac == 255:
                raise ValueError("Use an explicit LocalBroadcast for MS/TP broadcast")
        else:
            raise ValueError("MS/TP link requires a one-octet local destination")
        async with self._slots:
            self._next_id = self._next_id % 0xFFFFFFFF + 1
            identifier = self._next_id
            future = asyncio.get_running_loop().create_future()
            self._pending[identifier] = future
            try:
                async with asyncio.timeout(2):
                    await self._send(1, struct.pack("!IB", identifier, mac) + raw)
                    if not await future:
                        raise WorkbenchError("mstp_queue_full", "Native MS/TP send queue is full", 503)
            finally:
                self._pending.pop(identifier, None)
                if not future.done():
                    future.cancel()

    async def statistics(self):
        if self._stats_future is not None:
            return await asyncio.wait_for(asyncio.shield(self._stats_future), 2)
        future = self._stats_future = asyncio.get_running_loop().create_future()
        try:
            async with asyncio.timeout(2):
                await self._send(4)
                return await future
        finally:
            self._stats_future = None
            if not future.done():
                future.cancel()

    def close(self):
        if self._close_task is None:
            self._closing = True
            self._close_task = asyncio.create_task(self._shutdown(), name="mstp-close")

    async def aclose(self):
        self.close()
        await self._close_task

    async def _shutdown(self):
        self._fail("MS/TP transport stopped")
        if self.process:
            if self.process.stdin:
                self.process.stdin.close()
            if self.process.returncode is None:
                try:
                    self.process.terminate()
                except ProcessLookupError:
                    pass
                try:
                    await asyncio.wait_for(self.process.wait(), 2)
                except asyncio.TimeoutError:
                    self.process.kill()
                    await self.process.wait()
        for task in self._tasks:
            task.cancel()
        await asyncio.gather(*self._tasks, return_exceptions=True)
        self._pending.clear()
        while not self._incoming.empty():
            self._incoming.get_nowait()
            self._incoming.task_done()


class MSTPPort(NetworkPortObject):
    _vendor_id = None

    @property
    def address(self):
        return LocalStation(self.macAddress)

    async def write_property(self, attr, value, index=None, priority=None):
        # Do not acknowledge metadata changes that were not applied to hardware.
        from bacpypes3.basetypes import PropertyIdentifier
        from bacpypes3.errors import PropertyError
        name = PropertyIdentifier(attr).attr if isinstance(attr, (str, int)) else str(attr)
        if name in {"macAddress", "networkType", "networkNumber", "linkSpeed", "maxManager", "maxInfoFrames", "outOfService"}:
            raise PropertyError("writeAccessDenied")
        return await super().write_property(attr, value, index, priority)


class MSTPApplicationMixin:
    def add_object(self, obj):
        if not isinstance(obj, MSTPPort):
            return super().add_object(obj)
        if obj.objectName in self.objectName or obj.objectIdentifier in self.objectIdentifier:
            raise ValueError("Duplicate MS/TP Network Port")
        link = MSTPLink(self._mstp_network, self._mstp_helper,
                        lambda k, d: self.event_sink(k, d) if self.event_sink else None)
        self.objectName[obj.objectName] = obj
        self.objectIdentifier[obj.objectIdentifier] = obj
        obj._app = self
        self.link_layers[obj.objectIdentifier] = link
        self.nsap.bind(link, net=obj.networkNumber or None, address=link.address)


def build_mstp_application(cls, profile, helper):
    vendor = get_vendor_info(profile.device.vendor_id)
    device_cls = vendor.registered_object_classes.get(ObjectType.device, DeviceObject)
    device = device_cls(objectIdentifier=("device", profile.device.instance), objectName=profile.device.name,
                        maxApduLengthAccepted=480)
    app = cls.from_object_list([device])
    app._mstp_network, app._mstp_helper = profile.network, helper
    cfg = profile.network.mstp
    try:
        app.add_object(MSTPPort(objectIdentifier=("network-port", 1), objectName="NetworkPort-1",
            networkType=NetworkType.mstp, protocolLevel="bacnet-application",
            networkNumber=profile.network.network_number,
            networkNumberQuality="configured" if profile.network.network_number else "unknown",
            macAddress=station(profile.network.address, master=True).addrAddr,
            linkSpeed=float(cfg.baud), maxManager=cfg.max_master, maxInfoFrames=cfg.max_info_frames,
            statusFlags=[0, 0, 0, 0], reliability="no-fault-detected", outOfService=False,
            changesPending=False, apduLength=480))
        return app
    except BaseException:
        app.close()
        raise
