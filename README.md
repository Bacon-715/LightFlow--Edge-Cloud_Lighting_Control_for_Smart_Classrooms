# 智光随行 · LightFlow

**面向智慧教室的分区照明控制系统 · V1.2**

LightFlow 在电脑上用 YOLOv8n 检测人员，统计教室前、中、后三区人数。每区联动两路灯具输出，控制端可以是本机模拟器，也可以是运行 V1.1 固件的 ESP32-S3。

[版本更新](CHANGELOG.md) · [程序架构](docs/ARCHITECTURE.md) · [模拟器](docs/SIMULATOR.md) · [视觉模块](docs/VISION.md) · [硬件复测](docs/HARDWARE.md) · [已知问题](docs/KNOWN_ISSUES.md)

## 版本导航

| 版本 | 主要更新 | 验证范围 |
| --- | --- | --- |
| [V1.2](https://github.com/Bacon-715/LightFlow--Edge-Cloud_Lighting_Control_for_Smart_Classrooms/releases/tag/v1.2) | 连续视频、摄像头接口、软件模拟器、实时监控和实验审计 | 电脑端与本机模拟器连续运行两小时 |
| [V1.1](https://github.com/Bacon-715/LightFlow--Edge-Cloud_Lighting_Control_for_Smart_Classrooms/releases/tag/v1.1) | 固件自检、六路电平回读、通信回执与手动接管 | ESP32-S3 裸板，未接外置灯具 |
| [V1.0](https://github.com/Bacon-715/LightFlow--Edge-Cloud_Lighting_Control_for_Smart_Classrooms/releases/tag/v1.0) | 静态图片检测、三区六灯联动与控制面板 | 竞赛原型整理版 |

## 先体验模拟控灯

在仓库根目录打开终端。Python 3.11 可直接运行模拟器，无需下载权重、安装视觉依赖或连接设备。

```bash
python -m simulator
```

浏览器打开 [本机面板](http://127.0.0.1:8080/)。保持自动模式，在另一个终端模拟前区 2 人、中区无人、后区 1 人。

```bash
python -c "from pc.send_detect import send_counts; send_counts((2, 0, 1), '127.0.0.1', 8888)"
```

确认 1、2、5、6 号灯亮。切换手动模式可以逐灯控制。恢复自动后，下一条有效人数消息将更新灯态。测试结束时在启动服务的终端按 Ctrl+C。

## 运行视频检测

1. 建议创建 Python 3.11 虚拟环境并激活。安装[直接依赖](pc/requirements.txt)，需要 GPU 时选择适配显卡的 PyTorch。原型 Windows CUDA 环境见[版本清单](pc/requirements-lock.txt)。
2. 准备自己有权使用的 YOLOv8n 人员检测权重，将其保存为 `pc/yolov8n.pt`。本仓库不包含权重、原始图片、录像或 Flash 备份。
3. 将示例中的 `classroom.mp4` 替换为自己的本地视频路径。下列命令会新建独立的本机模拟器并自动打开监控页。

```bash
python -m pip install -r pc/requirements.txt
python run_video.py --source classroom.mp4 --rate 4 --loop --duration 60 --open
```

页面提供检测框、分区人数、六路灯态和处理耗时。点击“结束实验”保存结果并停止程序。关闭标签页会让检测进程继续运行至预设时长。

| 选项 | 作用 |
| --- | --- |
| `--target simulator` | 默认使用本机模拟器与动态端口 |
| `--target offline` | 只检测，不发送控制指令 |
| `--target board` | 连接真实设备，默认使用 `192.168.4.1`。操作前请核对硬件、负载及隔离环境 |
| `--camera 0` | 显式选择编号 0 的摄像头，替代文件输入，请仅在获准场景使用 |
| `--device auto` | 优先使用可用 GPU，也可指定 `cpu` 或 `cuda:0` |
| `--stride N`、`--rate Hz` | 按帧步长和时间间隔选帧 |
| `--fast` | 按素材时间选帧，加速完成文件回放 |
| `--preview` | 使用 OpenCV 窗口，按空格暂停，Q 或 Esc 退出 |

使用 `python run_video.py --help` 查看完整参数。默认配置见 [config/default.json](config/default.json)。不指定输入时使用项目五图序列，需按 [sample_labels.csv](tests/sample_labels.csv) 补齐本地 `data/` 下的样图。普通视频模式不依赖这些样图。

## 验证与复测

安装视觉依赖后，可先运行离线测试。测试使用受控输入和本机回环连接，无需实体设备、原始样图或模型权重。

```bash
python -m unittest discover -s tests -p "test_*.py" -v
```

下面是使用自有视频的长测示例。每次使用新的实验目录名，避免覆盖旧记录。

```bash
python run_video.py --source classroom.mp4 --loop --name trial01 --rate 4 --duration 7200
python tests/audit_run.py runs/video/trial01 --soak
python tests/build_review.py
```

`runs/video/trial01/` 包含逐帧 CSV、SQLite 数据库、配置与摘要。审计后打开 `runs/实验总览.html` 查看曲线。短时实验省略 `--soak` 即可。原型测试使用五图循环序列，时间数据如下。

| 指标 | 本机结果 |
| --- | ---: |
| 实际运行时长 | 7,200 秒 |
| 有效检测与模拟器回执 | 28,800 / 28,800 |
| 有效检测频率 | 4.00 Hz |
| 平均推理耗时 | 11.087 ms |
| 推理至状态核对耗时 | 平均 21.879 ms，P95 35.680 ms |
| CSV 与 SQLite 一致性 | 逐行通过 |

该测试使用 RTX 5070 Laptop GPU、循环样图和本机模拟器。重复回放只能检验软件稳定性。真实教室的人员检测准确率、灯具响应与节能效果仍需现场验证。

## 使用范围

实板继续使用 [V1.1 固件](firmware)。设备的开放热点仅供隔离测试。V1.2 已区分采集失败、推理异常和有效零人结果。一次有效的零人检测仍会触发对应区域关灯，短时漏检的影响留待后续研究。

[后续路线](docs/ROADMAP.md) · [版本与协作](UPLOAD.md)
