"""Validate the second cut in isolation. --apply creates a new, unapproved workspace."""
import argparse
import json
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "pipeline"))

import creative
import frames
from build_workflows import build
from flow import init_project
from orchestrator import SHOTS, read, save
from preflight import preflight
from script_v2 import compile_ready

STORE = ROOT / "视频项目" / "顺风顺水休闲洗浴"
OUT_PARENT = STORE / "剧情试片_第二版"
SRC = ROOT / "idea" / "顺风顺水_剧情试片"


def scripts():
    docs = [read(path) for path in sorted(SRC.glob("ep_*.json"))]
    cfg = read(SRC / "brief.json")
    pool = read(SRC / "creative_pool.json")["ideas"]
    ranked = creative.rank(pool, cfg, read(STORE / "store_profile.json"))
    creative.select(ranked, cfg, [doc["idea_id"] for doc in docs])
    for doc in docs:
        item = next(row for row in pool if row["id"] == doc["idea_id"])
        if any(doc[k] != item[k] for k in ("title", "primary_selling_point", "inspiration_id")):
            raise ValueError(f"{doc['episode_id']} 与候选池不一致")
    return docs


def stage(parent, docs):
    report = []
    for doc in docs:
        folder = parent / (doc["episode_id"] + "_" + doc["title"])
        folder.mkdir(exist_ok=False)
        init_project(folder, title=doc["title"], store=STORE)
        target = folder / "episode.json"
        save(target, doc)
        check = compile_ready(target)
        if check["errors"] or not check["written"]:
            raise ValueError(f"{doc['title']} 编译失败 {check['errors']}")
        data = read(folder / SHOTS)
        plan = preflight(folder / SHOTS)
        if plan["errors"]:
            raise ValueError(plan["errors"])
        jobs = {job[0]: job for job in frames.jobs(folder)}
        lengths = []
        for shot in data["shots"]:
            sid = shot["id"]
            if not shot.get("visual_check") or sid not in jobs:
                raise ValueError(f"{sid} 缺少观察点或首帧任务")
            wf = build(shot, data["spec"], i2v=True)
            node = wf["6"]
            if (node["class_type"] != "MiniMaxH3ImageToVideo"
                    or node["inputs"].get("first_frame") != ["16", 0]
                    or wf["16"]["inputs"]["image"] != frames.frame_path(folder, sid).name):
                raise ValueError(f"{sid} H3 首帧接线错误")
            lengths.append(node["inputs"]["length"])
        report.append({"title": doc["title"], "episode": doc["episode_id"],
                       "h3_i2v_frames": lengths, "speed": data["speedup"]["factor"],
                       "dissolves": plan["plan"]["transitions"], "seconds": plan["plan"]["total"],
                       "warnings": list(dict.fromkeys(check["warnings"] + plan["warnings"]))})
    return report


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--apply", action="store_true", help="仅新建第二版目录，不改已有项目")
    args = ap.parse_args()
    docs = scripts()
    with tempfile.TemporaryDirectory() as tmp:
        report = stage(Path(tmp), docs)
    if args.apply:
        if OUT_PARENT.exists():
            ap.error(f"不覆盖已有项目 {OUT_PARENT}，请在对应 episode.json 上逐镜修改")
        OUT_PARENT.mkdir()
        report = stage(OUT_PARENT, docs)
    print(json.dumps({"mode": "draft" if args.apply else "preview", "episodes": report},
                     ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
