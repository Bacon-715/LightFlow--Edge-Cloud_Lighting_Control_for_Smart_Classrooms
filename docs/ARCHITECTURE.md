# 智光随行程序调用关系与接口

## V1.4 分区控制

[入口和参数](SPATIAL.md)对应以下代码路径。`spatial.layout` 读配置并生成灯位、回路与分区的映射。`spatial.studio` 在本机提供可编辑模拟或只读视频监控。两条路径共用 `spatial.runtime.Run`。

```text
摄像头或视频 → spatial.video → YOLOv8n → 可选跟踪 → 四角投影 ┐
工作台      → 俯视图坐标或模拟断流                          ├→ Sensor.assign
                                                              ↓
每区人数 → Lighting.step → 按回路编码 LF4 → TCP 回执 → HTTP 与 GPIO 回读
                                                              ↓
                   事件入库与 CSV 导出 → spatial.audit 复算 ────┘
```

传输仅包含会话、时间、人数、回路分配和输出。摄像头画面留在本机。模拟端使用 `SpatialBoard`，设备端逻辑位于 `firmware/main/spatial.hpp`。时序控制沿用 `control`，默认三区模式保留旧映射，空间模式显式提供区域数及回路表。

## V1.3 三区接口

## 连续处理

```text
run_video.py → Capture 读取本地文件或摄像头 → 候选帧与时间采样
   → Detector 常驻推理 → 检测框中心分区 → 三区人数
   → Lighting 逐区决策 → TemporalController 用 LF3 发送人数与灯态 → 模拟器或控制板
   → 回执与状态核对 → Journal 写入 CSV 和 SQLite → Web 或 OpenCV 预览
```

只检测时跳过控制器。脚本使用一帧空白图预热模型，预热不发送消息。模拟端通过 TCP 收取人数和独立灯态，随后直接读取同一进程内的模拟器状态。外部控制器通过 TCP 确认并用 HTTP 回读。监控页仅绑定 127.0.0.1，手动按钮仅操作当前实例的内置模拟器。

- 有效报零默认启动延时。传输异常、暂停或手动接管会重置连续确认。详见[策略、LF3 和日志字段](CONTROL.md)。无效图像、相机读取失败、推理抛错时不生成任何人数命令。连续五次推理失败后退出并留存错误日志。
- 摄像头首次失败后释放设备，逐步增加重试间隔，最多 2 秒。重试用尽后退出。正常视频结束可选择循环播放。文件时钟使用帧序号和标称帧率，变帧率素材存在时间近似。
- `inference_ms` 包括模型预处理、推理、后处理及检测框提取。`communication_ms` 从开始建立 TCP 连接计到应用回执或失败。`response_ms` 从传入已解码帧到状态核对结束，不含视频取帧、预热和灯具响应。缺少回执不代表控制器未执行。
- `frame_id` 是尝试记录序号，`source_frame` 是当前轮次的源帧序号，`cycle` 从 0 起。`boxes` 依次保存 x1、y1、x2、y2、置信度和 0/1/2 区号。`confidence` 为当前人员框置信度均值，无框为空。
- `detection_valid` 标明检测是否完成，`ack` 标明是否收到执行回执，空值代表未发送。`lamp_states` 是灯 1 至 6 的六位字符串。用表格软件打开 CSV 时请选择文本列，以保留开头的 0。SQLite 文件是复核依据之一。
- 主循环按单调时钟记录经过时间，另保存本地带时区的时间戳。日志每约 5 秒提交一次，退出时再次提交。断电或强制结束可能丢失尚未提交的记录。

## 从图片到六盏灯（旧版单次指令）

```mermaid
flowchart TD
    CLI["命令行 send_detect.py"] --> File["detect_people 读取图片"]
    File --> Detect["detect_image_bytes 解码并运行 YOLOv8n"]
    PC["PC 面板 light_tool.py"] --> Upload["POST /detect 解码 Base64"]
    Upload --> Detect
    Detect --> Counts["前区、中区、后区人数"]
    Counts --> Dry["--detect-only 打印后结束"]
    Counts --> Send["发送模式或网页上传调用 send_counts"]
    Send -->|TCP 8888| Receive["ESP32-S3 tcp_server_task"]
    Receive --> Validate{"写端关闭且报文有效？"}
    Validate -->|是| Update["handle_people_count 更新人数"]
    Validate -->|否| Reject["拒绝并保持状态"]
    Update --> Mode{"当前模式"}
    Mode -->|自动| Area["set_area_leds 逐区联动"]
    Area --> GPIO["set_led 写入 GPIO"]
    Mode -->|手动| Hold["保留用户指定灯态"]
    Area --> ACK["返回 OK"]
    Hold --> ACK
    PC -->|HTTP| HTTP["设备控制与状态接口"]
    Web["设备面板 display.html"] -->|HTTP| HTTP
    HTTP -->|手动指令| GPIO
    HTTP -->|状态查询| Read["灯态、模式、人数、熄灯比例"]
```

命令行的 `--detect-only` 分支完全在电脑上运行。通过 PC 网页上传图片会主动发送结果到控制板。浏览器预览和 `camera_detect.py` 都只显示画面，连续检测请使用 `run_video.py`。

## 文件职责与异常处理

| 入口 | 使用的数据与输出 | 异常处理和接续点 |
| --- | --- | --- |
| [pc/detect.py](../pc/detect.py) | `detect_people` 读取路径，`detect_image_bytes` 通过 OpenCV 解码，并在首次调用时加载同目录权重。返回三个整数。 | 空数据、无法解码的图像或缺失的权重会抛出异常。发送方据此停止发送。 |
| [pc/send_detect.py](../pc/send_detect.py) | `main` 可只打印结果，或由 `send_counts` 建立一次 TCP 连接。 | 连接超时参数为 3 秒。已处理的读取、推理或通信错误返回退出码 1。 |
| [pc/camera_detect.py](../pc/camera_detect.py) | 显式运行入口后打开摄像头 0，按 Q 或 Esc 退出。 | 导入不打开设备。连续 10 次读取失败后释放资源并退出，V1.2 再做重连。 |
| [pc/light_tool.py](../pc/light_tool.py) | PC 页面、图片上传、文本解析和设备 HTTP 调用。 | 上传图像无效返回 400，推理不可用返回 503，发送失败返回 502。 |
| [firmware/main/main.cpp](../firmware/main/main.cpp) | `app_main` 初始化 NVS、互斥量、GPIO、自检、热点、HTTP 和 TCP 服务。 | 自动模式更新每区灯态。手动模式仅更新人数。TCP 消息接收与故障处理详见问题清单。 |
| [firmware/main/display.html](../firmware/main/display.html) | 设备面板轮询状态与统计，提供手动模式、单灯控制和摄像头预览。 | 状态请求失败时显示连接异常。自然语言功能由电脑上的服务提供。 |
| [固件根 CMake](../firmware/CMakeLists.txt) 与 [main 组件](../firmware/main/CMakeLists.txt) | 工程名 `smart_light`，编译 `main.cpp`，通过 `EMBED_TXTFILES` 嵌入 `display.html`。 | [默认配置](../firmware/sdkconfig.defaults) 指定 `esp32s3`。修改设备页面后需重新编译并烧录。 |

## 三区定义与灯号

视觉模块使用人体框中心点的纵坐标。将图像高度归一到 1280 后得到 `y = (top + bottom) × 640 / 原图高度`。下表采用归一后的像素坐标。检测器只保留人员类 0，置信度阈值为 0.20，IoU 阈值为 0.40，最多返回 100 个目标。

| 区域 | 纵坐标 | Python 变量 | /detect 字段 | /status 下标 | 固件区域号 | 灯号与 GPIO |
| --- | --- | --- | --- | --- | --- | --- |
| 前区 | y ≥ 487 | front | front | peopleCount[0] | 1 | 1、2 |
| 中区 | 247 ≤ y < 487 | middle | mid | peopleCount[1] | 2 | 3、4 |
| 后区 | y < 247 | back | back | peopleCount[2] | 3 | 5、6 |

例如 `people 2 0 1` 表示前区 2 人、中区 0 人、后区 1 人。自动模式应点亮 1、2、5、6 号灯。手动模式只更新人数。`occupiedArea` 表示人数最多的单个区域，并列时优先前面的区域，全零时返回 0。完整占用情况应读取 `peopleCount`。

## 服务边界

| 服务 | 接口 | 实际行为 |
| --- | --- | --- |
| 电脑 `127.0.0.1:9000` | `GET /`、`POST /detect` | 返回 PC 面板，或接收含 `image` 字段的 JSON。图片请求体上限 12 MiB。 |
| 电脑 `127.0.0.1:9000` | `POST /ai` | 读取 `DEEPSEEK_API_KEY` 和可选的 `DEEPSEEK_MODEL`，仅传文本。最多允许 6 条受限灯控命令，由浏览器切到手动后逐条执行。 |
| 控制板 `192.168.4.1:8888` | `people 前区人数 中区人数 后区人数` | 每次连接一条 ASCII 消息，发送端关闭写方向后读取 `OK` 或 `ERR`。 |
| 控制板 `192.168.4.1:80` | `GET /status`、`GET /stats` | 返回固件版本、1～6 号逻辑输出、引脚电平 `gpioLevels`、模式和人数，或当前熄灯比例。光照为模拟量，累计时长和电量为零值占位。 |
| 控制板 HTTP | `GET /mode/manual`、`GET /mode/auto` | 切换模式。恢复自动后，下一条人数消息驱动灯态更新。 |
| 控制板 HTTP | `GET /control?lamp=1&cmd=on`、`GET /setAll?cmd=off` | 仅限手动模式，支持 `on` 和 `off`。还需读取 JSON 内的 `success` 或 `error`。 |

PC 面板在上一次状态请求结束后等待 1 秒再刷新，每 5 秒请求统计。固件面板对应间隔为 0.5 秒和 3 秒。两端按 `peopleCount` 高亮全部有人区域，按实际返回的六个灯态字段显示输出。状态请求失败时清除旧灯态，禁用手动全开和全关，重连后恢复。

## V1.1 人数消息约定

仅在当前会话没有 LF3 数据时接受。LF3 超时不能解锁旧版立即关灯消息。

1. 每次建立一个 TCP 连接，写出一条 ASCII 消息。字段以单个空格分隔，人数为非负十进制整数。三者之和不超过检测器的 `max_det=100`。可附带行尾，含行尾总长不得超过 63 字节。
2. 发送端使用 `shutdown(SHUT_WR)` 结束写入，保留读方向。设备累计接收直至收到 EOF。相邻接收等待超时为 1 秒。空消息、缺字段、越界、混入空字符、尾随无关内容或读取失败均不更新状态。
3. 设备处理有效消息后返回 `OK\n`，拒绝时尝试返回 `ERR\n`。手动模式下，成功表示本次人数已经更新，灯态保持原值。回执不能证明灯具真的发光。
4. PC 连接与读操作超时为 3 秒。缺少有效回执时提示未确认，网页接口返回 502。这时可读 `/status` 核对，仍有可能是设备已处理但回执丢失。
5. 板端保留旧端关闭连接即结束报文的用法。`area 0` 和 `area 0 count 0` 都按三区清零处理，手动模式仍保留灯态。V1.1 发送程序要求回执，配合没有回执的老固件会报告未确认。旧版本仍保留在 V1.0。

板端还允许手动单灯和全灯操作。HTTP 调用需检查 JSON 的 `error` 或 `success` 字段。后续变更配置时，同时核对 [问题清单](KNOWN_ISSUES.md) 和 [实板复测说明](HARDWARE.md)。
