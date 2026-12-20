"""V1.3 video and camera entry point. Defaults to project stills and a loopback simulator."""

import argparse
from datetime import datetime
import json
import math
from pathlib import Path
import re
import sys
from control import MODES, Settings

ROOT = Path(__file__).resolve().parent
DEFAULT_RESULTS = (
    ROOT.parents[1] / "Results"
    if ROOT.parent.name == "Code" and ROOT.parents[1].name == "V1.3"
    else ROOT / "runs"
) / "video"


def arguments(argv=None):
    defaults = json.loads((ROOT / "config/default.json").read_text(encoding="utf-8-sig"))
    p = argparse.ArgumentParser(description="智光随行 V1.3 • 默认运行样图序列和本机模拟器。")
    p.add_argument("--policy", choices=MODES, help="立即关灯、延时、投票加延时或自适应延时")
    p.add_argument(
        "--tracker",
        choices=("none", "sort", "bytetrack", "botsort"),
        default="none",
        help="可选跟踪器，原始高分框直通控灯",
    )
    p.add_argument(
        "--weak-limit", type=float, default=30.0, help="同轨迹连续低分续接的秒数上限，0 禁用"
    )
    p.add_argument("--track-low", type=float, default=0.10, help="二次匹配低阈值，需低于 --conf")
    p.add_argument("--delay", type=float, help="基础关灯延时（秒）")
    p.add_argument(
        "--zone-delays",
        type=float,
        nargs=3,
        metavar=("FRONT", "MIDDLE", "BACK"),
        help="前中后各区延时，优先于统一延时",
    )
    p.add_argument("--vote-window", type=int, help="奇数投票窗口，单位为有效检测帧")
    p.add_argument("--max-gap", type=float, help="连续样本最大允许间隔（秒）")
    src = p.add_mutually_exclusive_group()
    src.add_argument(
        "--source",
        default="demo",
        help="本地视频文件、demo（12 秒）或 lesson（76 秒，自适应 V2 为 90 秒）",
    )
    src.add_argument("--camera", type=int, help="明确指定摄像头编号，如 0")
    p.add_argument("--device", choices=["cpu", "auto", "0", "cuda:0"])
    p.add_argument("--conf", type=float)
    p.add_argument("--iou", type=float)
    p.add_argument("--imgsz", type=int)
    p.add_argument("--rate", type=float, help="每秒目标检测次数")
    p.add_argument("--stride", type=int, help="每 N 帧保留一个候选帧")
    p.add_argument("--duration", type=float, default=0, help="预热之后的墙钟秒数上限")
    p.add_argument("--limit", type=int, default=0, help="最大记录数")
    p.add_argument("--loop", action="store_true", help="文件循环")
    p.add_argument("--fast", action="store_true", help="按视频时间采样，不等待实时播放")
    p.add_argument("--camera-retries", type=int)
    p.add_argument(
        "--target",
        choices=["simulator", "offline", "board"],
        default="simulator",
        help="本机模拟器、只检测或显式连接控制板",
    )
    p.add_argument("--host", default="192.168.4.1")
    p.add_argument("--tcp-port", type=int, default=8888)
    p.add_argument("--http-port", type=int, default=80)
    p.add_argument("--timeout", type=float)
    p.add_argument("--preview", action="store_true", help="OpenCV 窗口，空格暂停，Q 退出")
    p.add_argument("--dashboard", action="store_true", help="本机浏览器监控与控制")
    p.add_argument("--web-port", type=int, default=0)
    p.add_argument("--open", action="store_true", help="打开本机监控页")
    p.add_argument("--out", default=str(DEFAULT_RESULTS), help="实验父目录")
    p.add_argument(
        "--name", default=datetime.now().strftime("%Y%m%d-%H%M%S-%f"), help="唯一的实验目录名"
    )
    p.set_defaults(**defaults)
    a = p.parse_args(argv)
    try:
        Settings.from_args(a)
    except ValueError as e:
        p.error(str(e))
    if not 0 <= a.weak_limit <= 120:
        p.error("--weak-limit 必须在 0～120 秒之间")
    if (
        not math.isfinite(a.track_low)
        or not 0 <= a.track_low <= 1
        or (a.tracker != "none" and a.track_low >= a.conf)
    ):
        p.error("跟踪时需满足 0 ≤ --track-low < --conf ≤ 1")
    if not re.fullmatch(r"[\w-]{1,80}", a.name):
        p.error("实验名请仅使用中英文、数字、下划线或连字符")
    if a.open:
        a.dashboard = True
    if a.camera is not None and (a.camera < 0 or a.fast or a.loop):
        p.error("摄像头必须指定非负编号，不支持文件加速和循环模式")
    if any(not math.isfinite(x) for x in [a.duration, a.rate, a.timeout, a.conf, a.iou]) or not (
        0 < a.rate <= 240
        and 0 < a.timeout <= 60
        and 0 <= a.conf <= 1
        and 0 <= a.iou <= 1
        and a.duration >= 0
        and a.limit >= 0
        and a.stride > 0
        and a.camera_retries >= 0
        and 32 <= a.imgsz <= 2048
        and 0 <= a.web_port <= 65535
        and 0 < a.tcp_port <= 65535
        and 0 < a.http_port <= 65535
    ):
        p.error("请检查频率、步长、时长、画幅、重试次数、置信度或端口参数")
    return a


def main(argv=None):
    args = arguments(argv)
    out = Path(args.out).resolve() / args.name
    print("本次结果", out, flush=True)
    try:
        from pipeline import run

        summary = run(args, out)
    except Exception as e:
        print(f"运行失败 {type(e).__name__} {e}", file=sys.stderr)
        return 1
    return int(
        summary["reason"] in ("capture_failed", "inference_failed", "interrupted")
        or not summary["valid"]
        or summary["errors"] > 0
    )


if __name__ == "__main__":
    sys.exit(main())
