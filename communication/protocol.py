"""LF3 frames use the receiver's uptime, independent of wall-clock synchronization."""

from dataclasses import dataclass
import re
import secrets
import socket
import time

from control import valid_counts, valid_mask

TTL_MS = 2000
MAX_SEQ = 2147483647


def uptime_ms():
    return time.perf_counter_ns() // 1000000


@dataclass(frozen=True)
class Frame:
    epoch: int
    seq: int
    stamp: int
    counts: tuple | None = None
    mask: str | None = None

    def encode(self):
        head = f"{self.epoch} {self.seq} {self.stamp}"
        if self.counts is None and self.mask is None:
            return ("P3 " + head).encode("ascii")
        if not valid_counts(self.counts) or not valid_mask(self.mask):
            raise ValueError("无效 V3 帧")
        return ("V3 " + head + " " + " ".join(map(str, self.counts)) + " " + self.mask).encode(
            "ascii"
        )


def parse(record):
    tokens = record.split(b" ")
    if not ((tokens[0] == b"P3" and len(tokens) == 4) or (tokens[0] == b"V3" and len(tokens) == 8)):
        return None
    if not all(re.fullmatch(rb"[0-9]{1,18}", v) for v in tokens[1:]):
        return None
    args = [int(x) for x in tokens[1:4]]
    if args[0] > MAX_SEQ or args[1] > MAX_SEQ:
        return None
    if len(tokens) == 4:
        return Frame(*args)
    counts = tuple(int(x) for x in tokens[4:7])
    mask = tokens[-1].decode("ascii")
    return Frame(*args, counts, mask) if valid_counts(counts) and valid_mask(mask) else None


class Gate:
    """Used under simulator lock. The firmware has the same rules in protocol.hpp."""

    def __init__(self):
        self.epoch = secrets.randbelow(MAX_SEQ - 1) + 1
        self.seq = 0
        self.received = None
        self.stamp = 0

    def rotate(self):
        self.epoch = self.epoch % MAX_SEQ + 1
        self.seq = self.stamp = 0
        self.received = None

    def link(self, now):
        if self.received is None:
            return "idle"
        return "online" if now - self.received <= TTL_MS else "stale"

    def accept(self, packet, now, manual, actual):
        if packet.epoch != self.epoch or packet.seq != self.seq + 1 or packet.seq > MAX_SEQ:
            return False
        if not 0 <= now - packet.stamp <= TTL_MS or packet.stamp < self.stamp:
            return False
        if packet.counts is not None and not manual:
            for i, n in enumerate(packet.counts):
                p = packet.mask[i * 2 : i * 2 + 2]
                if n and p != "11" or not n and p not in ("00", actual[i * 2 : i * 2 + 2]):
                    return False
        self.seq = packet.seq
        self.stamp = packet.stamp
        self.received = now
        return True


def transmit(packet, host, port, timeout):
    with socket.create_connection((host, port), timeout=timeout) as sock:
        sock.sendall(packet.encode())
        sock.shutdown(socket.SHUT_WR)
        with sock.makefile("rb") as stream:
            ack = stream.readline(48)
    if ack != f"OK {packet.epoch} {packet.seq}\n".encode():
        raise ConnectionError("设备回执缺失或会话和序号不匹配")
