# SPDX-License-Identifier: AGPL-3.0-only
"""Manual aligned frame samples for the live detector."""
import csv
import datetime as dt
import json
import threading
from pathlib import Path

_lock = threading.Lock()


def _safe_name(text):
    cleaned = "".join(ch for ch in text if ch not in '<>:"/\\|?*' and ord(ch) >= 32)
    return cleaned.strip() or "样本"


def save_sample(folder, meta, raw_jpeg, aligned_png=None, moment=None):
    """Save raw/aligned images and metadata; append one CSV row; return file names."""
    folder = Path(folder)
    moment = moment or dt.datetime.now()
    label = str(meta.get("label") or "样本")
    stamp = moment.strftime("%Y%m%d-%H%M%S-") + f"{moment.microsecond // 1000:03d}"
    base = _safe_name(f"{stamp}-{meta.get('id', 0)}-{label}")
    raw_name = base + ".jpg"
    aligned_name = base + "-aligned.png" if aligned_png else None
    meta_name = base + ".json"
    with _lock:
        folder.mkdir(parents=True, exist_ok=True)
        n = 1
        while (folder / raw_name).exists() or (folder / meta_name).exists() or (
                aligned_name and (folder / aligned_name).exists()):
            n += 1
            raw_name = f"{base}-{n}.jpg"
            meta_name = f"{base}-{n}.json"
            aligned_name = f"{base}-{n}-aligned.png" if aligned_png else None
        (folder / raw_name).write_bytes(raw_jpeg)
        if aligned_png:
            (folder / aligned_name).write_bytes(aligned_png)
        record = {"saved_at": moment.isoformat(timespec="milliseconds"),
                  "image": raw_name, "aligned_image": aligned_name, "metadata": meta_name}
        record.update(meta)
        (folder / meta_name).write_text(json.dumps(record, ensure_ascii=False, indent=2),
                                        encoding="utf-8")
        log_path = folder / "样本记录.csv"
        new = not log_path.exists()
        with log_path.open("a", encoding="utf-8-sig" if new else "utf-8", newline="") as f:
            writer = csv.writer(f)
            if new:
                writer.writerow(["保存时间", "图像文件", "对齐图像", "元数据文件", "帧号", "类别",
                                 "三类相似度", "色差阈值", "字符亮差阈值"])
            writer.writerow([moment.isoformat(timespec="milliseconds"), raw_name,
                             aligned_name or "", meta_name, meta.get("id", ""), label,
                             " ".join(str(x) for x in meta.get("scores", [])),
                             meta.get("strength", ""), meta.get("contrast", "")])
    return {"image": raw_name, "aligned": aligned_name, "metadata": meta_name}
