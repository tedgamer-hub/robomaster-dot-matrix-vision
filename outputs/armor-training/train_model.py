# SPDX-License-Identifier: AGPL-3.0-only
"""在本机训练点阵占位图案的检测与关键点模型，并保存验证图片的预测结果。"""

import json
import os
from pathlib import Path
import shutil

OUTPUT = Path(__file__).resolve().parent
os.environ["YOLO_CONFIG_DIR"] = str(OUTPUT / "settings")
os.environ["MPLCONFIGDIR"] = str(OUTPUT / ".cache/matplotlib")
os.environ["TORCH_HOME"] = str(OUTPUT / ".cache/torch")

import cv2
import torch
import ultralytics
from ultralytics import YOLO


def main():
    data_path = OUTPUT / "dataset/data.yaml"
    if not data_path.is_file():
        raise FileNotFoundError(f"找不到训练数据集：{data_path}")
    if (OUTPUT / "runs/dot_matrix").exists():
        raise FileExistsError("训练目录已经存在，请使用新名称保留已有训练结果")
    device = "mps" if torch.backends.mps.is_available() else "cpu"
    torch.set_num_threads(4)
    print(json.dumps({"device": device, "torch": torch.__version__,
                      "ultralytics": ultralytics.__version__}, ensure_ascii=False), flush=True)
    (OUTPUT / "models").mkdir(exist_ok=True)
    model = YOLO(str(OUTPUT / "models/yolo11n-pose.pt"))
    metrics = model.train(
        data=str(data_path), epochs=80, patience=20, imgsz=640, batch=4,
        device=device, workers=0, project=str(OUTPUT / "runs"), name="dot_matrix",
        seed=0, deterministic=True, optimizer="AdamW", lr0=0.001, lrf=0.01,
        amp=False, cache=False, mosaic=0.5, close_mosaic=10,
        degrees=5.0, translate=0.1, scale=0.3, fliplr=0.5, flipud=0.0,
        hsv_h=0.015, hsv_s=0.3, hsv_v=0.3, plots=True,
    )
    best_path = OUTPUT / "runs/dot_matrix/weights/best.pt"
    if not best_path.is_file():
        raise FileNotFoundError("训练没有生成最佳模型权重")
    shutil.copy2(best_path, OUTPUT / "best.pt")
    trained_model = YOLO(str(OUTPUT / "best.pt"))
    prediction_dir = OUTPUT / "predictions/validation"
    prediction_dir.mkdir(parents=True, exist_ok=True)
    predictions = []
    for result in trained_model.predict(
        source=str(OUTPUT / "dataset/images/val"), imgsz=640,
        conf=0.25, device=device, stream=True, verbose=False,
    ):
        filename = Path(result.path).name
        rendered = result.plot(kpt_line=False)
        if not cv2.imwrite(str(prediction_dir / filename), rendered):
            raise OSError(f"预测图片无法写入：{filename}")
        predictions.append({"image": filename, "detections": json.loads(result.to_json())})
    (OUTPUT / "predictions/results.json").write_text(
        json.dumps(predictions, ensure_ascii=False, indent=2), encoding="utf-8")
    summary = {
        "device": device, "torch_version": torch.__version__,
        "ultralytics_version": ultralytics.__version__,
        "metrics": {key: float(value) for key, value in metrics.results_dict.items()},
        "weights": str(OUTPUT / "best.pt"), "prediction_count": len(predictions),
        "class_names": trained_model.names,
        "limitations": "24张占位图案合成图片，验证集只有6个标注目标，不能代表真实新装甲检测效果。",
    }
    (OUTPUT / "training_summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False), flush=True)


if __name__ == "__main__":
    main()
