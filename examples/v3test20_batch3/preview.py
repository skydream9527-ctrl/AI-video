"""Compile the three batch-3 rewrite candidates in a temporary directory. Does not write production episodes."""

import json
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
sys.path.insert(0, str(ROOT / "pipeline"))

from script_v2 import compile_ready
from store_locator import write_project_file

STORE = ROOT / "视频项目" / "顺风顺水休闲洗浴"
DRAFTS = ("insp_46.json", "insp_47.json", "insp_49.json")


def main():
    rows = []
    with TemporaryDirectory() as work:
        tmp = Path(work).resolve()
        for name in DRAFTS:
            draft = json.loads((HERE / name).read_text(encoding="utf-8"))
            folder = tmp / draft["episode_id"]
            folder.mkdir()
            write_project_file(folder, STORE, draft["title"])
            path = folder / "episode.json"
            path.write_text(json.dumps(draft, ensure_ascii=False, indent=2), encoding="utf-8")
            check = compile_ready(path)
            shots_path = folder / "05_ComfyUI工作流" / "shots.json"
            shots_data = json.loads(shots_path.read_text(encoding="utf-8")) if shots_path.is_file() else {}
            rows.append({
                "id": draft["episode_id"],
                "title": draft["title"],
                "shots": len(draft["shots"]),
                "frames": (shots_data.get("spec") or {}).get("frames"),
                "speedup_factor": (shots_data.get("speedup") or {}).get("factor"),
                "errors": check.get("errors") or [],
                "warnings": check.get("warnings") or [],
                "duration": (check.get("duration") or {}).get("message", ""),
            })
    print(json.dumps(rows, ensure_ascii=False, indent=2))
    return 1 if any(row["errors"] for row in rows) else 0


if __name__ == "__main__":
    sys.exit(main())
