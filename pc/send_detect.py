#!/usr/bin/env python3
"""Run image detection on the PC and optionally send counts to the ESP32."""

import argparse
import socket
import sys

ESP32_HOST = "192.168.4.1"
ESP32_PORT = 8888


def send_counts(counts, host=ESP32_HOST, port=ESP32_PORT, *, timeout=3):
    """Half-close one record and require a V1.1 application acknowledgement."""
    front, middle, back = counts
    if (
        any(type(n) is not int or n < 0 for n in (front, middle, back))
        or front + middle + back > 100
    ):
        raise ValueError("分区人数应为非负整数，总人数最多为 100。")
    message = f"people {front} {middle} {back}".encode("ascii")
    with socket.create_connection((host, port), timeout=timeout) as connection:
        connection.sendall(message)
        connection.shutdown(socket.SHUT_WR)
        with connection.makefile("rb") as response:
            if response.readline(8) != b"OK\n":
                raise ConnectionError("未收到 V1.1 控制板的有效回执，请核对版本和设备状态。")


def main():
    parser = argparse.ArgumentParser(description="在本地检测照片中的分区人数。")
    parser.add_argument("image", help="待检测图片")
    parser.add_argument("host", nargs="?", default=ESP32_HOST, help="ESP32 地址")
    parser.add_argument("port", nargs="?", type=int, default=ESP32_PORT, help="TCP 端口")
    parser.add_argument("--detect-only", action="store_true", help="只检测图片")
    args = parser.parse_args()

    from detect import detect_people

    try:
        counts = detect_people(args.image)
        print("前区 {} 人，中区 {} 人，后区 {} 人".format(*counts))
        if not args.detect_only:
            send_counts(counts, args.host, args.port)
            print(f"{args.host}:{args.port} 已确认人数，灯态请在设备面板核对。")
    except (OSError, ValueError, RuntimeError) as error:
        print(f"处理失败：{error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
