"""V1.3 control path. Commands carry both observations and a separate output mask."""

from dataclasses import asdict
from http.client import HTTPException
import json
from time import perf_counter
from communication import Controller
from communication.protocol import Frame, TTL_MS, transmit
from control import Lighting

IO_ERRORS = (OSError, HTTPException, KeyError, TypeError, ValueError, AttributeError)


def observed(status):
    if (
        any(type(status.get(str(i))) is not bool for i in range(1, 7))
        or type(status["manualMode"]) is not bool
    ):
        raise ValueError("灯态或模式不完整")
    return "".join("1" if status[str(i)] else "0" for i in range(1, 7))


def encode(at, before, manual, reset, decision, packet):
    return json.dumps(
        {
            "time": at,
            "before": before,
            "manual": manual,
            "reset": reset,
            **asdict(decision),
            "epoch": packet.epoch,
            "seq": packet.seq,
            "stamp": packet.stamp,
        },
        separators=(",", ":"),
        allow_nan=False,
    )


class TemporalController(Controller):
    def __init__(self, *args, settings, **kwargs):
        super().__init__(*args, **kwargs)
        self.logic = Lighting(settings)
        self.last_packet = None

    def invalidate(self):
        # Never count missing frames or an offline period toward a vacancy.
        self.logic.reset()
        self.last_packet = None

    def heartbeat(self):
        data = self.status()
        if data.get("firmware") not in ("1.3","1.4"):
            raise ValueError("V1.3 延时控制需要配套固件或内置模拟器")
        packet = Frame(data["epoch"], data["seq"] + 1, data["uptimeMs"])
        transmit(packet, self.host, self.tcp_port, self.timeout)
        self.invalidate()

    def apply_at(self, counts, at, start):
        state = {"ack": 0}
        try:
            data = self.status()
            if data.get("firmware") not in ("1.3","1.4"):
                raise ValueError("协议版本不匹配")
            before = observed(data)
            manual = data["manualMode"]
            epoch, seq = data["epoch"], data["seq"]
            reset = self.last_packet != (epoch, seq) or data["link"] != "online"
            decision = self.logic.step(at, counts, actual=before, manual=manual, reset=reset)
            age_ms = int(1000 * (perf_counter() - start))
            if age_ms > TTL_MS:
                raise TimeoutError("本帧经过的时间已超出有效期")
            packet = Frame(epoch, seq + 1, max(0, data["uptimeMs"] - age_ms), counts, decision.mask)
            state["decision"] = encode(at, before, manual, reset, decision, packet)
        except IO_ERRORS as exc:
            self.invalidate()
            return {"error_type": "preflight", "error_detail": str(exc)}
        sent = perf_counter()
        try:
            transmit(packet, self.host, self.tcp_port, self.timeout)
            state["ack"] = 1
        except OSError as exc:
            state.update(error_type="communication", error_detail=str(exc))
        state["communication_ms"] = round(1000 * (perf_counter() - sent), 3)
        try:
            now = self.status()
            mask = observed(now)
            state.update(control_mode="manual" if now["manualMode"] else "auto", lamp_states=mask)
            if state["ack"] and (
                now["epoch"] != epoch
                or now["seq"] != packet.seq
                or now["peopleCount"] != list(counts)
                or mask != decision.mask
                or manual != now["manualMode"]
            ):
                state.update(error_type="mismatch", error_detail="期间模式改变或输出与回执不一致")
        except IO_ERRORS as exc:
            if "error_type" not in state:
                state.update(error_type="status", error_detail=str(exc))
        if state.get("error_type"):
            self.invalidate()
        else:
            self.last_packet = (packet.epoch, packet.seq)
        return state
