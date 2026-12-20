# V1.2 人员检测模块

[vision](../vision/detector.py) 负责一帧画面的推理和分区，调用方负责图片、视频或摄像头的读取。每个视频处理进程可以在循环外创建一个 `Detector`，之后重复调用 `predict`，保持模型常驻内存或显存。

## 从一张图片开始

在 LightFlow 根目录运行下面的 Python 代码。模型权重默认使用 `pc/yolov8n.pt`。程序在本地完成识别，不需要连接控制板。

```python
from pathlib import Path
from vision import Detector, decode_image

detector = Detector(device="auto", conf=0.20, iou=0.40, imgsz=640)
frame = decode_image(Path("data/test.jpg").read_bytes())
result = detector.predict(frame)
print(result.device, result.counts, result.inference_ms)
for box in result.boxes:
    print(box.xyxy, box.confidence, box.zone)
```

模型输入是非空的三通道 BGR 图像，数组类型为 `uint8`。OpenCV 成功读取一帧后即可传给 `predict`。读取失败、模型不可用或返回结果异常时，调用方需要记录故障并跳过本次人数发送。只有一次有效推理返回零个框时，才会得到 `(0, 0, 0)`。

## 参数与结果

| 字段 | 含义 |
| --- | --- |
| `device` | `auto` 优先使用 CUDA，否则使用 CPU。`cpu` 固定使用处理器。`0` 或 `cuda:0` 指定第一块可见显卡，无法使用时会报错。 |
| `conf`、`iou` | 人员检测置信度阈值与非极大值抑制的交并比阈值。默认值与 V1.1 相同。 |
| `imgsz` | 模型输入边长，默认 640。可返回至多 100 个人员框，类别编号为 0。 |
| `detector.load_ms` | 初始化时加载模型的毫秒数，包含首次导入 PyTorch 和 Ultralytics 的时间。 |
| `result.inference_ms` | 从进入检测方法到分区计数完成的毫秒数，包含预处理、模型前向、后处理和坐标读取。首次使用还包含设备初始化和预热，视频程序另行记录预热耗时。 |
| `result.device` | 本帧实际使用的推理设备。 |
| `result.counts` | 前、中、后三个区域的整数人数。 |
| `box.xyxy`、`box.confidence` | 原图左上角和右下角的像素坐标，以及单个检测框的置信度。 |
| `box.zone` | 0 代表前区，1 代表中区，2 代表后区。 |

沿用 V1.1 的机位假设，讲台靠近图像底边。设 `y = (top + bottom) × 640 / 图像高度`，`y < 247` 为后区，`247 ≤ y < 487` 为中区，`y ≥ 487` 为前区。更换摄像头角度后需要重新校准这两条分界。

本机显式隐藏全部显卡时，旧环境自检记录过原生 CUDA 运行时异常。切换 CPU 请直接指定 `device="cpu"`，并在未通过 `CUDA_VISIBLE_DEVICES` 隐藏全部显卡的终端启动程序。

## 回归验证

以下测试均不访问真实摄像头。第一条执行五个离线单元测试，并使用真实权重分别验证自动选卡、CPU 与 [V1.1 单图入口](../pc/detect.py)。第二条核对推理器和权重实际使用的设备。第三条运行原来的九个离线测试。

```powershell
$python = 'python'
& $python .\tests\test_vision.py --real
& $python .\tests\check_environment.py --require-cuda
& $python .\tests\test_v11.py
```

这台电脑上自动选卡使用 `cuda:0`。五张样图的预测依次为 `(6,7,7)`、`(6,4,0)`、`(0,0,0)`、`(1,5,5)`、`(6,10,7)`，与 V1.1 输出一致。此项测试用于识别重构引入的预测变化。第 4 张图片的目视参考仍为 `(2,5,4)`，标注待复核。原有样图的分区偏差仍需真实视频与人工标注评估。
