# V1.4 硬件与复测

本文记录旧版网络固件。V2.0 的无网运行方式、示例引脚和验证顺序见[离线双板开发说明](OFFLINE.md)。两个固件入口和协议不同。

本版固件已通过 ESP-IDF 5.5.4 编译与电脑端协议测试。尚未烧录 V1.4，不能将模拟器回读当作实物验证。`/status` 的 `firmware` 应为 `1.4`。接收 LF4 后，`protocol` 为 4，`channelZone` 按输出编号列出所属区域。固件只更新安排给本次布局的前 C 路，剩余输出保持原状。

实板复核前先停掉旧发送程序，核对板型、接线表和相机四角。新固件上电会依次自检 6 路。先在裸板验证 6 个单区、全开、全关、手动接管、断开重连和分组映射，再按实际灯位核对。应用记录同时保留逻辑灯态和 GPIO 核对结果，灯具是否实际点亮仍需外部观察。详见 [LF4 通信](SPATIAL.md#板端与协议)。

## V1.3 三区复测记录

本版在 ESP-IDF 5.5.4 下编译，尚未烧录。下表为 V1.1 实板基线。新版的 `/status` 返回 `firmware="1.3"`，另有 `epoch`、`seq`、`uptimeMs` 和 `link`。PC 每个有效样本都核对回执与输出。详细规则见 [LF3 通信约定](CONTROL.md)。

新版上板后，先在裸板上核对自检和手动接管。停止所有旧版人数发送程序，使用 `python run_video.py --source classroom.mp4 --target board --policy delay --delay 60`。准备有明确离场及长空段的素材，观察三区的输出、回读及断流保持。实板不使用加速回放。切回旧协议前先停掉新版发送端，再通过设备页面切换手动并恢复自动。板端自检会依次改变六路 GPIO 电平。

## V1.1 基线与旧协议复测

下表记录项目使用的测试板配置。复现前请核对自己的板型、Flash 容量、串口和灯板电路。

## 硬件与接口

| 项目 | 本次实测或固件设置 |
| --- | --- |
| 芯片 | ESP32-S3 QFN56，revision v0.2，内置 8 MB PSRAM |
| Flash | 8 MB，DIO，80 MHz，应用分区 1 MiB |
| 电脑连接 | Silicon Labs CP210x，COM3，查看日志用 115200 波特率 |
| 设备服务 | SmartLight 开放热点，设备地址 `192.168.4.1`，HTTP 80，TCP 8888 |
| 上电动作 | GPIO 1～6 依次拉高约 200 ms，回到低电平约 100 ms。高、低电平各读取一次，全部结束后进入自动模式。 |
| 前区 | 灯 1、2 对应 GPIO 1、2 |
| 中区 | 灯 3、4 对应 GPIO 3、4 |
| 后区 | 灯 5、6 对应 GPIO 5、6 |

仅在隔离实验环境使用。当前设备无接入认证，结束演示后可断开 USB 供电。上电自检会逐路输出高电平，接线前必须先断电。GPIO 3 是 ESP32-S3 的启动配置引脚之一，连接外设前请先核对具体开发板原理图和启动时的电平要求。[乐鑫 ESP32-S3 GPIO 说明](https://docs.espressif.com/projects/esp-idf/en/v5.5.4/esp32s3/api-reference/peripherals/gpio.html)

复核仅限匹配的低压 LED 测试台，先核对限流、共地与驱动极性。请勿将市电、教室灯具或未知负载直接接到 GPIO。若板型或灯板接线不清楚，先保留 USB 裸板状态。

## 从电脑复测

在克隆后的仓库根目录运行。测试素材和权重需在本地补齐。前 3 条测试不连接开发板，也不使用真实摄像头。

```powershell
$lightPython = 'python'
& $lightPython .\tests\check_environment.py --require-cuda
& $lightPython .\tests\test_v11.py
& $lightPython .\tests\evaluate_samples.py
```

实板测试会真实切换输出。确认使用隔离的裸板或经过复核的低压演示台后，让电脑连接 SmartLight，打开 [设备状态](http://192.168.4.1/status)。检查 `firmware` 为 `1.1` 或 `1.3`，`gpioLevels` 有六个值。以下两个脚本可独立运行。

```powershell
& $lightPython .\tests\board_check.py --run
& $lightPython .\tests\check_concurrent.py --run
```

再运行 PC 工具并保持窗口开启。

```powershell
& $lightPython .\pc\light_tool.py
```

在另一个位于 LightFlow 根目录的 PowerShell 中运行五图上传复测。若电脑已有 Node.js、Playwright 和 Edge，可选做最后一条浏览器复测。Node 需能解析 `playwright`。

```powershell
& 'python' .\tests\upload_board.py --run
node .\tests\check_panels.cjs --run
```

脚本结果保存在仓库的 `runs/`，同名复测会更新对应记录。测试后检查 `manualMode=false`，`peopleCount=[0,0,0]`，`gpioLevels=[0,0,0,0,0,0]`。结束 PC 服务后将 Wi-Fi 切回原网络。上述项目脚本本身不改电脑的 WLAN 配置。

## 六盏实物灯如何验收

准备好低压测试台后，正常上电，先记录每盏灯的亮灭顺序。之后在[设备面板](http://192.168.4.1/)操作，逐条核对。发生异常时，保留对应 `/status` 返回值和接线照片。

| 操作 | 应观察到的结果 |
| --- | --- |
| 重新上电 | 1 至 6 号灯依次短亮，结束时全灭，控制板正常启动。 |
| 手动全关后逐盏开、关 | 每次只有所选灯响应，实际灯号与卡片、GPIO 一一对应。 |
| 手动全开、全关 | 六路一致响应。 |
| 手动点亮 3 号灯后上传空教室图片 | 人数更新为零，3 号灯保持亮。 |
| 切回自动并上传第 2 张图 | 前中两区 1～4 号灯亮，5、6 号灯灭。 |
| 再上传第 3 张图 | 三个区域人数均为零，六灯全灭。 |

板内电平回读不能证明 LED 极性、限流、位置或实际发光正常。页面“当前熄灯比例”只与当下的开关数量相关。

## 构建和备份

原型验证使用 ESP-IDF v5.5.4 工具与独立的 Python 3.12 虚拟环境，编译无需切换或修改 YOLO 环境。`firmware\build.ps1` 默认使用 `D:\ESP`、`%USERPROFILE%\.espressif` 和其中的 `python_env\idf5.5_py3.12_env\Scripts\python.exe`。迁移到另一台电脑时，可使用 `-IdfPath`、`-ToolsPath`、`-IdfPython` 或 `-StageParent` 设置等效路径。

```powershell
.\firmware\build.ps1
```

构建结束时会打印构建目录。该脚本只编译，保留独立的构建输出。归档中的 `flash_args` 记录写入地址，`manifest.json` 保存了源码与二进制的 SHA-256。重编译时构建时间等元数据可能发生变化。

仓库不包含原程序的 Flash 备份。原型验证使用 esptool 4.14.0 的 `read_flash`、`verify_flash`、`write_flash`。全片备份可能包含设备配置，只保留在本地。恢复会覆盖当前程序和存储数据，需先核对同一块板和备份摘要。当前未执行回滚。[乐鑫 esptool 基本命令](https://docs.espressif.com/projects/esptool/en/latest/esp32s3/esptool/basic-commands.html)
