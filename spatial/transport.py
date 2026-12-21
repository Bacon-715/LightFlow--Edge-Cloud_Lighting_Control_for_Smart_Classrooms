"""LF4 link. Variable length counts and a circuit-to-zone map, independent of lamp positions."""

from dataclasses import asdict, dataclass
from time import perf_counter
import re

from communication import Controller
from communication.protocol import Frame, MAX_SEQ, TTL_MS, transmit, uptime_ms
from control import Lighting, valid_counts, valid_mask
from simulator import Simulator
from .layout import MAX


@dataclass(frozen=True)
class Packet:
    epoch: int
    seq: int
    stamp: int
    counts: tuple
    mapping: tuple
    mask: str

    def valid(self):
        n, c = len(self.counts), len(self.mapping)
        return (
            1 <= n <= c <= MAX
            and valid_counts(self.counts, n)
            and valid_mask(self.mask, c)
            and all(type(i) is int for i in self.mapping)
            and set(self.mapping) == set(range(1, n + 1))
            and all(type(v) is int for v in (self.epoch, self.seq, self.stamp))
            and 0 < self.epoch <= MAX_SEQ
            and 0 < self.seq <= MAX_SEQ
            and 0 <= self.stamp < 10**18
        )

    def encode(self):
        if not self.valid():
            raise ValueError("无效的 LF4 消息或回路映射")
        nums = (
            self.epoch,
            self.seq,
            self.stamp,
            len(self.counts),
            len(self.mapping),
            *self.counts,
            *self.mapping,
        )
        return ("V4 " + " ".join(map(str, nums)) + " " + self.mask).encode("ascii")


def parse(record):
    tokens = record.split(b" ")
    if (
        len(record) > 511
        or len(tokens) < 9
        or tokens[0] != b"V4"
        or not re.fullmatch(rb"[01]{1,64}", tokens[-1])
    ):
        return None
    if any(not re.fullmatch(rb"[0-9]{1,18}", t) for t in tokens[1:-1]):
        return None
    epoch, seq, stamp, n, c, *values = map(int, tokens[1:-1])
    if len(values) != n + c or not 1 <= n <= c <= MAX:
        return None
    p = Packet(epoch, seq, stamp, tuple(values[:n]), tuple(values[n:]), tokens[-1].decode("ascii"))
    return p if p.valid() else None


class SpatialBoard(Simulator):
    """A loopback-only LF4 device. The simulated capacity is the number of circuits."""

    spatial = True

    def __init__(self, room, **kwargs):
        super().__init__(**kwargs)
        self.room = room
        self._lamps = [False] * room.channels
        self._counts = [0] * room.n
        self._page = b'<!doctype html><meta charset=utf-8><title>LightFlow LF4</title><h2>LightFlow LF4</h2><pre></pre><script>async function poll(){document.querySelector("pre").textContent=JSON.stringify(await (await fetch("/status")).json(),null,2);setTimeout(poll,500)}poll()</script>'

    def status(self):
        data = super().status()
        data.update(
            firmware="1.4",
            protocol=4,
            capacity=self.room.channels,
            channelZone=list(self.room.mapping),
        )
        return data

    def _accept(self, p):
        if not isinstance(p, Packet) or not p.valid() or p.mapping != self.room.mapping:
            return b"ERR\n"
        actual = "".join(str(int(v)) for v in self._lamps)
        if not self._manual:
            for z, count in enumerate(p.counts, 1):
                pins = [i for i, k in enumerate(p.mapping) if k == z]
                bits = "".join(p.mask[i] for i in pins)
                old = "".join(actual[i] for i in pins)
                if (count and "0" in bits) or (not count and "1" in bits and bits != old):
                    return b"ERR\n"
        if not self._gate.accept(Frame(p.epoch, p.seq, p.stamp), uptime_ms(), self._manual, actual):
            return b"ERR\n"
        self._counts = list(p.counts)
        if not self._manual:
            self._set_lamps([v == "1" for v in p.mask], "lf4")
        return f"OK {p.epoch} {p.seq}\n".encode("ascii")


class Link(Controller):
    def __init__(
        self,
        room,
        settings,
        *,
        board=None,
        host="192.168.4.1",
        tcp_port=8888,
        http_port=80,
        timeout=2,
    ):
        super().__init__(
            "127.0.0.1" if board else host,
            board.tcp_port if board else tcp_port,
            board.http_port if board else http_port,
            timeout=timeout,
            simulator=board,
        )
        self.room = room
        self.logic = Lighting(settings, room.mapping)
        self.last = None
        self.preflight(self.status())

    def preflight(self, d):
        c = self.room.channels
        if (
            not isinstance(d, dict)
            or d.get("firmware") != "1.4"
            or type(d.get("capacity")) is not int
            or not c <= d["capacity"] <= MAX
        ):
            raise ValueError(f"需 LF4 固件和 {c} 路独立输出，拒绝截断或复用通道")
        if (
            any(type(d.get(key)) is not int for key in ("epoch", "seq", "uptimeMs"))
            or not 0 < d["epoch"] <= MAX_SEQ
            or not 0 <= d["seq"] <= MAX_SEQ
            or d["uptimeMs"] < 0
            or d.get("link") not in ("idle", "online", "stale")
        ):
            raise ValueError("设备会话或时钟数据无效")
        if self.simulator is None and not d.get("simulated"):
            self.room.check_board(d["capacity"])
        if d["seq"] and (d.get("protocol") != 4 or d.get("channelZone") != list(self.room.mapping)):
            raise ValueError("已有其他控制映射，请停发并在设备端切换模式后重新接入")
        if type(d.get("manualMode")) is not bool or any(
            type(d.get(str(i + 1))) is not bool for i in range(c)
        ):
            raise ValueError("回读状态缺失")
        mask = "".join("1" if d[str(i + 1)] else "0" for i in range(c))
        gpio = d.get("gpioLevels")
        if (
            not isinstance(gpio, list)
            or len(gpio) < c
            or any(type(v) is not int for v in gpio[:c])
            or gpio[:c] != list(map(int, mask))
        ):
            raise ValueError("回读的 GPIO 电平与灯态不一致")
        return mask

    def invalidate(self):
        self.logic.reset()
        self.last = None

    def apply(self, counts, at, started=None):
        started = perf_counter() if started is None else started
        try:
            data = self.status()
            before = self.preflight(data)
            manual = data["manualMode"]
            epoch, seq = data["epoch"], data["seq"]
            reset = self.last != (epoch, seq) or data["link"] != "online"
            decision = self.logic.step(at, counts, actual=before, manual=manual, reset=reset)
            age = int(1000 * (perf_counter() - started))
            if age > TTL_MS:
                raise TimeoutError("感知已超时，跳过该帧")
            packet = Packet(
                epoch,
                seq + 1,
                max(0, data["uptimeMs"] - age),
                tuple(counts),
                self.room.mapping,
                decision.mask,
            )
            transmit(packet, self.host, self.tcp_port, self.timeout)
            read = self.status()
            mask = self.preflight(read)
            if (
                read["epoch"] != epoch
                or read["seq"] != seq + 1
                or read["link"] != "online"
                or read["manualMode"] != manual
                or not valid_counts(read.get("peopleCount"), self.room.n)
                or read["peopleCount"] != list(counts)
                or mask != packet.mask
            ):
                raise ConnectionError("LF4 回执后回读的会话、人数、逻辑输出或电平不一致")
            self.last = (epoch, seq + 1)
            return dict(
                **asdict(decision),
                ack=True,
                epoch=epoch,
                seq=packet.seq,
                stamp=packet.stamp,
                before=before,
                manual=manual,
                reset=reset,
            )
        except Exception:
            self.invalidate()
            raise
