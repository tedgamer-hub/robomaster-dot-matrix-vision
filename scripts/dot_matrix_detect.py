# SPDX-License-Identifier: AGPL-3.0-only
"""运行点阵占位图案模型，保存离线预测、标注对照与小样本检查报告。"""

import argparse
from datetime import datetime
import hashlib
from importlib.metadata import version
import json
import math
import os
from pathlib import Path
import platform
import sys
import time
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_WEIGHTS = ROOT / "outputs/armor-training/best.pt"
DEFAULT_SOURCE = ROOT / "assets/dot_matrix_examples"
ANNOTATED_SOURCE = ROOT / "outputs/infantry-photo-trial-20261129/synthetic/images"
DEFAULT_ANNOTATIONS = ANNOTATED_SOURCE.parents[1] / "synthesis.json"
DEFAULT_OUTPUT = ROOT / "outputs/dot-matrix-detection"
os.environ.setdefault("YOLO_CONFIG_DIR", str(ROOT / "outputs/armor-training/settings"))
os.environ.setdefault("MPLCONFIGDIR", str(ROOT / "outputs/armor-training/.cache/matplotlib"))

import cv2
import numpy as np
import torch
from ultralytics import YOLO

CLASS_NAMES = ["pattern_0", "pattern_1", "pattern_2"]
KEYPOINT_NAMES = ["top_left", "top_right", "bottom_right", "bottom_left", "center"]
KEYPOINT_LABELS = ["TL", "TR", "BR", "BL", "C"]
IMAGE_SUFFIXES = {".jpg", ".jpeg", ".png", ".bmp"}
VIDEO_SUFFIXES = {".mp4", ".avi", ".mov", ".mkv"}
PREDICT_ARGS = {
    "device": "cpu", "imgsz": 640, "conf": 0.25, "iou": 0.7,
    "batch": 1, "rect": False, "quantize": 32, "augment": False,
    "agnostic_nms": False, "max_det": 300, "save": False, "verbose": False,
}
MATCH_IOU = 0.5
LOW_KEYPOINT_CONFIDENCE = 0.5


def sha256_file(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def write_json(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False), encoding="utf-8")


def read_image(path):
    image = cv2.imread(str(path), cv2.IMREAD_COLOR)
    if image is None:
        raise ValueError(f"图片无法解码：{path}")
    return image


def collect_images(source):
    if not source.exists():
        raise FileNotFoundError(f"找不到输入路径：{source}")
    if source.is_file():
        if source.suffix.lower() not in IMAGE_SUFFIXES:
            raise ValueError(f"不支持的图片类型：{source.suffix}")
        images = [source]
    else:
        images = sorted(path for path in source.iterdir()
                        if path.is_file() and path.suffix.lower() in IMAGE_SUFFIXES)
    if not images:
        raise ValueError(f"输入目录中没有支持的图片：{source}")
    # 推理前逐张检查，避免损坏图片留下不完整的成功报告。
    for path in images:
        read_image(path)
    return images


def load_annotations(images):
    if not all(path.parent == ANNOTATED_SOURCE.resolve() for path in images):
        return None, None
    document = json.loads(DEFAULT_ANNOTATIONS.read_text(encoding="utf-8"))
    if document["class_names"] != CLASS_NAMES or document["keypoint_order"] != KEYPOINT_NAMES:
        raise ValueError("合成标注的类别或关键点顺序与模型约定不一致")
    records = {record["photo"]: record["objects"] for record in document["records"]}
    if len(records) != len(document["records"]):
        raise ValueError("合成标注中存在重复图片名称")
    for path in images:
        if path.name not in records:
            raise ValueError(f"合成标注中缺少图片：{path.name}")
    return records, DEFAULT_ANNOTATIONS


def annotation_to_pixels(obj, width, height):
    box = np.asarray(obj["bbox"], dtype=float)
    points = np.asarray(obj["keypoints"], dtype=float)
    category = obj["type"]
    if box.shape != (4,) or points.shape != (5, 2):
        raise ValueError("合成标注必须包含一个中心宽高框和五个关键点")
    coordinates = np.concatenate([box, points.ravel()])
    if not np.isfinite(coordinates).all() or np.any(coordinates < 0) or np.any(coordinates > 1):
        raise ValueError("合成标注必须使用有限的归一化坐标")
    if category not in range(len(CLASS_NAMES)) or box[2] <= 0 or box[3] <= 0:
        raise ValueError("合成标注的类别或检测框尺寸不合法")
    cx, cy, bw, bh = box
    return {
        "class_id": category, "class_name": CLASS_NAMES[category],
        "bbox_xyxy": [(cx - bw / 2) * width, (cy - bh / 2) * height,
                      (cx + bw / 2) * width, (cy + bh / 2) * height],
        "keypoints": [{"name": name, "x": float(x * width), "y": float(y * height)}
                      for name, (x, y) in zip(KEYPOINT_NAMES, points)],
    }


def result_to_predictions(result, width, height):
    if tuple(result.orig_shape) != (height, width):
        raise ValueError("推理结果没有恢复到原图尺寸")
    if result.boxes is None or result.keypoints is None:
        raise ValueError("模型没有返回检测框与关键点，请检查是否为 Pose 模型")
    boxes = result.boxes.xyxy.cpu().numpy()
    scores = result.boxes.conf.cpu().numpy()
    categories = result.boxes.cls.cpu().numpy().astype(int)
    points = result.keypoints.data.cpu().numpy()
    if points.shape != (len(boxes), 5, 3):
        raise ValueError(f"模型应输出五个带置信度的关键点，实际形状：{points.shape}")
    if not all(np.isfinite(values).all() for values in (boxes, scores, points)):
        raise ValueError("模型返回了非有限数值")
    predictions = []
    for box, score, category, keypoints in zip(boxes, scores, categories, points):
        if category not in range(len(CLASS_NAMES)):
            raise ValueError(f"模型返回未知类别：{category}")
        predictions.append({
            "class_id": int(category), "class_name": CLASS_NAMES[category],
            "confidence": float(score), "bbox_xyxy": box.tolist(),
            "keypoints": [{"name": name, "x": float(x), "y": float(y),
                           "confidence": float(confidence),
                           "low_confidence": bool(confidence < LOW_KEYPOINT_CONFIDENCE)}
                          for name, (x, y, confidence) in zip(KEYPOINT_NAMES, keypoints)],
        })
    return predictions


def box_iou(first, second):
    x0, y0 = max(first[0], second[0]), max(first[1], second[1])
    x1, y1 = min(first[2], second[2]), min(first[3], second[3])
    intersection = max(0.0, x1 - x0) * max(0.0, y1 - y0)
    first_area = max(0.0, first[2] - first[0]) * max(0.0, first[3] - first[1])
    second_area = max(0.0, second[2] - second[0]) * max(0.0, second[3] - second[1])
    union = first_area + second_area - intersection
    return intersection / union if union > 0 else 0.0


def evaluate_image(predictions, annotations, width, height):
    candidates = []
    for prediction_index, prediction in enumerate(predictions):
        for annotation_index, annotation in enumerate(annotations):
            iou = box_iou(prediction["bbox_xyxy"], annotation["bbox_xyxy"])
            if iou >= MATCH_IOU:
                candidates.append((-iou, prediction_index, annotation_index))
    matched_predictions, matched_annotations = set(), set()
    matches = []
    for negative_iou, prediction_index, annotation_index in sorted(candidates):
        if prediction_index in matched_predictions or annotation_index in matched_annotations:
            continue
        prediction, annotation = predictions[prediction_index], annotations[annotation_index]
        errors = [math.hypot(predicted["x"] - target["x"], predicted["y"] - target["y"])
                  for predicted, target in zip(prediction["keypoints"][:4], annotation["keypoints"][:4])]
        matches.append({"prediction_index": prediction_index, "annotation_index": annotation_index,
                        "iou": -negative_iou,
                        "class_correct": prediction["class_id"] == annotation["class_id"],
                        "corner_errors_px": errors,
                        "corner_mean_error_px": sum(errors) / 4,
                        "corner_mean_diagonal_ratio": sum(errors) / (4 * math.hypot(width, height))})
        matched_predictions.add(prediction_index)
        matched_annotations.add(annotation_index)
    missed = sorted(set(range(len(annotations))) - matched_annotations)
    extra = sorted(set(range(len(predictions))) - matched_predictions)
    return {"annotation_count": len(annotations), "prediction_count": len(predictions),
            "matched_count": len(matches), "missed_count": len(missed), "extra_count": len(extra),
            "class_error_count": sum(not match["class_correct"] for match in matches),
            "missed_annotation_indices": missed, "extra_prediction_indices": extra, "matches": matches}


def text(image, message, position, color, scale=0.6):
    thickness = max(1, round(scale))
    cv2.putText(image, message, position, cv2.FONT_HERSHEY_SIMPLEX, scale, (0, 0, 0), thickness + 3, cv2.LINE_AA)
    cv2.putText(image, message, position, cv2.FONT_HERSHEY_SIMPLEX, scale, color, thickness, cv2.LINE_AA)


def draw_objects(image, objects, prediction):
    rendered = image.copy()
    color = (80, 255, 80) if prediction else (255, 220, 30)
    scale = max(1.0, image.shape[1] / 900)
    title = "MODEL PREDICTION" if prediction else "SYNTHETIC ANNOTATION"
    text(rendered, f"{title} | objects: {len(objects)}", (15, round(30 * scale)), color, 0.8 * scale)
    if prediction:
        text(rendered, "Low keypoint confidence (<0.50): orange X", (15, round(60 * scale)), (30, 160, 255), 0.65 * scale)
        if not objects:
            text(rendered, "No predictions at confidence >= 0.25", (15, round(90 * scale)), color, 0.75 * scale)
    for number, obj in enumerate(objects, start=1):
        x0, y0, x1, y1 = [round(value) for value in obj["bbox_xyxy"]]
        cv2.rectangle(rendered, (x0, y0), (x1, y1), color, 2)
        title = f"{'P' if prediction else 'G'}{number} {obj['class_name']}"
        if prediction:
            title += f" {obj['confidence']:.2f}"
        label_y = min(max(18, y0 - 10), image.shape[0] - 5)
        text(rendered, title, (max(0, x0), label_y), color, 0.6 * scale)
        for label, point in zip(KEYPOINT_LABELS, obj["keypoints"]):
            position = (round(point["x"]), round(point["y"]))
            point_color = color
            if prediction and point["low_confidence"]:
                point_color = (30, 160, 255)
                cv2.drawMarker(rendered, position, point_color, cv2.MARKER_TILTED_CROSS, 14, 2)
            else:
                cv2.circle(rendered, position, 5, point_color, -1)
            message = f"{label} {point['confidence']:.2f}" if prediction else label
            label_position = (min(max(0, position[0] + 7), max(0, image.shape[1] - 100)),
                              min(max(15, position[1] - 7), image.shape[0] - 5))
            text(rendered, message, label_position, point_color, 0.5 * scale)
    return rendered


def make_panel(image, title, width=640, height=520):
    panel = np.full((height, width, 3), 245, dtype=np.uint8)
    scale = min(width / image.shape[1], (height - 38) / image.shape[0])
    resized = cv2.resize(image, (round(image.shape[1] * scale), round(image.shape[0] * scale)))
    x = (width - resized.shape[1]) // 2
    y = 38 + (height - 38 - resized.shape[0]) // 2
    panel[y:y + resized.shape[0], x:x + resized.shape[1]] = resized
    cv2.putText(panel, title, (10, 26), cv2.FONT_HERSHEY_SIMPLEX, 0.58, (25, 25, 25), 1, cv2.LINE_AA)
    return panel


def save_image(path, image):
    if not cv2.imwrite(str(path), image):
        raise OSError(f"图片保存失败：{path}")


def summarize(records):
    evaluations = [record["evaluation"] for record in records if record["evaluation"] is not None]
    summary = {"image_count": len(records),
               "prediction_count": sum(len(record["predictions"]) for record in records),
               "images_without_predictions": sum(not record["predictions"] for record in records),
               "evaluated_image_count": len(evaluations),
               "low_confidence_corner_count": sum(point["low_confidence"] for record in records
                                                   for obj in record["predictions"]
                                                   for point in obj["keypoints"][:4])}
    if not evaluations:
        return summary
    for name in ("annotation_count", "matched_count", "missed_count", "extra_count", "class_error_count"):
        summary[name] = sum(evaluation[name] for evaluation in evaluations)
    matches = [match for evaluation in evaluations for match in evaluation["matches"]]
    summary["localization_precision"] = (summary["matched_count"] / summary["prediction_count"]
                                         if summary["prediction_count"] else None)
    summary["localization_recall"] = (summary["matched_count"] / summary["annotation_count"]
                                      if summary["annotation_count"] else None)
    summary["matched_class_accuracy"] = ((len(matches) - summary["class_error_count"]) / len(matches)
                                          if matches else None)
    summary["corner_mean_error_px"] = (sum(match["corner_mean_error_px"] for match in matches) / len(matches)
                                        if matches else None)
    summary["corner_mean_diagonal_ratio"] = (sum(match["corner_mean_diagonal_ratio"] for match in matches)
                                              / len(matches) if matches else None)
    return summary


def percent(value):
    return "无可计算样本" if value is None else f"{value * 100:.2f}%"


def write_report(run_dir, records, summary):
    title = "小样本合成照片测试" if summary["evaluated_image_count"] else "无标注图片离线预测"
    lines = [f"# {title}", "",
             "使用固定模型进行离线预测。本报告中的类别为占位图案类别，测试结果不能推算真实点阵屏识别率或实车命中率。", "",
             f"处理图片：{summary['image_count']} 张；预测目标：{summary['prediction_count']} 个；"
             f"没有预测目标的图片：{summary['images_without_predictions']} 张。", "",
             "预测框和关键点由模型独立输出；对照图左侧为合成标注，右侧为模型预测。橙色叉号表示关键点置信度低于 0.50。", "",
             "[预测总览](predictions_overview.jpg) · [完整预测与检查数据](predictions.json) · [运行参数与文件指纹](run_manifest.json)", ""]
    if summary["evaluated_image_count"]:
        lines.extend([
            f"标注目标：{summary['annotation_count']} 个；定位匹配：{summary['matched_count']} 个；"
            f"漏检：{summary['missed_count']} 个；额外检测：{summary['extra_count']} 个；"
            f"匹配目标中的类别错误：{summary['class_error_count']} 个。", "",
            f"定位精确率：{percent(summary['localization_precision'])}；"
            f"定位召回率：{percent(summary['localization_recall'])}；"
            f"匹配目标的类别正确率：{percent(summary['matched_class_accuracy'])}。", "",
            "定位匹配忽略类别，按 IoU≥0.5 从高到低进行一对一匹配。类别错误单独统计。"
            "未匹配预测计入额外检测，可能包括重复框；未匹配标注计入漏检。", "",
        ])
        if summary["corner_mean_error_px"] is not None:
            lines.extend([f"匹配目标四角平均误差：{summary['corner_mean_error_px']:.2f} 像素，"
                          f"平均占对应图像对角线的 {percent(summary['corner_mean_diagonal_ratio'])}。", "",
                          "角点误差包含匹配目标中低置信度的原始预测坐标，按照固定角点名称逐一比较，未重新排列角点。", ""])
        else:
            lines.extend(["没有定位匹配目标，角点误差与匹配目标类别正确率无法计算。", ""])
        lines.extend(["## 逐张检查", "", "| 图片 | 标注 | 预测 | 匹配 | 漏检 | 额外检测 | 类别错误 |",
                      "| --- | ---: | ---: | ---: | ---: | ---: | ---: |"])
        for record in records:
            evaluation = record["evaluation"]
            lines.append(f"| [{record['image']}](comparisons/{record['image']}.jpg) | "
                         f"{evaluation['annotation_count']} | {evaluation['prediction_count']} | "
                         f"{evaluation['matched_count']} | {evaluation['missed_count']} | "
                         f"{evaluation['extra_count']} | {evaluation['class_error_count']} |")
        lines.extend(["", "## 失败与需要复核的图片", ""])
        failures = []
        for record in records:
            evaluation = record["evaluation"]
            reasons = [f"{label} {evaluation[key]} 个" for key, label in
                       [("missed_count", "漏检"), ("extra_count", "额外检测"), ("class_error_count", "类别错误")]
                       if evaluation[key]]
            low_count = sum(point["low_confidence"] for obj in record["predictions"] for point in obj["keypoints"][:4])
            if low_count:
                reasons.append(f"低置信度角点 {low_count} 个")
            if reasons:
                failures.append(f"- [{record['image']}](comparisons/{record['image']}.jpg)：{'；'.join(reasons)}。")
        lines.extend(failures or ["未发现漏检、额外检测、类别错误或低置信度角点，仍需人工查看角点位置。"])
        ranked = sorted((record for record in records if record["evaluation"]["matches"]),
                        key=lambda record: max(match["corner_mean_error_px"] for match in record["evaluation"]["matches"]),
                        reverse=True)[:3]
        if ranked:
            lines.extend(["", "四角平均误差较大的图片（按匹配目标中的最大平均误差排序）：", ""])
            for record in ranked:
                error = max(match["corner_mean_error_px"] for match in record["evaluation"]["matches"])
                lines.append(f"- [{record['image']}](comparisons/{record['image']}.jpg)：{error:.2f} 像素。")
    else:
        lines.extend(["当前输入没有关联的合成标注，仅保存预测结果，不计算漏检、额外检测或角点误差。", ""])
    data_note = ("该批照片未用于本次模型更新。原始素材来自同一批室内拍摄，合成图案与实际新装甲的外观仍可能存在差异。"
                 if summary["evaluated_image_count"] else "本次仅运行固定模型。当前输入未关联标注，无法据此计算检测准确性。")
    lines.extend(["", "## 参数与数据边界", "",
                  "CPU；输入 640×640；正方形填充；单张推理；FP32；检测置信度阈值 0.25；NMS IoU 阈值 0.7；CPU 线程数 4。", "",
                  data_note, "",
                  "运行成功表示检测程序和检查流程已完成；模型效果应依据本报告中的实际预测和失败样例判断。", ""])
    (run_dir / "report.md").write_text("\n".join(lines), encoding="utf-8")


def predict_image(model, image):
    height, width = image.shape[:2]
    start = time.perf_counter()
    result = model.predict(source=image, **PREDICT_ARGS)[0]
    elapsed = (time.perf_counter() - start) * 1000
    return result_to_predictions(result, width, height), elapsed, result.speed


def process_images(model, images, annotation_records, run_dir):
    (run_dir / "predictions").mkdir(parents=True, exist_ok=False)
    if annotation_records is not None:
        (run_dir / "comparisons").mkdir()
    records, tiles = [], []
    for path in images:
        image = read_image(path)
        height, width = image.shape[:2]
        predictions, elapsed, speed = predict_image(model, image)
        prediction_image = draw_objects(image, predictions, prediction=True)
        save_image(run_dir / "predictions" / f"{path.name}.jpg", prediction_image)
        annotations, evaluation = None, None
        if annotation_records is not None:
            annotations = [annotation_to_pixels(obj, width, height) for obj in annotation_records[path.name]]
            evaluation = evaluate_image(predictions, annotations, width, height)
            annotation_image = draw_objects(image, annotations, prediction=False)
            comparison = np.hstack([make_panel(annotation_image, f"{path.name} | SYNTHETIC ANNOTATION"),
                                    make_panel(prediction_image, f"{path.name} | MODEL PREDICTION")])
            save_image(run_dir / "comparisons" / f"{path.name}.jpg", comparison)
        records.append({"image": path.name, "source": str(path), "source_sha256": sha256_file(path),
                        "width": width, "height": height, "prediction_elapsed_ms": elapsed,
                        "inference_speed_ms": speed, "predictions": predictions,
                        "annotations": annotations, "evaluation": evaluation})
        tiles.append(make_panel(prediction_image, f"{path.name} | predictions: {len(predictions)}", 400, 330))
        print(f"{path.name}: predictions={len(predictions)}"
              + (f", matched={evaluation['matched_count']}, missed={evaluation['missed_count']}, extra={evaluation['extra_count']}"
                 if evaluation is not None else ""), flush=True)
    while len(tiles) % 4:
        tiles.append(np.full_like(tiles[0], 245))
    overview = np.vstack([np.hstack(tiles[index:index + 4]) for index in range(0, len(tiles), 4)])
    save_image(run_dir / "predictions_overview.jpg", overview)
    summary = summarize(records)
    write_json(run_dir / "predictions.json", {"schema_version": 1, "summary": summary, "images": records})
    write_report(run_dir, records, summary)
    return summary


def validate_video_fps(fps):
    if not math.isfinite(fps) or fps <= 0:
        raise ValueError(f"录像帧率无效：{fps}，无法保留原帧率及计算帧时间")
    return fps


def verify_video_output(path, frame_count, fps, size):
    capture = cv2.VideoCapture(str(path))
    try:
        readable, frame = capture.read()
        if not readable or frame is None or frame.shape[1::-1] != size:
            raise OSError(f"输出录像无法读取或画幅不正确：{path}")
        if round(capture.get(cv2.CAP_PROP_FRAME_COUNT)) != frame_count:
            raise OSError(f"输出录像帧数与处理帧数不一致：{path}")
        if not math.isclose(capture.get(cv2.CAP_PROP_FPS), fps, rel_tol=1e-3, abs_tol=1e-3):
            raise OSError(f"输出录像未保留原帧率：{path}")
    finally:
        capture.release()


def write_video_report(run_dir, summary):
    previews = [f"- [第 {item['frame_index']} 帧]({item['path']})" for item in summary["previews"]]
    reason = "达到指定帧数上限" if summary["stop_reason"] == "max_frames" else "读取至解码器结束"
    lines = ["# 无标注录像离线预测", "",
             f"处理帧数：{summary['frame_count']}；预测目标：{summary['prediction_count']} 个；"
             f"没有预测目标的帧：{summary['frames_without_predictions']}。", "",
             f"源帧率：{summary['source_fps']:.6g} FPS；原画幅：{summary['width']}×{summary['height']}；"
             f"输出画幅：{summary['encoded_width']}×{summary['encoded_height']}。", "",
             f"处理耗时：{summary['elapsed_seconds']:.2f} 秒；平均处理速度：{summary['processing_fps']:.2f} 帧/秒；"
             f"平均每帧预测耗时：{summary['mean_prediction_elapsed_ms']:.2f} 毫秒。", "",
             f"结束原因：{reason}。输入声明的总帧数：{summary['source_reported_frame_count']}，程序根据实际解码结果计数。", "",
             "[带标注录像](predictions.mp4) · [逐帧预测](frames.jsonl) · [统计数据](video_summary.json) · "
             "[预测预览](predictions_overview.jpg) · [运行参数](run_manifest.json)", "",
             "## 预测预览", "", *previews, "", "## 数据与时间约定", "",
             "使用固定模型独立预测，绿色标记表示预测结果，橙色叉号表示关键点置信度低于 0.50。"
             "没有预测目标的帧同样写入录像和逐帧数据。", "",
             "帧号从零开始，timestamp_ms = frame_index × 1000 / source_fps，表示依据源帧率计算的名义时间。"
             "输出为无声、固定帧率 MP4；原帧为奇数边长时在右侧或底部补黑色像素，预测坐标仍使用原帧尺寸。", "",
             "CPU；4 个线程；输入 640×640；正方形填充；FP32；检测置信度阈值 0.25；NMS IoU 阈值 0.7。", "",
             "当前录像没有关联目标标注，仅统计模型输出和处理耗时，不计算漏检率、准确率或角点误差。"
             "类别为三种占位图案，本次运行未更新模型，结果不能推算真实点阵屏识别率或实车命中率。", ""]
    (run_dir / "report.md").write_text("\n".join(lines), encoding="utf-8")


def process_video(model, source, run_dir, max_frames):
    start = time.perf_counter()
    capture = cv2.VideoCapture(str(source))
    writer = None
    try:
        if not capture.isOpened():
            raise ValueError(f"无法打开录像或读取首帧：{source}")
        readable, image = capture.read()
        if not readable or image is None or image.size == 0:
            raise ValueError(f"无法读取录像首帧：{source}")
        fps = validate_video_fps(capture.get(cv2.CAP_PROP_FPS))
        reported_count = capture.get(cv2.CAP_PROP_FRAME_COUNT)
        reported_count = int(reported_count) if math.isfinite(reported_count) and reported_count >= 0 else None
        height, width = image.shape[:2]
        encoded_size = (width + width % 2, height + height % 2)
        writer = cv2.VideoWriter(str(run_dir / "predictions.mp4"), cv2.VideoWriter_fourcc(*"mp4v"),
                                 fps, encoded_size)
        if not writer.isOpened():
            raise OSError(f"无法创建输出录像：{run_dir / 'predictions.mp4'}")
        (run_dir / "previews").mkdir()
        summary = {"frame_count": 0, "prediction_count": 0, "frames_without_predictions": 0,
                   "low_confidence_corner_count": 0, "source_fps": fps,
                   "source_reported_frame_count": reported_count, "width": width, "height": height,
                   "encoded_width": encoded_size[0], "encoded_height": encoded_size[1],
                   "max_frames": max_frames, "stop_reason": None, "previews": []}
        tiles, prediction_elapsed_ms = [], 0.0
        with (run_dir / "frames.jsonl").open("w", encoding="utf-8") as stream:
            while True:
                if image.shape != (height, width, 3):
                    raise ValueError("录像在处理过程中改变了画幅或颜色通道")
                index = summary["frame_count"]
                timestamp_ms = index * 1000.0 / fps
                predictions, elapsed, speed = predict_image(model, image)
                prediction_elapsed_ms += elapsed
                rendered = draw_objects(image, predictions, prediction=True)
                text(rendered, f"Frame {index} | {timestamp_ms / 1000:.3f}s", (15, height - 16), (80, 255, 80))
                if index % 30 == 0 and len(tiles) < 12:
                    preview_path = f"previews/frame_{index:08d}.jpg"
                    save_image(run_dir / preview_path, rendered)
                    summary["previews"].append({"frame_index": index, "path": preview_path})
                    tiles.append(make_panel(rendered, f"frame {index} | predictions: {len(predictions)}", 400, 330))
                padded = cv2.copyMakeBorder(rendered, 0, height % 2, 0, width % 2,
                                            cv2.BORDER_CONSTANT, value=(0, 0, 0))
                writer.write(padded)
                record = {"frame_index": index, "timestamp_ms": timestamp_ms, "width": width, "height": height,
                          "prediction_elapsed_ms": elapsed, "inference_speed_ms": speed, "predictions": predictions}
                stream.write(json.dumps(record, ensure_ascii=False, allow_nan=False) + "\n")
                summary["frame_count"] += 1
                summary["prediction_count"] += len(predictions)
                summary["frames_without_predictions"] += not predictions
                summary["low_confidence_corner_count"] += sum(point["low_confidence"] for obj in predictions
                                                               for point in obj["keypoints"][:4])
                if index % 30 == 0:
                    print(f"frame={index}, timestamp_ms={timestamp_ms:.3f}, predictions={len(predictions)}", flush=True)
                if max_frames is not None and summary["frame_count"] >= max_frames:
                    summary["stop_reason"] = "max_frames"
                    break
                readable, image = capture.read()
                if not readable:
                    summary["stop_reason"] = "decoder_end"
                    break
    finally:
        capture.release()
        if writer is not None:
            writer.release()
    verify_video_output(run_dir / "predictions.mp4", summary["frame_count"], fps, encoded_size)
    while len(tiles) % 4:
        tiles.append(np.full_like(tiles[0], 245))
    save_image(run_dir / "predictions_overview.jpg", np.vstack([
        np.hstack(tiles[index:index + 4]) for index in range(0, len(tiles), 4)]))
    summary["elapsed_seconds"] = time.perf_counter() - start
    summary["processing_fps"] = summary["frame_count"] / summary["elapsed_seconds"]
    summary["mean_prediction_elapsed_ms"] = prediction_elapsed_ms / summary["frame_count"]
    write_json(run_dir / "video_summary.json", {"schema_version": 1, "summary": summary, "frames_file": "frames.jsonl"})
    write_video_report(run_dir, summary)
    return summary


def run(source, weights, output, max_frames=None):
    source, weights, output = source.expanduser().resolve(), weights.expanduser().resolve(), output.expanduser().resolve()
    if not weights.is_file():
        raise FileNotFoundError(f"找不到模型权重：{weights}")
    if not source.exists():
        raise FileNotFoundError(f"找不到输入路径：{source}")
    is_video = source.is_file() and source.suffix.lower() in VIDEO_SUFFIXES
    if max_frames is not None and (not isinstance(max_frames, int) or isinstance(max_frames, bool) or max_frames <= 0):
        raise ValueError("--max-frames 必须为正整数")
    if max_frames is not None and not is_video:
        raise ValueError("--max-frames 仅适用于录像文件")
    images = [] if is_video else collect_images(source)
    annotation_records, annotation_path = (None, None) if is_video else load_annotations(images)
    torch.set_num_threads(4)
    model = YOLO(str(weights))
    if model.task != "pose" or list(model.model.kpt_shape) != [5, 3]:
        raise ValueError("需要具有五个带置信度关键点的 Pose 模型")
    if model.names != dict(enumerate(CLASS_NAMES)):
        raise ValueError(f"模型类别不符合占位图案约定：{model.names}")
    started = datetime.now(ZoneInfo("Asia/Shanghai"))
    run_dir = output / started.strftime("run_%Y%m%d_%H%M%S_%f")
    run_dir.mkdir(parents=True, exist_ok=False)
    manifest = {"schema_version": 1, "status": "running", "started_at": started.isoformat(),
                "timezone": "Asia/Shanghai", "source": str(source), "weights": str(weights),
                "media_type": "video" if is_video else "images", "max_frames": max_frames,
                "weights_sha256": sha256_file(weights), "program_sha256": sha256_file(Path(__file__)),
                "annotations": str(annotation_path) if annotation_path else None,
                "annotations_sha256": sha256_file(annotation_path) if annotation_path else None,
                "python_version": platform.python_version(), "platform": platform.platform(),
                "dependencies": {name: version(name) for name in ["ultralytics", "torch", "opencv-python", "numpy"]},
                "predict_parameters": PREDICT_ARGS, "cpu_threads": torch.get_num_threads(),
                "class_names": CLASS_NAMES, "keypoint_order": KEYPOINT_NAMES,
                "coordinate_system": "原图像素坐标，原点为图像左上角，x 向右、y 向下",
                "matching_iou_threshold": MATCH_IOU,
                "low_keypoint_confidence_threshold": LOW_KEYPOINT_CONFIDENCE,
                "test_type": "无标注录像离线预测" if is_video else (
                    "小样本合成照片测试" if annotation_records is not None else "无标注图片离线预测"),
                "model_updated": False, "command": sys.argv}
    write_json(run_dir / "run_manifest.json", manifest)
    try:
        if is_video:
            manifest["source_sha256"] = sha256_file(source)
            write_json(run_dir / "run_manifest.json", manifest)
            summary = process_video(model, source, run_dir, max_frames)
        else:
            summary = process_images(model, images, annotation_records, run_dir)
        if sha256_file(weights) != manifest["weights_sha256"]:
            raise RuntimeError("运行期间模型文件发生变化，结果不能视为固定模型测试")
    except BaseException as error:
        # 记录失败或用户中断后继续抛出原始异常，保留可追溯的部分结果。
        manifest.update(status="failed", finished_at=datetime.now(ZoneInfo("Asia/Shanghai")).isoformat(),
                        error={"type": type(error).__name__, "message": str(error)})
        write_json(run_dir / "run_manifest.json", manifest)
        raise
    manifest.update(status="completed", finished_at=datetime.now(ZoneInfo("Asia/Shanghai")).isoformat())
    write_json(run_dir / "run_manifest.json", manifest)
    print(json.dumps({"run_directory": str(run_dir), **summary}, ensure_ascii=False, allow_nan=False), flush=True)
    return run_dir


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, default=DEFAULT_SOURCE, help="单张图片、图片目录或录像文件；目录只读取当前层")
    parser.add_argument("--weights", type=Path, default=DEFAULT_WEIGHTS, help="三类占位图案、五关键点的模型权重")
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT, help="结果根目录，每次运行创建独立子目录")
    parser.add_argument("--max-frames", type=int, help="只处理录像的前 N 帧；默认处理至解码器结束")
    args = parser.parse_args()
    run(args.source, args.weights, args.output, args.max_frames)


if __name__ == "__main__":
    main()
