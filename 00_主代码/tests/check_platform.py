"""Checks for platform-specific launch and camera command construction."""
import sys
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE))
import live


def check():
    live.CAMERA = "/dev/video1"
    live.FRAME_SIZE = "640x480"
    live.CAMERA_FPS = 8
    live.CAMERA_INPUT = "mjpeg"
    posix = live.camera_command("/usr/bin/ffmpeg", "posix")
    assert posix[posix.index("-f") + 1] == "v4l2"
    assert posix[posix.index("-input_format") + 1] == "mjpeg"
    assert posix[posix.index("-c:v") + 1] == "copy"
    assert posix[posix.index("-video_size") + 1] == "640x480"
    assert posix[posix.index("-framerate") + 1] == "8"
    assert "/dev/video1" in posix
    live.CAMERA_INPUT = "yuyv422"
    yuyv = live.camera_command("/usr/bin/ffmpeg", "posix")
    assert yuyv[yuyv.index("-input_format") + 1] == "yuyv422"
    assert yuyv[yuyv.index("-c:v") + 1] == "mjpeg"
    win = live.camera_command("ffmpeg.exe", "nt")
    assert win[win.index("-f") + 1] == "dshow"
    assert "video=/dev/video1" in win
    saved = sys.argv
    sys.argv = ["live.py", "--camera", "/dev/video2", "--size", "640x360", "--fps", "7",
                "--input-format", "yuyv422", "--bind", "0.0.0.0", "--port", "8000",
                "--no-browser", "--wait", "123"]
    try:
        args = live.parse_args()
    finally:
        sys.argv = saved
    assert args.camera == "/dev/video2" and args.size == "640x360" and args.fps == 7
    assert args.input_format == "yuyv422" and args.bind == "0.0.0.0" and args.port == 8000
    assert args.no_browser and args.wait == 123
    print("Platform checks passed: 12 checks")


if __name__ == "__main__":
    check()
