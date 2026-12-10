#!/usr/bin/env python3
"""摄像头画面预览，按Q退出"""
import cv2

cap = cv2.VideoCapture(0)
if not cap.isOpened():
    print("无法打开摄像头")
    exit(1)

print("按Q退出")
while True:
    ret, frame = cap.read()
    if not ret:
        continue
    cv2.imshow("Camera", frame)
    if cv2.waitKey(1) & 0xFF == ord('q'):
        break

cap.release()
cv2.destroyAllWindows()
