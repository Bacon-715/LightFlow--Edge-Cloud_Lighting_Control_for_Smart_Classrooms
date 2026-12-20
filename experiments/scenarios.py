"""Scripted traces. Each segment specifies seconds, reference occupancy, and optional observation."""

from dataclasses import dataclass


@dataclass(frozen=True)
class Scene:
    name: str
    group: str
    description: str
    segments: tuple

    def samples(self, hz):
        if hz not in (2, 4, 8):
            raise ValueError("支持 2、4、8 Hz")
        i = 0
        for seg in self.segments:
            duration, truth = seg[:2]
            seen = seg[2] if len(seg) == 3 else truth
            if int(duration * hz) != duration * hz:
                raise ValueError("区间需完整落在采样网格上")
            for _ in range(int(duration * hz)):
                yield i / hz, tuple(map(int, truth)), (
                    None if seen is None else tuple(map(int, seen))
                ), 1 / hz
                i += 1


# All selection scenes finish with at least 250 empty seconds, beyond even the longest
# double-delay trial. The 40 s reference has a deliberately short, finite horizon.
END = (255, "000")
SCENES = (
    Scene(
        "参考算例",
        "reference",
        "前区漏检 3 秒，再断流 2 秒。第 25 秒真实离场。",
        ((10, "100"), (3, "100", "000"), (2, "100", None), (10, "100"), (15, "000")),
    ),
    Scene(
        "正常进出",
        "selection",
        "三区先后入场和离开，没有检测错误。",
        ((5, "000"), (12, "100"), (17, "110"), (8, "111"), (9, "011"), (7, "001"), END),
    ),
    Scene(
        "前排遮挡",
        "selection",
        "前区有人，分别漏检 1 秒、3 秒和 8 秒。",
        (
            (8, "110"),
            (1, "110", "010"),
            (7, "110"),
            (3, "110", "010"),
            (12, "110"),
            (8, "110", "010"),
            (14, "110"),
            END,
        ),
    ),
    Scene(
        "静坐漏检",
        "selection",
        "中区静坐，输出连续 20 秒为零，前区已真正离场。",
        ((10, "110"), (20, "010", "000"), (20, "010"), END),
    ),
    Scene(
        "低头与遮挡",
        "selection",
        "后区先短暂漏检，恢复后又连续漏检 42 秒。",
        ((15, "001"), (2, "001", "000"), (10, "001"), (42, "001", "000"), (10, "001"), END),
    ),
    Scene(
        "跨区移动",
        "selection",
        "从前区经中区到后区，边界处前区和中区出现间歇漏检。",
        (
            (16, "100"),
            (2, "110", "010"),
            (5, "110"),
            (12, "010"),
            (4, "011", "001"),
            (3, "011"),
            (9, "001"),
            END,
        ),
    ),
    Scene(
        "独立长遮挡",
        "selection",
        "前区连续 45 秒漏检。中区期间离场，后区保持有人。",
        ((20, "111"), (12, "111", "011"), (33, "101", "001"), (12, "101"), END),
    ),
    Scene(
        "断流与重连",
        "selection",
        "三区的无人证据被断流打断。恢复后前区重新出现，中后区确实无人。",
        ((10, "111"), (8, "100", "000"), (5, "100", None), (10, "100", "000"), (10, "100"), END),
    ),
    Scene(
        "双区同时漏检",
        "selection",
        "前、中同时漏检 12 秒，随后后区加入。",
        ((18, "110"), (12, "110", "000"), (5, "111"), (6, "101"), END),
    ),
    Scene(
        "持续误报",
        "stress",
        "教室一直无人，三次虚假检出造成额外亮灯。",
        (
            (8, "000"),
            (0.5, "000", "100"),
            (14, "000"),
            (0.5, "000", "010"),
            (2, "000"),
            (3, "000", "001"),
            END,
        ),
    ),
    Scene(
        "超长遮挡",
        "stress",
        "前区连续漏检 75 秒，后区连续漏检 135 秒。",
        ((10, "101"), (75, "101", "000"), (60, "101", "100"), (10, "101"), END),
    ),
    Scene(
        "断流期间离场",
        "stress",
        "画面中断 35 秒，人在断流 5 秒后离开。同一时段禁止推断无人。",
        ((10, "100"), (5, "100", None), (30, "000", None), END),
    ),
    Scene(
        "入场晚检",
        "stress",
        "首次进入时漏检 3 秒，与亮灯后误关单独统计。",
        ((4, "000"), (3, "100", "000"), (7, "100"), END),
    ),
)
