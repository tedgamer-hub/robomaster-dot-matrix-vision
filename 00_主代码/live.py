# SPDX-License-Identifier: AGPL-3.0-only
"""Local USB camera and screen pattern monitor for Windows and Linux."""
import argparse
import base64
import collections
import csv
import datetime as dt
try:
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
except ImportError:  # Python 3.6: ThreadingHTTPServer was added in 3.7.
    from http.server import BaseHTTPRequestHandler, HTTPServer
    from socketserver import ThreadingMixIn

    class ThreadingHTTPServer(ThreadingMixIn, HTTPServer):
        daemon_threads = True
import json
import logging
import math
import os
from pathlib import Path
import secrets
import shutil
import socket
import subprocess
import sys
import threading
import time
import traceback

from sampling import save_sample
from video_capture import VideoRecorder

if os.name == "nt":
    import msvcrt
else:
    import fcntl

ROOT = Path(__file__).resolve().parent
os.chdir(ROOT)
if os.name == "nt":
    sys.path.insert(0, str(ROOT / "runtime"))
LOGS = ROOT / "日志"
LOGS.mkdir(exist_ok=True)
CACHE = ROOT / "cache"
CACHE.mkdir(exist_ok=True)
DEFAULT_CAMERA = "TTQ HD720P Camera" if os.name == "nt" else "/dev/video0"
CAMERA = DEFAULT_CAMERA
FRAME_SIZE = "1280x720"
CAMERA_FPS = 10
CAMERA_INPUT = "mjpeg"
BIND = "127.0.0.1"
PORT = 0
ALLOWED_HOSTS = set()
NO_BROWSER = False
CONFIG = ROOT / "screen_settings.json"
SAMPLES = ROOT / "样本"
VIDEOS = SAMPLES / "视频"
CALIB_FILE = ROOT / "校准" / "现场校准.json"
clock = time.perf_counter
now = dt.datetime.now
run = now().strftime("%Y%m%d-%H%M%S-") + str(os.getpid())
stop = threading.Event()
cv = threading.Condition()
events = collections.deque(maxlen=40)
raw_times = collections.deque(maxlen=120)
out_times = collections.deque(maxlen=120)
stats = dict(camera=CAMERA, run=run, device="等待网页连接", model="等待启动",
             captured=0, checked=0, skipped=0, hits=0, retries=0, ms=0,
             resolution="—", last="—", strength=68, contrast=24, red=0, blue=0, displayed=False)
raw = output = None
last_seen = clock()
active = threading.Event()
failed = threading.Event()
secret = "/" + secrets.token_urlsafe(24) + "/"
html = (ROOT / "ui.tpl").read_bytes()
screen_module = None
screen_lock = threading.Lock()
sample_lock = threading.Lock()
video_control_lock = threading.Lock()
video_state_lock = threading.Lock()
video_session = None
video_last = None
SAMPLE_FRAMES = 6
SAMPLE_TIMEOUT = 3.0
SAMPLE_STABLE = 0.80

def note(msg):
    with cv:
        logging.info(msg)
        events.appendleft([now().strftime("%H:%M:%S"), msg])

def configure(data, save=False):
    strength, contrast = int(data["strength"]), int(data["contrast"])
    if not 20 <= strength <= 100 or not 8 <= contrast <= 65:
        raise ValueError("参数超出范围")
    values = dict(strength=strength, contrast=contrast)
    with cv:
        if save:
            tmp = CONFIG.with_suffix(".tmp")
            tmp.write_text(json.dumps(values, indent=2), encoding="utf-8")
            tmp.replace(CONFIG)
        stats.update(values)
        note(f"检测参数 | 色差 {strength} | 字符亮差 {contrast}")

def get_screen():
    global screen_module
    if screen_module is None:
        with screen_lock:
            if screen_module is None:
                import screen
                screen.configure_calibration(CALIB_FILE)
                screen_module = screen
    return screen_module

def parse_quad(value):
    if not isinstance(value, (list, tuple)) or len(value) != 4:
        raise ValueError("对齐框无效")
    points = []
    for p in value:
        if not isinstance(p, (list, tuple)) or len(p) != 2:
            raise ValueError("对齐框无效")
        x, y = float(p[0]), float(p[1])
        if not math.isfinite(x) or not math.isfinite(y):
            raise ValueError("对齐框无效")
        points.append((x, y))
    return points

def can_open_browser():
    return (os.name == "nt" or sys.platform == "darwin"
            or bool(os.environ.get("DISPLAY")) or bool(os.environ.get("WAYLAND_DISPLAY")))

def open_url(url):
    if NO_BROWSER or not can_open_browser():
        return
    try:
        if os.name == "nt":
            os.startfile(url)
        else:
            import webbrowser
            webbrowser.open(url)
    except Exception:
        pass

def camera_command(binary, system=None):
    if (system or os.name) == "nt":
        return [binary,"-hide_banner","-nostdin","-loglevel","error","-f","dshow",
                "-video_size",FRAME_SIZE,"-framerate",str(CAMERA_FPS),"-i","video="+CAMERA,
                "-an","-c:v","mjpeg","-q:v","4","-f","mpjpeg","pipe:1"]
    command = [binary,"-hide_banner","-nostdin","-loglevel","error","-f","v4l2"]
    if CAMERA_INPUT:
        command += ["-input_format",CAMERA_INPUT]
    command += ["-video_size",FRAME_SIZE,"-framerate",str(CAMERA_FPS),"-i",CAMERA,"-an"]
    if CAMERA_INPUT.lower() == "mjpeg":
        command += ["-c:v","copy"]
    else:
        command += ["-c:v","mjpeg","-q:v","4"]
    return command + ["-f","mpjpeg","pipe:1"]

def try_lock(lock):
    lock.seek(0)
    if os.name == "nt":
        try:
            msvcrt.locking(lock.fileno(),msvcrt.LK_NBLCK,1)
            return True
        except OSError:
            return False
    try:
        fcntl.flock(lock.fileno(),fcntl.LOCK_EX|fcntl.LOCK_NB)
        return True
    except OSError:
        return False

def lock_url(lock):
    lock.seek(0)
    return lock.read().decode("ascii","ignore").strip()

def default_route_ip():
    try:
        probe = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        probe.settimeout(0.2)
        probe.connect(("8.8.8.8", 80))
        address = probe.getsockname()[0]
        probe.close()
        return address
    except OSError:
        return None

def local_host_names(bind):
    names = {"127.0.0.1", "localhost"}
    try:
        hostname = socket.gethostname()
        if hostname:
            names.add(hostname)
            names.add(hostname.lower())
    except OSError:
        pass
    try:
        names.update(socket.gethostbyname_ex(socket.gethostname())[2])
    except OSError:
        pass
    if bind and bind not in ("0.0.0.0", ""):
        names.add(bind)
    address = default_route_ip()
    if address:
        names.add(address)
    return sorted(n for n in names if n and n != "0.0.0.0")

def parse_args():
    env = os.environ
    parser = argparse.ArgumentParser(description="点阵屏实时识别")
    parser.add_argument("--bind", default=env.get("PANEL_BIND", "127.0.0.1"),
                        help="监听地址；局域网访问可用 0.0.0.0")
    parser.add_argument("--port", type=int, default=int(env.get("PANEL_PORT", "0")),
                        help="端口；0 为自动选择")
    parser.add_argument("--camera", default=env.get("PANEL_CAMERA", DEFAULT_CAMERA),
                        help="摄像头设备")
    parser.add_argument("--size", default=env.get("PANEL_SIZE", "1280x720"),
                        help="画面尺寸，例如 1280x720 或 640x480")
    parser.add_argument("--fps", type=int, default=int(env.get("PANEL_FPS", "10")),
                        help="采集帧率")
    parser.add_argument("--input-format", default=env.get("PANEL_INPUT_FORMAT", "mjpeg"),
                        help="Linux V4L2 输入格式，例如 mjpeg 或 yuyv422")
    parser.add_argument("--no-browser", action="store_true",
                        default=env.get("PANEL_NO_BROWSER", "").lower() in ("1", "true", "yes"),
                        help="不自动打开浏览器，只打印访问地址")
    parser.add_argument("--wait", type=int, default=None,
                        help="等待网页连接的秒数；默认桌面为 60，无显示环境为 300")
    args = parser.parse_args()
    if not 0 <= args.port <= 65535:
        parser.error("--port 必须在 0 到 65535 之间")
    if args.fps < 1:
        parser.error("--fps 必须大于 0")
    try:
        width, height = (int(x) for x in args.size.lower().split("x", 1))
    except ValueError:
        parser.error("--size 需要写成 宽x高，例如 1280x720")
    if width < 64 or height < 64:
        parser.error("--size 数值过小")
    if args.wait is not None and args.wait < 1:
        parser.error("--wait 必须大于 0")
    return args

def rate(times, tick):
    if len(times) < 2 or tick-times[-1] > 2:
        return 0
    return round((len(times)-1) / max(0.001, times[-1]-times[0]), 1)

def tick(times, t):
    times.append(t)
    while len(times) > 2 and t-times[0] > 4:
        times.popleft()

def get_video_session():
    with video_state_lock:
        return video_session

def video_status():
    with video_state_lock:
        session = video_session
        last = video_last
    if session is not None:
        return session.status()
    if last is not None:
        return dict(last)
    return {"active": False}

def status():
    with cv:
        t = clock()
        age = round((t-output[0])*1000) if output else None
        result = dict(stats, fps=rate(raw_times,t), detect=rate(out_times,t),
                      age=age, events=list(events), live=age is not None and age < 2500)
    result["video"] = video_status()
    return result

def ingest_frame(data):
    global raw
    with cv:
        t = clock()
        if not raw_times:
            stats["device"] = "已连接"
            note("摄像头已连接，收到首帧")
        tick(raw_times,t)
        stats["captured"] += 1
        stamp = now().isoformat(timespec="milliseconds")
        raw = (stats["captured"], t, stamp, data)
        cv.notify_all()
        frame_id = raw[0]
    session = get_video_session()
    if session is not None:
        session.submit(frame_id,t,stamp,data)

# There is only one pending frame. Slow inference never builds up a video queue.
def read_camera(pipe):
    try:
        while not stop.is_set():
            line = pipe.readline(512)
            if not line:
                break
            if not line.lower().startswith(b"content-length:"):
                continue
            n = int(line.split(b":",1)[1])
            if not 0 < n < 16000000 or pipe.readline(8).strip():
                break
            data = pipe.read(n)
            if len(data) != n or data[:2] != b"\xff\xd8":
                break
            ingest_frame(data)
    except Exception:
        logging.exception("读取视频流失败")

def errors(pipe):
    for i, line in enumerate(pipe):
        if i < 4 and not stop.is_set():
            note("采集 | " + line.decode("utf8","replace").strip()[:240])

def capture():
    global raw, output
    binary = shutil.which("ffmpeg")
    if not binary:
        with cv:
            stats["device"] = "未找到 FFmpeg"
            note("找不到 FFmpeg，请检查 PATH 后重新启动")
        return
    command = camera_command(binary)
    popen_kwargs = {}
    if os.name == "nt":
        popen_kwargs["creationflags"] = subprocess.CREATE_NO_WINDOW
    while not stop.is_set() and not failed.is_set():
        with cv:
            stats["device"] = "正在连接"
            note("连接 " + CAMERA)
            raw_times.clear()
            out_times.clear()
        try:
            with subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE, **popen_kwargs) as proc:
                reader = threading.Thread(target=read_camera,args=(proc.stdout,),daemon=True)
                err = threading.Thread(target=errors,args=(proc.stderr,),daemon=True)
                try:
                    err.start()
                    reader.start()
                    begin = clock()
                    while not stop.wait(.2) and not failed.is_set() and reader.is_alive():
                        with cv:
                            last = raw_times[-1] if raw_times else begin
                        if clock()-last > 8:
                            note("连续 8 秒未收到画面")
                            break
                finally:
                    if proc.poll() is None:
                        proc.terminate()
                    proc.wait()
                    reader.join(2)
                    err.join(2)
        except Exception as exc:
            note("采集出错 | " + str(exc))
        try:
            stop_video(required=False)
        except Exception:
            logging.exception("摄像头中断时结束视频采集失败")
        with cv:
            raw = output = None
            raw_times.clear()
            out_times.clear()
            if stop.is_set() or failed.is_set():
                stats["device"] = "已释放"
                break
            stats["device"] = "连接中断"
            note("5 秒后重连，请确认 USB 已接入且其他程序未占用")
        if stop.wait(5):
            break
        with cv:
            stats["retries"] += 1

def infer():
    global output
    try:
        with cv:
            stats["model"] = "加载中"
            note("启动实时点阵识别")
        import cv2
        import numpy as np
        screen = get_screen()
        detect = screen.detect
        cv2.setNumThreads(2)
        with cv:
            stats["model"] = "就绪"
            note(f"实时点阵识别就绪 | OpenCV {cv2.__version__} | 自动定位同色双灯条并识别 1 / 3 / 哨兵")
            calibrated = [name for name, active in screen.calibration_state().items() if active]
            if calibrated:
                note("已载入现场校准 | " + " ".join(calibrated))
        last_event = {}
        previous = 0
        with (LOGS/(run+".csv")).open("w",encoding="utf-8-sig",newline="") as f:
            writer = csv.writer(f)
            writer.writerow(["采集时间","采集帧号","跳过帧数","检测毫秒","处理总毫秒","色差阈值","字符亮差阈值",
                             "红色灯条候选","蓝色灯条候选","红屏数","蓝屏数","屏幕颜色与图案","图案相似度","未通过图案检查的候选对数"])
            while not stop.is_set():
                with cv:
                    if not cv.wait_for(lambda: stop.is_set() or (raw and raw[0]!=previous),1):
                        continue
                    if stop.is_set():
                        break
                    idx, received, stamp, data = raw
                    strength, contrast = stats["strength"], stats["contrast"]
                image = cv2.imdecode(np.frombuffer(data,np.uint8),cv2.IMREAD_COLOR)
                if image is None:
                    note(f"帧 {idx} 解码失败")
                    previous = idx
                    continue
                start = clock()
                diag = {"red":0,"blue":0}
                panels = detect(image,strength,contrast,diag)
                ms = (clock()-start)*1000
                red = sum(p["color"]=="red" for p in panels)
                blue = len(panels)-red
                labels = {"red":"红", "blue":"蓝"}
                details = " ".join(labels[p["color"]]+p["digit"] for p in panels)
                scores = " ".join(str(p["similarity"]) for p in panels)
                for color,count in (("red", red), ("blue",blue)):
                    if count and clock()-last_event.get(color,-10)>5:
                        last_event[color]=clock()
                        note(f"第 {idx} 帧 | 检出{labels[color]}色点阵屏 {count} 块 | {details}")
                skipped = idx-previous-1
                previous = idx
                t = clock()
                total = round((t-received)*1000,1)
                writer.writerow([stamp,idx,skipped,round(ms,1),total,strength,contrast,diag["red"],diag["blue"],red,blue,details,scores,diag["rejected"]])
                f.flush()
                with cv:
                    if raw is None or not raw_times or received < raw_times[0] and t-received > 4:
                        continue
                    tick(out_times,t)
                    if not stats["checked"]:
                        note(f"首次完成检测 | {image.shape[1]} × {image.shape[0]} | {ms:.1f} ms")
                    stats.update(checked=stats["checked"]+1, skipped=stats["skipped"]+skipped,
                                 red=stats["red"]+bool(red), blue=stats["blue"]+bool(blue),
                                 hits=stats["hits"]+bool(panels), last=stamp[11:], ms=round(ms,1),
                                 resolution=f"{image.shape[1]} × {image.shape[0]}")
                    meta = dict(id=idx,panels=panels,ms=round(ms,1),strength=strength,
                                contrast=contrast,bars=diag,captured=stamp)
                    output = (t,meta,data)
                    cv.notify_all()
    except Exception as exc:
        logging.exception("检测异常")
        with cv:
            output = None
            stats["model"] = "加载或检测失败"
            note("检测停止 | "+str(exc)[:200]+"，请查看本次日志")
        failed.set()
        note("请结束本次运行，排查后重新启动")

def preview_quad(quad):
    import cv2
    import numpy as np
    pts = parse_quad(quad)
    with cv:
        current = output if output and clock()-output[0] < 2.5 else None
    if current is None:
        raise ValueError("暂无实时画面")
    image = cv2.imdecode(np.frombuffer(current[2], np.uint8), cv2.IMREAD_COLOR)
    if image is None:
        raise ValueError("当前画面无法解码")
    info = get_screen().analyse_quad(image, pts, stats["contrast"])
    if info is None:
        raise ValueError("对齐区域无效：请让白色图案清晰、完整地位于框内")
    rgb = np.clip(info["grid"], 0, 255).astype(np.uint8)
    bgr = cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR)
    ok, png = cv2.imencode(".png", cv2.resize(bgr, (160, 160), interpolation=cv2.INTER_NEAREST))
    if not ok:
        raise ValueError("预览生成失败")
    return {"ok": True, "png": base64.b64encode(png.tobytes()).decode("ascii"),
            "scores": [round(float(x), 4) for x in info["scores"]]}

def take_sample(quad, k):
    import cv2
    import numpy as np
    pts = parse_quad(quad)
    if k not in (0, 1, 2):
        raise ValueError("图案类别无效")
    screen = get_screen()
    with sample_lock:
        samples = []
        frames = []
        grid = raw = meta = None
        last = -1
        start = clock()
        while len(samples) < SAMPLE_FRAMES and clock() - start < SAMPLE_TIMEOUT:
            if stop.is_set():
                raise ValueError("检测已结束")
            with cv:
                cv.wait_for(lambda: stop.is_set() or (output and output[1]["id"] > last), 0.5)
                current = output
            if current is None or current[1]["id"] <= last:
                continue
            last = current[1]["id"]
            image = cv2.imdecode(np.frombuffer(current[2], np.uint8), cv2.IMREAD_COLOR)
            if image is None:
                continue
            info = screen.analyse_quad(image, pts, stats["contrast"])
            if info is None:
                raise ValueError("对齐区域无效：请让白色图案清晰、完整地位于框内")
            if samples and screen.similarity(samples[0], info["ink"]) < SAMPLE_STABLE:
                raise ValueError("采样期间图案变化较大，请固定后重试")
            samples.append(info["ink"])
            frames.append(last)
            grid, raw, meta = info["grid"], current[2], current[1]
        if len(samples) < SAMPLE_FRAMES:
            raise ValueError("采样超时，请确认摄像头画面正常后重试")
        average = np.mean(samples, axis=0).astype(np.float32)
        screen.set_calibration(k, average)
        scores = screen.scores_for(average)
        aligned_png = None
        if grid is not None:
            rgb = np.clip(grid, 0, 255).astype(np.uint8)
            bgr = cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR)
            ok, png = cv2.imencode(".png", cv2.resize(bgr, (320, 320),
                                                     interpolation=cv2.INTER_NEAREST))
            if ok:
                aligned_png = png.tobytes()
        record = {
            "id": meta.get("id") if meta else None,
            "captured": meta.get("captured") if meta else None,
            "label": screen.NAMES[k],
            "class_index": k,
            "quad": [[x, y] for x, y in pts],
            "scores": [round(float(x), 4) for x in scores],
            "frame_ids": frames,
            "strength": stats["strength"],
            "contrast": stats["contrast"],
            "bars": meta.get("bars") if meta else None,
            "detect_ms": meta.get("ms") if meta else None,
        }
        saved = save_sample(SAMPLES, record, raw, aligned_png)
        note("图片采集 | " + saved["image"] + " | " + screen.NAMES[k])
        return {"ok": True,
                "message": "已采样 " + screen.NAMES[k] + " · 已保存图片并更新校准",
                "sample": saved, "calibrated": screen.calibration_state(),
                "scores": [round(float(x), 4) for x in scores]}

def start_video(label):
    global video_session
    try:
        label = int(label)
    except (TypeError, ValueError):
        raise ValueError("图案标记无效")
    if label == -1:
        label_name = "未标注"
    elif 0 <= label <= 2:
        label_name = get_screen().NAMES[label]
    else:
        raise ValueError("图案标记无效")
    with cv:
        current = raw if raw and clock()-raw[1] < 2.5 else None
    if current is None:
        raise ValueError("暂无实时画面")
    binary = shutil.which("ffmpeg")
    if not binary:
        raise ValueError("未找到 FFmpeg")
    with video_control_lock:
        with video_state_lock:
            if video_session is not None:
                raise ValueError("视频采集已在进行")
        screen = get_screen()
        size = stats["resolution"] if stats["resolution"] != "—" else FRAME_SIZE
        recorder = VideoRecorder(VIDEOS, label=label_name, fps=CAMERA_FPS,
                                 start_frame=current[0], ffmpeg=binary,
                                 settings={"strength": stats["strength"],
                                           "contrast": stats["contrast"]},
                                 calibration=screen.calibration_state(), size=size)
        with video_state_lock:
            video_session = recorder
        try:
            recorder.start()
        except Exception:
            with video_state_lock:
                if video_session is recorder:
                    video_session = None
            raise
        snapshot = recorder.status()
        if snapshot.get("error"):
            try:
                recorder.stop()
            except Exception:
                pass
            with video_state_lock:
                if video_session is recorder:
                    video_session = None
            raise ValueError("无法开始视频采集：" + str(snapshot.get("error")))
        note("视频采集开始 | " + snapshot["file"])
        return snapshot

def stop_video(required=True):
    global video_session, video_last
    with video_control_lock:
        with video_state_lock:
            session = video_session
        if session is None:
            if required:
                raise ValueError("当前没有正在采集的视频")
            return None
        result = session.stop()
        with video_state_lock:
            if video_session is session:
                video_session = None
            video_last = dict(result)
        if result.get("saved"):
            tail = " | " + str(result.get("frames", 0)) + " 帧"
            if result.get("dropped"):
                tail += " | 丢弃 " + str(result.get("dropped")) + " 帧"
            if result.get("error"):
                tail += " | " + str(result["error"])
            note("视频采集结束 | " + str(result.get("file")) + tail)
        else:
            note("视频采集结束 | " + str(result.get("error") or "未保存"))
        return result

class Page(BaseHTTPRequestHandler):
    def log_message(self,*args):
        pass
    def valid(self):
        return (self.headers.get("Host","").lower() in ALLOWED_HOSTS and self.path.startswith(secret)
                and self.headers.get("Sec-Fetch-Site","none") in ("none","same-origin"))
    def send(self,body=b"",mime="text/plain",code=200,meta=None):
        try:
            self.send_response(code)
            self.send_header("Content-Type",mime)
            self.send_header("Cache-Control","no-store")
            self.send_header("Referrer-Policy","no-referrer")
            self.send_header("Content-Security-Policy","default-src 'none'; connect-src 'self'; img-src blob: data:; script-src 'unsafe-inline'; style-src 'unsafe-inline'; frame-ancestors 'none'; base-uri 'none'")
            if meta is not None:
                self.send_header("X-Result",json.dumps(meta,separators=(",",":")))
            self.send_header("Content-Length",str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        except OSError:
            pass
    def reply_json(self,payload,code=200):
        return self.send(json.dumps(payload,ensure_ascii=False).encode(),
                         "application/json; charset=utf-8", code)
    def body_json(self,limit=4096):
        self.connection.settimeout(3)
        n=int(self.headers.get("Content-Length","0"))
        if not 0<n<=limit:
            raise ValueError("请求无效")
        try:
            return json.loads(self.rfile.read(n))
        except ValueError:
            raise ValueError("请求无效")
    def do_GET(self):
        if not self.valid():
            return self.send(code=404)
        route = self.path[len(secret):]
        if not route:
            return self.send(html,"text/html; charset=utf-8")
        if route=="state":
            return self.send(json.dumps(status()).encode(),"application/json")
        if route=="calibration":
            try:
                state=get_screen().calibration_state()
            except Exception:
                state={"1":False,"3":False,"哨兵":False}
            return self.reply_json({"ok":True,"calibrated":state})
        if route.startswith("frame?"):
            self.connection.settimeout(4)
            try:
                prev = int(route.split("?",1)[1])
            except ValueError:
                return self.send(code=400)
            with cv:
                cv.wait_for(lambda: stop.is_set() or (output and output[1]["id"]>prev),1)
                current = output
            if current and current[1]["id"]>prev and clock()-current[0]<2.5:
                return self.send(current[2],"image/jpeg",meta=current[1])
            return self.send(code=204)
        return self.send(code=404)
    def do_POST(self):
        global last_seen
        if not self.valid() or (self.headers.get("Origin","").lower()
                != "http://"+self.headers.get("Host","").lower()):
            return self.send(code=403)
        route=self.path[len(secret):]
        if route=="active":
            last_seen=clock()
            active.set()
        elif route=="displayed":
            with cv:
                if not stats["displayed"]:
                    stats["displayed"]=True
                    note("浏览器已绘制首帧检测画面")
        elif route=="settings":
            try:
                self.connection.settimeout(3)
                n=int(self.headers["Content-Length"])
                if not 0<n<200:
                    raise ValueError()
                configure(json.loads(self.rfile.read(n)),True)
            except (ValueError,KeyError,TypeError,OSError,OverflowError):
                return self.send(code=400)
        elif route=="sample":
            try:
                data=self.body_json()
                if not isinstance(data,dict):
                    raise ValueError("请求无效")
                return self.reply_json(take_sample(data.get("quad"),int(data.get("class"))))
            except ValueError as exc:
                return self.reply_json({"ok":False,"message":str(exc) or "图片采集失败"})
            except (TypeError,KeyError):
                return self.reply_json({"ok":False,"message":"请求无效"})
            except Exception:
                logging.exception("图片采集失败")
                return self.reply_json({"ok":False,"message":"图片采集失败，请查看日志"})
        elif route=="preview":
            try:
                data=self.body_json()
                if not isinstance(data,dict):
                    raise ValueError("请求无效")
                return self.reply_json(preview_quad(data.get("quad")))
            except ValueError as exc:
                return self.reply_json({"ok":False,"message":str(exc) or "预览失败"})
            except Exception:
                logging.exception("对齐预览失败")
                return self.reply_json({"ok":False,"message":"预览失败，请查看日志"})
        elif route=="calibration/clear":
            try:
                state=get_screen().clear_calibration()
            except Exception:
                logging.exception("清除校准失败")
                return self.reply_json({"ok":False,"message":"清除校准失败，请查看日志"})
            note("已清除现场校准")
            return self.reply_json({"ok":True,"message":"已清除校准模板，恢复内置模板",
                                    "calibrated":state})
        elif route=="video/start":
            try:
                data=self.body_json()
                if not isinstance(data,dict):
                    raise ValueError("请求无效")
                snapshot=start_video(data.get("label",-1))
                return self.reply_json({"ok":True,"message":"开始视频采集","video":snapshot})
            except ValueError as exc:
                return self.reply_json({"ok":False,"message":str(exc) or "开始视频采集失败"})
            except Exception:
                logging.exception("开始视频采集失败")
                return self.reply_json({"ok":False,"message":"开始视频采集失败，请查看日志"})
        elif route=="video/stop":
            try:
                result=stop_video()
                if not result.get("saved"):
                    message="视频未保存：" + str(result.get("error") or "没有采集到画面")
                elif result.get("error"):
                    message="视频采集已结束，但有错误：" + str(result.get("error"))
                else:
                    message="已保存视频：" + str(result.get("file") or "")
                return self.reply_json({"ok":True,"message":message,"video":video_status()})
            except ValueError as exc:
                return self.reply_json({"ok":False,"message":str(exc) or "没有正在采集的视频"})
            except Exception:
                logging.exception("停止视频采集失败")
                return self.reply_json({"ok":False,"message":"停止视频采集失败，请查看日志"})
        elif route=="stop":
            note("网页请求结束检测")
            self.send(b"ok")
            stop.set()
            return
        else:
            return self.send(code=404)
        self.send(b"ok")

def main():
    global capture_thread, CAMERA, FRAME_SIZE, CAMERA_FPS, CAMERA_INPUT, BIND, PORT
    global NO_BROWSER, ALLOWED_HOSTS
    args = parse_args()
    CAMERA = args.camera
    FRAME_SIZE = args.size
    CAMERA_FPS = args.fps
    CAMERA_INPUT = args.input_format
    BIND = args.bind
    PORT = args.port
    NO_BROWSER = args.no_browser
    stats["camera"] = CAMERA
    with (CACHE/"instance.lock").open("a+b") as lock:
        if not try_lock(lock):
            addr = lock_url(lock)
            if addr:
                print("已有实例在运行：" + addr, flush=True)
                open_url(addr)
            return
        log_handler = logging.FileHandler(LOGS/(run+".log"), encoding="utf-8")
        log_handler.setFormatter(logging.Formatter("%(asctime)s | %(message)s"))
        root_logger = logging.getLogger()
        for old_handler in list(root_logger.handlers):
            root_logger.removeHandler(old_handler)
        root_logger.setLevel(logging.INFO)
        root_logger.addHandler(log_handler)
        note("启动点阵实时检测 | "+run)
        note("平台 | " + sys.platform + " | Python " + sys.version.split()[0])
        if os.name != "nt":
            note("Linux 摄像头 | " + CAMERA + " | " + CAMERA_INPUT + " | "
                 + FRAME_SIZE + " @ " + str(CAMERA_FPS) + " fps")
        if CONFIG.exists():
            try:
                configure(json.loads(CONFIG.read_text(encoding="utf-8-sig")))
            except Exception:
                note("设置文件无效，使用默认参数 68 / 24")
        server=ThreadingHTTPServer((BIND,PORT),Page)
        port=server.server_port
        ALLOWED_HOSTS={("%s:%d"%(name,port)).lower() for name in local_host_names(BIND)}
        local_url="http://127.0.0.1:%d%s" % (port,secret)
        remote_urls=[]
        if BIND in ("0.0.0.0",""):
            primary_ip=default_route_ip()
            candidates=[primary_ip] if primary_ip else local_host_names(BIND)
            for name in candidates:
                parts=name.split(".")
                if (name not in ("127.0.0.1","localhost") and len(parts)==4
                        and all(part.isdigit() for part in parts)):
                    remote_urls.append("http://%s:%d%s" % (name,port,secret))
        elif BIND not in ("127.0.0.1","localhost"):
            remote_urls.append("http://%s:%d%s" % (BIND,port,secret))
        if BIND not in ("127.0.0.1","localhost"):
            note("页面监听 | " + BIND + ":" + str(port) + "；远程访问请按当次规则确认")
        lock.truncate(0)
        lock.seek(0)
        lock.write((" "+local_url).encode("ascii"))
        lock.flush()
        capture_thread=threading.Thread(target=capture,daemon=True)
        engine=threading.Thread(target=infer,daemon=True)
        threading.Thread(target=server.serve_forever,daemon=True).start()
        try:
            print("本机识别页面：" + local_url, flush=True)
            for url in remote_urls:
                print("局域网识别页面：" + url, flush=True)
            if args.wait is not None:
                connect_wait=args.wait
            elif NO_BROWSER or not can_open_browser():
                connect_wait=300
            else:
                connect_wait=60
            if NO_BROWSER or not can_open_browser():
                print("未自动打开浏览器；请在 %d 秒内用浏览器打开上述地址。" % connect_wait,
                      flush=True)
            else:
                open_url(local_url)
            if not active.wait(connect_wait):
                note("%d 秒内未收到页面连接" % connect_wait)
                print("%d 秒内未收到页面连接，程序退出。" % connect_wait, flush=True)
                return
            note("网页已连接")
            engine.start()
            capture_thread.start()
            due=clock()+10
            while not stop.wait(.5):
                if clock()-last_seen > 45:
                    note("网页离线 45 秒，自动关闭")
                    break
                if clock()>=due:
                    s=status()
                    note(("{device} | 采集 {fps} fps | 检测 {detect} fps | 检测 {ms} ms | "
                          "已检 {checked} 帧 | 红屏 {red} 帧 | 蓝屏 {blue} 帧 | 跳过 {skipped} 帧 | 重连 {retries} 次").format(**s))
                    due=clock()+10
        finally:
            stop.set()
            with cv:
                cv.notify_all()
            try:
                stop_video(required=False)
            except Exception:
                logging.exception("退出时结束视频采集失败")
            for worker in (capture_thread,engine):
                if worker.is_alive():
                    worker.join(5)
            server.shutdown()
            server.server_close()
            lock.seek(0)
            lock.truncate(0)
            note("结束 | 采集 {captured} 帧 | 已检 {checked} 帧 | 红屏 {red} 帧 | 蓝屏 {blue} 帧 | 重连 {retries} 次".format(**status()))

if __name__=="__main__":
    # pythonw has no console. Keep startup errors available for diagnosis.
    with (LOGS/"启动异常.txt").open("a",encoding="utf-8") as err:
        if sys.stderr is None:
            sys.stderr=err
        if sys.stdout is None:
            sys.stdout=err
        try:
            main()
        except Exception:
            print(now(),file=err)
            traceback.print_exc(file=err)
            raise
