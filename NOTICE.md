# 来源与许可

本仓库以 RoboMaster 比赛中的视觉开发与离线实验为用途，包含原项目源码和新增的点阵屏实验程序。

| 内容 | 来源 | 许可 |
| --- | --- | --- |
| 原 C++ 自瞄、配置、辅助工具及原始说明 | [TongjiSuperPower/sp_vision_25](https://github.com/TongjiSuperPower/sp_vision_25) | 保留根目录 `LICENSE` 中的 MIT 许可及 Copyright (c) 2025 TongjiSuperPower。 |
| 新增点阵离线程序、训练与数据准备脚本、对应检查及发布工具 | 本仓库新增工作，使用 Ultralytics YOLO | AGPL-3.0-only，完整文本见 `LICENSE-AGPL-3.0`。 |
| `outputs/armor-training/best.pt` | 基于 Ultralytics YOLO11n-pose 预训练权重完成的小样本迁移训练 | AGPL-3.0-only；对应代码、训练参数与依赖一并提供。 |
| `outputs/armor-training/dot-matrix-20261203.pt` | 基于首轮示例权重微调的第二轮模型，见[模型说明](outputs/armor-training/MODEL_CARD.md) | AGPL-3.0-only，见 `LICENSE-AGPL-3.0`。 |
| `outputs/armor-training/dot-matrix-20261214.pt` | 基于第二轮 YOLO11n-pose 实验权重继续训练，见 [离线评估](docs/offline-evaluation-20261214.md) | AGPL-3.0-only，见 `LICENSE-AGPL-3.0`。 |
| `assets/dot_matrix_examples/` 中的 PNG | 从原项目公开 `assets/demo/demo.avi` 提取的第 0、519 帧 | 保留原项目 MIT 来源；仅用于预测与坐标导出的功能检查。 |
| `external/ArmorDatasetConverter` | [BUAA-Transistor-alg/ArmorDatasetConverter](https://github.com/BUAA-Transistor-alg/ArmorDatasetConverter)，固定提交 `26fe1e9dfbafd5f916a9b6687c0488e80edc69a9` | 作为外部 Git 子模块引用，不将其源码、模型、图片或依赖重新授权为本仓库许可。使用、修改或再分发时需核对其上游条款。 |

根目录 MIT 文本保留上游授权；新增点阵程序与相关权重适用 AGPL-3.0。部署或组合使用时，应遵守相应组件及依赖的许可，不能将全部内容视为仅有 MIT 授权。

Ultralytics 官方许可说明：[Ultralytics License](https://www.ultralytics.com/license)。PyTorch、OpenCV、NumPy 等依赖保留各自许可；相机 SDK 的头文件、库与使用条件遵循对应厂商条款。发布包不内置相机 SDK 二进制库，原项目对应版本可通过下载器获取。

本仓库公开完整的新增程序和训练入口。队内原始照片、其合成副本、本机虚拟环境和大型实验录像未随代码发布；公开测试帧来自上游公开素材。需要训练示例数据时，请按说明从外部转换器的原仓库取得素材。
