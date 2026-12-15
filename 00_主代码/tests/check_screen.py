"""Synthetic checks for the automatic three-pattern live detector."""
import os
import sys
from pathlib import Path
BASE = Path(__file__).resolve().parent.parent
if os.name == "nt":
    sys.path.insert(0, str(BASE / "runtime"))
sys.path.insert(0, str(BASE))
import cv2 as cv
import numpy as np
from screen import detect, NAMES, _reference

CELL_W, CELL_H = 18, 16
PX, PY = 350, 100

def panel(k, color, *, left=None, right=None, glyph=True, strip_brightness=1.0, glyph_brightness=235):
    image = np.full((720, 1280, 3), (18, 14, 12), np.uint8)
    cv.rectangle(image, (PX, PY), (PX + 32 * CELL_W - 1, PY + 32 * CELL_H - 1), (22, 22, 22), -1)
    colors = {"red": (35, 45, 230), "blue": (230, 60, 30), "white": (245, 245, 245)}
    for cx, name in ((2.25, left if left is not None else color), (29.75, right if right is not None else color)):
        if name not in colors:
            continue
        bgr = tuple(int(v * strip_brightness) for v in colors[name])
        x0, x1 = round(PX + (cx - 1.5) * CELL_W), round(PX + (cx + 1.5) * CELL_W)
        cv.rectangle(image, (x0, PY + 5 * CELL_H), (x1, PY + 27 * CELL_H), bgr, -1)
    if glyph:
        cells = _reference(k)
        for y in range(24):
            for x in range(20):
                if cells[y * 20 + x]:
                    gx, gy = 6 + x, 4 + y
                    cv.rectangle(image, (PX + gx * CELL_W, PY + gy * CELL_H),
                                 (PX + (gx + 1) * CELL_W - 1, PY + (gy + 1) * CELL_H - 1),
                                 (glyph_brightness,) * 3, -1)
    return image

def read(image, strength=100, contrast=24):
    return [(p["color"], p["digit"]) for p in detect(image, strength, contrast)]

def check():
    positive = negative = 0
    for color in ("red", "blue"):
        for k, name in enumerate(NAMES):
            image = panel(k, color)
            assert read(image) == [(color, name)], (color, name, read(image))
            positive += 1
            for width in (640, 480):
                small = cv.resize(image, (width, round(720 * width / 1280)), interpolation=cv.INTER_AREA)
                ok, jpeg = cv.imencode(".jpg", small, [1, 80])
                assert read(cv.imdecode(jpeg, 1)) == [(color, name)], (color, name, width)
                positive += 1
    for label, kwargs in [
        ("no strips", dict(left="off", right="off")),
        ("white strips", dict(left="white", right="white")),
        ("mismatched colors", dict(left="red", right="blue")),
        ("no glyph", dict(glyph=False)),
        ("too dark glyph", dict(glyph_brightness=50)),
    ]:
        for color in ("red", "blue"):
            image = panel(0, color, **kwargs)
            assert read(image) == [], (label, color, read(image))
            negative += 1
    print("Three-pattern automatic checks passed:", positive, "positive,", negative, "negative")

if __name__ == "__main__":
    check()
