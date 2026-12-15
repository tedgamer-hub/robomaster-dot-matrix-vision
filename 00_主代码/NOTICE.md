# 来源与许可

本目录的实时识别程序是在 RoboMaster 点阵屏视觉实验基础上整理的独立运行版本：

- 原 C++ 自瞄与设备接口来自 [TongjiSuperPower/sp_vision_25](https://github.com/TongjiSuperPower/sp_vision_25)，根目录 `LICENSE` 保留其 MIT 许可及版权声明。
- 点阵屏识别、模板匹配与灯条检测代码沿用点阵屏视觉适配项目的新增工作，适用 AGPL-3.0-only，许可全文见 `LICENSE-AGPL-3.0`。
- 实时程序用系统 FFmpeg 读取摄像头并编码视频，识别依赖 OpenCV 和 NumPy。Windows 使用 `requirements-windows.txt` 安装依赖，Linux 使用系统包。各依赖的许可随安装包提供。

完整的上游来源、离线模型、示例素材和外部转换器清单见[仓库来源说明](../NOTICE.md)。
