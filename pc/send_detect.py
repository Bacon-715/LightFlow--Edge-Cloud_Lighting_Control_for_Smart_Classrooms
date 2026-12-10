#!/usr/bin/env python3
"""Run image detection on the PC and optionally send counts to the ESP32."""

import argparse
import socket
import sys

from detect import detect_people


ESP32_HOST = "192.168.4.1"
ESP32_PORT = 8888


def send_counts(counts, host=ESP32_HOST, port=ESP32_PORT):
    front, middle, back = counts
    message = f"people {front} {middle} {back}".encode("ascii")
    with socket.create_connection((host, port), timeout=3) as connection:
        connection.sendall(message)


def main():
    parser = argparse.ArgumentParser(description="在本地检测照片中的分区人数。")
    parser.add_argument("image", help="待检测图片")
    parser.add_argument("host", nargs="?", default=ESP32_HOST, help="ESP32 地址")
    parser.add_argument("port", nargs="?", type=int, default=ESP32_PORT, help="TCP 端口")
    parser.add_argument("--detect-only", action="store_true", help="只检测图片")
    args = parser.parse_args()

    try:
        counts = detect_people(args.image)
        print("前区 {} 人，中区 {} 人，后区 {} 人".format(*counts))
        if not args.detect_only:
            send_counts(counts, args.host, args.port)
            print(f"已发送至 {args.host}:{args.port}，请在设备面板确认灯态。")
    except (OSError, ValueError, RuntimeError) as error:
        print(f"处理失败：{error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
