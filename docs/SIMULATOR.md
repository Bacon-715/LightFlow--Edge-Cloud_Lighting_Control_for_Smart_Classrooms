# V1.3 本机灯光模拟器

模拟器支持 LF3 和旧版 V1.1 单次人数协议。服务只监听 `127.0.0.1`，不修改 Wi-Fi，不访问摄像头或实物 GPIO。状态字段 `simulated=true` 标明本次结果来自模拟，`firmware="1.3"` 表示兼容的协议版本。

视频程序默认启动独立的内置模拟器并发送 LF3 报文。等待期间，`peopleCount` 可以为零且同区的两灯仍亮。会话一旦收到 LF3 报文，就拒绝旧版人数报文，超时也保持此限制。详见[延时控制与通信](CONTROL.md)。下列手工发包例子只验证兼容协议。

## 启动和体验

在 `LightFlow` 根目录打开 PowerShell，运行以下命令。模拟器仅依赖 Python 标准库。

```powershell
$py = 'python'
& $py -B -m simulator --event-log .\runs\simulator.jsonl
```

打开[本地控制面板](http://127.0.0.1:8080/)。另开一个 PowerShell 窗口，在同一目录运行以下命令。

```powershell
$py = 'python'
& $py -B -c "from pc.send_detect import send_counts; send_counts((2,0,1),'127.0.0.1',8888)"
```

1. 默认自动模式。前区 2 人、后区 1 人时，灯 1、2、5、6 亮。图上应显示熄灯比例 33.3%。
2. 切换手动，点击“全关”后打开灯 3，再运行同一条发送命令。人数刷新，灯 3 仍保持亮。
3. 切换自动时灯 3 保持当前状态。再发一次人数后，灯 1、2、5、6 亮。
4. 在模拟器窗口按 Ctrl+C 退出。可选 `--tcp-port` 和 `--http-port` 指定端口，传入 0 时由操作系统分配空闲端口。自动启动内置模拟器的程序无需再运行独立实例。

灯态发生变化时，`--event-log` 指定的 JSONL 文件会追加时间、来源、模式、三区人数、六路模拟灯态和模拟标志。仅人数变化且灯态不变时不重复写入。未传参数时，仅保留内存中最近 1024 次灯态变化。

## 故障注入

```python
from simulator import Simulator
from pc.send_detect import send_counts

with Simulator(tcp_port=0, http_port=0) as board:
    board.inject_fault("drop_ack")
    try:
        send_counts((2, 0, 1), "127.0.0.1", board.tcp_port)
    except OSError:
        print("发送未获确认", board.status())
    print(board.changes())
```

| 参数 | 服务端处理 | 观察重点 |
| --- | --- | --- |
| `drop_ack` | 正常处理人数后直接关闭连接 | 客户端未获确认时，板端可能已经更新。 |
| `disconnect` | 收到完整消息后断开，跳过处理 | 人数与灯态保持原值。 |
| `timeout` | 等待 `delay` 秒后断开，跳过处理 | 设置的延迟应超过客户端读超时。 |

通过 `board.inject_fault(kind, count=1, delay=3.5)` 按调用顺序排队。仅格式有效的 TCP 报文消耗故障次数。故障次数耗尽后，后续报文恢复正常。独立服务示例为 `python -m simulator --fault timeout --delay 3.5 --count 1`。每个模拟实例独立，一次超时不会阻塞其他连接。

## 协议边界

- TCP 默认端口为 8888。每个连接发送一条 ASCII 报文 `people 前 中 后`，以发送方半关闭结束，可附带行尾。最多 63 字节，三区均为非负十进制整数，总人数不超过 100。支持 `area 0` 和 `area 0 count 0` 旧指令。有效时返回 `OK\n`，无效或等待数据超过 1 秒时返回 `ERR\n` 并保持原状态。
- HTTP 默认端口为 8080。`/` 跳转 `/display.html`。`/status` 读取灯态和人数，`/stats` 读取瞬时熄灯比例。光照等级为固定模拟值，累计灯时和用电量为兼容占位值。
- `GET /mode/manual` 与 `GET /mode/auto` 切换模式。仅手动模式可执行 `GET /control?lamp=3&cmd=on` 或 `GET /setAll?cmd=off`。调用方需要检查 JSON 中的 `success`、`mode` 或 `error`。
- 同一进程可通过 `board.status()` 获取状态快照，`board.changes()` 返回灯态变更副本。`with` 退出时关闭监听，也可显式调用 `board.start()` 和 `board.close()`。重新启动需要新建实例。
- 断线模拟针对单次消息。端口无法连接可通过关闭服务测试。模型异常时应跳过发送。发送有效的 `people 0 0 0` 会按 V1.1 规则立即关灯，无法表达感知失败。模拟结果仅用于软件联调，实际电路、无线时延、板载资源限制和真实节能率另需验证。

## 本机回归检查

```powershell
& 'python' -B .\tests\test_simulator.py
```

脚本将既有 42 项板端检查重定向至临时本机端口，并单独验证故障恢复、并发读取、HTTP 页面、实例隔离、关闭与日志。无需连接实板，也无需预先启动服务。
