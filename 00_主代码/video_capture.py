# SPDX-License-Identifier: AGPL-3.0-only
"""Asynchronous raw-camera video capture for motion datasets."""
import csv
import datetime as dt
import json
import os
import queue
import subprocess
import threading
import time
from pathlib import Path


def _safe_name(text):
    cleaned = "".join(ch for ch in text if ch not in '<>:"/\\|?*' and ord(ch) >= 32)
    return cleaned.strip() or "视频"


class VideoRecorder:
    """Write raw camera JPEG frames to an H.264 MP4 in a background thread.

    The inference thread only reads the latest frame. This recorder gets every
    camera frame through its own queue, so a slow detector cannot silently drop
    frames from a motion clip. If the encoder cannot keep up, the queue drops
    frames and reports the count.
    """
    MAX_QUEUE = 256

    def __init__(self, folder, label, fps, start_frame, ffmpeg="ffmpeg",
                 settings=None, calibration=None, size="", moment=None):
        self.folder = Path(folder)
        self.label = label or "未标注"
        self.fps = max(1, int(round(fps)))
        self.start_frame = int(start_frame)
        self.ffmpeg = ffmpeg
        self.settings = dict(settings or {})
        self.calibration = dict(calibration or {})
        self.size = size
        self.started_at = moment or dt.datetime.now()
        self.folder.mkdir(parents=True, exist_ok=True)
        stamp = self.started_at.strftime("%Y%m%d-%H%M%S-") + f"{self.started_at.microsecond // 1000:03d}"
        base = _safe_name(f"{stamp}-{self.start_frame}-{self.label}")
        video_name = base + ".mp4"
        meta_name = base + ".json"
        suffix = 1
        while (self.folder / video_name).exists() or (self.folder / meta_name).exists():
            suffix += 1
            video_name = f"{base}-{suffix}.mp4"
            meta_name = f"{base}-{suffix}.json"
        self.video_name = video_name
        self.meta_name = meta_name
        self.video_path = self.folder / video_name
        self.meta_path = self.folder / meta_name
        self._queue = queue.Queue(maxsize=self.MAX_QUEUE)
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._ready = threading.Event()
        self._thread = None
        self._stderr_thread = None
        self._proc = None
        self._frames = 0
        self._dropped = 0
        self._first_frame = None
        self._last_frame = None
        self._first_stamp = None
        self._last_stamp = None
        self._error = None
        self._stderr = []
        self._started_mono = time.perf_counter()
        self._end_mono = None
        self._result = None

    def start(self):
        if self._thread is not None:
            raise RuntimeError("视频采集已启动")
        self._thread = threading.Thread(target=self._write_video, daemon=True)
        self._thread.start()
        self._ready.wait(2.0)
        return self.status()

    def submit(self, frame_id, t, stamp, data):
        if self._stop.is_set() or frame_id <= self.start_frame:
            return
        try:
            self._queue.put_nowait((frame_id, t, stamp, data))
        except queue.Full:
            with self._lock:
                self._dropped += 1

    def _write_video(self):
        command = [self.ffmpeg, "-y", "-hide_banner", "-nostdin", "-loglevel", "error",
                   "-f", "image2pipe", "-framerate", str(self.fps), "-i", "-",
                   "-an", "-c:v", "libx264", "-preset", "ultrafast", "-crf", "23",
                   "-pix_fmt", "yuv420p", str(self.video_path)]
        try:
            popen_kwargs = {}
            if os.name == "nt":
                popen_kwargs["creationflags"] = subprocess.CREATE_NO_WINDOW
            proc = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL,
                                    stderr=subprocess.PIPE, **popen_kwargs)
            self._proc = proc
            self._stderr_thread = threading.Thread(target=self._read_stderr,
                                                   args=(proc.stderr,), daemon=True)
            self._stderr_thread.start()
            self._ready.set()
            while True:
                if self._stop.is_set() and self._queue.empty():
                    break
                try:
                    frame_id, t, stamp, data = self._queue.get(timeout=0.1)
                except queue.Empty:
                    continue
                try:
                    proc.stdin.write(data)
                except (BrokenPipeError, OSError, ValueError) as exc:
                    with self._lock:
                        if self._error is None:
                            self._error = "写入视频失败: " + str(exc)
                    break
                with self._lock:
                    self._frames += 1
                    if self._first_frame is None:
                        self._first_frame = frame_id
                        self._first_stamp = stamp
                    self._last_frame = frame_id
                    self._last_stamp = stamp
            try:
                proc.stdin.close()
            except (OSError, ValueError):
                pass
            returncode = proc.wait()
            if returncode != 0:
                with self._lock:
                    if self._error is None:
                        self._error = "FFmpeg 退出码 %d" % returncode
        except Exception as exc:
            with self._lock:
                if self._error is None:
                    self._error = str(exc)
        finally:
            proc = self._proc
            if proc is not None and proc.poll() is None:
                try:
                    if proc.stdin is not None:
                        proc.stdin.close()
                except (OSError, ValueError):
                    pass
                try:
                    proc.terminate()
                    proc.wait(timeout=3)
                except Exception:
                    try:
                        proc.kill()
                    except Exception:
                        pass
            self._ready.set()

    def _read_stderr(self, pipe):
        try:
            for line in pipe:
                text = line.decode("utf-8", "replace").strip()
                if text:
                    with self._lock:
                        self._stderr.append(text)
                        if len(self._stderr) > 8:
                            self._stderr = self._stderr[-8:]
        except Exception:
            pass

    def _snapshot(self, active):
        with self._lock:
            elapsed = (self._end_mono or time.perf_counter()) - self._started_mono
            return {
                "active": active,
                "file": self.video_name,
                "label": self.label,
                "frames": self._frames,
                "dropped": self._dropped,
                "elapsed": round(max(0.0, elapsed), 1),
                "fps": self.fps,
                "size": self.size,
                "error": self._error,
                "started_at": self.started_at.isoformat(timespec="milliseconds"),
            }

    def status(self):
        with self._lock:
            if self._result is not None:
                return dict(self._result)
        return self._snapshot(True)

    def stop(self):
        if self._thread is None:
            raise RuntimeError("视频采集未启动")
        self._stop.set()
        self._thread.join(timeout=15)
        if self._thread.is_alive():
            proc = self._proc
            if proc is not None and proc.poll() is None:
                proc.terminate()
            self._thread.join(timeout=3)
            if self._thread.is_alive() and self._proc is not None and self._proc.poll() is None:
                self._proc.kill()
                self._thread.join(timeout=2)
            with self._lock:
                if self._error is None:
                    self._error = "停止视频时超时"
        if self._stderr_thread is not None:
            self._stderr_thread.join(timeout=2)
        with self._lock:
            if self._result is not None:
                return dict(self._result)
            self._end_mono = time.perf_counter()
            elapsed = self._end_mono - self._started_mono
            frames = self._frames
            dropped = self._dropped
            first_frame = self._first_frame
            last_frame = self._last_frame
            first_stamp = self._first_stamp
            last_stamp = self._last_stamp
            error = self._error
            stderr = list(self._stderr)
        if error is not None and stderr and error.startswith("FFmpeg 退出码"):
            error = stderr[-1]
        elif error is None and stderr:
            error = stderr[-1]
        ended_at = dt.datetime.now()
        result = {
            "active": False,
            "file": self.video_name,
            "label": self.label,
            "frames": frames,
            "dropped": dropped,
            "elapsed": round(max(0.0, elapsed), 1),
            "fps": self.fps,
            "size": self.size,
            "error": error,
            "started_at": self.started_at.isoformat(timespec="milliseconds"),
            "ended_at": ended_at.isoformat(timespec="milliseconds"),
        }
        if frames <= 0 or not self.video_path.exists() or self.video_path.stat().st_size == 0:
            try:
                self.video_path.unlink()
            except OSError:
                pass
            result["saved"] = False
            result["error"] = error or "没有采集到画面"
            with self._lock:
                self._result = dict(result)
            return dict(result)
        result["error"] = error
        result["saved"] = True
        result["metadata"] = self.meta_name
        average_fps = round(frames / max(0.001, elapsed), 2)
        result["average_fps"] = average_fps
        record = dict(result)
        record.update({
            "saved_at": ended_at.isoformat(timespec="milliseconds"),
            "video": self.video_name,
            "metadata": self.meta_name,
            "start_frame": self.start_frame,
            "first_frame": first_frame,
            "last_frame": last_frame,
            "first_timestamp": first_stamp,
            "last_timestamp": last_stamp,
            "duration_seconds": round(elapsed, 3),
            "strength": self.settings.get("strength"),
            "contrast": self.settings.get("contrast"),
            "calibrated": self.calibration,
        })
        try:
            self.meta_path.write_text(json.dumps(record, ensure_ascii=False, indent=2),
                                      encoding="utf-8")
            log_path = self.folder / "视频记录.csv"
            new = not log_path.exists()
            with log_path.open("a", encoding="utf-8-sig" if new else "utf-8", newline="") as f:
                writer = csv.writer(f)
                if new:
                    writer.writerow(["保存时间", "视频文件", "元数据文件", "开始时间", "结束时间",
                                     "起始帧", "首帧", "末帧", "帧数", "丢弃帧", "平均帧率",
                                     "视频帧率", "分辨率", "色差阈值", "字符亮差阈值", "图案标记",
                                     "错误"])
                writer.writerow([ended_at.isoformat(timespec="milliseconds"), self.video_name,
                                 self.meta_name,
                                 self.started_at.isoformat(timespec="milliseconds"),
                                 ended_at.isoformat(timespec="milliseconds"), self.start_frame,
                                 first_frame if first_frame is not None else "",
                                 last_frame if last_frame is not None else "", frames, dropped,
                                 average_fps, self.fps, self.size,
                                 self.settings.get("strength", ""), self.settings.get("contrast", ""),
                                 self.label, error or ""])
        except Exception as exc:
            with self._lock:
                self._error = "保存视频信息失败: " + str(exc)
            result["error"] = self._error
            result["saved"] = self.video_path.exists()
        with self._lock:
            self._result = dict(result)
        return dict(result)
