"""Generate first-frame candidates for the 3 standalone episodes serially."""
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "pipeline"))

import frames
from production_guard import gpu

BASE = ROOT / "视频项目" / "顺风顺水休闲洗浴" / "新灵感独立3条"
DIRS = [
    BASE / "ep_01_同一晚两种耗法",
    BASE / "ep_02_工牌还在外套先飞",
    BASE / "ep_03_肩峰抬到一半僵住",
]


def main():
    out = {}
    with gpu():
        for d in DIRS:
            t0 = time.time()
            sheets = frames.candidates(d, None, n=2)
            out[d.name] = {"seconds": round(time.time() - t0, 1), "sheets": sheets}
            print(d.name, json.dumps(out[d.name], ensure_ascii=False), flush=True)
    (ROOT / "examples" / "new_insp_3" / "firstframe_sheets.json").write_text(
        json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8"
    )


if __name__ == "__main__":
    main()
