# 智光随行 · 版本更新记录

## [V1.4.1 · 相邻分区与照明策略复核](https://github.com/Bacon-715/LightFlow--Edge-Cloud_Lighting_Control_for_Smart_Classrooms/releases/tag/v1.4.1)

- 新增可选的 `connected` 模式，只有共边的灯位单元才能合并。分区工作台提示被分隔的回路和区域，保留用户指定的接线。原有 `auto`、2 列 × 3 行示例和 60 秒延时继续作为默认设置。
- 修复非有限坐标导致记录中断、短采样间隔下快进复位等问题。发送前后核对灯态和模拟 GPIO，回执后核对会话、序号及人数。读不到输出时显示未知，手动部分开启时按实际回路展示。
- 新增只读灯时复算、逐帧标注模板、定位点对照和离线交互报告。六个合成场景比较八种策略与五档固定延时，支持 CSV 导出。详见[实验说明](docs/SPATIAL_REVIEW.md)。
- 本版沿用 V1.4 固件与 LF4 协议。电脑端验证涵盖 124 项 Python 测试、两组 C++ 主机测试、桌面与移动视口以及本地录像回放。未连接开发板或相机，现场误关率与用电量待测。

## [V1.4 · 六区独立感知与自适应空间分区](https://github.com/Bacon-715/LightFlow--Edge-Cloud_Lighting_Control_for_Smart_Classrooms/releases/tag/v1.4)

- 用 `run_spatial.py` 打开分区工作台。标准教室按左前、右前、左中、右中、左后独立计数、计时和控制。保留 `run_video.py` 的三区对照路径。
- 新增按教室面积、座位排数、灯位、灯数与共用回路自动分区的算法。支持规则与不规则灯位、相机四角标定、人员跟踪和跨区防抖。可导入、导出布局并逐帧复算。
- 增加 LF4 可变长度消息、电脑模拟器、ESP32-S3 固件及网页回读。软件最多 64 路，现有固件最多 6 路。缺少明确接线或超出容量时拒绝实板控制。
- 通过 106 项自动化测试、64 种六区占用组合、6 个示例的 48 个单点检查和 96 个随机布局验证。ESP-IDF 5.5.4 编译通过。实板、实地分区精度和节能量待验证。详见[使用说明](docs/SPATIAL.md)。

## [V1.3.1 · 人员跟踪对照与自适应延时优化](https://github.com/Bacon-715/LightFlow--Edge-Cloud_Lighting_Control_for_Smart_Classrooms/releases/tag/v1.3.1)

- 新增 SORT 本地实现，接入 Ultralytics ByteTrack 和 BoT-SORT。保留无跟踪、仅高分 ByteTrack 对照。实时控灯保留高分观察，弱检测只在相同轨迹和区域内限时续接。
- 新增 `adaptive-v2`，按真实时间调整每区等待时长。原固定 60 秒和旧自适应策略保留。无须变更固件。
- 增加 MOT17 公开检测框实验、项目视频的 2、4、8 Hz 复算、1,281 组延时实验、490 组联合对照与 180 组低分续接实验。新增[离线报告与复现说明](docs/TRACKING.md)。
- 逐帧审计可重放跟踪关联和参与控灯的候选。监控页仅增加方法、轨迹数及耗时摘要。摄像头、实板和真实能耗仍待验证。

## [V1.3 · 分区延时、防误关与异常恢复](https://github.com/Bacon-715/LightFlow--Edge-Cloud_Lighting_Control_for_Smart_Classrooms/releases/tag/v1.3)

- 前、中、后区独立记录占用状态、延时与原因。立即开灯，默认在连续有效无人 60 秒后关灯。支持统一延时、分区延时、投票和自适应对照。
- 视频程序和模拟器接入 LF3 协议，将人数与目标灯态分开。增加心跳、会话、序号、过期判断、回执核对和手动优先。V1.1 旧协议保留为显式即时模式。
- 面板显示各区等待状态和倒计时。CSV、SQLite 记录决策，审计脚本复核时钟、灯态及策略状态，保留 V1.2 日志读取能力。
- 新增 [624 组脚本对照、离线交互页面、视频复算和人工标注模板](docs/CONTROL.md)。模拟选参和压力测试独立报告。三个采样频率的竞赛视频共 2,544 条记录通过审计，尚无真实占用标签。
- 配套 ESP32-S3 固件完成编译及主机端协议检查。未烧录硬件，未测量真实负载的耗电量。

## [V1.2 · 连续视频检测 · 本机模拟器与实验审计](https://github.com/Bacon-715/LightFlow--Edge-Cloud_Lighting_Control_for_Smart_Classrooms/releases/tag/v1.2)

新增常驻视觉检测、本机模拟控制和可回放的实验记录。使用标准库即可启动模拟器。

```bash
python -m simulator
```

打开 [本机控制面板](http://127.0.0.1:8080/)，可单独测试三区人数、六盏模拟灯和手动接管。

- 支持本地视频、摄像头输入、CPU/GPU 选择、抽帧、暂停、循环和摄像头重试。
- 增加模拟 ESP32-S3 的 TCP 与 HTTP 服务，支持断线、超时和回执丢失测试。采集失败或推理抛错时不发送零人指令。
- 新增浏览器实时面板、CSV 与 SQLite 双份记录、灯态事件、严格审计和交互式实验总览。

**验证范围**　五图循环视频与本机模拟器连续运行 7,200 秒。平均每秒 4 次有效检测，28,800 次检测均收到回执。平均处理耗时 21.879 ms，P95 为 35.680 ms。数据反映软件稳定性，现场识别准确性、实际灯光响应和节能效果尚待实测。

**兼容性**　实板沿用 V1.1 固件。权重、原始图像、视频、设备备份和实验明细未随源码发布。

[查看代码改动](https://github.com/Bacon-715/LightFlow--Edge-Cloud_Lighting_Control_for_Smart_Classrooms/compare/v1.1...v1.2)

## [V1.1 · 工程复现 · ESP32-S3 固件与通信验证](https://github.com/Bacon-715/LightFlow--Edge-Cloud_Lighting_Control_for_Smart_Classrooms/releases/tag/v1.1)

完成静态图片识别到 ESP32-S3 六路 GPIO 输出的联调。

- 使用 ESP-IDF 5.5.4 构建 8 MB Flash 固件，增加上电自检、版本号与六路引脚电平回读。
- 支持分段收包、人数上限、异常报文拒收、超时与应用层回执。手动模式下继续更新人数，保留指定灯态。
- 修正多区同时有人的高亮和灯态显示，增加全开、全关、离线提示及五图检测核对工具。
- 新增 GPU 环境检查、离线测试、实板和浏览器复测脚本。

**验证范围**　9 项离线、42 项裸板、7 项网页检查通过。板端测试未接外置 LED，实际灯具亮灭与用电仍待验证。

**兼容性**　新版发送端要求设备返回 `OK`，建议将电脑端与固件一起升级。

[查看代码改动](https://github.com/Bacon-715/LightFlow--Edge-Cloud_Lighting_Control_for_Smart_Classrooms/compare/v1.0...v1.1)

## [V1.0 · 竞赛原型 · 三区六灯联动](https://github.com/Bacon-715/LightFlow--Edge-Cloud_Lighting_Control_for_Smart_Classrooms/releases/tag/v1.0)

首个公开版本，保留原竞赛整理版提交。

- 在电脑端使用 YOLOv8n 识别教室静态图片，按前、中、后区统计人数。
- 通过 TCP 将人数发给 ESP32-S3，每个区域联动两路灯具输出。
- 提供设备端与电脑端网页，支持手动控灯、自动模式、图片上传和可选的自然语言控制入口。

分区依据为检测框中心的纵坐标。摄像头入口仅预览，环境光照为模拟值，当前熄灯比例不能代表实测节能率。
