"""Checks for asynchronous raw-camera video recording."""
import csv
import json
import os
import shutil
import sys
import tempfile
import time
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent
if os.name == "nt":
    sys.path.insert(0, str(BASE / "runtime"))
sys.path.insert(0, str(BASE))
import cv2
import numpy as np
from video_capture import VideoRecorder


def check():
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        print("Video checks skipped: ffmpeg not found")
        return
    frames = []
    for i in range(12):
        image = np.full((720, 1280, 3), (20 + i, 60, 100), np.uint8)
        cv2.circle(image, (120 + i * 60, 360), 70, (0, 255, 255), -1)
        ok, buf = cv2.imencode(".jpg", image, [1, 90])
        assert ok
        frames.append(buf.tobytes())
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp) / "视频"
        rec = VideoRecorder(folder, label="哨兵", fps=10, start_frame=0, ffmpeg=ffmpeg,
                            settings={"strength": 100, "contrast": 32},
                            calibration={"哨兵": True}, size="1280x720")
        rec.start()
        for i, data in enumerate(frames):
            rec.submit(i + 1, time.perf_counter(), "2026-12-15T11:00:00.%03d" % i, data)
        result = rec.stop()
        assert result["saved"] and result["frames"] == 12 and result["dropped"] == 0, result
        video = folder / result["file"]
        side = json.loads((folder / result["metadata"]).read_text(encoding="utf-8"))
        assert side["frames"] == 12 and side["label"] == "哨兵" and side["first_frame"] == 1
        capture = cv2.VideoCapture(str(video))
        count = 0
        while capture.read()[0]:
            count += 1
        capture.release()
        assert count == 12, count
        rows = list(csv.reader((folder / "视频记录.csv").open(encoding="utf-8-sig", newline="")))
        assert len(rows) == 2 and rows[1][1] == result["file"] and rows[1][8] == "12"
        empty = VideoRecorder(folder, label="未标注", fps=10, start_frame=1, ffmpeg=ffmpeg)
        empty.start()
        result = empty.stop()
        assert result["saved"] is False and result["frames"] == 0
        print("Video checks passed: 10 checks")


if __name__ == "__main__":
    check()
