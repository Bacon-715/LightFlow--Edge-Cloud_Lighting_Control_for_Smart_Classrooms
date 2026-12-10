# 智光随行

智光随行是一个教室分区照明原型。PC 在本地用 YOLOv8n 分析教室图片，统计前、中、后三区人数。ESP32-S3 接收人数，独立控制三个区域，每区联动两盏 LED。浏览器可以查看灯态、切换模式，并在手动模式下单灯控制。

```text
教室图片 → PC 本地检测与分区统计 → TCP → ESP32-S3 → GPIO → 六盏 LED
                                       浏览器 → HTTP → ESP32-S3
```

自动控灯只依赖 PC 和 ESP32 之间的局域网连接。自然语言控灯是可选功能，PC 通过 DeepSeek API 解析文本，图片不发送给大模型。

## 当前功能

| 功能 | 运行方式 |
| --- | --- |
| 人员检测 | 命令行读取图片，或在 PC 面板上传 JPEG、PNG。上传图片在内存中解码。 |
| 照明控制 | 自动模式按三区人数驱动六灯。手动模式优先控制灯态，同时继续显示收到的人数。 |
| Web 面板 | ESP32 提供基础面板，PC 面板增加图片上传和自然语言入口。 |
| 统计 | 面板显示当前熄灯比例。累计灯时与实测电量仍待实现。 |
| 摄像头 | `camera_detect.py` 用于预览。连续视频自动控灯仍待接入。 |

华山派 CV1812H 的 TPU 推理、六区独立感知、照度闭环和 MQTT 灯具节点见[开发路线](docs/ROADMAP.md)。

## 目录

```text
firmware/          ESP-IDF 工程和烧录到设备的 Web 面板
pc/                本地检测脚本、PC 面板和 Python 依赖
docs/ROADMAP.md    华山派迁移与实验计划
UPLOAD.md          从本地文件夹到 GitHub 的完整步骤
```

## 运行 ESP32-S3

准备 ESP32-S3、USB 数据线和用于演示的 LED。固件使用 GPIO 1 至 GPIO 6。前区用 GPIO 1、2，中区用 GPIO 3、4，后区用 GPIO 5、6。每盏演示 LED 使用一个限流电阻，接线时按开发板引脚标注核对。此固件的热点和 HTTP 控制接口面向隔离的本地演示环境。

在配置好 ESP-IDF 的 PowerShell 中，从仓库根目录执行以下命令。将 `COM5` 换成开发板实际串口。若 ESP-IDF 无法处理路径，先把仓库复制到简短的纯英文目录。原项目的构建记录使用 ESP-IDF v6.0.2。 [乐鑫 Windows 命令行构建文档](https://docs.espressif.com/projects/esp-idf/en/v6.0.2/esp32s3/api-guides/tools/idf-py.html)

```powershell
Set-Location .\firmware
idf.py set-target esp32s3
idf.py build
idf.py -p COM5 flash monitor
```

烧录后让电脑连接 ESP32 创建的 `SmartLight` 热点，再打开 [ESP32 面板](http://192.168.4.1/)。先切换到手动模式，点单个灯具卡片确认 GPIO 和灯号映射，然后切回自动模式。可访问 [状态接口](http://192.168.4.1/status) 查看设备返回的人数与灯态。

## 运行 PC 工具

PC 工具已在 Windows 的 Python 3.14 环境验证。也可以使用与 PyTorch 和 Ultralytics 兼容的 Python 3.11 或 3.12 环境。以下命令从仓库根目录运行，直接使用虚拟环境里的 Python。 [Ultralytics 安装指南](https://docs.ultralytics.com/quickstart/)

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r .\pc\requirements.txt
```

将从 [Ultralytics 官方 YOLOv8 资源](https://github.com/ultralytics/assets/releases/download/v8.3.0/yolov8n.pt) 获取的 `yolov8n.pt` 保存到 `pc/yolov8n.pt`。也可以使用你们已有的同名权重。模型文件和输入照片由本地提供。

```powershell
# 先把一张可用于测试的图片放到 data\test.jpg
.\.venv\Scripts\python.exe .\pc\send_detect.py .\data\test.jpg --detect-only

# 连接 SmartLight 后，将检测结果发送到处于自动模式的 ESP32
.\.venv\Scripts\python.exe .\pc\send_detect.py .\data\test.jpg

# 启动带图片上传的 PC 面板
.\.venv\Scripts\python.exe .\pc\light_tool.py
```

在同一台电脑打开 [PC 面板](http://127.0.0.1:9000/)。用上传入口选择图片，设备在自动模式下按检测结果更新灯态。若只想验证图片识别，用 `--detect-only` 即可，电脑无需连接 ESP32。固件采用 `people 前区人数 中区人数 后区人数` 文本协议，发送成功后可在设备面板核对状态。

### 可选的自然语言控灯

电脑需同时能访问 ESP32 和互联网。启动 PC 工具前，在同一 PowerShell 会话输入自己的 DeepSeek API 密钥。默认模型为 `deepseek-flash`。用 PC 面板输入“打开前区灯”或“关闭所有灯”测试，指令经校验后切到手动模式执行。需要恢复视觉自动控制时，在面板点“自动模式”。 [DeepSeek API 文档](https://api-docs.deepseek.com/)

```powershell
$env:DEEPSEEK_API_KEY = [System.Net.NetworkCredential]::new(
    '',
    (Read-Host '请输入 DeepSeek API 密钥' -AsSecureString)
).Password
.\.venv\Scripts\python.exe .\pc\light_tool.py
```

## 开发与上传

- [GitHub 仓库初始化、首次推送与日常更新](UPLOAD.md)
- [华山派 CV1812H 迁移、六区控制与实验路线](docs/ROADMAP.md)

本仓库基于智光随行竞赛原型源码整理。项目源码的开源许可由团队确定。ESP-IDF、Ultralytics 及其模型按各自上游条款使用。 [GitHub 许可证说明](https://docs.github.com/en/repositories/managing-your-repositorys-settings-and-features/customizing-your-repository/licensing-a-repository) · [Ultralytics 许可说明](https://www.ultralytics.com/license)
