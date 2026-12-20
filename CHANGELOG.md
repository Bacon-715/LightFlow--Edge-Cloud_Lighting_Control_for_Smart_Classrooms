# 智光随行 · 版本更新记录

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
