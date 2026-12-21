"""V1.4 entry. The design studio runs on localhost, without a physical device or camera."""

import argparse
import math
from datetime import datetime
from pathlib import Path
import re
import sys

from control import MODES
from spatial.layout import STANDARD, RESULTS, load_layout
from spatial.runtime import dump, settings


def arguments(argv=None):
    p = argparse.ArgumentParser(description="智光随行 V1.4 · 自动分区与独立照明")
    p.add_argument("--layout", type=Path, default=STANDARD)
    mode = p.add_mutually_exclusive_group()
    mode.add_argument("--source", help="demo、lesson 或已获准的本地视频")
    mode.add_argument("--camera", type=int)
    mode.add_argument("--plan", type=Path, help="导出规划结果后退出")
    p.add_argument("--target", choices=("simulator", "board"), default="simulator")
    p.add_argument("--policy", choices=MODES, default="delay")
    p.add_argument("--delay", type=float, default=60)
    p.add_argument("--zone-delays", type=float, nargs="+")
    p.add_argument("--max-gap", type=float, default=1.5)
    p.add_argument("--vote-window", type=int, default=5)
    p.add_argument("--tracker", choices=("none", "sort", "bytetrack", "botsort"), default="none")
    p.add_argument("--weak-limit", type=float, default=30)
    p.add_argument("--margin", type=float, default=0.15, help="同一轨迹跨区所需距离优势，单位米")
    p.add_argument("--device", choices=("auto", "cpu", "cuda:0", "0"), default="auto")
    p.add_argument("--rate", type=float, default=4)
    p.add_argument("--fast", action="store_true")
    p.add_argument("--loop", action="store_true")
    p.add_argument("--open", action="store_true", help="打开本机仪表盘")
    p.add_argument("--dashboard", action="store_true")
    p.add_argument("--port", type=int, default=0)
    p.add_argument("--host", default="192.168.4.1")
    p.add_argument("--tcp-port", type=int, default=8888)
    p.add_argument("--http-port", type=int, default=80)
    p.add_argument("--limit", type=int, default=0)
    p.add_argument("--duration", type=float, default=0)
    p.add_argument("--out", type=Path, default=RESULTS / "runs")
    p.add_argument("--name", default=datetime.now().strftime("%Y%m%d-%H%M%S-%f"))
    a = p.parse_args(argv)
    if (
        not 0 < a.rate <= 100
        or not math.isfinite(a.duration)
        or a.duration < 0
        or a.limit < 0
        or not 0 <= a.margin <= 2
        or not 0 <= a.weak_limit <= 120
        or not 0 <= a.port <= 65535
        or not 1 <= a.tcp_port <= 65535
        or not 1 <= a.http_port <= 65535
        or not re.fullmatch(r"[\w-]{1,80}", a.name)
    ):
        p.error("请检查采样率、延时、端口和实验名称")
    if a.camera is not None and (a.camera < 0 or a.fast or a.loop):
        p.error("摄像头编号应非负，不支持加速或循环")
    if a.target == "board" and (a.fast or a.source is None and a.camera is None):
        p.error("板端要求显式的非加速视频或相机输入，设计页只连接模拟器")
    return a


def main(argv=None):
    a = arguments(argv)
    room = load_layout(a.layout)
    cfg = settings(room, a.policy, a.delay, a.zone_delays, a.vote_window, a.max_gap)
    if a.plan:
        if a.plan.resolve() == a.layout.resolve() or (
            a.plan.exists() and a.layout.samefile(a.plan)
        ):
            raise ValueError("导出计划不能覆盖输入布局，请另选 --plan 文件")
        a.plan.parent.mkdir(exist_ok=True, parents=True)
        dump(a.plan, room.describe())
        print(f"生成 {room.n} 区、{len(room.points)} 盏、{room.channels} 路", a.plan)
        return 0
    path = a.out.resolve() / a.name
    if path.exists():
        raise FileExistsError("该实验已存在，请更换 --name")
    if a.target == "board":
        room.check_board(6)
    print("结果目录", path, flush=True)
    if a.source is not None or a.camera is not None:
        from spatial.video import run_video

        return int(not run_video(a, room, cfg, path))
    from spatial.studio import Studio

    with Studio(a, path, room=room) as studio:
        studio.launch()
        studio.loop()
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        print("已结束，记录已关闭。")
    except Exception as exc:
        print("运行中止", str(exc), file=sys.stderr)
        sys.exit(1)
