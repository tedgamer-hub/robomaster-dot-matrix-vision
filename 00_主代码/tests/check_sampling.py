"""Checks for manual aligned frame sampling."""
import csv
import json
import sys
import tempfile
from datetime import datetime
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE))
from sampling import save_sample


def check():
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        raw = b"\xff\xd8\xff\xd9"
        aligned = b"\x89PNG\r\n\x1a\nsample"
        meta = {"id": 12, "label": "哨兵", "scores": [0.8, 0.2, 0.93],
                "strength": 100, "contrast": 32}
        moment = datetime(2026, 12, 14, 21, 0, 0, 123000)
        saved = save_sample(folder, meta, raw, aligned, moment)
        assert saved["image"] == "20261214-210000-123-12-哨兵.jpg", saved
        assert saved["aligned"] == "20261214-210000-123-12-哨兵-aligned.png", saved
        assert (folder / saved["image"]).read_bytes() == raw
        assert (folder / saved["aligned"]).read_bytes() == aligned
        side = json.loads((folder / saved["metadata"]).read_text(encoding="utf-8"))
        assert side["id"] == 12 and side["label"] == "哨兵" and side["scores"] == [0.8, 0.2, 0.93]
        rows = list(csv.reader((folder / "样本记录.csv").open(encoding="utf-8-sig", newline="")))
        assert len(rows) == 2 and rows[1][5] == "哨兵" and rows[1][6] == "0.8 0.2 0.93"
        second = save_sample(folder, meta, raw, aligned, moment)
        assert second["image"] == "20261214-210000-123-12-哨兵-2.jpg", second
        assert (folder / second["aligned"]).exists()
        no_aligned = save_sample(folder, {"id": 13, "label": "1", "scores": [0.9]}, raw,
                                 None, datetime(2026, 12, 14, 21, 0, 1, 5000))
        assert no_aligned["aligned"] is None and no_aligned["image"].endswith("-13-1.jpg")
        rows = list(csv.reader((folder / "样本记录.csv").open(encoding="utf-8-sig", newline="")))
        assert len(rows) == 4 and rows[-1][2] == ""
        print("Sampling checks passed: 11 checks")


if __name__ == "__main__":
    check()
