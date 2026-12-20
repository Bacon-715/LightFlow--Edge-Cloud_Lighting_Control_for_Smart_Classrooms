# 智光随行 · LightFlow V1.1

通过 YOLOv8n 在电脑上识别教室图片中的人员，按前、中、后区将人数发给 ESP32-S3。每区联动两路 GPIO，网页支持实时查看人数与灯态、手动开关和自动控制。

[更新记录](CHANGELOG.md) · [硬件与复测](docs/HARDWARE.md) · [协议与模块](docs/ARCHITECTURE.md) · [已知问题](docs/KNOWN_ISSUES.md)

## V1.1 的改动

接收端可以处理分段消息、拒绝异常计数并回复执行结果。Web 面板同时展示全部有人区域，读取固件返回的六路输出。设备上电依次自检，`/status` 同时给出灯态与引脚电平。电脑发送端需要 V1.1 的 `OK` 回执。

## 先在本地测试

使用 Python 3.11，以下命令从仓库根目录运行。

```bash
python -m pip install -r pc/requirements.txt
python tests/test_v11.py
```

单图检测需自行提供兼容的 YOLOv8n 权重 `pc/yolov8n.pt`。将自己有权使用的图片保存为 `data/test.jpg`，再执行以下命令。原始图像与权重未公开。

```bash
python pc/send_detect.py data/test.jpg --detect-only
```

## 与设备联调

固件位于 [firmware](firmware)，原型使用 ESP-IDF 5.5.4、ESP32-S3 和 8 MB Flash。核对板型、供电、引脚和备份后参阅[硬件指南](docs/HARDWARE.md)。SmartLight 是用于隔离测试的开放式热点，自动模式收到有效零人指令会直接关灯。

在已连接测试板的电脑上运行 `python pc/light_tool.py`，访问 [PC 面板](http://127.0.0.1:9000/)。设备页面位于 [192.168.4.1](http://192.168.4.1/)。自然语言解析为可选功能，使用本机环境变量 `DEEPSEEK_API_KEY`。不要把密钥写入源码。

## 验证范围

9 项离线测试、42 项裸板检查和 7 项网页检查通过。实物未接外置 LED，未测量真实照度与耗电量。`tests/sample_labels.csv` 只提供项目样图的目视参考及文件清单，第 4 张标注仍待复核。
