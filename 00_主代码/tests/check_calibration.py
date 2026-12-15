"""Checks for persisted glyph calibration templates."""
import json
import os
import sys
import tempfile
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent
if os.name == "nt":
    sys.path.insert(0, str(BASE / "runtime"))
sys.path.insert(0, str(BASE))
import screen


def check():
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "校准" / "现场校准.json"
        screen.configure_calibration(path)
        assert not any(screen.calibration_state().values())
        screen.set_calibration(2, screen.EXPECTED[0])
        scores = screen.scores_for(screen.EXPECTED[0])
        assert float(scores[2]) > 0.99 and screen.calibration_state()["哨兵"]
        saved = json.loads(path.read_text(encoding="utf-8"))
        assert saved["version"] == 1 and len(saved["templates"]["2"]) == 480
        screen.set_calibration(1, screen.EXPECTED[2])
        screen.configure_calibration(path)
        state = screen.calibration_state()
        assert state == {"1": False, "3": True, "哨兵": True}, state
        assert float(screen.scores_for(screen.EXPECTED[2])[1]) > 0.99
        screen.clear_calibration()
        assert not path.exists() and not any(screen.calibration_state().values())
        try:
            screen.set_calibration(9, screen.EXPECTED[0])
        except ValueError:
            pass
        else:
            raise AssertionError("invalid class accepted")
        try:
            screen.set_calibration(0, [0.0] * 10)
        except ValueError:
            pass
        else:
            raise AssertionError("invalid vector accepted")
        print("Calibration checks passed: 9 checks")


if __name__ == "__main__":
    check()
