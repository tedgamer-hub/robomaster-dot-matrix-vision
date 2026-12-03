# SPDX-License-Identifier: AGPL-3.0-only
"""检查定位匹配、角点误差与离线命令行的实际行为。"""

import json
import math
import os
from pathlib import Path
import shutil
import signal
import subprocess
import sys
import tempfile
import unittest

import cv2

from scripts.dot_matrix_detect import (
    DEFAULT_SOURCE,
    DEFAULT_WEIGHTS,
    KEYPOINT_NAMES,
    ROOT,
    annotation_to_pixels,
    box_iou,
    evaluate_image,
    sha256_file,
    summarize,
    validate_video_fps,
)

from ultralytics import YOLO


def object_for_geometry_test(box, category=0, offset=(0, 0)):
    x0, y0, x1, y1 = box
    points = [(x0, y0), (x1, y0), (x1, y1), (x0, y1), ((x0 + x1) / 2, (y0 + y1) / 2)]
    return {"bbox_xyxy": list(box), "class_id": category,
            "keypoints": [{"name": name, "x": x + offset[0], "y": y + offset[1],
                           "low_confidence": False}
                          for name, (x, y) in zip(KEYPOINT_NAMES, points)]}


class GeometryTests(unittest.TestCase):
    def test_invalid_video_fps_reports_failure(self):
        for fps in (0, -1, math.nan, math.inf):
            with self.subTest(fps=fps), self.assertRaisesRegex(ValueError, "录像帧率无效"):
                validate_video_fps(fps)

    def test_normalized_annotations_use_original_image_dimensions(self):
        annotation = {"type": 2, "bbox": [0.25, 0.5, 0.2, 0.4],
                      "keypoints": [[0.15, 0.3], [0.35, 0.3], [0.35, 0.7], [0.15, 0.7], [0.25, 0.5]]}
        result = annotation_to_pixels(annotation, width=1000, height=500)
        self.assertEqual(result["bbox_xyxy"], [150, 150, 350, 350])
        self.assertEqual([point["name"] for point in result["keypoints"]], KEYPOINT_NAMES)
        self.assertEqual((result["keypoints"][2]["x"], result["keypoints"][2]["y"]), (350, 350))
        self.assertEqual(result["class_name"], "pattern_2")

    def test_iou_uses_continuous_coordinates(self):
        self.assertAlmostEqual(box_iou([0, 0, 100, 100], [50, 0, 150, 100]), 1 / 3)
        self.assertEqual(box_iou([0, 0, 10, 10], [10, 0, 20, 10]), 0)

    def test_highest_iou_wins_and_class_errors_are_separate(self):
        annotations = [object_for_geometry_test([0, 0, 100, 100]),
                       object_for_geometry_test([100, 0, 200, 100])]
        predictions = [object_for_geometry_test([10, 0, 110, 100]),
                       object_for_geometry_test([0, 0, 100, 100], category=1, offset=(3, 4)),
                       object_for_geometry_test([250, 0, 300, 100])]
        result = evaluate_image(predictions, annotations, width=300, height=100)
        self.assertEqual(result["matched_count"], 1)
        self.assertEqual(result["matches"][0]["prediction_index"], 1)
        self.assertEqual(result["class_error_count"], 1)
        self.assertEqual(result["missed_annotation_indices"], [1])
        self.assertEqual(result["extra_prediction_indices"], [0, 2])
        self.assertEqual(result["matches"][0]["corner_errors_px"], [5, 5, 5, 5])
        self.assertAlmostEqual(result["matches"][0]["corner_mean_diagonal_ratio"], 5 / math.hypot(300, 100))

    def test_empty_predictions_keep_misses_and_undefined_errors(self):
        evaluation = evaluate_image([], [object_for_geometry_test([0, 0, 10, 10])], 100, 100)
        summary = summarize([{"predictions": [], "evaluation": evaluation}])
        self.assertEqual(summary["missed_count"], 1)
        self.assertEqual(summary["localization_recall"], 0)
        self.assertIsNone(summary["localization_precision"])
        self.assertIsNone(summary["matched_class_accuracy"])
        self.assertIsNone(summary["corner_mean_error_px"])


class CommandLineTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cache = ROOT / "outputs/dot-matrix-detection/.cache"
        cache.mkdir(parents=True, exist_ok=True)
        cls.temporary = tempfile.TemporaryDirectory(prefix="cli-tests-", dir=cache)
        cls.folder = Path(cls.temporary.name)
        cls.short_video = cls.folder / "真实录像片段.avi"
        capture = cv2.VideoCapture(str(ROOT / "assets/demo/demo.avi"))
        writer = cv2.VideoWriter(str(cls.short_video), cv2.VideoWriter_fourcc(*"MJPG"),
                                 30.0, (1440, 1080))
        try:
            if not writer.isOpened():
                raise OSError("测试录像无法创建")
            for _ in range(3):
                readable, frame = capture.read()
                if not readable:
                    raise ValueError("测试需要示例录像中的三帧真实画面")
                writer.write(frame)
        finally:
            capture.release()
            writer.release()
        cls.positive_video = cls.folder / "公开样例短录像.avi"
        # 无损保存原画幅，避免测试样例因二次缩放或压缩改变模型输出。
        writer = cv2.VideoWriter(str(cls.positive_video), cv2.VideoWriter_fourcc(*"FFV1"),
                                 25.0, (1440, 1080))
        try:
            if not writer.isOpened():
                raise OSError("测试录像无法创建")
            for filename in ("frame_000519.png", "frame_000000.png"):
                frame = cv2.imread(str(DEFAULT_SOURCE / filename))
                if frame is None:
                    raise ValueError(f"测试照片无法读取：{filename}")
                writer.write(frame)
        finally:
            writer.release()

    @classmethod
    def tearDownClass(cls):
        cls.temporary.cleanup()

    def invoke(self, *arguments):
        return subprocess.run([sys.executable, str(ROOT / "scripts/dot_matrix_detect.py"), *map(str, arguments)],
                              cwd=ROOT, capture_output=True, text=True, timeout=120)

    def read_video_run(self, output):
        runs = list(output.glob("run_*"))
        self.assertEqual(len(runs), 1)
        folder = runs[0]
        summary = json.loads((folder / "video_summary.json").read_text(encoding="utf-8"))["summary"]
        manifest = json.loads((folder / "run_manifest.json").read_text(encoding="utf-8"))
        records = [json.loads(line) for line in (folder / "frames.jsonl").read_text(encoding="utf-8").splitlines()]
        capture = cv2.VideoCapture(str(folder / "predictions.mp4"))
        count = 0
        try:
            self.assertTrue(capture.isOpened())
            self.assertAlmostEqual(capture.get(cv2.CAP_PROP_FPS), summary["source_fps"], places=3)
            while True:
                readable, frame = capture.read()
                if not readable:
                    break
                self.assertEqual(frame.shape[:2], (summary["encoded_height"], summary["encoded_width"]))
                count += 1
        finally:
            capture.release()
        self.assertEqual(count, len(records))
        self.assertEqual(count, summary["frame_count"])
        self.assertEqual(manifest["status"], "completed")
        self.assertEqual(manifest["media_type"], "video")
        self.assertIsNone(manifest["annotations"])
        self.assertNotIn("localization_recall", summary)
        self.assertTrue((folder / "report.md").is_file())
        self.assertTrue((folder / "predictions_overview.jpg").is_file())
        return folder, summary, records

    def test_real_video_without_predictions_keeps_all_frames(self):
        output = self.folder / "video-complete"
        before = sha256_file(DEFAULT_WEIGHTS)
        result = self.invoke("--source", self.short_video, "--output", output)
        self.assertEqual(result.returncode, 0, result.stderr + result.stdout)
        folder, summary, records = self.read_video_run(output)
        self.assertEqual(summary["frame_count"], 3)
        self.assertEqual(summary["stop_reason"], "decoder_end")
        self.assertEqual(summary["prediction_count"], 0)
        self.assertEqual(summary["frames_without_predictions"], 3)
        self.assertEqual([record["predictions"] for record in records], [[], [], []])
        self.assertEqual(summary["previews"], [{"frame_index": 0, "path": "previews/frame_00000000.jpg"}])
        self.assertTrue((folder / summary["previews"][0]["path"]).is_file())
        self.assertEqual(sha256_file(DEFAULT_WEIGHTS), before)

    def test_video_frame_limit_and_zero_reported_source_count(self):
        capture = cv2.VideoCapture(str(ROOT / "assets/demo/demo.avi"))
        try:
            self.assertEqual(capture.get(cv2.CAP_PROP_FRAME_COUNT), 0)
        finally:
            capture.release()
        output = self.folder / "video-limited"
        result = self.invoke("--source", ROOT / "assets/demo/demo.avi", "--output", output, "--max-frames", 30)
        self.assertEqual(result.returncode, 0, result.stderr + result.stdout)
        _, summary, records = self.read_video_run(output)
        self.assertEqual(summary["frame_count"], 30)
        self.assertEqual(summary["source_reported_frame_count"], 0)
        self.assertEqual(summary["stop_reason"], "max_frames")
        self.assertEqual([record["frame_index"] for record in records], list(range(30)))
        for index, record in enumerate(records):
            self.assertAlmostEqual(record["timestamp_ms"], index * 1000 / 30)

    def test_video_predictions_match_direct_inference_in_original_coordinates(self):
        output = self.folder / "video-predictions"
        result = self.invoke("--source", self.positive_video, "--output", output)
        self.assertEqual(result.returncode, 0, result.stderr + result.stdout)
        _, summary, records = self.read_video_run(output)
        self.assertEqual(summary["frame_count"], 2)
        model = YOLO(str(DEFAULT_WEIGHTS))
        capture = cv2.VideoCapture(str(self.positive_video))
        try:
            for index, saved_record in enumerate(records):
                readable, frame = capture.read()
                self.assertTrue(readable)
                raw = model.predict(source=frame, device="cpu", imgsz=640, conf=0.25, iou=0.7,
                                    rect=False, batch=1, quantize=32, verbose=False)[0]
                predictions = saved_record["predictions"]
                if index == 0:
                    self.assertGreater(len(predictions), 0)
                self.assertEqual(len(predictions), len(raw.boxes))
                self.assertEqual((saved_record["width"], saved_record["height"]), (1440, 1080))
                self.assertEqual(saved_record["frame_index"], index)
                self.assertAlmostEqual(saved_record["timestamp_ms"], index * 1000 / 25)
                for number, prediction in enumerate(predictions):
                    self.assertEqual(prediction["class_id"], int(raw.boxes.cls[number]))
                    self.assertAlmostEqual(prediction["confidence"], float(raw.boxes.conf[number]), places=5)
                    for actual, expected in zip(prediction["bbox_xyxy"], raw.boxes.xyxy[number].tolist()):
                        self.assertAlmostEqual(actual, expected, places=3)
                    for point_index, point in enumerate(prediction["keypoints"]):
                        x, y, confidence = raw.keypoints.data[number, point_index].tolist()
                        self.assertEqual(point["name"], KEYPOINT_NAMES[point_index])
                        self.assertAlmostEqual(point["x"], x, places=3)
                        self.assertAlmostEqual(point["y"], y, places=3)
                        self.assertAlmostEqual(point["confidence"], confidence, places=5)
        finally:
            capture.release()

    def test_empty_and_corrupt_videos_record_failure(self):
        for name, contents in (("empty.mp4", b""), ("corrupt.mov", b"invalid video container")):
            with self.subTest(name=name):
                source = self.folder / name
                source.write_bytes(contents)
                output = self.folder / f"{name}-output"
                result = self.invoke("--source", source, "--output", output)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("无法打开录像或读取首帧", result.stderr)
                runs = list(output.glob("run_*"))
                self.assertEqual(len(runs), 1)
                manifest = json.loads((runs[0] / "run_manifest.json").read_text(encoding="utf-8"))
                self.assertEqual(manifest["status"], "failed")
                self.assertEqual(manifest["error"]["type"], "ValueError")
                self.assertIn(str(source), manifest["error"]["message"])
                self.assertFalse((runs[0] / "video_summary.json").exists())

    def test_invalid_frame_limits_report_failure(self):
        for limit in (0, -1):
            with self.subTest(limit=limit):
                result = self.invoke("--source", self.short_video, "--max-frames", limit)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("--max-frames 必须为正整数", result.stderr)
        result = self.invoke("--max-frames", 1)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("--max-frames 仅适用于录像文件", result.stderr)

    @unittest.skipUnless(os.name == "posix", "需要 POSIX 中断信号")
    def test_interruption_records_failure_and_finalizes_video(self):
        output = self.folder / "video-interrupted"
        command = [sys.executable, str(ROOT / "scripts/dot_matrix_detect.py"),
                   "--source", str(ROOT / "assets/demo/demo.avi"), "--output", str(output)]
        with subprocess.Popen(command, cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True) as process:
            try:
                for line in process.stdout:
                    if line.startswith("frame=0,"):
                        break
                else:
                    self.fail("录像处理未进入首帧，无法检查中断行为")
                process.send_signal(signal.SIGINT)
                process.communicate(timeout=30)
                self.assertNotEqual(process.returncode, 0)
            finally:
                if process.poll() is None:
                    process.kill()
                    process.communicate()
        runs = list(output.glob("run_*"))
        self.assertEqual(len(runs), 1)
        manifest = json.loads((runs[0] / "run_manifest.json").read_text(encoding="utf-8"))
        self.assertEqual(manifest["status"], "failed")
        self.assertEqual(manifest["error"]["type"], "KeyboardInterrupt")
        self.assertFalse((runs[0] / "video_summary.json").exists())
        capture = cv2.VideoCapture(str(runs[0] / "predictions.mp4"))
        try:
            readable, frame = capture.read()
            self.assertTrue(readable)
            self.assertIsNotNone(frame)
        finally:
            capture.release()

    def test_empty_input_directory_reports_failure(self):
        empty = self.folder / "empty"
        empty.mkdir()
        result = self.invoke("--source", empty, "--output", self.folder / "empty-output")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("输入目录中没有支持的图片", result.stderr)
        self.assertFalse((self.folder / "empty-output").exists())

    def test_corrupt_image_reports_failure(self):
        corrupt = self.folder / "corrupt.jpg"
        corrupt.write_bytes(b"deliberately invalid jpeg for decoder error testing")
        result = self.invoke("--source", corrupt, "--output", self.folder / "corrupt-output")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("图片无法解码", result.stderr)
        self.assertFalse((self.folder / "corrupt-output").exists())

    def test_missing_weights_reports_failure(self):
        result = self.invoke("--weights", self.folder / "missing.pt")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("找不到模型权重", result.stderr)

    def test_custom_single_image_predicts_without_claiming_annotations(self):
        source = self.folder / "自定义图片.jpg"
        shutil.copy2(DEFAULT_SOURCE / "frame_000519.png", source)
        before = sha256_file(DEFAULT_WEIGHTS)
        result = self.invoke("--source", source, "--output", self.folder / "custom-output")
        self.assertEqual(result.returncode, 0, result.stderr + result.stdout)
        outputs = list((self.folder / "custom-output").glob("run_*"))
        self.assertEqual(len(outputs), 1)
        document = json.loads((outputs[0] / "predictions.json").read_text(encoding="utf-8"))
        manifest = json.loads((outputs[0] / "run_manifest.json").read_text(encoding="utf-8"))
        self.assertEqual(document["summary"]["image_count"], 1)
        self.assertEqual(document["summary"]["evaluated_image_count"], 0)
        self.assertIsNone(document["images"][0]["annotations"])
        self.assertIsNone(document["images"][0]["evaluation"])
        self.assertEqual(manifest["status"], "completed")
        self.assertIsNone(manifest["annotations"])
        self.assertEqual(manifest["test_type"], "无标注图片离线预测")
        self.assertEqual(sha256_file(DEFAULT_WEIGHTS), before)
        self.assertTrue((outputs[0] / "predictions" / f"{source.name}.jpg").is_file())
        # 使用真实权重独立推理，核对导出坐标与模型原始输出，避免混入合成标注。
        raw = YOLO(str(DEFAULT_WEIGHTS)).predict(
            source=str(source), device="cpu", imgsz=640, conf=0.25, iou=0.7,
            rect=False, batch=1, quantize=32, verbose=False,
        )[0]
        saved = document["images"][0]["predictions"]
        self.assertGreater(len(saved), 0)
        self.assertEqual(len(saved), len(raw.boxes))
        self.assertEqual(document["images"][0]["height"], raw.orig_shape[0])
        self.assertEqual(document["images"][0]["width"], raw.orig_shape[1])
        for index, prediction in enumerate(saved):
            self.assertEqual(prediction["class_id"], int(raw.boxes.cls[index]))
            self.assertAlmostEqual(prediction["confidence"], float(raw.boxes.conf[index]), places=5)
            for actual, expected in zip(prediction["bbox_xyxy"], raw.boxes.xyxy[index].tolist()):
                self.assertAlmostEqual(actual, expected, places=3)
            for point_index, point in enumerate(prediction["keypoints"]):
                x, y, confidence = raw.keypoints.data[index, point_index].tolist()
                self.assertEqual(point["name"], KEYPOINT_NAMES[point_index])
                self.assertAlmostEqual(point["x"], x, places=3)
                self.assertAlmostEqual(point["y"], y, places=3)
                self.assertAlmostEqual(point["confidence"], confidence, places=5)


if __name__ == "__main__":
    unittest.main()
