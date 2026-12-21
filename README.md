# 智光随行 · LightFlow

**面向智慧教室的分区照明控制系统 · V2.0.0-dev.1 离线开发分支**

目标是在没有局域网、互联网和电脑的教室里控灯。华山派 CV1812H 本地运行 YOLOv8n，通过 UART 发送各区人数，ESP32-S3 独立计时并控制输出。离线版无需热点、云服务、API 密钥或大语言模型。

已经在电脑上完成 BF16、INT8 模型转换与模拟推理、RISC-V 交叉编译、模拟串口联调和两种 ESP32-S3 固件构建。实际摄像头采集、板载 TPU 与双板运行待验证。详见[离线开发与部署准备](docs/OFFLINE.md)。编译离线版请使用 `firmware/offline`，下文保留的 V1.4.1 工具和网络固件继续用于对照。

LightFlow 用人员位置判断教室各区的占用情况，按区控制照明。默认示例宽 8 米、进深 9 米，6 排座位对应 2 列 × 3 行的 6 个独立区域。只有左前区有人时，右前灯可以保持关闭。每区独立计时，默认在连续有效观测无人满 60 秒后关灯。

## 先试六区独立控制

用 Python 3.11 在项目根目录执行以下命令。工作台仅连接本机模拟器，可以在没有模型、摄像头和开发板的电脑上运行。

```bash
python -S run_spatial.py --open
```

1. 点击俯视图的左前、右中和左后，查看 1、4、5 号回路独立开启。清空人员后点击“快进 60 秒”。
2. 在“布局设置”更改尺寸、座位排数和灯具数量，或填入实测灯位与接线。生成方案并导出 JSON。算法根据给定参数推算分区，支持共用回路与非均匀布灯。
3. 需要接入 YOLOv8n 和跟踪器时，按[相机标定与视频运行说明](docs/SPATIAL.md#视频与相机)配置。软件可模拟 1～64 路，当前 ESP32-S3 固件支持 6 路，已编译，实板待测。

[下载分区演示](https://github.com/Bacon-715/LightFlow--Edge-Cloud_Lighting_Control_for_Smart_Classrooms/releases/download/v1.4.1/LightFlow-v1.4.1-zones.html)可离线查看 6 套布局。要同时放入多人或修改接线，可在工作台选择“自动划分 · 只合并相邻区域”，查看共用回路是否把一个区域分隔成几块。

[下载照明策略对照](https://github.com/Bacon-715/LightFlow--Edge-Cloud_Lighting_Control_for_Smart_Classrooms/releases/download/v1.4.1/LightFlow-v1.4.1-benchmark.html)后直接打开，选择“长时遮挡”，把采样时间移到第 97 秒，依次点击“六区 · 60 秒”和“六区 · 自适应 V2”。两种策略对右前灯的处理不同。可导出对照表和六路逐帧 CSV。

六段合成场景中，自适应 V2 比固定 60 秒少一次误关，多亮 243 灯秒。实测占用及照度仍待标注和测量，默认延时保持 60 秒。详见[八种策略的实验设计与标注方法](docs/SPATIAL_REVIEW.md)。

[分区算法、相机标定与验收](docs/SPATIAL.md) · [版本更新](CHANGELOG.md) · [跟踪与延时实验](docs/TRACKING.md) · [防误关策略与实验](docs/CONTROL.md) · [程序架构](docs/ARCHITECTURE.md) · [模拟器](docs/SIMULATOR.md) · [视觉模块](docs/VISION.md) · [硬件复测](docs/HARDWARE.md) · [已知问题](docs/KNOWN_ISSUES.md)

## 版本导航

| 版本 | 主要更新 | 验证范围 |
| --- | --- | --- |
| [V1.4.1](https://github.com/Bacon-715/LightFlow--Edge-Cloud_Lighting_Control_for_Smart_Classrooms/releases/tag/v1.4.1) | 相邻分区、回读异常保护、灯时复算与离线对照 | 256 组布局、12 组共线压力测试、8 种策略、历史回放兼容性 |
| [V1.4](https://github.com/Bacon-715/LightFlow--Edge-Cloud_Lighting_Control_for_Smart_Classrooms/releases/tag/v1.4) | 六区独立控制、自动分区、四点标定、可变回路 | 64 种占用组合、随机布局、样图与视频回放、固件编译 |
| [V1.3.1](https://github.com/Bacon-715/LightFlow--Edge-Cloud_Lighting_Control_for_Smart_Classrooms/releases/tag/v1.3.1) | SORT、ByteTrack、BoT-SORT 对照，低分续接和自适应延时 V2 | 公开行人序列、项目视频与合成场景，实地效果待验证 |
| [V1.3](https://github.com/Bacon-715/LightFlow--Edge-Cloud_Lighting_Control_for_Smart_Classrooms/releases/tag/v1.3) | 三区延时、防误关、通信保护、离线对照与逐帧复算 | 电脑端和模拟器验证，固件已编译，实板待测 |
| [V1.2](https://github.com/Bacon-715/LightFlow--Edge-Cloud_Lighting_Control_for_Smart_Classrooms/releases/tag/v1.2) | 连续视频、摄像头接口、软件模拟器、实时监控和实验审计 | 电脑端与本机模拟器连续运行两小时 |
| [V1.1](https://github.com/Bacon-715/LightFlow--Edge-Cloud_Lighting_Control_for_Smart_Classrooms/releases/tag/v1.1) | 固件自检、六路电平回读、通信回执与手动接管 | ESP32-S3 裸板，未接外置灯具 |
| [V1.0](https://github.com/Bacon-715/LightFlow--Edge-Cloud_Lighting_Control_for_Smart_Classrooms/releases/tag/v1.0) | 静态图片检测、三区六灯联动与控制面板 | 竞赛原型整理版 |

## V1.3.1 跟踪与自适应延时

以下各节保留三区基线的命令。六区与动态分区实验使用 [V1.4 入口](docs/SPATIAL.md)。

[下载离线交互报告](https://github.com/Bacon-715/LightFlow--Edge-Cloud_Lighting_Control_for_Smart_Classrooms/releases/download/v1.3.1/LightFlow-v1.3.1-tracking.html)后直接用浏览器打开。它提供场景时间轴、延时策略取舍和匿名轨迹指标，不包含原始录像。

默认保留无跟踪及固定 60 秒策略。用下列命令试用新方案。需要自备视频及本地模型，见下文的运行说明。

```bash
python -m pip install -r pc/requirements.txt -r pc/requirements-tracking.txt
python run_video.py --source classroom.mp4 --tracker bytetrack --policy adaptive-v2 --delay 60 --open
```

高分候选直接用于控灯。低分框须接续同区域的已确认轨迹，连续最多 30 秒。自适应延时 V2 依据近期漏检恢复和此前连续有人时间，将等待时间限定在 60～120 秒。项目视频没有人工占用标注，暂不据此改动默认策略。详见[实验设计、结果和复现命令](docs/TRACKING.md)。

## 复现 V1.3 的 16 种关灯策略

用 Python 3.11 在仓库根目录运行，无需模型、视频、开发板或第三方库。

```bash
python -m experiments.compare
```

打开 `runs/comparison/策略对照.html`。可以切换场景并拖动时间轴，逐区查看人员占用、检测、立即关灯和当前策略。对照脚本同时导出 CSV 和 JSON。按版本整理的工作区将结果写到 `V1.3/Results/`。

在 4 Hz 的 8 个模拟选参场景中，立即关灯造成 12 次误关，共 174 区秒。固定延时 60 秒消除了这组误关，同时产生 1,226 区秒的空区亮灯。独立压力组还有 2 次误关，共 90 区秒。60 秒是演示设置，真实教室需要单独标注与验证。详见[指标定义和失败案例](docs/CONTROL.md)。

## 单独调试模拟器

以下示例使用旧版单次人数消息，接到零人立即关灯。体验新版延时请使用上面的对照页或下方的视频程序。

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
python run_video.py --source classroom.mp4 --rate 4 --loop --duration 180 --open
```

页面提供检测框、分区人数、关灯倒计时、六路灯态和处理耗时。点击“结束实验”保存结果并停止程序。关闭标签页会让检测进程继续运行至预设时长。

| 选项 | 作用 |
| --- | --- |
| `--policy` | 可选 `immediate`、`delay`（默认）、`vote`、`adaptive` 或 `adaptive-v2` |
| `--delay 60`、`--zone-delays 30 60 120` | 统一延时或分别指定前、中、后区的延时，单位为秒 |
| `--vote-window 5`、`--max-gap 1.5` | 投票窗口帧数和连续观测允许的最大间隔秒数 |
| `--source lesson` | 样图演示，10 秒后为空教室。固定延时演示长 76 秒，自适应 V2 演示长 90 秒 |
| `--tracker` | `none`（默认）、`sort`、`bytetrack` 或 `botsort` |
| `--track-low 0.10 --weak-limit 30` | 跟踪候选低阈值及单条轨迹连续低分续接秒数上限 |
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

`runs/video/trial01/` 包含逐帧 CSV、SQLite 数据库、配置与摘要。审计后打开 `runs/实验总览.html` 查看曲线。短时实验省略 `--soak` 即可。单轮文件输入可另用 `python -m experiments.replay runs/video/sample` 重放同一份人数记录，导出 16 种策略的切换次数、累计灯秒和空白标注模板。须将 `sample` 换成实际实验名。

### V1.2 历史长测

以下数据为 V1.2 的实际两小时测试，V1.3 单列了[控制加速测试和复现方法](docs/CONTROL.md)。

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

LF4 需要 [V1.4 固件](firmware)，该固件兼容 LF3。使用 V1.1 固件时必须显式选择 `--policy immediate`。板端开放热点仅供隔离测试，单一发送端控制。V1.3 已做 ESP-IDF 编译和主机协议测试，尚未在板端完成新版实测。

[后续路线](docs/ROADMAP.md) · [版本与协作](UPLOAD.md)
