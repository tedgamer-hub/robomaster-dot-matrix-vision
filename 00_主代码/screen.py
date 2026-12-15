"""Automatic three-pattern screen detector for the live USB view.

The detector locates same-colour light bars and reads the white 1 / 3 / sentry
pattern between them. It uses a 20x24 grid, three reference glyphs and lowered
similarity gates. Optional user-sampled templates can override or extend the
built-in glyphs; they are kept in a small local JSON file.
"""
import datetime as dt
import json
import threading
from pathlib import Path

import cv2 as cv
import numpy as np


def strips(mask):
    results = []
    # Join LED dots and short scan gaps without joining the two sides.
    for w,h in ((3,5),(7,15)):
        connected=cv.morphologyEx(mask,cv.MORPH_CLOSE,np.ones((h,w),np.uint8))
        found=cv.findContours(connected,cv.RETR_EXTERNAL,cv.CHAIN_APPROX_SIMPLE)
        contours=found[0] if len(found)==2 else found[1]
        for contour in sorted(contours,key=cv.contourArea,reverse=True)[:70]:
            (x,y),(a,b),angle=cv.minAreaRect(contour)
            if a>b:
                a,b=b,a
                angle+=90
            if b<14 or not 0.026<(a+1)/(b+1)<0.35 or cv.contourArea(contour)<0.28*a*b:
                continue
            axis=np.array([-np.sin(np.deg2rad(angle)),np.cos(np.deg2rad(angle))])
            if axis[1]<0:
                axis=-axis
            if axis[1]<0.69:
                continue
            center=np.array([x,y])
            if any(np.linalg.norm(center-c)<0.12*b and abs(b-l)<0.2*b for c,l,_,_ in results):
                continue
            results.append((center,b,axis,a))
    return sorted(results,key=lambda z:-z[1])[:24]


def blown_strips(main,other,g,gray,strength):
    # USB auto-exposure can clip LED cores to white. Check the colored rim
    # around each bright component before accepting it as a colored strip.
    bright=cv.inRange(gray,186,255)
    tint=cv.inRange(cv.subtract(main,other),max(24,strength//2),255)
    tint[cv.subtract(main,g)<6]=0
    bars=[]
    for p,h,axis,w in strips(bright):
        if h<26 or w<1 or w/h>.25:
            continue
        line=np.rint(p+np.linspace(-.40,.40,32)[:,None]*axis*h).astype(int)
        if np.mean(bright[np.clip(line[:,1],0,gray.shape[0]-1),
                          np.clip(line[:,0],0,gray.shape[1]-1)]>0)<.62:
            continue
        normal=np.array([axis[1],-axis[0]])
        offsets=np.linspace(-.42,.42,18)[:,None,None]*axis*h
        votes=[]
        for side in (-1,1):
            across=side*normal*np.linspace(w*.30,w*.62+h*.085,22)[:,None]
            pts=np.rint(p+offsets+across).astype(int)
            xs=np.clip(pts[:,:,0],0,gray.shape[1]-1)
            ys=np.clip(pts[:,:,1],0,gray.shape[0]-1)
            votes.append(np.mean(np.count_nonzero(tint[ys,xs],axis=1)>=2))
        if min(votes)>.35 and sum(votes)>1.18:
            bars.append((p,h,axis,w))
    return bars

NAMES = ("1", "3", "哨兵")
LIMITS = (0.68, 0.68, 0.58)
GAP = 0.10


def _paint(cells, y, a, b):
    for i in range(a, b + 1):
        cells[20 * y + i] = 1


def _reference(k):
    cells = [0] * (24 * 20)
    if k == 0:  # digit 1
        for y in range(2, 22):
            _paint(cells, y, 9, 12)
        for y in range(2, 9):
            _paint(cells, y, max(4, 11 - y), max(7, 14 - y))
        for y in range(19, 22):
            _paint(cells, y, 4, 14)
    elif k == 1:  # digit 3
        for y in range(4, 20):
            _paint(cells, y, 13, 16)
        for y in (2, 21):
            _paint(cells, y, 6, 13)
        for y in (3, 20):
            _paint(cells, y, 4, 15)
        for y in (4, 19):
            _paint(cells, y, 3, 16)
        for y in (5, 6, 17, 18):
            _paint(cells, y, 3, 6)
        for y in (10, 11, 12):
            _paint(cells, y, 8, 14)
        cells[11 * 20 + 16] = 0
    else:  # sentry icon
        rows = {4: [(9, 10)], 5: [(5, 11)], 6: [(3, 6), (10, 13)], 7: [(1, 3), (13, 18)],
                8: [(1, 1), (14, 15), (18, 18)], 9: [(1, 1), (18, 18)],
                10: [(1, 2), (12, 18)], 11: [(2, 2), (11, 12)],
                12: [(2, 6), (10, 11)], 13: [(6, 6), (10, 10)],
                14: [(5, 6), (10, 11)], 15: [(5, 12)], 16: [(5, 12)],
                17: [(4, 5), (12, 13)], 18: [(3, 4), (13, 14)], 19: [(2, 15)]}
        for y, pairs in rows.items():
            for a, b in pairs:
                _paint(cells, y, a, b)
    return np.asarray(cells, dtype=np.float32)


def _smooth(a):
    src = np.asarray(a, dtype=np.float32).reshape(24, 20)
    padded = np.pad(src, 1)
    out = np.zeros_like(src)
    for j in (-1, 0, 1):
        for k in (-1, 0, 1):
            out += padded[1 + j:1 + j + 24, 1 + k:1 + k + 20] * (1 if j else 2) * (1 if k else 2)
    return (out / 16).ravel()


def _centered(a):
    a = np.asarray(a, dtype=np.float32)
    mass = float(a.sum())
    if mass < 1:
        return a.copy()
    index = np.arange(480)
    dx = float(np.clip(np.dot(index % 20, a) / mass - 9.5, -4, 4))
    dy = float(np.clip(np.dot(index // 20, a) / mass - 11.5, -3, 3))
    result = np.zeros(480, dtype=np.float32)
    for i in range(480):
        x = (i % 20) + dx
        y = (i // 20) + dy
        left = int(np.floor(x))
        top = int(np.floor(y))
        for j in (top, top + 1):
            for k in (left, left + 1):
                if 0 <= k < 20 and 0 <= j < 24:
                    result[i] += a[j * 20 + k] * (1 - abs(k - x)) * (1 - abs(j - y))
    return _smooth(result)


def _similarity(cells, template):
    count = len(template)
    dot = float(np.dot(cells, template))
    sum_c = float(cells.sum())
    sum_t = float(template.sum())
    sum_cc = float(np.dot(cells, cells))
    sum_tt = float(np.dot(template, template))
    return (dot - sum_c * sum_t / count) / np.sqrt(max(1e-8,
        (sum_cc - sum_c * sum_c / count) * (sum_tt - sum_t * sum_t / count)))


EXPECTED = [_centered(_reference(k)) for k in range(3)]

_CALIBRATION = [None, None, None]
_CALIBRATION_LOCK = threading.Lock()
_CALIBRATION_PATH = None


def configure_calibration(path):
    """Load optional custom templates from path and remember it for saving."""
    global _CALIBRATION_PATH
    p = Path(path)
    values = [None, None, None]
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
        templates = data.get("templates") if isinstance(data, dict) else None
        if isinstance(templates, dict):
            for k in range(3):
                raw = templates.get(str(k))
                if isinstance(raw, list) and len(raw) == 480:
                    vector = np.asarray(raw, dtype=np.float32)
                    if np.all(np.isfinite(vector)):
                        values[k] = vector
    except (OSError, ValueError):
        pass
    with _CALIBRATION_LOCK:
        _CALIBRATION_PATH = p
        _CALIBRATION[:] = values
    return calibration_state()


def calibration_state():
    with _CALIBRATION_LOCK:
        return {NAMES[k]: _CALIBRATION[k] is not None for k in range(3)}


def _write_calibration_locked():
    if _CALIBRATION_PATH is None:
        return
    path = Path(_CALIBRATION_PATH)
    templates = {str(k): [round(float(x), 6) for x in _CALIBRATION[k]]
                 for k in range(3) if _CALIBRATION[k] is not None}
    if not templates:
        try:
            path.unlink()
        except FileNotFoundError:
            pass
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {"version": 1, "updated": dt.datetime.now().isoformat(timespec="seconds"),
               "templates": templates}
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    tmp.replace(path)


def set_calibration(k, ink):
    """Store one custom glyph vector (480 values) and persist it."""
    if k not in (0, 1, 2):
        raise ValueError("未知图案类别")
    vector = np.asarray(ink, dtype=np.float32)
    if vector.shape != (480,) or not np.all(np.isfinite(vector)):
        raise ValueError("校准模板无效")
    with _CALIBRATION_LOCK:
        previous = _CALIBRATION[k]
        _CALIBRATION[k] = vector.copy()
        try:
            _write_calibration_locked()
        except Exception:
            _CALIBRATION[k] = previous
            raise
    return calibration_state()


def clear_calibration():
    with _CALIBRATION_LOCK:
        _CALIBRATION[:] = [None, None, None]
        _write_calibration_locked()
    return calibration_state()


def similarity(a, b):
    return _similarity(a, b)


def scores_for(ink):
    ink = np.asarray(ink, dtype=np.float32)
    with _CALIBRATION_LOCK:
        custom = tuple(_CALIBRATION)
    scores = []
    for k in range(3):
        score = max(0.0, _similarity(ink, EXPECTED[k]))
        if custom[k] is not None:
            score = max(score, _similarity(ink, custom[k]))
        scores.append(score)
    return np.asarray(scores, dtype=np.float32)


def _grid(image, quad):
    """Sample the 32x32 grid using the same geometry as the browser reader."""
    a, b, c, d = [np.asarray(p, dtype=np.float64) for p in quad]
    dx, dy = b[0] - c[0], b[1] - c[1]
    ex, ey = d[0] - c[0], d[1] - c[1]
    sx, sy = a[0] - b[0] + c[0] - d[0], a[1] - b[1] + c[1] - d[1]
    det = dx * ey - ex * dy
    if abs(det) < 1:
        return None
    m = (sx * ey - ex * sy) / det
    n = (dx * sy - sx * dy) / det
    xx, xy = b[0] - a[0] + m * b[0], d[0] - a[0] + n * d[0]
    yx, yy = b[1] - a[1] + m * b[1], d[1] - a[1] + n * d[1]
    coords = (np.arange(32)[:, None] + (np.arange(9)[None, :] + 0.5) / 9).ravel()
    xg, yg = np.meshgrid(coords, coords)
    u = (xg - 2.25) / 27.5
    v = np.clip((yg - 5) / 22, 0, 1)
    z = 1 + u * m + v * n
    if np.any(np.abs(z) < 1e-6):
        return None
    px = (a[0] + xx * u + xy * v) / z
    py = (a[1] + yx * u + yy * v) / z
    if not np.all(np.isfinite(px)) or not np.all(np.isfinite(py)):
        return None
    h, w = image.shape[:2]
    if px.min() < 0 or py.min() < 0 or px.max() >= w or py.max() >= h:
        return None
    ix = np.floor(px).astype(np.int32)
    iy = np.floor(py).astype(np.int32)
    sampled = image[iy, ix, ::-1].astype(np.float32)
    return sampled.reshape(32, 9, 32, 9, 3).mean(axis=(1, 3))


def _analyse_grid(grid, contrast):
    if grid is None:
        return None
    pixels = grid[4:28, 6:26, :].reshape(480, 3)
    raw = pixels.min(axis=1)
    ordered = np.sort(raw)
    floor, top = float(ordered[92]), float(ordered[451])
    span = top - floor
    if ordered[199] > 232:
        return None
    if span < contrast or top < 92:
        return None
    high = pixels.max(axis=1)
    pale = np.clip((raw / np.maximum(1, high) - 0.55) / 0.26, 0, 1)
    shaped = np.clip(((raw - floor) / span - 0.34) / 0.53, 0, 1)
    cells = np.where(raw < 70, 0.0, pale * shaped).astype(np.float32)
    fill = float(cells.mean())
    if fill < 0.045 or fill > 0.59:
        return None
    ink = _centered(cells)
    return {"grid": grid, "ink": ink, "scores": scores_for(ink), "fill": fill}


def analyse_quad(image, quad, contrast=24):
    """Return the sampled grid, normalized glyph and class scores for one quad."""
    return _analyse_grid(_grid(image, quad), contrast)


def _read_quad(image, quad, contrast):
    info = analyse_quad(image, quad, contrast)
    if info is None:
        return None
    scores = info["scores"]
    best = float(scores.max())
    k = int(scores.argmax())
    runner = float(np.sort(scores)[-2])
    if best < LIMITS[k] or best - runner < GAP:
        return None
    return NAMES[k], best


def detect(image, strength=68, contrast=24, diagnostics=None):
    """Return panels found by the same bar search as screen.py."""
    b, g, r = cv.split(image)
    gray = cv.cvtColor(image, cv.COLOR_BGR2GRAY)
    found = []
    if diagnostics is not None:
        diagnostics.update(red=0, blue=0, rejected=0)
    for color, main, other in (("red", r, b), ("blue", b, r)):
        diff = cv.subtract(main, other)
        green_diff = cv.subtract(main, g)
        bars = blown_strips(main, other, g, gray, strength)
        levels = (155, strength) if color == "red" else (155, strength, max(20, round(0.65 * strength)))
        for threshold in levels:
            green_limit = max(6, int(threshold * (0.16 if color == "blue" else 0.45)))
            mask = cv.bitwise_and(cv.compare(diff, threshold, cv.CMP_GE),
                                  cv.compare(green_diff, green_limit, cv.CMP_GE))
            mask[main < min(165, 47 + threshold)] = 0
            if cv.countNonZero(mask) < 24:
                continue
            for bar in strips(mask):
                if not any(np.linalg.norm(bar[0] - c) < 0.10 * l and abs(bar[1] - l) < 0.16 * l
                           for c, l, _, _ in bars):
                    bars.append(bar)
        bars = bars[:28]
        if diagnostics is not None:
            diagnostics[color] = len(bars)
        for n, first in enumerate(bars):
            for second in bars[n + 1:]:
                left, right = sorted([first, second], key=lambda item: item[0][0])
                p, h, u, w = left
                q, k, v, z = right
                if min(h, k) < 0.58 * max(h, k) or u @ v < 0.91 or min(w, z) + 1 < 0.28 * (max(w, z) + 1):
                    continue
                height = (h + k) * 0.5
                delta = q - p
                gap = np.linalg.norm(delta) / height
                if not 0.79 < gap < 1.85 or abs(delta @ ((u + v) * 0.5)) > 0.41 * height:
                    continue
                quad = np.float32([p - u * h * 0.5, q - v * k * 0.5, q + v * k * 0.5, p + u * h * 0.5])
                mid = (p + q) * 0.5
                if any(np.linalg.norm(mid - c) < 0.5 * height for c, _ in found):
                    continue
                reading = _read_quad(image, quad, contrast)
                if reading is None:
                    if diagnostics is not None:
                        diagnostics["rejected"] = diagnostics.get("rejected", 0) + 1
                    continue
                name, score = reading
                pad = (q - p) * 0.09
                outline = quad + np.array([-pad - u * h * 0.11, pad - v * k * 0.11,
                                           pad + v * k * 0.11, -pad + u * h * 0.11])
                found.append((mid, dict(color=color, digit=name,
                                        similarity=round(score, 3),
                                        outline=np.rint(outline).astype(int).tolist())))
                if len(found) >= 10:
                    return [d for _, d in found]
    return [d for _, d in found]
