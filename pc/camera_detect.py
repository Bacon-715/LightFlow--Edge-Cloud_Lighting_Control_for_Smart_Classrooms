#!/usr/bin/env python3
"""摄像头画面预览，按Q退出"""
import cv2


def main():
    cap = cv2.VideoCapture(0)
    try:
        if not cap.isOpened():
            print("无法打开摄像头")
            return 1
        print("仅预览，按 Q 退出")
        failures = 0
        while True:
            ok, frame = cap.read()
            if ok:
                failures = 0
                cv2.imshow("Camera", frame)
            else:
                failures += 1
                if failures >= 10:
                    print("连续读取失败，请检查摄像头。")
                    return 1
            if cv2.waitKey(1 if ok else 100) & 0xFF in (ord('q'), ord('Q'), 27):
                return 0
    finally:
        cap.release()
        cv2.destroyAllWindows()


if __name__ == "__main__":
    raise SystemExit(main())
