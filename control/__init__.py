"""Deterministic, causal lighting decisions. There is no clock or transport in this module."""

from collections import deque
from dataclasses import dataclass
import math

MODES = ("immediate", "delay", "vote", "adaptive", "adaptive-v2")
DARK = "000000"


def valid_counts(counts, zones=3):
    return (
        isinstance(counts, (tuple, list))
        and len(counts) == zones
        and all(type(n) is int and n >= 0 for n in counts)
        and sum(counts) <= 100
    )


def valid_mask(mask, channels=6):
    return isinstance(mask, str) and len(mask) == channels and set(mask) <= set("01")


@dataclass(frozen=True)
class Settings:
    policy: str = "delay"
    delays: tuple = (60.0, 60.0, 60.0)
    window: int = 5
    max_gap: float = 1.5
    zones: int = 3

    def __post_init__(self):
        if self.policy not in MODES:
            raise ValueError("未知控灯策略")
        if type(self.zones) is not int or not 1 <= self.zones <= 64:
            raise ValueError("需要 1～64 个分区")
        if len(self.delays) != self.zones or not all(
            type(v) in (int, float) and math.isfinite(v) and 0 < v <= 600 for v in self.delays
        ):
            raise ValueError("每区关灯延时应大于 0，且不超过 600 秒")
        if type(self.window) is not int or self.window % 2 != 1 or not 3 <= self.window <= 61:
            raise ValueError("投票窗口应为 3～61 之间的奇数")
        if not math.isfinite(self.max_gap) or self.max_gap <= 0:
            raise ValueError("最大采样间隔必须为正数")
        object.__setattr__(self, "delays", tuple(self.delays))

    @classmethod
    def from_args(cls, args):
        return cls(
            args.policy, tuple(args.zone_delays or [args.delay] * 3), args.vote_window, args.max_gap
        )


@dataclass
class _Memory:
    votes: deque
    first_zero: float | None = None
    since: float | None = None
    risk_until: float = -1
    hold: float = 0.0
    visible_since: float | None = None
    recovered_at: float | None = None
    recovered_gap: float = 0.0

    def adaptive_delay(self, at, base):
        """Freeze the duration at the first zero. Both contributions are in seconds."""
        visible = 0.0 if self.visible_since is None else at - self.visible_since
        decay = 0.0 if self.recovered_at is None else max(0.0, 1 - (at - self.recovered_at) / base)
        presence = min(base / 2, visible)
        repeat = min(base / 2, 2 * self.recovered_gap) * decay
        return min(600.0, base + presence + repeat)


@dataclass(frozen=True)
class Decision:
    mask: str
    states: tuple
    remaining: tuple
    reason: tuple


class Lighting:
    """One state machine per zone. Mapping lists one 1-based zone for every electrical circuit."""

    def __init__(self, settings=Settings(), mapping=(1, 1, 2, 2, 3, 3)):
        self.settings = settings
        self.mapping = tuple(mapping)
        if (
            not 1 <= len(mapping) <= 64
            or any(type(z) is not int for z in mapping)
            or set(mapping) != set(range(1, settings.zones + 1))
        ):
            raise ValueError("每个分区至少需要一个独立回路")
        self.outputs = tuple(
            tuple(i for i, z in enumerate(mapping) if z == k) for k in range(1, settings.zones + 1)
        )
        self.mask = "0" * len(mapping)
        self.last = None
        self.reset()

    def reset(self):
        """Forget evidence. Preserve the last outputs while awaiting reliable observations."""
        self.zones = [
            _Memory(deque(maxlen=self.settings.window)) for _ in range(self.settings.zones)
        ]

    def step(self, at, counts, *, actual=None, manual=False, reset=False):
        if not math.isfinite(at) or at < 0 or (self.last is not None and at <= self.last):
            raise ValueError("采样时间必须非负且严格递增")
        if actual is not None and not valid_mask(actual, len(self.mapping)):
            raise ValueError("灯态位数与回路数不一致")
        if counts is not None and not valid_counts(counts, self.settings.zones):
            raise ValueError("每区需要一个非负整数，总人数不超过 100")
        if actual is not None and actual != self.mask:
            reset = True
            self.mask = actual
        gap = self.last is not None and at - self.last > self.settings.max_gap + 1e-9
        self.last = at
        if reset or gap or manual or counts is None:
            self.reset()
        if manual or counts is None:
            state = "manual" if manual else "invalid"
            return Decision(
                self.mask,
                (state,) * self.settings.zones,
                (None,) * self.settings.zones,
                ("override" if manual else "no_observation",) * self.settings.zones,
            )
        outputs = list(self.mask)
        states = []
        waits = []
        reasons = []
        for i, n in enumerate(counts):
            pair = "".join(self.mask[j] for j in self.outputs[i])
            lamps, state, remaining, reason = self._zone(i, pair, n, at)
            for j, v in zip(self.outputs[i], lamps, strict=True):
                outputs[j] = v
            states.append(state)
            waits.append(remaining)
            reasons.append(reason)
        self.mask = "".join(outputs)
        return Decision(self.mask, tuple(states), tuple(waits), tuple(reasons))

    def _zone(self, i, pair, n, at):
        cfg = self.settings
        z = self.zones[i]
        z.votes.append(n > 0)
        if n > 0:
            if cfg.policy == "adaptive-v2":
                if z.first_zero is not None and "1" in pair:
                    z.recovered_gap = at - z.first_zero
                    z.recovered_at = at
                    z.visible_since = at
                elif z.visible_since is None:
                    z.visible_since = at
            if z.first_zero is not None and at - z.first_zero <= cfg.delays[i] and "1" in pair:
                z.risk_until = at + 30.0
            z.first_zero = z.since = None
            return "1" * len(pair), "occupied", 0.0, "positive"
        if "1" not in pair or cfg.policy == "immediate":
            z.since = z.first_zero = None
            return (
                "0" * len(pair),
                "empty",
                0.0,
                "immediate" if cfg.policy == "immediate" else "already_off",
            )
        if z.first_zero is None:
            z.first_zero = at
        if cfg.policy in ("vote", "adaptive") and z.votes.count(False) < cfg.window // 2 + 1:
            return pair, "pending", None, "voting"
        if z.since is None:
            z.since = at
            z.hold = cfg.delays[i]
            if cfg.policy == "adaptive" and at < z.risk_until:
                z.hold = min(600.0, 2 * z.hold)
            elif cfg.policy == "adaptive-v2":
                z.hold = z.adaptive_delay(at, cfg.delays[i])
        remaining = z.hold - (at - z.since)
        if remaining > 1e-9:
            return (
                pair,
                "pending",
                round(remaining, 6),
                "extended" if z.hold > cfg.delays[i] else "waiting",
            )
        z.since = z.first_zero = None
        z.visible_since = z.recovered_at = None
        z.recovered_gap = 0.0
        return "0" * len(pair), "empty", 0.0, "confirmed"
