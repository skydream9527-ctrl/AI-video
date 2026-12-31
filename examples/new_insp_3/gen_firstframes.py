"""Windows GPU runner for a single second-edition draft. Never pick or approve shots."""

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "pipeline"))

import bridge
import frames
import ownership
from editing import check_compilation
from orchestrator import SHOTS, read
from production_guard import episode, gpu
from scaffold_standalone import OUT_PARENT


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--episode", required=True, choices=["ep_01", "ep_02", "ep_03"])
    parser.add_argument("--stage", choices=["frames", "video"], default="frames")
    parser.add_argument("--shots", nargs="+")
    parser.add_argument("--candidates", type=int, default=2)
    args = parser.parse_args()
    dirs = list(OUT_PARENT.glob(args.episode + "_*"))
    if len(dirs) != 1:
        parser.error("请先建立第二版独立项目，每集只保留一个工作目录")
    root = dirs[0]
    with episode(root), gpu():
        ownership.check(root, required=bool(ownership.mount()))
        if (root / "07_交付/delivery.json").exists():
            parser.error("本集已交付，请另建版本")
        data = read(root / SHOTS)
        check_compilation(root, data)
        if any(not s.get("visual_check") or not s.get("h3_prompt") for s in data["shots"]):
            parser.error("第二版须逐镜填写 H3 动作和画面观察点")
        if args.stage == "frames":
            sheets = frames.candidates(root, args.shots, n=args.candidates)
            print(json.dumps({"episode": root.name, "sheets": sheets}, ensure_ascii=False, indent=2))
            return
        bridge.run_project(str(root / SHOTS), None, 5400, True, args.shots, False, 2, "small", "cpu")


if __name__ == "__main__":
    main()
