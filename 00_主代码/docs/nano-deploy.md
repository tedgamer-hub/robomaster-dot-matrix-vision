# Jetson Nano / Linux 部署

这套实时识别程序同时支持 Windows 和 Linux（含 Jetson Nano ARM64）。Windows 用 `启动实时识别.cmd`；Linux 用 `启动实时识别.sh`。两套系统共用 `live.py`、`screen.py`、`sampling.py`、`video_capture.py`、`ui.tpl`。

本页只说明 Python/OpenCV 实时识别程序。Linux 使用系统安装的 OpenCV 和 NumPy，可以跳过 Windows 依赖安装步骤。

## 依赖

在 Nano 上先检查：

```bash
python3 -c "import cv2, numpy; print('cv2', cv2.__version__, 'numpy', numpy.__version__)"
ffmpeg -version
ffmpeg -hide_banner -encoders | grep libx264
```

缺少时安装系统包（Ubuntu 18.04 的 apt `python3-opencv` 可能是 OpenCV 3.2；代码兼容 OpenCV 3.x/4.x 的 `findContours` 返回布局，但仍建议优先保留 JetPack 自带的 OpenCV 版本）：

```bash
sudo apt-get update
sudo apt-get install -y ffmpeg v4l-utils
# 仅当 cv2/numpy 检查失败时再装（可能覆盖 JetPack 自带 OpenCV，装前确认）
sudo apt-get install -y python3-opencv python3-numpy
```

程序运行时不访问互联网。若 Nano 不能联网，需要提前准备好 ffmpeg、OpenCV、NumPy 的本地安装包或镜像。

经典的 JetPack 4.6 是 Ubuntu 18.04，系统默认 Python 3.6，`live.py` 已兼容；`ThreadingHTTPServer` 在 Python 3.6 上会走兼容分支。需要 Python 3.6 及以上。

装好后可先运行不依赖摄像头的检查：

```bash
python3 -B tests/check_screen.py
python3 -B tests/check_calibration.py
python3 -B tests/check_sampling.py
python3 -B tests/check_platform.py
python3 -B tests/check_video.py
```

## 复制文件

把整个 `00_主代码` 复制到 Nano 即可。`runtime/` 是 Windows 专用，可以不复制，也可以保留但 Linux 不会加载它。不要从 `runtime/` 里安装包。

需要一起带走的运行文件：`live.py`、`screen.py`、`sampling.py`、`video_capture.py`、`ui.tpl`、`screen_settings.json`、`启动实时识别.sh`。

## 摄像头

当前摄像头采集层使用 FFmpeg 的 V4L2 输入，面向 USB UVC 摄像头：

```bash
v4l2-ctl --list-devices
```

程序默认使用 `/dev/video0`、`mjpeg`、`1280x720`、`10 fps`。如果设备节点不同或摄像头不支持 MJPEG：

```bash
bash 启动实时识别.sh --camera /dev/video1 --input-format yuyv422 --size 1280x720 --fps 10
```

如果提示无法打开 `/dev/video0`，检查当前用户是否有 video 组权限（例如 `sudo usermod -aG video $USER`，重新登录后生效）。

如果图像太慢，可以先试较低采集尺寸，例如 `--size 960x540 --fps 8` 或 `--size 640x480 --fps 10`，再在实机上观察识别效果。

视频采集按启动时的 `--fps` 录制原始帧（默认 10fps）。要抓高速旋转/快速移动的画面，可以先用 `--fps 30` 启动并确认摄像头支持；视频采集线程独立于识别线程，不会因为识别慢而主动丢弃视频帧，但源摄像头帧率决定最高细节。

大恒工业相机不是 UVC 设备，当前版本不直接支持；需要接入其 Galaxy SDK 并替换 `live.py` 里的采集层。

## 启动

```bash
cd /path/to/00_主代码
bash 启动实时识别.sh
# 如果还有执行权限，也可以用: ./启动实时识别.sh
```

若提示权限问题，先执行 `chmod +x 启动实时识别.sh`，或者始终用 `bash 启动实时识别.sh`。

启动时会打印带随机路径的本机地址。Nano 有桌面并且检测到 `DISPLAY`/`WAYLAND_DISPLAY` 时，会尝试自动打开浏览器；没有桌面时只打印地址。默认必须打开页面后才开始采集和识别，页面断开 45 秒后程序退出。

没有传 `--wait` 时，能自动打开浏览器的桌面环境默认等待 60 秒，无显示/`--no-browser` 环境默认等待 300 秒；远程调试可以用 `--wait 600` 放宽。

### Nano 无显示器：SSH 端口转发

在 Nano 上：

```bash
bash 启动实时识别.sh --port 8000 --no-browser --wait 600
```

在另一台电脑上建立转发（本地端口和 Nano 端口保持相同，页面 Host 校验才能通过）：

```bash
ssh -L 8000:127.0.0.1:8000 user@nano-ip
```

然后在电脑浏览器打开 Nano 终端打印的地址（应为 `http://127.0.0.1:8000/.../`）。这种方式不需要把程序监听到局域网，适合机器人现场调试。

### Nano 无显示器：局域网直接访问

```bash
bash 启动实时识别.sh --bind 0.0.0.0 --port 8000 --no-browser --wait 600
```

程序会额外打印一个局域网地址，用电脑浏览器打开即可。默认监听 `127.0.0.1`，只有显式加 `--bind 0.0.0.0` 才会监听局域网；是否允许这样联网、是否允许远程页面，按当届机甲大师竞赛规则和现场网络要求执行。页面没有账号认证，靠随机路径和同源校验保护，不要暴露到公网。

建议从另一台电脑的 Edge/Chrome 访问页面；`ui.tpl` 使用现代浏览器接口。

## 性能与边界

- 当前识别是 Python + OpenCV 的 CPU 模板匹配，不是 TensorRT，也没有加载 YOLO。Nano 上的实际帧率与延迟需要在目标机实测；配置项不能代替实测。
- 如果现场不允许网页监控或不能接显示器，当前程序还没有“无页面模式”——它需要页面连入后才启动采集/识别。需要比赛车上长期无人运行，应另加无页面启动和结果接口。
- 自动识别不需要做采集；采集面板只用于手动保存图片/视频、更新现场校准模板。视频采集需要 FFmpeg 带 H.264 编码器（`libx264`）；如果目标机的 FFmpeg 不包含该编码器，视频采集会失败，需要换完整构建或自行调整编码参数。
