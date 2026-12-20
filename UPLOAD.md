# 版本与协作

[版本更新记录](CHANGELOG.md)汇总了各版本功能和验证范围。GitHub Releases 提供每一版的源码快照。

复现某个版本前，先检查当前工作目录的修改并妥善保留。可在独立目录检出指定标签。

```bash
git clone --branch v1.3.1 --single-branch https://github.com/Bacon-715/LightFlow--Edge-Cloud_Lighting_Control_for_Smart_Classrooms.git LightFlow-v1.3.1
```

提交变更前请复查 `git diff --cached`。模型、私人图像、视频、设备 Flash 备份、实验日志、密钥和本机 IDE 配置均留在本地。发布测试结论时请明确输入来源、版本、指标和硬件范围。

提交新版本时同步更新 README 与 CHANGELOG，保留已经发布的历史标签。
