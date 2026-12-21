# 智光随行 V2.0.0-dev.1 离线双板开发说明

目标是让教室照明在没有局域网、互联网和电脑时仍可自动工作。华山派负责本地识别，ESP32-S3 通过有线串口接收人数并独立计时。离线程序无 IP、DHCP、Wi-Fi 热点、云推理、网络校时或 API 密钥依赖。自然语言控灯、网页、ByteTrack 和自适应延时暂留在 PC 方案中。

**当前进度**　已生成两种 CV181x 模型、两个 RISC-V 候选程序与两套 ESP32-S3 固件，并在电脑端进行模拟验证。实际摄像头采集适配、板端推理、两板通信与无电脑冷启动仍待完成。下文构建命令只在本机产生文件。

```text
SENSOR0 摄像头 → 采集适配程序（待接入） → RGB 数据
    → 华山派 CV1812H · YOLOv8n → 人体位置 → 透视校正 → 各区人数
    → UART · LF5 → ESP32-S3 · 占用计时 → GPIO 1～6
                 ← 确认帧与灯态 ← GPIO 电平回读
```

## 1　模型与结果

参考[算能 CV181x YOLOv8 部署指南](https://doc.sophgo.com/cvitek-develop-docs/master/docs_latest_release/CV180x_CV181x/zh/01.software/TPU/YOLO_Development_Guide/build/html/6_Yolov8_development.html)和[TPU-MLIR 的 CV18xx 说明](https://tpumlir.org/quick_start_en/Appx.02_cv18xx_guide.html)。导出器仅在当前进程中替换检测头的输出，保留步长 8、16、32 的回归及分类张量，共六个输出。六个输出与教室分区数相互独立。

- 输入为 1 × 3 × 640 × 640 的 RGB、NCHW、FP32。等比缩放，居中填充灰度 114，像素除以 255。ONNX opset 13。
- 后处理用 DFL 16 桶还原坐标，保留最佳类别为 person 且置信度至少 0.20 的框，NMS IoU 为 0.40。去掉填充后再投影到教室平面，按最近灯位与回路映射统计人数。
- 校准取既有视频中的 48 个不同输入。另用 5 张去重样图检查转换结果，其中第一张也用于编译器一致性检查。样本按输入数据哈希去重，可能有相似场景。对照基准为同输入的 ONNX 输出。

| 精度 | 模型大小 | 候选框经筛选后 | 与 ONNX 的 64 个框匹配 | 六区有无人一致 |
| --- | ---: | ---: | ---: | ---: |
| BF16 | 8,062,952 字节 | 64 | 64 | 30 / 30 |
| INT8 | 3,555,080 字节 | 62 | 59 | 30 / 30 |

按 IoU 从高到低做一对一匹配，阈值 0.50。建议首次联调先用 BF16，再记录 INT8 的延迟、功耗与人数变化。第 5 张图的两种模型分别输出 23 人和 21 人，六区仍均判有人。这里没有人工真值，不能据此报告现场识别精度、误关率或节能率。

## 2　从权重重新构建

在仓库根目录运行。权重、采集材料及生成文件保存在本地。选择可用的 COCO YOLOv8n 权重、获准使用的视频和独立检查图片。`work` 需为新目录。示例使用 Linux 路径，Windows 也可单独完成第一步。

```bash
python -B -m edge.export --weights pc/yolov8n.pt --out work \
  --video private/classroom.mp4 --images data --count 48
```

本轮导出用 Python 3.11、Ultralytics 8.3.163、PyTorch 2.13.0、NumPy 2.4.4 及 `edge/windows-export.txt` 中的依赖。先校验 ONNX，再用同一随机输入比对原模型、拆分后的 PyTorch 和 ONNX，误差记录到 `model.json`。`calibration` 和 `checks` 中的数组可以还原画面，应按原图管理。

在 x86_64 Linux 的独立 TPU-MLIR 环境中运行第二步。需要能执行 `model_transform.py`、`run_calibration.py`、`model_deploy.py` 并导入 `pyruntime_cvi`。本轮为 Python 3.10、TPU-MLIR 1.31、NumPy 1.24.3、ONNX Runtime 1.21.1、PyTorch 2.6.0 CPU。使用与上一步相同的数据目录。需保留原件时，先完整复制一份到 Linux 的新工作目录。

```bash
bash edge/convert.sh work
```

脚本检查 ONNX 和校准输入的哈希，生成 MLIR、BF16、校准表与 INT8，再逐图比对。使用 48 帧校准，取其中 5 帧调优。两次转换的比对结果一致，生成物的哈希可能随构建时间变化。请让同一轮的 `*.cvimodel` 和 `*.check.json` 配对。检查 `transform.log`、`bf16.log`、`tune.log` 和 `int8.log` 后保留日志。

## 3　电脑验证

Linux 基础测试只需要 Python 3.10+ 和本机 C/C++ 编译器。包含图像行跨度、CRC、64 种灯态、故障、重放、75 秒中断、手动接管和分组回路测试。

```bash
bash tests/check_offline.sh /tmp/lf-host
```

更完整的模拟需要匹配的 [CVI Runtime 头文件](https://github.com/sophgo/cviruntime/tree/cba032da44b61f2b711bfbd2da5c01f0f134f358/include) 和模拟器 `libcviruntime.so`。设置 `CVI_INCLUDE` 并使动态加载器可找到模拟器。检查图中需有至少一张只有部分区域被占用。此测试使用示例六区、虚拟时钟和 Linux 伪终端，无需物理串口。

```bash
export CVI_INCLUDE=/path/to/sdk/include
bash edge/build.sh /tmp/lf-native
/tmp/lf-native/lightflow --self-test
bash tests/check_offline.sh /tmp/lf-host work
python -B -m edge.replay --controller /tmp/lf-host/lf_peer \
  --model work --layout config/rooms/sample-camera.json --cvi work
```

`check_offline.sh` 运行 C 推理、串口收发与实际固件共用的 C++ 控制逻辑。`edge.replay` 重新执行 ONNX 并回放已保存的芯片模拟记录。每张图后插入连续无人观测，验证故障保持和到时关灯。模拟时钟只链接到 `lf_sim`，不用模拟器墙钟时间估算板端延迟。

## 4　双板程序

**华山派。** `edge/build.sh` 默认构建主机程序。为板卡构建时，设置 `CC` 为与镜像、架构和 C 库对应的交叉编译器路径，`CVI_INCLUDE` 为同一 SDK 的头文件目录。C 程序在推理时加载系统的 `libcviruntime.so`。运行库或模型不匹配会退出。示例布局为 8 m × 9 m、2 列 × 3 行，六个位置依次为左前、右前、左中、右中、左后、右后。灯位、回路、定位点和相机四角变化后重新编译布局。

```bash
bash edge/build.sh /tmp/lf-target edge/example-room.json
```

`edge/build_config.py` 复用 V1.4 的分区算法。现场使用须提供明确灯位、回路及相机四角。本版支持 1～6 路，也可多灯共用回路。分区多于 6 路时，先调整实际回路设计或扩展控制板。随包布局仅供演示，程序不会自动测量房间或识别接线。

**摄像头。** `edge/native/capture.h` 已提供数据交接函数。仍需根据 SENSOR0 模组和 SDK 初始化传感器、视频输入和 VPSS，获取 RGB 帧后调用 `lf_capture_rgb`，传入实际行跨度与缓冲区大小，及时释放视频帧。错误时调用 `lf_capture_fault`。长边等比缩放至 640，不要提前补边。使用与推理进程相同的 `CLOCK_MONOTONIC`，记录采集时刻，避免缓存旧帧。标准输出只传数据，日志写标准错误。

| 入口 | 行为 |
| --- | --- |
| `--self-test` | 仅校验 LF5 校验码和编译布局，不加载模型 |
| `--check MODEL FRAME.rgb W H` | 使用指定模型处理一张无行填充的 RGB 图，不开串口 |
| `--stream MODEL UART` | 连续读取标准输入，经已核实的串口提交结果，会改变控制输出 |
| `--pty-test MODEL PTY` | 仅用于测试，参数需指向 Linux 伪终端 |

帧由 `RGB1 毫秒时间戳 宽 高` 加换行和紧随的 `宽×高×3` 字节组成。失败标记是单行 `FAULT`。动态模式下整幅同色、时间戳重复或超前、采集至推理完成超过 1.5 秒、推理失败及所有候选均不在有效区域时暂停无人计时。信号中断时不会补发零人数。时间戳持续更新的非纯色冻结画面和长期遮挡仍可能造成漏检。帧格式错误、输入结束或连续五轮通信失败会结束进程，现场需要配置进程重启与采集恢复。

**ESP32-S3。** 在已经激活的 ESP-IDF 5.5.4 PowerShell 里，从仓库根目录执行。构建脚本将必需源码复制到临时目录，选择新输出路径。脚本仅编译，不扫描串口、不烧录。

```powershell
.\firmware\build_offline.ps1 -Output "$PWD\runs\offline-default"
@('CONFIG_LF_LOCAL_BUTTON=y','CONFIG_LF_BUTTON_GPIO=7') | Set-Content -Encoding ascii .\runs\button.defaults
.\firmware\build_offline.ps1 -Output "$PWD\runs\offline-button" -Defaults .\runs\button.defaults
```

示例采用 8 MB Flash、DIO、80 MHz，UART1 的 TX/RX 为 GPIO 17/18，灯控 GPIO 1～6 高有效。上电初始化为低电平，无逐灯闪烁。按键版使用 GPIO 7 低有效，消抖 40 ms，首次获得映射后可在强制亮灯和自动控制间切换。回到自动模式会重新计时。上述引脚均待实物复核。没有有效观测的冷启动保持初始灯态，控制器掉电也会丢失原状态。

## 5　LF5 通信与失效处理

串口为 115200、8N1、无流控。每行是 ASCII 负载、星号、四位大写 CRC-16/CCITT-FALSE 和换行，总长小于 128 字节。CRC 覆盖星号前的负载。双方独立使用本机单调时钟，无需网络授时。

| 负载 | 含义 |
| --- | --- |
| `Q5` | 华山派申请本轮发送许可 |
| `S5 epoch seq stamp manual mask` | 控制器返回会话、最近序号、控制器时间、模式和六路灯态 |
| `V5 epoch next stamp N C counts... map...` | 回传序号加一，附 N 个区域人数和 C 个回路所属区号 |
| `F5 epoch next stamp` | 感知异常，保持原灯态并清除连续无人计时 |
| `A5 epoch seq O/M/H mask` | 自动、手动或保持。固件在写入并回读 GPIO 后发出回执 |
| `N5 INVALID` 或 `N5 GPIO` | 拒绝不合规数据或报告输出回读失败 |

有效人数信号立即点亮对应回路。只有连续有效无人满 60 秒才会关灯。许可有效期 2 秒，正常观测间隔超过 1.5 秒则下次要重新计时。单次串口应答等待 300 ms。重复序号、旧会话、校验失败或非法人数都不能推进无人计时。首个有效映射在本次控制器运行期间固定，改变接线须重新核对并初始化。电平回读只能证明引脚读值，实际灯具仍需观察。

## 6　后续实板验收顺序

1. 在解压后的部署包执行 `sh bundle_check.sh --verify`。核实镜像架构、动态加载器和 SDK。选择对应的 `musl` 或 `glibc` 候选。glibc 候选需要 GLIBC_2.34 符号。若版本不合，用板卡 SDK 重编。
2. 在允许使用板卡后，先执行 `sh bundle_check.sh --self-test musl`，再执行 `sh bundle_check.sh --model-test musl`。glibc 系统替换最后一个参数。第二项使用人工灰图验证两个模型各返回零人。两项都不开串口，不访问摄像头。合成图通过后，再以授权样本核对实际人员识别。
3. 核实摄像头模组、图像方向和四角标定。记录正常帧、低照度、断流和恢复。核对两板串口电平、引脚复用、控制台占用及灯板高低有效逻辑后，再做低压灯板联调。
4. 断开所有网络和电脑，在独立供电下从冷启动开始，逐区测试、跨区移动、确认无人、采集失败与串口断开恢复。首轮建议连续运行至少 2 小时，记录有效频率、响应延迟 P95、误关次数、空亮时间和功耗，独立保留实测记录。
