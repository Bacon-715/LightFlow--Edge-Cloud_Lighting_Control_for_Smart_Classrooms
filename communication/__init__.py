"""Transport compatible with the V1.1 ESP32-S3; the default runner only uses localhost."""

from http.client import HTTPConnection, HTTPException
import json
from time import perf_counter

from pc.send_detect import send_counts


class Controller:
    def __init__(self, host, tcp_port, http_port, *, timeout=2, simulator=None):
        self.host, self.tcp_port, self.http_port = host, tcp_port, http_port
        self.simulator, self.timeout = simulator, timeout

    def status(self):
        if self.simulator is not None:
            return self.simulator.status()
        conn = HTTPConnection(self.host, self.http_port, timeout=self.timeout)
        try:
            conn.request("GET", "/status")
            r = conn.getresponse()
            if r.status != 200:
                raise ConnectionError(f"HTTP {r.status}")
            return json.loads(r.read(4096))
        finally:
            conn.close()

    def apply(self, counts):
        start = perf_counter()
        state = {"ack": 0}
        try:
            send_counts(counts, self.host, self.tcp_port, timeout=self.timeout)
            state["ack"] = 1
        except OSError as error:
            state.update(error_type="communication", error_detail=str(error))
        state["communication_ms"] = round(1000 * (perf_counter() - start), 3)
        try:
            data = self.status()
            if not isinstance(data.get("manualMode"), bool) or any(
                type(data.get(str(i))) is not bool for i in range(1, 7)
            ):
                raise ValueError("设备未返回完整的模式与六灯状态")
            lamps = "".join(str(int(data[str(i)])) for i in range(1, 7))
            mode = "manual" if data["manualMode"] else "auto"
            state.update(control_mode=mode, lamp_states=lamps)
            if state["ack"] and (
                data.get("peopleCount") != list(counts)
                or mode == "auto"
                and lamps != "".join("11" if n else "00" for n in counts)
            ):
                state.update(error_type="mismatch", error_detail="设备状态与最新人数不一致")
        except (OSError, HTTPException, ValueError, AttributeError, TypeError, KeyError) as error:
            if "error_type" not in state:
                state.update(error_type="status", error_detail=str(error))
        return state
